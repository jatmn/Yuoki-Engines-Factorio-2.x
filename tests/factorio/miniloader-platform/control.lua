-- luacheck: globals script game helpers serpent
local loader = "ye_tranport_tube_green_loader"
local placer = loader .. "-placement"
-- Headless 2.1.20 has no test player. Apply the packaged capture handler to a real blueprint stack.
require("__yi_engines__.scripts.miniloader").register({ [loader] = true }, function() end)
local capture = assert(script.get_event_handler(defines.events.on_player_setup_blueprint))

local function snapshot(blueprint)
  return helpers.json_to_table(helpers.decode_string(blueprint.export_stack():sub(2))).blueprint
end

script.on_init(function()
  local force = game.forces.player
  force.research_all_technologies()
  local platform =
    assert(force.create_space_platform({ planet = "nauvis", starter_pack = "space-platform-starter-pack" }))
  platform.apply_starter_pack()
  local hub = assert(platform.hub)
  local requests = hub.get_logistic_point(defines.logistic_member_index.space_platform_hub_requester).get_section(2)
  requests.group = "Platform supplies"
  requests.set_slot(1, { value = { name = "iron-plate", quality = "normal" }, min = 100, import_from = "nauvis" })
  local x, y = hub.position.x, hub.position.y
  assert(platform.surface.create_entity({
    name = "entity-ghost",
    inner_name = placer,
    force = force,
    position = { x + 5.5, y + 0.5 },
  }))
  local inventory = game.create_inventory(1)
  local blueprint = inventory[1]
  local function check_capture(mode)
    blueprint.set_stack({ name = "blueprint" })
    blueprint.create_blueprint({
      surface = platform.surface,
      force = force,
      area = { { x - 5, y - 5 }, { x + 7, y + 5 } },
    })
    if mode == "off" then
      blueprint.blueprint_snap_to_grid = nil
    else
      blueprint.blueprint_snap_to_grid = { 16, 12 }
      blueprint.blueprint_absolute_snapping = mode == "absolute"
      if mode == "absolute" then
        blueprint.blueprint_position_relative_to_grid = { 3, 5 }
      end
    end

    local expected = snapshot(blueprint)
    local included = {}
    for _, entry in ipairs(expected.entities) do
      included[entry.name] = true
      if entry.name == hub.name then
        local section = entry.request_filters.sections[hub.request_missing_construction_materials and 2 or 1]
        assert(section.group == "Platform supplies" and section.filters[1].count == 100)
      elseif entry.name == placer then
        entry.name = loader
        entry.variation = nil
        entry.type = "output"
      end
    end
    assert(included[hub.name] and included[placer])
    capture({ stack = blueprint })
    assert(serpent.line(snapshot(blueprint), { sortkeys = true }) == serpent.line(expected, { sortkeys = true }), mode)
  end
  for _, automatic in ipairs({ true, false }) do
    hub.request_missing_construction_materials = automatic
    for _, mode in ipairs({ "off", "relative", "absolute" }) do
      check_capture(mode)
    end
  end
  inventory.destroy()
  log("MINILOADER_PLATFORM: all three blueprint snap modes passed")
end)
