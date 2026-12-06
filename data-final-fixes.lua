-- The placeable Miniloader (Redux) entity is an inserter with a separate internal loader.
local miniloader = mods["miniloader-redux"] and data.raw.inserter["hps__ml-miniloader"]
if miniloader and miniloader.fast_replaceable_group and miniloader.fast_replaceable_group ~= "" then
  local loaders = data.raw["loader-1x1"]
  loaders["ye_tranport_tube_orange_loader"].fast_replaceable_group = miniloader.fast_replaceable_group
  loaders["ye_tranport_tube_green_loader"].fast_replaceable_group = miniloader.fast_replaceable_group
  data:extend({
    { type = "custom-input", name = "yi-engines-replace-miniloader", key_sequence = "", linked_game_control = "build" },
  })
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
