-- luacheck: globals script game prototypes
local orange = "ye_tranport_tube_orange_loader"
local green = "ye_tranport_tube_green_loader"

local function check_order(player, source, target)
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

script.on_event(defines.events.on_tick, function(event)
  if event.tick ~= 3 then
    return
  end
  local player = assert(game.get_player(1))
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
    local function round_trip(other)
      check_order(player, loader, other)
      loader = replace(player, loader, other)
      check_order(player, loader, name)
      loader = replace(player, loader, name)
    end
    if name == orange then
      round_trip(green)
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
      assert(belt.get_transport_line(1).get_item_count("iron-plate") == 1)
      loader = replace(player, main, name)
      assert(loader.get_transport_line(1).get_item_count("iron-plate") == 1)
    end
    loader.destroy()
  end
  log("LOADER_UPGRADES: passed")
  script.finish_test(true)
end)
