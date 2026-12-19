-- luacheck: globals script game prototypes
local function check_loader_undo(undo, previous_count, surface, position, source, target)
  assert(undo.get_undo_item_count() == previous_count + 1, "Placement must be one undo item")
  local removed, built = not source, false
  for _, action in ipairs(undo.get_undo_item(1)) do
    local entity = action.target
    if
      entity
      and action.surface_index == surface.index
      and entity.position.x == position.x
      and entity.position.y == position.y
    then
      removed = removed or (action.type == "removed-entity" and entity.name == source)
      built = built or (action.type == "built-entity" and entity.name == target)
    end
  end
  assert(removed and built, "Undo must record the live build and any removed loader")
end

local function check_swap(player, surface, position, redux_name, target, ghost, quality)
  for _, obstacle in
    pairs(surface.find_entities_filtered({
      position = position,
      radius = 3,
      type = { "tree", "simple-entity", "cliff", "unit-spawner" },
    }))
  do
    obstacle.destroy()
  end
  surface.set_tiles({ { name = "landfill", position = position } })
  if not ghost then
    player.teleport({ position.x - 2, position.y }, surface)
  end
  local main = assert(surface.create_entity({
    name = redux_name,
    position = position,
    direction = defines.direction.north,
    force = player.force,
    raise_built = true,
  }))
  local hand = assert(surface.find_entity(redux_name .. "-i", position))
  local belt = assert(surface.find_entity(redux_name .. "-l", position))
  local neighbour = assert(surface.create_entity({
    name = "transport-belt",
    position = { position.x, position.y - 1 },
    direction = defines.direction.north,
    force = player.force,
  }))
  local original_direction, original_mode = belt.direction, belt.loader_type
  assert(belt.loader_type == "output" and #belt.belt_neighbours.outputs == 1)
  neighbour.get_transport_line(1).force_insert_at(0.5, { name = "coal" })
  main.held_stack.set_stack({ name = "stone", count = 3, quality = quality })
  hand.held_stack.set_stack({ name = "copper-plate", count = 3 })
  local stone, copper = main.held_stack.count, hand.held_stack.count
  local belt_stack = prototypes.quality.rare and 4 or 1
  belt
    .get_transport_line(1)
    .force_insert_at(0.25, { name = "iron-plate", count = belt_stack, quality = quality }, belt_stack)
  belt.get_transport_line(2).force_insert_at(0.25, { name = "repair-pack" })
  local pack = belt.get_transport_line(2)[1]
  pack.durability, pack.health = 27, 0.75
  local health = pack.health
  if ghost then
    player.cursor_ghost = { name = target, quality = quality }
  else
    player.cursor_stack.set_stack({ name = target, count = 2, quality = quality })
  end
  local placement = { position = position, direction = defines.direction.north }
  local undo = player.undo_redo_stack
  local previous_count = undo.get_undo_item_count()
  assert(player.can_build_from_cursor(placement), "red Redux to Yuoki")
  player.build_from_cursor(placement)
  local built = assert(surface.find_entities_filtered({ name = target, position = position })[1])
  check_loader_undo(undo, previous_count, surface, position, redux_name, target)
  assert(built.direction == original_direction and built.loader_type == original_mode)
  local left, right = built.get_transport_line(1), built.get_transport_line(2)
  local function check_cargo(left_line, right_line)
    assert(
      left_line.get_item_count({ name = "iron-plate", quality = quality }) == belt_stack
        and left_line.get_item_count("copper-plate") == copper
    )
    assert(
      right_line.get_item_count({ name = "stone", quality = quality }) == stone
        and right_line.get_item_count("repair-pack") == 1
    )
    for i = 1, #right_line do
      if right_line[i].name == "repair-pack" then
        assert(right_line[i].durability == 27 and right_line[i].health == health)
      end
    end
  end
  check_cargo(left, right)
  assert(left.get_item_count("coal") == 0 and neighbour.get_transport_line(1).get_item_count("coal") == 1)
  assert(not main.valid and not hand.valid and not belt.valid)
  assert(surface.count_entities_filtered({ position = position, radius = 5, type = "item-entity" }) == 0)
  assert((ghost and player.cursor_ghost.name.name == target) or player.cursor_stack.count == 1)
  if ghost then
    player.cursor_ghost = { name = redux_name, quality = quality }
  else
    player.cursor_stack.set_stack({ name = redux_name, count = 2, quality = quality })
  end
  previous_count = undo.get_undo_item_count()
  built.set_filter(2, { name = "stone" })
  built.loader_filter_mode = "whitelist"
  placement.direction = defines.direction.east
  assert(player.can_build_from_cursor(placement), "red Yuoki to Redux")
  player.build_from_cursor(placement)
  check_loader_undo(undo, previous_count, surface, position, target, redux_name)
  assert(not built.valid, "Yuoki survived reverse swap")
  local restored =
    assert(surface.find_entities_filtered({ name = redux_name .. "-l", position = position })[1], "Redux belt missing")
  assert(restored.direction == original_direction and restored.loader_type == original_mode)
  assert(restored.loader_filter_mode == "whitelist" and restored.get_filter(2).name == "stone")
  left, right = restored.get_transport_line(1), restored.get_transport_line(2)
  check_cargo(left, right)
  assert(neighbour.get_transport_line(1).get_item_count("coal") == 1)
  assert(surface.count_entities_filtered({ position = position, radius = 5, type = "item-entity" }) == 0)
  assert((ghost and player.cursor_ghost.name.name == redux_name) or player.cursor_stack.count == 1)
end

local function check_fresh_lab_build(player, quality)
  local name = "ye_tranport_tube_green_loader"
  local surface = player.surface
  local position = assert(surface.find_non_colliding_position(name, { 6.5, 6.5 }, 5, 0.5, true))
  player.cursor_ghost = { name = name, quality = quality }
  local undo = player.undo_redo_stack
  local previous_count = undo.get_undo_item_count()
  player.build_from_cursor({ position = position })
  assert(
    surface.find_entity({ name = name, quality = quality }, position),
    "Sandbox did not immediately finish the loader"
  )
  check_loader_undo(undo, previous_count, surface, position, nil, name)
end

local function check_rejected_placement(player, quality)
  local surface = player.surface
  local name = "ye_tranport_tube_green_loader"
  local position = assert(surface.find_non_colliding_position("transport-belt", player.position, 5, 0.5, true))
  local placement = { position = position, direction = defines.direction.north }
  local blocker = assert(surface.create_entity({
    name = "hps__ml-fast-miniloader-l",
    position = position,
    force = player.force,
  }))
  local item = { name = name, quality = quality }
  local health = 0.625
  player.cursor_stack.set_stack({ name = name, quality = quality, count = 2, health = health })
  local inventory = player.get_main_inventory()
  inventory.clear()
  local original = inventory.get_item_count(item) + player.cursor_stack.count
  assert(player.can_build_from_cursor(placement), "The proxy must reach the failed native conversion")
  player.build_from_cursor(placement)
  assert(blocker.valid and not surface.find_entity(name, position))
  assert(not surface.find_entity(name .. "-placement", position), "Rejected placement left an inert proxy")
  assert(inventory.get_item_count(item) + player.cursor_stack.count == original, "Rejected placement consumed the item")
  local refunded = inventory.find_item_stack(item) or player.cursor_stack
  assert(refunded.health == health, "Rejected placement repaired the build item")
  assert(surface.count_entities_filtered({ position = position, radius = 5, type = "item-entity" }) == 0)
end

script.on_event(defines.events.on_tick, function(event)
  if event.tick ~= 3 then
    return
  end
  local player = assert(game.get_player(1))
  player.force.research_all_technologies()
  local lab = game.create_surface("bpsb-lab-p-cargo")
  local quality = prototypes.quality.rare and "rare" or "normal"
  for _, ghost in ipairs({ false, true }) do
    local surface = ghost and lab or player.surface
    surface.request_to_generate_chunks({ 0, 0 }, 2)
    surface.force_generate_chunk_requests()
    if ghost then
      player.set_controller({ type = defines.controllers.remote, position = { 0, 0 }, surface = surface })
    end
    for row, tier in ipairs({ "orange", "green" }) do
      for col, redux in ipairs({ "hps__ml-fast-miniloader", "hps__ml-express-miniloader" }) do
        check_swap(
          player,
          surface,
          { x = row * 12 + 0.5, y = col * 8 + 0.5 },
          redux,
          "ye_tranport_tube_" .. tier .. "_loader",
          ghost,
          quality
        )
      end
    end
    if ghost then
      check_fresh_lab_build(player, quality)
    else
      check_rejected_placement(player, quality)
    end
  end
  log("MINILOADER_CARGO: 16 cursor swaps passed, plus failed placement rollback")
  script.finish_test(true)
end)
