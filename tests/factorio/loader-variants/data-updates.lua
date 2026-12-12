-- luacheck: globals data
local fast = data.raw.inserter["hps__ml-fast-miniloader"]

-- This third-party style cursor helper reaches the visible inserter without
-- colliding with the internal belt. It has no Redux cargo handler.
local item = table.deepcopy(data.raw.item[fast.name])
item.name = "test-other-loader"
item.place_result = item.name
data:extend({
  item,
  {
    type = "simple-entity-with-owner",
    name = item.name,
    icons = item.icons,
    flags = fast.flags,
    picture = { filename = "__core__/graphics/empty.png", size = 1 },
    collision_box = fast.collision_box,
    selection_box = fast.selection_box,
    collision_mask = fast.collision_mask,
    fast_replaceable_group = "loader",
    minable = { mining_time = 0.1, result = item.name },
  },
})

-- Linked tiers must have identical geometry. Give Fast its own chain.
data.raw.inserter["hps__ml-miniloader"].next_upgrade = nil
fast.next_upgrade = nil
fast.collision_box = { { -0.25, -0.25 }, { 0.25, 0.25 } }
