-- luacheck: globals script game
local yuoki = "ye_tranport_tube_green_loader"
local redux = "hps__ml-fast-miniloader"
local position = { x = 4.5, y = 3.5 }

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
  local lab = game.create_surface("bpsb-lab-p-blueprints")
  prepare(lab)
  player.set_controller({ type = defines.controllers.remote, position = position, surface = surface })
  player.cursor_ghost = { name = yuoki, quality = "normal" }
  player.build_from_cursor({ position = position })
  local ghost = assert(surface.find_entity("entity-ghost", position))
  player.clear_cursor()
  local blueprint = player.cursor_stack
  blueprint.set_stack({ name = "blueprint" })
  blueprint.create_blueprint({ surface = surface, force = player.force, area = { { 4, 3 }, { 5, 4 } } })
  assert(blueprint.get_blueprint_entities()[1].name == yuoki, "A queued loader should blueprint as the native entity")
  ghost.destroy()

  player.teleport(position, lab)
  local main =
    assert(lab.create_entity({ name = redux, position = position, force = player.force, raise_built = true }))
  local belt = assert(lab.find_entity(redux .. "-l", position))
  main.held_stack.set_stack({ name = "copper-plate", count = 2 })
  local held = main.held_stack.count
  belt.get_transport_line(1).force_insert_at(0.25, { name = "iron-plate" })
  -- Factorio leaves this collision untouched when stamping a native loader blueprint.
  player.build_from_cursor({ position = position, build_mode = defines.build_mode.superforced })
  assert(main.valid and main.held_stack.count == held and belt.valid)
  assert(belt.get_transport_line(1).get_item_count("iron-plate") == 1)
  assert(lab.count_entities_filtered({ position = position, radius = 3, type = "item-entity" }) == 0)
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
  build("storage-chest", { 0.5, 1.5 }).insert({ name = redux, count = 1 })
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
    local main = assert(surface.find_entity(redux, position))
    local belt = assert(surface.find_entity(redux .. "-l", position))
    assert(
      main.get_filter(1).name == "stone" and belt.loader_type == "output" and belt.direction == defines.direction.north
    )
    assert(belt.get_transport_line(2).get_item_count("copper-plate") == 1)
    assert(surface.count_entities_filtered({ position = position, radius = 4, type = "item-entity" }) == 0)
    log("MINILOADER_BLUEPRINTS: queued loader and configured robot replacement passed")
    script.finish_test(true)
  end
end)
