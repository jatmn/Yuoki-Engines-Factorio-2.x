-- An item preview must collide with the visible Redux inserter but not its internal belt.
-- Keep the placer prototype available for existing construction ghosts when Redux is removed.
local registry = mods["miniloader-redux"] and data.raw["mod-data"].miniloader
if registry then
  -- Factorio checks the group before the cursor can trigger our cargo transfer.
  for name in pairs(registry.data) do
    data.raw.inserter[name].fast_replaceable_group = "loader"
  end
end

local masks = require("collision-mask-util")
for _, tier in ipairs({ "orange", "green" }) do
  local name = "ye_tranport_tube_" .. tier .. "_loader"
  local loader = data.raw["loader-1x1"][name]
  local mask = table.deepcopy(masks.get_mask(loader))
  mask.layers.transport_belt = nil
  local placer = {
    type = "simple-entity-with-owner",
    name = name .. "-placement",
    hidden = true,
    hidden_in_factoriopedia = true,
    localised_name = { "entity-name." .. name },
    localised_description = { "entity-description." .. name },
    icon = loader.icon,
    icon_size = loader.icon_size,
    picture = loader.structure.direction_out,
    flags = loader.flags,
    collision_box = loader.collision_box,
    selection_box = loader.selection_box,
    collision_mask = mask,
    surface_conditions = loader.surface_conditions,
    tile_buildability_rules = loader.tile_buildability_rules,
    max_health = loader.max_health,
    minable = loader.minable,
    placeable_by = { item = name, count = 1 },
    fast_replaceable_group = loader.fast_replaceable_group,
  }
  if registry then
    loader.placeable_by = { item = name, count = 1 }
    data.raw.item[name].place_result = placer.name
  end
  data:extend({ placer })
end

local j_fatmice_overhaul = settings.startup["j_fatmice_behaviour"].value
if j_fatmice_overhaul == true then
  local recipe = data.raw.recipe["y-rmvpol"]
  if recipe then
    recipe.hidden = true
    recipe.enabled = false
  end

  -- Lets change up the efficiency of the Fatmice
  data.raw["assembling-machine"]["y-electric-air-heater"].crafting_speed = 1
  data.raw["assembling-machine"]["y-electric-air-heater"].energy_source.emissions_per_minute = { pollution = -250 }
end
