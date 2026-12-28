-- luacheck: globals script game storage prototypes
local distance = require("util").distance
local M = {}
local cursor_order_tag = "yi_engines_cursor_order"

local function position_key(surface, position)
  return surface.index .. ":" .. math.floor(position.x) .. ":" .. math.floor(position.y)
end

-- Redux registers its visible inserters here; each assembly has one belt
-- and one or more inserters, depending on its tier and operating mode.
local function assembly(main)
  if main.type == "loader-1x1" then
    return main, {}
  end
  local name = main.name
  local belt
  local hands = { main }
  for _, part in
    ipairs(main.surface.find_entities_filtered({
      position = main.position,
      force = main.force,
      name = { name .. "-i", name .. "-l", name .. "-turbo-l", name .. "-turbo-lf-l" },
    }))
  do
    if part.type == "loader-1x1" then
      belt = part
    else
      hands[#hands + 1] = part
    end
  end
  return belt, hands
end

-- Mining one end removes the wire from the other loader. Keep the same
-- wire record if that loader changes tier while the first build is waiting.
local function pending_wires(entity)
  if not storage.loader_ghosts then
    return
  end
  local wires
  for _, pending in pairs(storage.loader_swaps) do
    if pending.wires and pending.old ~= entity then
      for _, wire in ipairs(pending.wires) do
        if wire.other == entity then
          wires = wires or {}
          wires[#wires + 1] = wire
        end
      end
    end
  end
  return wires
end

-- Redux disables wires and controls on its optional Chute.
local function incompatible_circuit(target, belt)
  if not (target and target.nerf_mode) then
    return false
  end
  local control = belt.get_control_behavior()
  if
    control
    and (
      control.circuit_enable_disable
      or control.circuit_set_filters
      or control.circuit_read_transfers
      or control.connect_to_logistic_network
    )
  then
    return true
  end
  for _, connector in pairs(belt.get_wire_connectors(false)) do
    if connector.connection_count > 0 then
      return true
    end
  end
  return pending_wires(belt) ~= nil
end

local function save_wires(swap, belt, hands)
  -- The other end may have been mined before this replacement was ordered.
  -- Share its pending wire record, then append connections still on the loader.
  swap.wires = pending_wires(swap.old)
  local members = { [belt.unit_number] = belt }
  for _, hand in ipairs(hands) do
    members[hand.unit_number] = hand
  end
  for _, part in pairs(members) do
    for _, connector in pairs(part.get_wire_connectors(false)) do
      for _, connection in ipairs(connector.connections) do
        local target = connection.target
        local other = target.owner
        if not members[other.unit_number] then
          swap.wires = swap.wires or {}
          swap.wires[#swap.wires + 1] = {
            id = connector.wire_connector_id,
            other = other,
            other_id = target.wire_connector_id,
            origin = connection.origin,
          }
        end
      end
    end
  end
end

local function restore_circuit(swap, belt, hands)
  local main = hands and hands[1] or belt
  for _, wire in ipairs(swap.wires or {}) do
    if wire.other.valid then
      local target = wire.other.get_wire_connector(wire.other_id, true)
      main.get_wire_connector(wire.id, true).connect_to(target, false, wire.origin)
    else
      wire.other = main
    end
  end
  if not swap.control then
    return
  end
  local control = belt.get_or_create_control_behavior()
  if main == belt then
    for key, value in pairs(swap.control) do
      control[key] = value
    end
  end
  -- Redux distributes its configuration to the whole assembly, except for
  -- Factorio's red/green network selections.
  control.input_networks = swap.input_networks
  control.output_networks = swap.output_networks
  for _, hand in ipairs(hands or {}) do
    local inserter = hand.get_or_create_control_behavior()
    inserter.input_networks = swap.input_networks
    inserter.output_networks = swap.output_networks
  end
end

local function take_cargo(belt, hands)
  local items = {}
  for lane = 1, 2 do
    for _, item in ipairs(belt.get_transport_line(lane).get_detailed_contents()) do
      items[#items + 1] = { source = item.stack, lane = lane, position = item.position }
    end
  end
  local left = belt.get_transport_line(1).get_line_item_position(0)
  local right = belt.get_transport_line(2).get_line_item_position(0)
  for _, hand in ipairs(hands) do
    if hand.held_stack.valid_for_read then
      local endpoint = belt.loader_type == "input" and hand.pickup_position or hand.drop_position
      local lane = distance(endpoint, left) <= distance(endpoint, right) and 1 or 2
      items[#items + 1] = { source = hand.held_stack, hand = hand, lane = lane }
    end
  end
  if #items == 0 then
    return
  end
  local inventory = game.create_inventory(#items + 1)
  for i, item in ipairs(items) do
    if item.hand then
      inventory[i].transfer_stack(item.source)
    else
      inventory[i].set_stack(item.source)
    end
    item.source = nil
  end
  for lane = 1, 2 do
    belt.get_transport_line(lane).clear()
  end
  return { inventory = inventory, items = items }
end

local function put_cargo(cargo, belt, rollback)
  if not cargo then
    return
  end
  for i, item in ipairs(cargo.items) do
    local stack = cargo.inventory[i]
    local line = belt.get_transport_line(item.lane)
    if item.hand then
      if rollback and item.hand.valid then
        item.hand.held_stack.transfer_stack(stack)
      end
      if stack.valid_for_read then
        local single = cargo.inventory[#cargo.inventory]
        while stack.valid_for_read do
          single.transfer_stack(stack, 1)
          line.force_insert_at(0, single)
          single.clear()
        end
      end
    else
      line.force_insert_at(item.position, stack, stack.count)
    end
  end
  cargo.inventory.destroy()
end

local function forget(key)
  local swap = storage.loader_swaps[key]
  if swap.watch then
    storage.loader_ghosts[swap.watch] = nil
    if not next(storage.loader_ghosts) then
      storage.loader_ghosts = nil
    end
    swap.watch = nil
  else
    storage.loader_expiring[key] = nil
    if not next(storage.loader_expiring) then
      storage.loader_expiring = nil
      script.on_event(defines.events.on_tick, nil)
    end
  end
  storage.loader_swaps[key] = nil
  if not next(storage.loader_swaps) then
    storage.loader_swaps = nil
  end
end

local function recover(key, swap)
  -- Another cursor action can also discover a canceled ghost before its
  -- destruction event arrives. Cancel only the removal we ordered.
  if swap.awaiting_mining and not swap.ghost.valid and swap.old.valid and swap.old.to_be_deconstructed() then
    swap.old.cancel_deconstruction(swap.force)
  end
  if swap.locked and swap.old.valid then
    swap.old.minable_flag = true
  end
  if swap.cargo then
    if swap.belt.valid then
      put_cargo(swap.cargo, swap.belt, true)
    else
      -- Another mining/build listener can remove the source and cancel the build.
      if swap.surface.valid then
        swap.surface.spill_inventory({ position = swap.position, inventory = swap.cargo.inventory, allow_belts = false })
      end
      swap.cargo.inventory.destroy()
    end
  end
  forget(key)
end

local function cancel_placement(entity, item, event)
  local surface, position = entity.surface, entity.position
  local refund = { name = item, quality = entity.quality.name }
  local consumed = event.consumed_items and event.consumed_items.find_item_stack(refund)
  local stack = consumed or event.stack
  refund.health = stack and stack.valid and stack.valid_for_read and stack.health or entity.health / entity.max_health
  local pickup_force = event.robot and entity.force
  entity.destroy()

  local builder
  if consumed then
    builder = game.get_player(event.player_index)
  elseif event.platform then
    builder = event.platform.valid and event.platform.hub
  elseif not pickup_force then
    -- Script revival can build a placer without consuming an item.
    return
  end
  if not (builder and builder.valid and builder.insert(refund) == 1) then
    -- Construction robots finish consuming their carried stack after this event.
    surface.spill_item_stack({ position = position, stack = refund, force = pickup_force, allow_belts = false })
  end
end

local function expire(event)
  for key in pairs(storage.loader_expiring) do
    local swap = storage.loader_swaps[key]
    if swap.tick < event.tick then
      recover(key, swap)
    end
  end
end

local function remember(key, swap)
  storage.loader_swaps = storage.loader_swaps or {}
  storage.loader_swaps[key] = swap
  if swap.ghost and swap.ghost.valid then
    swap.watch = script.register_on_object_destroyed(swap.ghost)
    storage.loader_ghosts = storage.loader_ghosts or {}
    storage.loader_ghosts[swap.watch] = key
  else
    if not storage.loader_expiring then
      storage.loader_expiring = {}
      script.on_event(defines.events.on_tick, expire)
    end
    storage.loader_expiring[key] = true
  end
end

-- Redux reads filters from the main inserter when it creates the rest of the assembly.
local function set_redux_filters(inserter, swap)
  if inserter.filter_slot_count == 0 then
    return
  end
  for i = 1, inserter.filter_slot_count do
    inserter.set_filter(i, swap.filters[i])
  end
  inserter.use_filters = swap.filter_mode ~= "none"
  if inserter.use_filters then
    inserter.inserter_filter_mode = swap.filter_mode
  end
end

local function redux_config(swap)
  local config = table.deepcopy(swap.control or {})
  config.read_transfers = config.circuit_read_transfers
  config.circuit_read_transfers = nil
  config.direction = swap.mode == "input" and (swap.direction + 8) % 16 or swap.direction
  config.loader_type = swap.mode
  return config
end

local function sync_settings(swap, belt)
  swap.direction, swap.mode = belt.direction, belt.loader_type
  -- The Redux settings window edits the internal loader.
  local control = belt.get_control_behavior()
  swap.control = control
    and {
      circuit_enable_disable = control.circuit_enable_disable,
      circuit_condition = control.circuit_condition,
      circuit_set_filters = control.circuit_set_filters,
      circuit_read_transfers = control.circuit_read_transfers,
      connect_to_logistic_network = control.connect_to_logistic_network,
      logistic_condition = control.logistic_condition,
    }
  if control then
    swap.input_networks = control.input_networks
    swap.output_networks = control.output_networks
  end
  swap.filters = {}
  for i = 1, belt.filter_slot_count do
    swap.filters[i] = belt.get_filter(i)
  end
  swap.filter_mode = belt.loader_filter_mode or "none"
  if swap.old ~= belt then
    return
  end
  if belt.prototype.loader_adjustable_belt_stack_size then
    swap.stack_size = belt.loader_belt_stack_size_override
  end

  local ghost = swap.ghost
  if not (ghost and ghost.valid) or swap.remote_cursor then
    return
  end
  local tags = ghost.tags or {}
  tags.no_snapping = "true"
  tags.ml_config = redux_config(swap)
  ghost.tags = tags
  set_redux_filters(ghost, swap)
end

local function new_swap(old, belt, target, quality, tick, planner_ghost)
  local swap = {
    old = old,
    belt = belt,
    position = old.position,
    surface = old.surface,
    force = old.force,
    target = target,
    quality = quality,
    tick = tick,
    ghost = planner_ghost,
  }
  sync_settings(swap, belt)
  return swap
end

local function set_blueprint_entities(blueprint, entries)
  if script.active_mods.base ~= "2.1.20" then
    blueprint.set_blueprint_entities(entries, false)
    return
  end

  -- The 2.1.20 setter always snaps positions to the world grid. A captured
  -- layout has a common origin, determined by the entity on its coarsest grid.
  local anchor
  local size = 1
  for _, entry in ipairs(entries) do
    -- Despite its legacy name, this property returns a size in tiles.
    local grid_size = prototypes.entity[entry.name].building_grid_bit_shift
    if grid_size > size then
      anchor = entry
      size = grid_size
    end
  end
  if not anchor then
    blueprint.set_blueprint_entities(entries)
    return
  end

  -- Let Factorio position this prototype and direction on its world grid.
  local inventory = game.create_inventory(1)
  local probe = inventory[1]
  probe.set_stack({ name = "blueprint" })
  probe.set_blueprint_entities({
    {
      entity_number = 1,
      name = anchor.name,
      direction = anchor.direction,
      position = anchor.position,
      mirror = anchor.mirror,
    },
  })
  local world = probe.get_blueprint_entities()[1].position
  inventory.destroy()

  local grid = blueprint.blueprint_snap_to_grid
  local absolute = blueprint.blueprint_absolute_snapping
  local offset = blueprint.blueprint_position_relative_to_grid
  blueprint.blueprint_snap_to_grid = { size, size }
  blueprint.blueprint_absolute_snapping = true
  blueprint.blueprint_position_relative_to_grid =
    { (world.x - anchor.position.x) % size, (world.y - anchor.position.y) % size }
  blueprint.set_blueprint_entities(entries)
  blueprint.blueprint_snap_to_grid = grid
  blueprint.blueprint_absolute_snapping = absolute
  if offset then
    blueprint.blueprint_position_relative_to_grid = offset
  end
end

function M.register(loaders, snap)
  local registered = script.active_mods["miniloader-redux"] and prototypes.mod_data.miniloader
  local registry = registered and registered.data or {}
  local placers = {}
  for name in pairs(loaders) do
    placers[name .. "-placement"] = name
    local target = name .. "-upgrade"
    local index = 1
    while prototypes.entity[target] do
      placers[target] = name
      index = index + 1
      target = name .. "-upgrade-" .. index
    end
  end

  -- A pending demolition can keep the native ghost from fitting over Redux's
  -- hidden belt. Blueprints should still describe the finished Yuoki loader.
  local function prepare_blueprint(blueprint, player)
    if not (blueprint and blueprint.valid) then
      return
    end
    local record = blueprint.object_name == "LuaRecord"
    if record then
      if blueprint.type ~= "blueprint" or (not player and not blueprint.valid_for_write) then
        return
      end
    elseif not blueprint.valid_for_read or not blueprint.is_blueprint then
      return
    end
    if not blueprint.is_blueprint_setup() then
      return
    end
    for _, item in pairs(blueprint.cost_to_build) do
      if loaders[item.name] then
        local entries = blueprint.get_blueprint_entities()
        local changed = false
        for index, entry in ipairs(entries) do
          local native = placers[entry.name]
          if native then
            entry.name = native
            entry.variation = nil
            entry.type = "output"
            changed = true
          end
          -- Factorio recreates section 1 only when the hub requests missing construction materials.
          local requests = entry.request_filters
          if entry.request_missing_construction_materials and requests and requests.sections then
            table.remove(requests.sections, 1)
            for _, section in ipairs(requests.sections) do
              section.index = section.index - 1
            end
          end
          if loaders[entry.name] and entry.tags and entry.tags[cursor_order_tag] then
            entry.tags[cursor_order_tag] = nil
            if not player then
              blueprint.set_blueprint_entity_tag(index, cursor_order_tag, nil)
            end
          end
        end
        if changed then
          if record and player then
            -- Prepare the stamp before replacing the selected library record in the cursor.
            local inventory = game.create_inventory(1)
            local copy = inventory[1]
            if copy.import_stack(blueprint.export_record()) == 0 then
              set_blueprint_entities(copy, entries)
              if player.clear_cursor() then
                player.cursor_stack.swap_stack(copy)
                player.cursor_stack_temporary = true
              end
            end
            inventory.destroy()
          else
            set_blueprint_entities(blueprint, entries)
          end
        end
        return
      end
    end
  end

  local function cursor_blueprint_stack(player)
    local stack = player.cursor_stack
    while stack and stack.valid_for_read and stack.is_blueprint_book and stack.active_index do
      stack = stack.get_inventory(defines.inventory.item_main)[stack.active_index]
    end
    return stack and stack.valid_for_read and stack.is_blueprint and stack
  end

  local function cursor_blueprint(player)
    local record = player.cursor_record
    if not record then
      return cursor_blueprint_stack(player)
    end
    while record and record.type == "blueprint-book" do
      record = record.get_selected_record(player)
    end
    return record and record.type == "blueprint" and record
  end

  if next(registry) then
    script.on_event(defines.events.on_player_setup_blueprint, function(event)
      -- The setup event supplies the record the player is explicitly reassigning.
      prepare_blueprint(event.record or event.stack or cursor_blueprint_stack(game.get_player(event.player_index)))
    end)
    script.on_event(defines.events.on_player_configured_blueprint, function(event)
      prepare_blueprint(cursor_blueprint_stack(game.get_player(event.player_index)))
    end)
  end

  local cursor_placements = {}
  local function pre_build(event)
    local p = game.get_player(event.player_index)
    cursor_placements[p.index] = nil
    -- Script-created blueprints can bypass the player capture events.
    if registered and event.build_mode == defines.build_mode.superforced and p.is_cursor_blueprint() then
      local automatic = settings.global["bpsb-god-building"]
      if automatic and automatic.value and p.surface.name:match("^bpsb%-lab%-[pf]%-") then
        prepare_blueprint(cursor_blueprint(p), p)
      end
      return
    end
    local cursor = p.cursor_stack
    local item = cursor and cursor.valid_for_read and cursor.prototype or p.cursor_ghost and p.cursor_ghost.name
    local result = item and item.place_result
    if not result or result.fast_replaceable_group ~= "loader" then
      return
    end
    local native = loaders[result.name]
    if not native and not registered then
      return
    end
    local unsupported = not native and not placers[result.name] and not registry[result.name]
    local surface = p.surface
    local pos = { x = math.floor(event.position.x) + 0.5, y = math.floor(event.position.y) + 0.5 }
    local key = position_key(surface, pos)
    local automatic = settings.global["bpsb-god-building"]
    local lab = p.controller_type == defines.controllers.remote
      and automatic
      and automatic.value
      and surface.name:match("^bpsb%-lab%-[pf]%-") ~= nil
    local previous = storage.loader_swaps and storage.loader_swaps[key]
    if previous then
      if previous.ghost and previous.ghost.valid then
        return
      end
      recover(key, previous)
    end
    local old
    for _, e in
      ipairs(surface.find_entities_filtered({ position = pos, force = p.force, type = { "loader-1x1", "inserter" } }))
    do
      if (not unsupported and loaders[e.name]) or (not registry[result.name] and registry[e.name]) then
        old = e
        break
      end
    end
    local quality = cursor and cursor.valid_for_read and cursor.quality or p.cursor_ghost.quality
    local same = old and old.name == (native and result.name or placers[result.name]) and old.quality == quality
    local turn = same
      and p.cursor_ghost
      and old.minable
      and old.rotatable
      and not old.to_be_deconstructed()
      and not old.to_be_upgraded()
    if turn and lab then
      -- Automatic sandboxes can demolish the original before the ghost event.
      -- Turn it now and keep the duplicate-placement lock below.
      snap(old, event.direction)
    elseif native or turn or (lab and placers[result.name] and not (old and old.minable)) then
      cursor_placements[p.index] = { tick = event.tick, key = key, target = result.name, turn = turn and old }
      return
    end
    if not old or not old.minable or old.prototype.fast_replaceable_group ~= result.fast_replaceable_group then
      return
    end
    local belt, hands = assembly(old)
    if not belt then
      return
    end
    local swap = new_swap(old, belt, result.name, quality.name, event.tick)
    -- An unrelated cursor helper can collide with the visible inserter alone.
    -- Block its fast replacement before Redux destroys the loaded hidden parts.
    local protected = incompatible_circuit(registry[result.name], belt)
    if unsupported or protected or same then
      if protected then
        p.create_local_flying_text({ position = pos, text = { "yi-engines-message.miniloader-controlled" } })
      end
      old.minable_flag = false
      swap.locked = true
      remember(key, swap)
      return
    end
    swap.lab = lab
    if p.controller_type == defines.controllers.remote and not swap.lab then
      if registry[old.name] or registry[result.name] then
        swap.remote_cursor = true
        remember(key, swap)
      end
      return
    end
    -- Fast replacement disconnects wires before the player pre-mining event.
    save_wires(swap, belt, hands)
    if swap.lab then
      swap.player_index = event.player_index
      swap.cargo = take_cargo(belt, hands)
    end
    remember(key, swap)
  end
  script.on_event(defines.events.on_pre_build, pre_build)

  -- Undo and redo report their actions after the individual rotations and
  -- ghost builds. Match only entities from those events in the same tick.
  local recent = {}
  local function remember_action(event, entity, order_id)
    if recent.tick ~= event.tick then
      recent = { tick = event.tick }
    end
    recent[position_key(entity.surface, entity.position)] = {
      player = event.player_index,
      entity = entity,
      order_id = order_id,
      direction = entity.direction,
      mode = entity.loader_type,
    }
  end

  script.on_event(defines.events.on_player_rotated_entity, function(event)
    local loader = event.entity
    if not (loader.valid and loaders[loader.name]) then
      return
    end
    if recent.tick == event.tick then
      recent[position_key(loader.surface, loader.position)] = nil
    end
    if game.get_player(event.player_index).is_cursor_blueprint() then
      return
    end
    -- The native cursor can turn a loader without creating a ghost. Normal
    -- rotation reverses flow and should keep a connected machine on its side.
    local cursor = cursor_placements[event.player_index]
    loader.update_connections()
    if cursor and cursor.tick == event.tick and cursor.turn == loader then
      cursor_placements[event.player_index] = nil
      snap(loader, loader.direction)
    elseif not loader.loader_container then
      remember_action(event, loader)
      snap(loader)
    end
  end)

  -- A player can wire the loader after ordering a Chute. Cancel before
  -- mining takes any cargo, whether the ghost came from a planner or blueprint.
  local function cancel_incompatible_order(old, ghost)
    if ghost and ghost.valid and loaders[old.name] and incompatible_circuit(registry[ghost.ghost_name], old) then
      ghost.destroy()
      old.cancel_deconstruction(old.force)
      return true
    end
    return false
  end

  local function pre_mined(event)
    local old = event.entity
    local key = position_key(old.surface, old.position)
    local swap = storage.loader_swaps and storage.loader_swaps[key]
    if swap and swap.old == old and (event.player_index or swap.awaiting_mining) then
      if not swap.cargo and not swap.locked then
        local belt, hands = assembly(old)
        if belt then
          if swap.awaiting_mining then
            if cancel_incompatible_order(old, swap.ghost) then
              forget(key)
              return
            end
            swap.awaiting_mining = nil
            -- Settings may have changed while the construction order was waiting.
            sync_settings(swap, belt)
            save_wires(swap, belt, hands)
          end
          swap.cargo = take_cargo(belt, hands)
        end
      end
      return
    end
    if event.player_index then
      return
    end
    -- A construction robot can mine an ordered upgrade much later than the
    -- cursor action. Read what is moving now, when mining actually starts.
    local target, quality = old.get_upgrade_target()
    local ghost
    if not target then
      for _, candidate in
        ipairs(
          old.surface.find_entities_filtered({ position = old.position, force = old.force, type = "entity-ghost" })
        )
      do
        if placers[candidate.ghost_name] or loaders[candidate.ghost_name] or registry[candidate.ghost_name] then
          ghost = candidate
          target = candidate.ghost_prototype
          quality = candidate.quality
          break
        end
      end
    end
    if
      not target
      or not (placers[target.name] or (ghost and loaders[target.name]) or (loaders[old.name] and registry[target.name]))
    then
      return
    end
    local belt, hands = assembly(old)
    if not belt then
      return
    end
    if swap then
      recover(key, swap)
    end
    if cancel_incompatible_order(old, ghost) then
      return
    end
    swap = new_swap(old, belt, target.name, quality and quality.name, event.tick)
    swap.ghost = ghost
    local tags = ghost and ghost.tags or {}
    if tags.ml_config or (ghost and loaders[target.name] and not tags[cursor_order_tag]) then
      -- Explicit blueprint controls take precedence over the old loader.
      swap.control = nil
    end
    save_wires(swap, belt, hands)
    swap.cargo = take_cargo(belt, hands)
    remember(key, swap)
  end

  -- In-place upgrades skip pre_mined. Factorio reports the old entity and
  -- its upgrade target immediately before building the new one on this tile.
  local function upgrading(event)
    local old = event.entity
    if not (storage.loader_ghosts and old and old.valid and loaders[old.name]) then
      return
    end
    local target, quality = old.get_upgrade_target()
    if not (target and loaders[target.name]) then
      return
    end
    local key = position_key(old.surface, old.position)
    local wires = pending_wires(old)
    if wires and not storage.loader_swaps[key] then
      remember(key, {
        old = old,
        belt = old,
        target = target.name,
        force = old.force,
        quality = quality and quality.name,
        tick = event.tick,
        wires = wires,
      })
    end
  end

  local function track_cursor_order(order, key)
    script.register_on_object_destroyed(order)
    local id = order.unit_number
    storage.loader_cursor_orders = storage.loader_cursor_orders or {}
    storage.loader_cursor_orders[id] = key
    local tags = order.tags or {}
    tags[cursor_order_tag] = id
    order.tags = tags
  end

  script.on_event({ defines.events.on_undo_applied, defines.events.on_redo_applied }, function(event)
    if recent.tick ~= event.tick then
      return
    end
    for _, action in ipairs(event.actions) do
      local target = action.target
      if (action.type == "rotated-entity" or action.type == "removed-entity") and target and loaders[target.name] then
        local surface = action.surface_index and game.get_surface(action.surface_index)
        local key = surface and position_key(surface, target.position)
        local change = recent[key]
        if change and change.player == event.player_index and change.entity.valid then
          local entity = change.entity
          if action.type == "rotated-entity" and entity.name == target.name then
            -- Replaying a stamp can rotate the loader with an empty cursor.
            entity.loader_type = change.mode
            entity.direction = change.direction
            entity.update_connections()
          elseif
            action.type == "removed-entity"
            and change.order_id
            and action.tags
            and action.tags[cursor_order_tag] == change.order_id
            and entity.ghost_name == target.name
          then
            -- The restored ghost has a new unit number. A failed redo can
            -- report the same position without creating a ghost at all.
            track_cursor_order(entity, key)
          end
        end
      end
    end
    recent = {}
  end)

  local function built(event)
    local entity = event.entity
    if not (entity and entity.valid) then
      return
    end
    local ghost = entity.type == "entity-ghost"
    local name = ghost and entity.ghost_name or entity.name
    local key = position_key(entity.surface, entity.position)
    -- A sandbox can revive a placement inside the build action without passing
    -- the player. Match only the original cursor action, never a blueprint copy.
    local revived_by = event.name == defines.events.script_raised_revive and entity.last_user
    local index = event.player_index or (revived_by and revived_by.index)
    local cursor = cursor_placements[index]
    if cursor and cursor.tick == event.tick and cursor.key == key and cursor.target == name then
      cursor_placements[index] = nil
    else
      cursor = nil
    end
    if ghost then
      local old = cursor and cursor.turn
      if old and old.valid then
        -- A same-tier ghost can schedule demolition even for a simple turn.
        local direction = entity.direction
        entity.destroy()
        old.cancel_deconstruction(old.force)
        snap(old, direction)
        return
      end
      if loaders[name] then
        if cursor then
          track_cursor_order(entity, key)
          return
        end
        -- Scripted blueprint copies can carry the source ghost's tags.
        local tags = entity.tags
        if tags and tags[cursor_order_tag] and tags[cursor_order_tag] ~= entity.unit_number then
          if event.name == defines.events.on_built_entity then
            remember_action(event, entity, tags[cursor_order_tag])
          end
          tags[cursor_order_tag] = nil
          entity.tags = tags
        end
        return
      end
    end

    local swap = storage.loader_swaps and storage.loader_swaps[key]
    if
      swap
      and (
        swap.target ~= name
        or swap.locked
        or swap.force ~= entity.force
        or (swap.quality and swap.quality ~= entity.quality.name)
      )
    then
      swap = nil
    end
    if ghost then
      -- Automatic sandbox construction may queue demolition and ghost revival
      -- separately. Complete this accepted swap while its cargo is in hand.
      if swap and swap.lab then
        if swap.old.valid and swap.old.to_be_deconstructed() then
          swap.old.destroy({ raise_destroy = true })
        end
        if not swap.old.valid and entity.valid then
          entity.silent_revive({ raise_revive = true })
        end
      elseif swap and swap.remote_cursor and swap.old.valid and not swap.ghost then
        -- Keep remote cursor orders paired just like planner orders. Two connected
        -- loaders may both be gone by the time either replacement arrives.
        forget(key)
        swap.ghost = entity
        swap.awaiting_mining = true
        remember(key, swap)
      elseif placers[name] then
        -- Construction orders and blueprints use the real loader prototype.
        -- Only the initial cursor placement needs the Redux collision mask.
        local order = entity.surface.create_entity({
          name = "entity-ghost",
          inner_name = placers[name],
          position = entity.position,
          direction = entity.direction,
          force = entity.force,
          quality = entity.quality,
          player = event.player_index or entity.last_user,
        })
        if order then
          -- A copied blueprint can carry ghost tags. Only the outstanding order
          -- at its original tile should snap when an actual loader is built.
          track_cursor_order(order, key)
          local source = order.surface.find_entities_filtered({
            position = order.position,
            force = order.force,
            type = "loader-1x1",
            limit = 1,
          })[1]
          if source and loaders[source.name] then
            order.copy_settings(source)
          end
          if entity.valid then
            entity.destroy()
          end
          script.raise_script_built({ entity = order })
        end
      end
      return
    end
    local matching_swap = swap
    if swap and swap.old.valid then
      swap = nil
    end
    local native = placers[name]
    local belt, hands
    local from_redux = swap and swap.old ~= swap.belt
    local player_index = event.player_index or (swap and swap.player_index) or (cursor and index)
    if native then
      local user = entity.last_user
      -- Native tier changes follow the cursor and snap like ordinary Yuoki builds.
      local args = {
        name = native,
        position = entity.position,
        force = entity.force,
        quality = entity.quality,
        direction = from_redux and swap.direction or entity.direction,
        type = from_redux and swap.mode or "output",
        player = player_index,
        create_build_effect_smoke = false,
      }
      local health = entity.health / entity.max_health
      belt = entity.surface.create_entity(args)
      if not belt then
        if matching_swap and not (matching_swap.ghost and matching_swap.ghost.valid) then
          recover(key, matching_swap)
        end
        cancel_placement(entity, native, event)
        return
      end
      entity.destroy()
      belt.health = health * belt.max_health
      belt.last_user = user
      if swap and swap.filters then
        for i, filter in pairs(swap.filters) do
          belt.set_filter(i, filter)
        end
        belt.loader_filter_mode = swap.filter_mode
        if swap.stack_size and belt.prototype.loader_adjustable_belt_stack_size then
          belt.loader_belt_stack_size_override = swap.stack_size
        end
      end
      if not from_redux then
        snap(belt)
      end
    elseif loaders[name] then
      belt = entity
      local id = event.tags and event.tags[cursor_order_tag]
      local pending = storage.loader_cursor_orders
      local from_cursor = id and pending and pending[id] == key
      if from_cursor then
        pending[id] = nil
      end
      if from_redux then
        belt.loader_type = swap.mode
        belt.direction = swap.direction
        belt.update_connections()
      elseif from_cursor or cursor or event.name == defines.events.on_built_entity then
        snap(belt)
      end
    elseif swap then
      belt, hands = assembly(entity)
      -- A Redux blueprint has already applied its explicit orientation, filters and controls.
      local configured = event.tags and event.tags.ml_config
      local filtered = swap.filters and (swap.filter_mode ~= "none" or next(swap.filters))
      if
        belt
        and not configured
        and (swap.control or filtered or belt.loader_type ~= swap.mode or belt.direction ~= swap.direction)
      then
        -- Apply Redux's blueprint tags so its inserter vectors and operating
        -- mode agree with the original belt, even for a perpendicular cursor.
        local config = redux_config(swap)
        config.turbo_mode = belt.name ~= name .. "-l"
        config.lane_filter = belt.name == name .. "-turbo-lf-l"
        local replacement = entity.surface.create_entity({
          name = name,
          position = entity.position,
          force = entity.force,
          quality = entity.quality,
          direction = config.direction,
          player = player_index,
          create_build_effect_smoke = false,
        })
        if replacement then
          replacement.last_user = entity.last_user
          replacement.health = entity.health
          if filtered then
            set_redux_filters(replacement, swap)
          end
          forget(key)
          entity.destroy({ raise_destroy = true })
          script.raise_script_revive({ entity = replacement, tags = { ml_config = config, no_snapping = "true" } })
          if replacement.valid then
            local restored, parts = assembly(replacement)
            if restored then
              restore_circuit(swap, restored, parts)
              put_cargo(swap.cargo, restored, false)
              return
            end
          end
          remember(key, swap)
          return
        end
      end
    end
    if swap and belt then
      restore_circuit(swap, belt, hands)
      put_cargo(swap.cargo, belt, false)
      forget(key)
    end
    if native then
      -- The engine build event announced the proxy. Notify mods of the final loader.
      script.raise_script_built({ entity = belt })
    end
  end

  local build_filters = {}
  local mine_filters = {}
  for name in pairs(loaders) do
    build_filters[#build_filters + 1] = { filter = "name", name = name }
    build_filters[#build_filters + 1] = { filter = "ghost_name", name = name }
    mine_filters[#mine_filters + 1] = { filter = "name", name = name }
  end
  for name in pairs(placers) do
    build_filters[#build_filters + 1] = { filter = "name", name = name }
    build_filters[#build_filters + 1] = { filter = "ghost_name", name = name }
  end
  local redux_targets = {}
  for name in pairs(registry) do
    redux_targets["yi-engines-" .. name .. "-upgrade"] = name
    build_filters[#build_filters + 1] = { filter = "name", name = name }
    build_filters[#build_filters + 1] = { filter = "ghost_name", name = name }
    mine_filters[#mine_filters + 1] = { filter = "name", name = name }
  end
  if next(registry) then
    for _, event in ipairs({
      defines.events.on_pre_player_mined_item,
      defines.events.on_robot_pre_mined,
      defines.events.on_space_platform_pre_mined,
    }) do
      script.on_event(event, pre_mined, mine_filters)
    end
    for _, event in ipairs({
      defines.events.on_robot_mined_entity,
      defines.events.on_space_platform_mined_entity,
      defines.events.script_raised_destroy,
    }) do
      script.on_event(event, upgrading, mine_filters)
    end
  end
  for _, event in ipairs({
    defines.events.on_built_entity,
    defines.events.on_robot_built_entity,
    defines.events.on_space_platform_built_entity,
    defines.events.script_raised_built,
    defines.events.script_raised_revive,
  }) do
    script.on_event(event, built, build_filters)
  end
  script.on_event(defines.events.on_marked_for_upgrade, function(event)
    local entity = event.entity
    if not (entity and entity.valid and event.target) then
      return
    end
    local target = event.target.name
    local native = placers[target]
    local key = position_key(entity.surface, entity.position)
    local swap = storage.loader_swaps and storage.loader_swaps[key]
    local replacement = loaders[entity.name] and redux_targets[target]
    if registry[entity.name] and native and target ~= native .. "-placement" then
      replacement = native .. "-placement"
    end
    if replacement then
      -- An in-place robot upgrade skips pre-mining. Queue ordinary construction
      -- so pre_mined can collect both lanes and any inserter hands.
      local force, player = entity.force, event.player_index
      if not entity.cancel_upgrade(force, player) or swap then
        return
      end
      local belt = assembly(entity)
      -- The planner records its own undo item after this event. Start a new
      -- item here so the removal and ghost never join an unrelated build.
      if
        not belt
        or incompatible_circuit(registry[replacement], belt)
        or not entity.order_deconstruction(force, player, 0)
      then
        return
      end
      local ghost = entity.surface.create_entity({
        name = "entity-ghost",
        inner_name = replacement,
        position = entity.position,
        direction = entity.direction,
        quality = event.quality,
        force = force,
        player = player,
        undo_index = player and 1,
      })
      if not ghost then
        entity.cancel_deconstruction(force, player)
        return
      end
      -- Watch the ghost immediately, but collect cargo only when mining starts.
      swap = new_swap(entity, belt, ghost.ghost_name, ghost.quality.name, event.tick, ghost)
      swap.awaiting_mining = true
      remember(key, swap)
      return
    end
    if swap and swap.lab and swap.old == entity and target == swap.target then
      entity.apply_upgrade()
    end
  end)
  script.on_event(defines.events.on_object_destroyed, function(event)
    if storage.loader_cursor_orders and event.type == defines.target_type.entity then
      storage.loader_cursor_orders[event.useful_id] = nil
      if not next(storage.loader_cursor_orders) then
        storage.loader_cursor_orders = nil
      end
    end
    local key = storage.loader_ghosts and storage.loader_ghosts[event.registration_number]
    if key then
      recover(key, storage.loader_swaps[key])
    end
  end)
  script.on_load(function()
    if storage.loader_expiring then
      script.on_event(defines.events.on_tick, expire)
    end
  end)
end

return M
