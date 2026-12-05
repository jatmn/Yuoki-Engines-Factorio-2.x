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

local DIR_OFFSET = {
  [defines.direction.north] = { x = 0, y = -1 },
  [defines.direction.east] = { x = 1, y = 0 },
  [defines.direction.south] = { x = 0, y = 1 },
  [defines.direction.west] = { x = -1, y = 0 },
}

local CARDINAL_DIRS = {
  defines.direction.north,
  defines.direction.east,
  defines.direction.south,
  defines.direction.west,
}

local BELT_TYPES = {
  "transport-belt",
  "underground-belt",
  "splitter",
  "loader",
  "loader-1x1",
  "linked-belt",
}

local function set_loader_state(entity, loader_type, direction)
  entity.loader_type = loader_type
  entity.direction = direction
  entity.update_connections()
end

local function find_belt_at(surface, pos, dir)
  local off = DIR_OFFSET[dir]
  if not off then
    return nil
  end
  local entities = surface.find_entities_filtered({
    position = { x = pos.x + off.x, y = pos.y + off.y },
    type = BELT_TYPES,
  })
  return entities[1]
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

  local surface = entity.surface
  local pos = entity.position

  local probe_order = { orig_dir, OPPOSITE_DIR[orig_dir] }
  for _, d in ipairs(CARDINAL_DIRS) do
    if d ~= orig_dir and d ~= OPPOSITE_DIR[orig_dir] then
      probe_order[#probe_order + 1] = d
    end
  end

  local container_dir = nil
  local fallback_dir = nil
  for _, d in ipairs(probe_order) do
    set_loader_state(entity, "input", d)
    if entity.loader_container then
      if not fallback_dir then
        fallback_dir = d
      end
      if find_belt_at(surface, pos, OPPOSITE_DIR[d]) then
        container_dir = d
        break
      end
    end
  end
  container_dir = container_dir or fallback_dir

  if not container_dir then
    set_loader_state(entity, orig_type, orig_dir)
    return
  end

  local belt_dir = OPPOSITE_DIR[container_dir]
  local belt = find_belt_at(surface, pos, belt_dir)
  if belt and belt.valid then
    if belt.direction == container_dir then
      set_loader_state(entity, "input", container_dir)
      return
    elseif belt.direction == belt_dir then
      set_loader_state(entity, "output", belt_dir)
      return
    end
  end

  if orig_dir == belt_dir then
    set_loader_state(entity, "output", belt_dir)
  else
    set_loader_state(entity, "input", container_dir)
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
