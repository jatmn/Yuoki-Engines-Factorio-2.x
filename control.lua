-- luacheck: globals script game prototypes

local LOADER_NAMES = {
  ["ye_tranport_tube_orange_loader"] = true,
  ["ye_tranport_tube_green_loader"] = true,
}

local OPPOSITE_DIR = {
  [defines.direction.north] = defines.direction.south,
  [defines.direction.east] = defines.direction.west,
  [defines.direction.south] = defines.direction.north,
  [defines.direction.west] = defines.direction.east,
}

local CARDINAL_DIRS = {
  defines.direction.north,
  defines.direction.east,
  defines.direction.south,
  defines.direction.west,
}

local function set_loader_state(entity, loader_type, direction)
  entity.loader_type = loader_type
  entity.direction = direction
  entity.update_connections()
end

local function snap_transport_tube_loader(entity)
  if not (entity and entity.valid and LOADER_NAMES[entity.name]) then
    return
  end

  local orig_dir = entity.direction
  local orig_type = entity.loader_type
  if not OPPOSITE_DIR[orig_dir] then
    return
  end

  if entity.loader_container then
    local neighbours = entity.belt_neighbours
    if #(orig_type == "input" and neighbours.inputs or neighbours.outputs) > 0 then
      return
    end
  end

  local probe_order = { orig_dir, OPPOSITE_DIR[orig_dir] }
  for _, d in ipairs(CARDINAL_DIRS) do
    if d ~= orig_dir and d ~= OPPOSITE_DIR[orig_dir] then
      probe_order[#probe_order + 1] = d
    end
  end

  local fallback_dir = nil
  for _, container_dir in ipairs(probe_order) do
    set_loader_state(entity, "input", container_dir)
    if entity.loader_container then
      fallback_dir = fallback_dir or container_dir
      if #entity.belt_neighbours.inputs > 0 then
        return
      end

      -- An output loader can feed a perpendicular belt from the side.
      set_loader_state(entity, "output", OPPOSITE_DIR[container_dir])
      if entity.loader_container and #entity.belt_neighbours.outputs > 0 then
        return
      end
    end
  end

  if not fallback_dir then
    set_loader_state(entity, orig_type, orig_dir)
  elseif orig_dir == OPPOSITE_DIR[fallback_dir] then
    set_loader_state(entity, "output", orig_dir)
  else
    set_loader_state(entity, "input", fallback_dir)
  end
end

require("scripts.miniloader").register(LOADER_NAMES, snap_transport_tube_loader)

-- The item unlocks only its hidden cursor placer. Expose the planner source
-- and target when a player joins (including existing saves) or changes force.
if script.active_mods["miniloader-redux"] then
  script.on_event({ defines.events.on_player_joined_game, defines.events.on_player_changed_force }, function(event)
    local force = game.get_player(event.player_index).force
    for name in pairs(LOADER_NAMES) do
      local target = name .. "-upgrade"
      if prototypes.entity[target] then
        force.set_script_visible({ type = "entity", name = name }, true)
        force.set_script_visible({ type = "entity", name = target }, true)
      end
    end
  end)
end

script.on_configuration_changed(function(event)
  if event.mod_changes["miniloader-redux"] and not script.active_mods["miniloader-redux"] then
    -- The item places the native loader again, so restore computed visibility.
    for _, force in pairs(game.forces) do
      for name in pairs(LOADER_NAMES) do
        force.set_script_visible({ type = "entity", name = name }, nil)
      end
    end
  end

  -- Recipe defaults do not update saved force state when startup settings change.
  if not (event.mod_changes["yi_engines"] or event.mod_startup_settings_changed or event.migration_applied) then
    return
  end

  for _, force in pairs(game.forces) do
    local recipe = force.recipes["y-rmvpol"]
    if recipe then
      recipe.enabled = recipe.prototype.enabled
    end
  end
end)
