-- luacheck: globals script game storage helpers
local green = "ye_tranport_tube_green_loader"
local orange = "ye_tranport_tube_orange_loader"
local north, south = defines.direction.north, defines.direction.south

local function place_loaders(player)
  local force = player.force
  force.research_all_technologies()
  local platform = force.create_space_platform({ planet = "nauvis", starter_pack = "space-platform-starter-pack" })
  platform.apply_starter_pack()
  local hub, surface = platform.hub, platform.surface
  local y = math.floor(hub.bounding_box.left_top.y) - 0.5
  player.set_controller({ type = defines.controllers.remote, surface = surface, position = hub.position })
  local replay = helpers.compare_versions(script.active_mods.base, "2.1.28") >= 0
  local undo = player.undo_redo_stack
  hub.insert({ name = green, count = replay and 2 or 1 })
  hub.insert({ name = "iron-plate", count = 400 })
  storage.belts = {}
  for i, name in ipairs({ green, green, green, orange, replay and green or nil }) do
    local x = hub.position.x + i - 3.5
    local pos = { x, y }
    surface.set_tiles({
      { position = pos, name = "space-platform-foundation" },
      { position = { x, y - 1 }, name = "space-platform-foundation" },
    })
    local belt = assert(
      surface.create_entity({ name = "transport-belt", position = { x, y - 1 }, direction = north, force = force })
    )
    storage.belts[i] = belt
    if i == 1 or i == 5 then
      player.cursor_ghost = { name = green }
      player.build_from_cursor({ position = pos, direction = south })
      if i == 5 then
        -- The restored order must still align when the platform builds it.
        assert(undo.undo() and not surface.find_entity("entity-ghost", pos))
        assert(undo.redo() and surface.find_entity("entity-ghost", pos))
      end
    else
      -- The arrow points north but the loader's machine side faces the belt.
      local loader =
        assert(surface.create_entity({ name = name, position = pos, force = force, direction = north, type = "input" }))
      loader.set_filter(1, { name = "iron-plate" })
      local red = defines.wire_connector_id.circuit_red
      local wire = loader.get_wire_connector(red, true)
      local target = belt.get_wire_connector(red, true)
      assert(wire.connect_to(target))
      loader.get_transport_line(1).force_insert_at(0.25, { name = "stone" })
      if i == 2 then
        -- Native placement rotates in place. Redux uses a placement ghost.
        local direction = script.active_mods["miniloader-redux"] and north or south
        player.build_from_cursor({ position = pos, direction = direction })
      elseif i == 3 then
        player.build_from_cursor({ position = pos, direction = defines.direction.east })
      else
        player.clear_cursor()
        assert(loader.rotate({ by_player = player }))
      end
      assert(loader.valid and not loader.to_be_deconstructed() and not surface.find_entity("entity-ghost", pos))
      assert(loader.get_filter(1).name == "iron-plate" and wire.is_connected_to(target))
      assert(
        loader.get_transport_line(1).get_item_count("stone") + loader.get_transport_line(2).get_item_count("stone") == 1
      )
      assert(loader.direction == north and loader.loader_type == "output" and loader.loader_container == hub)
      if i == 4 then
        assert(loader.rotate({ by_player = player }))
        assert(loader.loader_type == "input" and loader.direction == south, "Connected loader must still reverse")
        -- A stamp is allowed to point the machine side away from the hub.
        player.cursor_stack.set_stack({ name = "blueprint" })
        player.cursor_stack.set_blueprint_entities({
          { entity_number = 1, name = name, position = { 0, 0 }, direction = north, type = "input" },
        })
        player.build_from_cursor({ position = pos, build_mode = defines.build_mode.superforced })
        player.clear_cursor()
        assert(loader.loader_type == "input" and loader.direction == north, "Stamp lost its input mode")
        if replay then
          assert(undo.undo() and loader.loader_type == "input" and loader.direction == south)
          assert(undo.redo())
          assert(loader.loader_type == "input" and loader.direction == north, "Redo lost the blueprint mode")
        end
        assert(loader.rotate({ by_player = player }))
      end
    end
  end
end

script.on_event(defines.events.on_tick, function(event)
  if event.tick == 2 then
    place_loaders(game.get_player(1))
  elseif event.tick == 120 then
    for i, belt in ipairs(storage.belts) do
      assert(belt.get_transport_line(1).get_item_count("iron-plate") > 0, "No hub output on belt " .. i)
    end
    log("LOADER_PLACEMENT: passed")
    script.finish_test(true)
  end
end)
