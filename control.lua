-- luacheck: globals script game

local LOADER_NAMES = {
  ["ye_tranport_tube_orange_loader"] = true,
  ["ye_tranport_tube_green_loader"] = true,
}

local LOADER_EVENT_FILTER = {
  { filter = "name", name = "ye_tranport_tube_orange_loader" },
  { filter = "name", name = "ye_tranport_tube_green_loader" },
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

script.on_event(defines.events.on_built_entity, function(event)
  snap_transport_tube_loader(event.entity)
end, LOADER_EVENT_FILTER)

-- Recipe defaults do not update saved force state when startup settings change.
script.on_configuration_changed(function(event)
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
