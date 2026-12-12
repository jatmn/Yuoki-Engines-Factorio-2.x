local masks = require("collision-mask-util")
local compare = require("util").table.compare
local registry = mods["miniloader-redux"] and data.raw["mod-data"].miniloader
local profiles = {}
-- Each distinct Redux box and mask needs its own planner target. Linked
-- tiers share a profile, but independent upgrade chains can differ.
local function register_miniloader(inserter)
  inserter.fast_replaceable_group = "loader"
  local geometry = { box = inserter.collision_box, mask = masks.get_mask(inserter) }
  for _, profile in ipairs(profiles) do
    if compare(profile, geometry) then
      return
    end
  end
  profiles[#profiles + 1] = geometry
end
if registry then
  -- Both Yuoki tiers share geometry through next_upgrade. Give each Redux
  -- tier a planner target with that geometry, leaving its real inserter alone.
  local loader = data.raw["loader-1x1"].ye_tranport_tube_orange_loader
  for name in pairs(registry.data) do
    local inserter = data.raw.inserter[name]
    register_miniloader(inserter)
    data:extend({
      {
        type = "simple-entity-with-owner",
        name = "yi-engines-" .. name .. "-upgrade",
        hidden_in_factoriopedia = true,
        localised_name = inserter.localised_name or { "entity-name." .. name },
        icons = inserter.icons,
        flags = loader.flags,
        picture = { filename = "__core__/graphics/empty.png", size = 1 },
        collision_box = loader.collision_box,
        collision_mask = masks.get_mask(loader),
        selection_box = loader.selection_box,
        placeable_by = { item = name, count = 1 },
        fast_replaceable_group = loader.fast_replaceable_group,
      },
    })
  end
end

-- Keep the cursor placer available for existing ghosts even after Redux is removed.
-- Its preview must collide with the visible inserter but not its internal belt.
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
  if #profiles > 0 then
    loader.placeable_by = { item = name, count = 1 }
    data.raw.item[name].place_result = placer.name

    -- Retain the original target name for existing planner mappings.
    for index, profile in ipairs(profiles) do
      local upgrade = table.deepcopy(placer)
      upgrade.name = name .. "-upgrade" .. (index == 1 and "" or "-" .. index)
      upgrade.hidden = false
      upgrade.collision_box = profile.box
      upgrade.collision_mask = profile.mask
      upgrade.minable = nil
      data:extend({ upgrade })
    end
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
