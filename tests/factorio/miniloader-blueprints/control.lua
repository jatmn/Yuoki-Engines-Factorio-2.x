-- luacheck: globals script game
local yuoki = "ye_tranport_tube_green_loader"
local redux = "hps__ml-fast-miniloader"
local position = { x = 4.5, y = 3.5 }
local cursor_position = { x = -4.5, y = 5.5 }
local blueprint_position = { x = -8.5, y = 5.5 }
local blocked_position = { x = 9.5, y = 5.5 }
local lab_name = "bpsb-lab-p-blueprints"

local function prepare(surface)
  surface.request_to_generate_chunks(position, 2)
  surface.force_generate_chunk_requests()
  local area = { { -12, -12 }, { 12, 12 } }
  for _, entity in pairs(surface.find_entities_filtered({ area = area, type = { "simple-entity", "tree", "cliff" } })) do
    entity.destroy()
  end
  local tiles = {}
  for x = -12, 12 do
    for y = -12, 12 do
      tiles[#tiles + 1] = { position = { x, y }, name = "landfill" }
    end
  end
  surface.set_tiles(tiles)
end

local function check_captured_ghost(player, surface)
  local lab = game.create_surface(lab_name)
  prepare(lab)
  player.set_controller({ type = defines.controllers.remote, position = position, surface = surface })
  player.cursor_ghost = { name = yuoki, quality = "normal" }
  player.build_from_cursor({ position = position })
  local function capture(area)
    player.clear_cursor()
    local blueprint = player.cursor_stack
    blueprint.set_stack({ name = "blueprint" })
    blueprint.create_blueprint({ surface = surface, force = player.force, area = area or { { 4, 3 }, { 5, 4 } } })
    return blueprint
  end
  assert(capture().get_blueprint_entities()[1].name == yuoki, "Queued loader must use the native blueprint prototype")
  assert(surface.find_entity("entity-ghost", position)).destroy()

  -- A still-occupied tile can only hold the temporary ghost until its Redux
  -- assembly is mined. Also exercise a script capture that bypasses the GUI.
  local occupied =
    assert(surface.create_entity({ name = redux, position = position, force = player.force, raise_built = true }))
  player.clear_cursor()
  player.cursor_ghost = { name = yuoki, quality = "normal" }
  player.build_from_cursor({ position = position })
  local pending = assert(surface.find_entity("entity-ghost", position))
  local blueprint = capture()

  player.teleport(position, lab)
  local main =
    assert(lab.create_entity({ name = redux, position = position, force = player.force, raise_built = true }))
  local belt = assert(lab.find_entity(redux .. "-l", position))
  main.held_stack.set_stack({ name = "copper-plate", count = 2 })
  local held = main.held_stack.count
  belt.get_transport_line(1).force_insert_at(0.25, { name = "iron-plate" })
  -- Factorio leaves this collision untouched when stamping a native loader blueprint.
  player.build_from_cursor({ position = position, build_mode = defines.build_mode.superforced })
  assert(blueprint.get_blueprint_entities()[1].name == yuoki)
  assert(main.valid and main.held_stack.count == held and belt.valid)
  assert(belt.get_transport_line(1).get_item_count("iron-plate") == 1)
  assert(lab.count_entities_filtered({ position = position, radius = 3, type = "item-entity" }) == 0)

  -- Widen the capture to include a rail on a different build grid.
  local rail = assert(surface.create_entity({ name = "straight-rail", position = { 1, 3 }, force = player.force }))
  blueprint = capture({ { -1, 1 }, { 5, 5 } })
  blueprint.blueprint_snap_to_grid = { 10, 10 }
  blueprint.blueprint_absolute_snapping = true
  blueprint.blueprint_position_relative_to_grid = { 5, 5 }
  local before = blueprint.get_blueprint_entities()
  player.build_from_cursor({ position = { 10, 10 }, build_mode = defines.build_mode.superforced })
  local after = blueprint.get_blueprint_entities()
  assert(#before == 2 and #after == 2)
  for index, entry in ipairs(before) do
    assert(after[index].name == (entry.name == yuoki .. "-placement" and yuoki or "straight-rail"))
    assert(after[index].position.x == entry.position.x and after[index].position.y == entry.position.y)
  end
  assert(blueprint.blueprint_absolute_snapping)
  assert(blueprint.blueprint_snap_to_grid.x == 10 and blueprint.blueprint_snap_to_grid.y == 10)
  assert(blueprint.blueprint_position_relative_to_grid.x == 5 and blueprint.blueprint_position_relative_to_grid.y == 5)
  rail.destroy()
  pending.destroy()
  occupied.destroy({ raise_destroy = true })
  player.teleport(position, surface)
end

local function supply_robot(player, surface)
  local function build(name, pos)
    return assert(surface.create_entity({ name = name, position = pos, force = player.force }))
  end
  local power = build("electric-energy-interface", { -5.5, -4.5 })
  power.power_production = 1e9
  power.electric_buffer_size = 1e9
  power.energy = 1e9
  build("substation", { -2, -2 })
  local port = build("roboport", { 3, -5 })
  port.energy = port.electric_buffer_size
  port.get_inventory(defines.inventory.roboport_robot).insert({ name = "construction-robot", count = 5 })
  local chest = build("storage-chest", { 0.5, 1.5 })
  chest.insert({ name = redux, count = 1 })
  chest.insert({ name = yuoki, count = 3 })

  -- A saved placement ghost can reach a robot with no visible Redux loader
  -- for the engine to fast-replace.
  build(redux .. "-l", blocked_position)
  assert(surface.create_entity({
    name = "entity-ghost",
    inner_name = yuoki .. "-placement",
    position = blocked_position,
    force = player.force,
  }))
end

local function queue_loaders(player, surface)
  local lab = game.surfaces[lab_name]
  local function connections(s, pos)
    local chest = s.create_entity({ name = "iron-chest", position = { pos.x, pos.y - 1 }, force = player.force })
    chest.insert({ name = "iron-plate", count = 50 })
    s.create_entity({
      name = "transport-belt",
      position = { pos.x, pos.y + 1 },
      force = player.force,
      direction = defines.direction.south,
    })
  end
  connections(surface, cursor_position)
  connections(surface, blueprint_position)
  connections(lab, cursor_position)
  local function place_from_cursor(s)
    player.teleport(cursor_position, s)
    player.clear_cursor()
    player.cursor_ghost = { name = yuoki, quality = "normal" }
    player.build_from_cursor({ position = cursor_position, direction = defines.direction.north })
  end
  place_from_cursor(surface)
  player.clear_cursor()
  local bp = player.cursor_stack
  bp.set_stack({ name = "blueprint" })
  local x, y = cursor_position.x, cursor_position.y
  bp.create_blueprint({ surface = surface, force = player.force, area = { { x - 0.2, y - 0.2 }, { x + 0.2, y + 0.2 } } })
  -- This copy has the exact same cursor ghost as its source, but its recorded
  -- north-facing output must stay as designed at the second position.
  bp.build_blueprint({
    surface = surface,
    force = player.force,
    position = blueprint_position,
    by_player = player,
    raise_built = true,
  })
  place_from_cursor(lab)
  player.teleport(position, surface)
  player.clear_cursor()
end

local function check_cursor_output(surface)
  local loader = assert(surface.find_entity(yuoki, cursor_position))
  assert(loader.loader_type == "output" and loader.direction == defines.direction.south and loader.loader_container)
  local belt = assert(loader.belt_neighbours.outputs[1])
  assert(
    belt.get_transport_line(1).get_item_count("iron-plate") + belt.get_transport_line(2).get_item_count("iron-plate")
      > 0
  )
end

script.on_event(defines.events.on_tick, function(event)
  if event.tick ~= 2 and event.tick ~= 70 and event.tick ~= 1200 then
    return
  end
  local player = assert(game.get_player(1))
  local surface = game.surfaces[1]
  if event.tick == 2 then
    prepare(surface)
    player.force.research_all_technologies()
    check_captured_ghost(player, surface)
    supply_robot(player, surface)
    local old = assert(surface.create_entity({
      name = yuoki,
      position = position,
      force = player.force,
      direction = defines.direction.east,
      type = "input",
    }))
    old.get_transport_line(2).force_insert_at(0.25, { name = "copper-plate" })
  elseif event.tick == 70 then
    queue_loaders(player, surface)
    player.cursor_stack.set_stack({ name = "blueprint" })
    player.cursor_stack.set_blueprint_entities({
      {
        entity_number = 1,
        name = redux,
        position = { 0, 0 },
        direction = defines.direction.north,
        tags = {
          ml_config = {
            loader_type = "output",
            direction = defines.direction.north,
            filter_mode = "whitelist",
            filters = { { name = "stone", quality = "normal", comparator = "=" } },
          },
          no_snapping = "true",
        },
      },
    })
    player.build_from_cursor({ position = position, build_mode = defines.build_mode.superforced })
    assert(surface.find_entity("entity-ghost", position).ghost_name == redux)
  else
    check_cursor_output(surface)
    check_cursor_output(game.surfaces[lab_name])
    local explicit = assert(surface.find_entity(yuoki, blueprint_position))
    assert(explicit.direction == defines.direction.north and explicit.loader_type == "output")
    local main = assert(surface.find_entity(redux, position))
    local belt = assert(surface.find_entity(redux .. "-l", position))
    assert(
      main.get_filter(1).name == "stone" and belt.loader_type == "output" and belt.direction == defines.direction.north
    )
    assert(belt.get_transport_line(2).get_item_count("copper-plate") == 1)
    assert(surface.count_entities_filtered({ position = position, radius = 4, type = "item-entity" }) == 0)
    assert(surface.find_entity(redux .. "-l", blocked_position))
    assert(not surface.find_entity("entity-ghost", blocked_position), "Robot did not attempt the blocked build")
    assert(not surface.find_entity(yuoki .. "-placement", blocked_position), "Robot left an inert proxy")
    local storage_chest = assert(surface.find_entity("storage-chest", { 0.5, 1.5 }))
    -- One loader came from the old Yuoki build and one from the failed placement.
    assert(storage_chest.logistic_network.get_item_count(yuoki) == 2, "Robot did not return the build item")
    log("MINILOADER_BLUEPRINTS: queued loader and configured robot replacement passed")
    script.finish_test(true)
  end
end)
