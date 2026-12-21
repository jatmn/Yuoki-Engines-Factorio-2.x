-- luacheck: globals script game prototypes
local orange = "ye_tranport_tube_orange_loader"
local green = "ye_tranport_tube_green_loader"

local function order(player, source, target)
  player.cursor_stack.set_stack({ name = "upgrade-planner" })
  local planner = player.cursor_stack
  planner.set_mapper(1, "from", { type = "entity", name = source.name })
  planner.set_mapper(1, "to", { type = "entity", name = target })
  local pos = source.position
  source.surface.upgrade_area({
    area = { { pos.x - 0.5, pos.y - 0.5 }, { pos.x + 0.5, pos.y + 0.5 } },
    force = player.force,
    player = player,
    item = planner,
  })
end

local function check_order(player, source, target)
  order(player, source, target)
  assert(source.get_upgrade_target() == prototypes.entity[target], source.name .. " to " .. target)
  source.cancel_upgrade(player.force)
end

local function replace(player, source, target)
  local pos = source.position
  player.cursor_stack.set_stack({ name = target, count = 2 })
  assert(player.can_build_from_cursor({ position = pos }), "Cannot replace " .. source.name .. " with " .. target)
  player.build_from_cursor({ position = pos })
  assert(not source.valid and player.cursor_stack.count == 1)
  return assert(player.surface.find_entity(target, pos))
end

local red_wire = defines.wire_connector_id.circuit_red
local green_wire = defines.wire_connector_id.circuit_green

local function connect(source, target, color)
  local connector = assert(source.get_wire_connector(color, true))
  assert(connector.connect_to(target.get_wire_connector(color, true)), source.name .. " cannot connect")
end

local function check_wire(source, target, color)
  local connector = assert(source.get_wire_connector(color, false), source.name)
  assert(connector.is_connected_to(target.get_wire_connector(color, true)), source.name .. " lost wire")
end

local function configure(belt, count)
  local control = belt.get_or_create_control_behavior()
  control.circuit_enable_disable = true
  control.circuit_condition = { first_signal = { type = "item", name = "stone" }, comparator = ">", constant = count }
  control.circuit_read_transfers = true
  control.connect_to_logistic_network = true
  control.logistic_condition = { first_signal = { type = "item", name = "coal" }, comparator = "<", constant = 7 }
  control.input_networks = { red = true, green = false }
  control.output_networks = { red = false, green = true }
end

local function check_controls(belt, count)
  local control = assert(belt.get_control_behavior(), belt.name)
  assert(control.circuit_enable_disable and control.circuit_condition.first_signal.name == "stone")
  assert(control.circuit_condition.constant == count and control.circuit_condition.comparator == ">")
  assert(control.circuit_read_transfers)
  assert(control.connect_to_logistic_network and control.logistic_condition.first_signal.name == "coal")
  assert(control.logistic_condition.constant == 7)
  assert(control.input_networks.red and not control.input_networks.green)
  assert(control.output_networks.green and not control.output_networks.red)
end

local function check_loaders(player)
  player.force.research_all_technologies()
  local vanilla = { "loader", "fast-loader", "express-loader" }
  if script.active_mods["space-age"] then
    vanilla[#vanilla + 1] = "turbo-loader"
  end
  for _, name in ipairs(vanilla) do
    assert(prototypes.entity[name].fast_replaceable_group == "loader", name)
  end
  assert(prototypes.entity[orange].next_upgrade == prototypes.entity[green])
  assert(not prototypes.entity[green].next_upgrade)
  for _, name in ipairs({ orange, green }) do
    assert(prototypes.entity[name].fast_replaceable_group == "loader", name)
    assert(prototypes.entity[name .. "-placement"].fast_replaceable_group == "loader")
    local pos = assert(player.surface.find_non_colliding_position(name, { 4.5, 0.5 }, 3, 0.5, true))
    local loader = assert(player.surface.create_entity({ name = name, position = pos, force = player.force }))
    local chest =
      assert(player.surface.create_entity({ name = "iron-chest", position = { 1.5, 2.5 }, force = player.force }))
    connect(loader, chest, red_wire)
    connect(loader, chest, green_wire)
    configure(loader, 5)
    local function check_circuit(entity, belt)
      check_wire(entity, chest, red_wire)
      check_wire(entity, chest, green_wire)
      check_controls(belt, 5)
    end
    local quality = prototypes.quality.rare and "rare" or "normal"
    loader.set_filter(1, { name = "stone" })
    loader.set_filter(4, { name = "iron-plate", quality = quality, comparator = "≥" })
    loader.loader_filter_mode = "blacklist"
    local function check_filters(belt)
      assert(belt.loader_filter_mode == "blacklist", belt.name)
      assert(belt.get_filter(1).name == "stone" and not belt.get_filter(2))
      local filter = assert(belt.get_filter(4))
      assert(filter.name == "iron-plate" and filter.quality == quality and filter.comparator == "≥")
    end
    local function round_trip(other)
      check_order(player, loader, other)
      loader = replace(player, loader, other)
      check_filters(loader)
      check_circuit(loader, loader)
      check_order(player, loader, name)
      loader = replace(player, loader, name)
      check_filters(loader)
      check_circuit(loader, loader)
    end
    if name == orange then
      round_trip(green)
      for _, target in ipairs({ green, orange }) do
        order(player, loader, target)
        loader.apply_upgrade()
        loader = assert(player.surface.find_entity(target, pos))
        check_circuit(loader, loader)
      end
    end
    -- Stock 1×2 loaders are hidden. Only visible, compact versions can pair with these loaders.
    for _, tier in ipairs(vanilla) do
      local prototype = prototypes.entity[tier]
      if not prototype.hidden and prototype.type == "loader-1x1" then
        round_trip(tier)
      end
    end
    if script.active_mods["miniloader-redux"] then
      local redux = "hps__ml-fast-miniloader"
      loader.get_transport_line(1).force_insert_at(0.25, { name = "iron-plate" })
      local main = replace(player, loader, redux)
      local belt = assert(player.surface.find_entity(redux .. "-l", pos))
      check_filters(belt)
      check_circuit(main, belt)
      assert(main.get_control_behavior().circuit_read_hand_contents)
      assert(main.use_filters and main.inserter_filter_mode == "blacklist" and main.get_filter(4).name == "iron-plate")
      assert(belt.get_transport_line(1).get_item_count("iron-plate") == 1)
      loader = replace(player, main, name)
      check_filters(loader)
      check_circuit(loader, loader)
      assert(loader.get_transport_line(1).get_item_count("iron-plate") == 1)
    end
    chest.destroy()
    loader.destroy()
  end
end

local compare = require("util").table.compare

local function plan_replacement(player, main, target)
  local match
  for name, candidate in
    pairs(prototypes.get_entity_filtered({ { filter = "type", type = "simple-entity-with-owner" } }))
  do
    if
      candidate.items_to_place_this
      and candidate.items_to_place_this[1].name == target
      and not candidate.hidden
      and compare(main.prototype.collision_box, candidate.collision_box)
      and compare(main.prototype.collision_mask, candidate.collision_mask)
    then
      assert(not match, "Duplicate planner choice for " .. main.name)
      match = name
    end
  end
  order(player, main, assert(match, main.name .. " to " .. target))
  assert(main.to_be_deconstructed(), main.name .. " to " .. target)
end

local function check_cancellation(player, tick)
  local surface, pos = player.surface, { x = 3.5, y = 0.5 }
  local name = "hps__ml-fast-miniloader"
  if tick == 3 then
    local main =
      assert(surface.create_entity({ name = name, position = pos, force = player.force, raise_built = true }))
    plan_replacement(player, main, orange)
    surface.find_entity(name .. "-l", pos).get_transport_line(1).force_insert_at(0.25, { name = "iron-plate" })
    surface.find_entity("entity-ghost", pos).order_deconstruction(player.force, player)
  elseif tick == 500 then
    local main = assert(surface.find_entity(name, pos), "Canceled upgrade mined the miniloader")
    assert(not main.to_be_deconstructed() and not surface.find_entity("entity-ghost", pos))
    local belt = assert(surface.find_entity(name .. "-l", pos))
    assert(belt.get_transport_line(1).get_item_count("iron-plate") == 1)
    if script.active_mods["loader-variants"] then
      local hand = assert(surface.find_entity(name .. "-i", pos))
      hand.held_stack.set_stack({ name = "stone" })
      player.cursor_stack.set_stack({ name = "test-other-loader", count = 2 })
      assert(player.can_build_from_cursor({ position = pos }))
      player.build_from_cursor({ position = pos })
      assert(main.valid and player.cursor_stack.count == 2 and hand.held_stack.name == "stone")
      assert(belt.get_transport_line(1).get_item_count("iron-plate") == 1)
    end
  elseif tick == 1200 then
    assert(surface.find_entity(name, pos).minable)
  end
end

local function check_robots(player, tick)
  local surface = player.surface
  local function build(name, pos)
    return assert(surface.create_entity({ name = name, position = pos, force = player.force, raise_built = true }))
  end
  local chest = { 0.5, 1.5 }
  if tick == 3 then
    local power = build("electric-energy-interface", { -5.5, -4.5 })
    power.power_production = 1e9
    power.electric_buffer_size = 1e9
    power.energy = 1e9
    build("substation", { -2, -2 })
    local port = build("roboport", { 3, -5 })
    port.energy = port.electric_buffer_size
    port.get_inventory(defines.inventory.roboport_robot).insert({ name = "construction-robot", count = 10 })
    build("storage-chest", chest)
  end
  local tiers = { "", "fast-", "express-" }
  if script.active_mods["space-age"] then
    tiers[#tiers + 1] = "turbo-"
  end
  for row, target in ipairs({ orange, green }) do
    for col, prefix in ipairs(tiers) do
      local pos = { x = col * 3 - 7.5, y = row * 3 + 0.5 }
      local name = "hps__ml-" .. prefix .. "miniloader"
      if tick == 3 then
        local main = build(name, pos)
        local belt = assert(surface.find_entity(name .. "-l", pos))
        plan_replacement(player, main, target)
        connect(main, surface.find_entity("substation", { -2, -2 }), red_wire)
        if row == 2 then
          connect(main, surface.find_entity(name, { pos.x, pos.y - 3 }), green_wire)
        end
        -- Redux opens its internal loader for editing. Change the filter after ordering.
        player.opened = main
        assert(player.opened == belt)
        belt.set_filter(1, { name = "iron-plate" })
        belt.loader_filter_mode = "whitelist"
        configure(belt, col)
        player.opened = nil
        -- Cargo arriving after the planner order must survive the wait for construction supplies.
        belt.get_transport_line(1).force_insert_at(0.25, { name = "iron-plate" })
        main.held_stack.set_stack({ name = "stone" })
      elseif tick == 500 then
        assert(not surface.find_entity(name, pos) and surface.find_entity("entity-ghost", pos))
      elseif tick == 1200 then
        local loader = assert(surface.find_entity(target, pos), name .. " to " .. target)
        assert(loader.get_transport_line(1).get_item_count("iron-plate") == 1)
        assert(loader.get_transport_line(2).get_item_count("stone") == 1)
        assert(loader.loader_filter_mode == "whitelist" and loader.get_filter(1).name == "iron-plate")
        check_controls(loader, col)
        check_wire(loader, surface.find_entity("substation", { -2, -2 }), red_wire)
        if row == 2 then
          check_wire(loader, surface.find_entity(orange, { pos.x, pos.y - 3 }), green_wire)
        end
        plan_replacement(player, loader, name)
        configure(loader, col + 10)
        -- Change the source after ordering, while robots are still on their way.
        if col == 1 then
          loader.loader_type = "input"
          loader.set_filter(1, nil)
          loader.set_filter(2, { name = "copper-plate" })
        elseif col == 2 then
          loader.set_filter(1, nil)
          loader.loader_filter_mode = "none"
          loader.get_control_behavior().circuit_set_filters = row == 2
        end
      else
        local main = assert(surface.find_entity(name, pos), target .. " to " .. name)
        local belt = assert(surface.find_entity(name .. "-l", pos))
        check_controls(belt, col + 10)
        check_wire(main, surface.find_entity("substation", { -2, -2 }), red_wire)
        if row == 2 then
          check_wire(main, surface.find_entity(name, { pos.x, pos.y - 3 }), green_wire)
        end
        if col == 1 then
          assert(belt.loader_type == "input" and belt.direction == defines.direction.south)
          assert(main.use_filters and not main.get_filter(1) and main.get_filter(2).name == "copper-plate")
        elseif col == 2 then
          local from_circuit = row == 2
          assert(main.use_filters == from_circuit and not main.get_filter(1))
          assert(belt.get_control_behavior().circuit_set_filters == from_circuit)
          assert(main.get_control_behavior().circuit_set_filters == from_circuit)
        else
          assert(
            main.use_filters and main.inserter_filter_mode == "whitelist" and main.get_filter(1).name == "iron-plate"
          )
        end
        -- Reversing the source belt swaps its lanes.
        assert(belt.get_transport_line(col == 1 and 2 or 1).get_item_count("iron-plate") == 1)
        assert(belt.get_transport_line(col == 1 and 1 or 2).get_item_count("stone") == 1)
      end
    end
    if tick == 500 then
      surface.find_entity("storage-chest", chest).insert({ name = target, count = #tiers })
    end
  end
end

-- The earlier round trips have used all the Redux items by tick 1500.
local function check_delayed_orders(player, tick)
  local surface = player.surface
  local source, peer, late = { 1.5, -0.5 }, { 5.5, -0.5 }, { -3.5, 0.5 }
  local staggered = { 6.5, 1.5 }
  local express = "hps__ml-express-miniloader"
  local fast = "hps__ml-fast-miniloader"
  local chute = "hps__ml-chute-miniloader"
  local chest = surface.find_entity("storage-chest", { 0.5, 1.5 })
  local function build(pos)
    return assert(surface.create_entity({ name = orange, position = pos, force = player.force }))
  end
  if tick == 1500 then
    local loader = build(source)
    connect(loader, build(peer), green_wire)
    connect(loader, build(staggered), red_wire)
    plan_replacement(player, loader, fast)
    if prototypes.entity[chute] then
      local wired = build(late)
      plan_replacement(player, wired, chute)
      connect(wired, chest, red_wire)
      wired.get_transport_line(1).force_insert_at(0.25, { name = "stone" })
      chest.insert({ name = chute, count = 1 })
    end
  elseif tick == 1800 then
    if prototypes.entity[chute] then
      local wired = assert(surface.find_entity(orange, late), "Chute replaced a newly wired loader")
      assert(not wired.to_be_deconstructed() and not surface.find_entity("entity-ghost", late))
      check_wire(wired, chest, red_wire)
      assert(wired.get_transport_line(1).get_item_count("stone") == 1)
    end
    assert(not surface.find_entity(orange, source) and surface.find_entity("entity-ghost", source))
    order(player, surface.find_entity(orange, peer), green)
    chest.insert({ name = green, count = 1 })
    local second = assert(surface.find_entity(orange, staggered))
    plan_replacement(player, second, express)
    connect(second, chest, green_wire)
    chest.insert({ name = express, count = 1 })
  elseif tick == 2100 then
    assert(surface.find_entity(green, peer) and surface.find_entity("entity-ghost", source))
    check_wire(assert(surface.find_entity(express, staggered)), chest, green_wire)
    chest.insert({ name = fast, count = 1 })
  elseif tick == 2400 then
    local first = assert(surface.find_entity(fast, source))
    check_wire(first, assert(surface.find_entity(green, peer)), green_wire)
    check_wire(first, assert(surface.find_entity(express, staggered)), red_wire)
  end
end

script.on_event(defines.events.on_tick, function(event)
  if event.tick == 1500 or event.tick == 1800 or event.tick == 2100 or event.tick == 2400 then
    if script.active_mods["miniloader-redux"] then
      check_delayed_orders(game.get_player(1), event.tick)
    end
  end
  if event.tick ~= 3 and event.tick ~= 500 and event.tick ~= 1200 and event.tick ~= 2400 then
    return
  end
  local player = assert(game.get_player(1))
  if event.tick == 3 then
    check_loaders(player)
  end
  if script.active_mods["miniloader-redux"] then
    check_robots(player, event.tick)
    check_cancellation(player, event.tick)
    if event.tick < 2400 then
      return
    end
  end
  log("LOADER_UPGRADES: passed")
  script.finish_test(true)
end)
