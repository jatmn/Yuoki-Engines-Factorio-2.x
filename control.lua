-- luacheck: globals script game prototypes

local LOADER_NAMES = {
  ["ye_tranport_tube_orange_loader"] = true,
  ["ye_tranport_tube_green_loader"] = true,
}

local LOADER_EVENT_FILTER = {
  { filter = "name", name = "ye_tranport_tube_orange_loader" },
  { filter = "name", name = "ye_tranport_tube_green_loader" },
}

local OPPOSITE_DIR = {
  [defines.direction.north] = defines.direction.south,
  [defines.direction.east] = defines.direction.west,
  [defines.direction.south] = defines.direction.north,
  [defines.direction.west] = defines.direction.east,
}

local CARDINAL_DIRS = {
  defines.direction.north,
  defines.direction.east,
  defines.direction.south,
  defines.direction.west,
}

local function set_loader_state(entity, loader_type, direction)
  entity.loader_type = loader_type
  entity.direction = direction
  entity.update_connections()
end

local function snap_transport_tube_loader(entity)
  if not (entity and entity.valid and LOADER_NAMES[entity.name]) then
    return
  end

  local orig_dir = entity.direction
  local orig_type = entity.loader_type
  if not OPPOSITE_DIR[orig_dir] then
    return
  end

  if entity.loader_container then
    local neighbours = entity.belt_neighbours
    if #(orig_type == "input" and neighbours.inputs or neighbours.outputs) > 0 then
      return
    end
  end

  local probe_order = { orig_dir, OPPOSITE_DIR[orig_dir] }
  for _, d in ipairs(CARDINAL_DIRS) do
    if d ~= orig_dir and d ~= OPPOSITE_DIR[orig_dir] then
      probe_order[#probe_order + 1] = d
    end
  end

  local fallback_dir = nil
  for _, container_dir in ipairs(probe_order) do
    set_loader_state(entity, "input", container_dir)
    if entity.loader_container then
      fallback_dir = fallback_dir or container_dir
      if #entity.belt_neighbours.inputs > 0 then
        return
      end

      -- An output loader can feed a perpendicular belt from the side.
      set_loader_state(entity, "output", OPPOSITE_DIR[container_dir])
      if entity.loader_container and #entity.belt_neighbours.outputs > 0 then
        return
      end
    end
  end

  if not fallback_dir then
    set_loader_state(entity, orig_type, orig_dir)
  elseif orig_dir == OPPOSITE_DIR[fallback_dir] then
    set_loader_state(entity, "output", orig_dir)
  else
    set_loader_state(entity, "input", fallback_dir)
  end
end

script.on_event(defines.events.on_built_entity, function(event)
  snap_transport_tube_loader(event.entity)
end, LOADER_EVENT_FILTER)

local function collect_miniloader_cargo(components)
  local cargo = {}
  for _, component in ipairs(components) do
    if component.type == "loader-1x1" then
      for index = 1, component.get_max_transport_line_index() do
        for _, item in ipairs(component.get_transport_line(index).get_detailed_contents()) do
          cargo[#cargo + 1] = { stack = item.stack, owner = component }
        end
      end
    elseif component.held_stack.valid_for_read then
      cargo[#cargo + 1] = { stack = component.held_stack, owner = component }
    end
  end
  return cargo
end

local function has_external_wires(entity, assembly)
  for _, connector in pairs(entity.get_wire_connectors(false)) do
    for _, connection in ipairs(connector.connections) do
      if not assembly[connection.target.owner.unit_number] then
        return true
      end
    end
  end
  return false
end

local function is_blueprint_sandbox(surface)
  local automatic_building = settings.global["bpsb-god-building"]
  return script.active_mods["blueprint-sandboxes"]
    and automatic_building
    and automatic_building.value
    and surface.name:match("^bpsb%-lab%-[pf]%-")
end

local function replace_miniloader(event)
  local player = game.get_player(event.player_index)
  if event.in_gui or not player then
    return
  end

  local surface = player.surface
  local cursor = player.cursor_stack
  local ghost
  if player.controller_type == defines.controllers.remote then
    -- Blueprint Sandboxes builds from ghost selections in Remote view.
    if not is_blueprint_sandbox(surface) or not player.cursor_ghost then
      return
    end
    ghost = player.cursor_ghost
  elseif not (cursor and cursor.valid_for_read) then
    return
  end

  local loader_name = ghost and ghost.name.name or cursor.name
  local quality = ghost and ghost.quality or cursor.quality
  if
    not LOADER_NAMES[loader_name]
    or (player.permission_group and not player.permission_group.allows_action(defines.input_action.build))
    or not player.force.is_quality_unlocked(quality)
  then
    return
  end

  local position = { x = math.floor(event.cursor_position.x) + 0.5, y = math.floor(event.cursor_position.y) + 0.5 }
  local miniloader
  local registered = prototypes.mod_data["miniloader"]
  if not registered then
    return
  end
  for _, entity in
    ipairs(surface.find_entities_filtered({ position = position, type = "inserter", force = player.force }))
  do
    if registered.data[entity.name] then
      miniloader = entity
      break
    end
  end
  local prototype = prototypes.entity[loader_name]
  if
    not (miniloader and miniloader.minable and (ghost or player.can_reach_entity(miniloader)))
    or prototype.fast_replaceable_group ~= miniloader.prototype.fast_replaceable_group
  then
    return
  end
  if player.can_build_from_cursor({ position = position, direction = miniloader.direction }) then
    return -- Let the normal build action handle replacements it already supports.
  end

  -- The engine's script fast replacement can replace the visible inserter even
  -- when its hidden loader blocks manual placement. Exclude any other blocker.
  local name = miniloader.name
  local components = surface.find_entities_filtered({
    position = position,
    force = player.force,
    name = { name .. "-i", name .. "-l", name .. "-turbo-l", name .. "-turbo-lf-l" },
  })
  local allowed = { [miniloader.unit_number] = true }
  local previous_loader
  for _, component in ipairs(components) do
    allowed[component.unit_number] = true
    if component.type == "loader-1x1" then
      previous_loader = component
    end
  end
  if not previous_loader then
    return
  end

  -- Redux wires its hidden entities to the visible inserter. Only connections
  -- outside that assembly would leave a broken circuit after the swap.
  local control = miniloader.get_control_behavior()
  local controlled = control
    and (control.circuit_enable_disable or control.circuit_set_filters or control.connect_to_logistic_network)
  controlled = controlled or has_external_wires(miniloader, allowed)
  for _, component in ipairs(components) do
    controlled = controlled or has_external_wires(component, allowed)
  end
  if controlled then
    player.create_local_flying_text({ position = position, text = { "yi-engines-message.miniloader-controlled" } })
    return
  end

  local layers = prototype.collision_mask.layers
  for _, entity in ipairs(surface.find_entities_filtered({ area = miniloader.bounding_box, collision_mask = layers })) do
    if not allowed[entity.unit_number] then
      return
    end
  end
  local tile = surface.get_tile(position)
  for layer in pairs(layers) do
    if tile.collides_with(layer) then
      return
    end
  end

  -- Redux removes its components during fast replacement. Save their cargo
  -- before that happens, including quality and any per-item metadata.
  local cargo = collect_miniloader_cargo(components)
  local inventory
  if #cargo > 0 then
    inventory = game.create_inventory(#cargo)
    for index, item in ipairs(cargo) do
      inventory[index].set_stack(item.stack)
    end
  end
  local loader = surface.create_entity({
    name = loader_name,
    position = position,
    direction = previous_loader.direction,
    type = previous_loader.loader_type,
    quality = quality,
    force = player.force,
    fast_replace = true,
    player = player,
  })
  if loader and not ghost then
    cursor.count = cursor.count - 1
  end

  -- Mining listeners run inside create_entity. Recover cargo from removed
  -- components even if the new loader could not be placed.
  for index, item in ipairs(cargo) do
    if not item.owner.valid then
      local stack = inventory[index]
      local remainder = stack.count
      if not ghost then
        remainder = remainder - player.insert(stack)
      end
      if remainder > 0 then
        stack.count = remainder
        -- Blueprint Sandboxes instantly removes items marked for deconstruction.
        surface.spill_item_stack({
          position = position,
          stack = stack,
          force = not ghost and player.force or nil,
          allow_belts = false,
        })
      end
    end
  end
  if inventory then
    inventory.destroy()
  end
  if loader then
    loader.update_connections()
    script.raise_script_built({ entity = loader })
  end
end

if prototypes.custom_input["yi-engines-replace-miniloader"] then
  script.on_event("yi-engines-replace-miniloader", replace_miniloader)
end

-- Recipe defaults do not update saved force state when startup settings change.
script.on_configuration_changed(function(event)
  if not (event.mod_changes["yi_engines"] or event.mod_startup_settings_changed or event.migration_applied) then
    return
  end

  for _, force in pairs(game.forces) do
    local recipe = force.recipes["y-rmvpol"]
    if recipe then
      recipe.enabled = recipe.prototype.enabled
    end
  end
end)
