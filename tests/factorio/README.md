# Factorio 2.1.24 regressions

These developer fixtures are excluded from the installable ZIP. They use the real
engine and dependency mods; lightweight CI only checks their Lua syntax/style.
Build and validate the candidate using `tools/package.py` and
`tools/validate_package.py`. Stage new production files before packaging.

Give every case its own mod directory and config:

```ini
[path]
read-data=/absolute/path/to/factorio/data
write-data=/absolute/path/to/case
```

Install the packaged Engines and Yuoki dependencies in that case's mod directory.
Use `mod-list.json` to explicitly enable base, Yuoki and yi_engines, plus each
case's official mods. Quality requires Recycler. Space Age cases enable
Space Age, Elevated Rails and Recycler, with Quality enabled or disabled.
Record exact game and dependency revisions. These fixtures were validated on
Factorio 2.1.24 build 87808.

## Fresh-game behavior

Copy `behavior/control.lua` to `WRITE_DATA/scenarios/engines-regression/control.lua`:

```sh
"$FACTORIO" --config "$CONFIG" --mod-directory "$MODS" \
  --test-scenario engines-regression --test-ticks 1201
```

Expect exit zero and `ENGINES_BEHAVIOR: 0 failures`. This checks restored module
slots and module quality, all eight productivity recipes, vanilla/Yuoki module
insertion, actual bonus output, a non-intermediate negative control, both
cold/hot generators and their fluid filters, and Fatmice recipe availability.
With the parent's unrestricted-productivity implementation, it also checks that
Yuoki modules remain usable on the negative-control recipe.

Run base, Quality, Space Age with Quality, and Space Age without Quality. Also
cover both Fatmice and special-sheet-metal settings, all three factory modes,
and the parent productivity toggle. Set startup settings in-game, or use a
fixture mod depending on `yi_engines` and `Yuoki` whose `settings-updates.lua`
changes defaults before the first launch in a fresh mod directory. For example:

```lua
data.raw["bool-setting"]["j_fatmice_behaviour"].default_value = true
data.raw["string-setting"]["j_factories_behaviour"].default_value = "Balanced"
data.raw["bool-setting"]["j_special_sheet_metal_behaviour"].default_value = false
data.raw["bool-setting"]["yuoki-prod-mod-behaviour"].default_value = false
```

Existing `mod-settings.dat` overrides defaults; use fresh case directories.
Compare `--dump-data` output before/after with identical settings to verify
unaffected prototypes, including fluid restrictions, capacities, crafting
categories, amounts, power, module effects and optional-mod behavior.

## Saved Fatmice setting

Make a test-only mod `save-probe_1.0.0` in both seed and upgrade mod directories,
using `fatmice/control.lua` and this metadata:

```json
{"name":"save-probe","version":"1.0.0","title":"Saved setting regression","author":"Yuoki Engines contributors","factorio_version":"2.1","dependencies":["yi_engines"]}
```

Run both with and without Quality/Recycler; the fixture checks rare quality when
available, normal otherwise. Enable the fixture alongside the real mods. Create seeds with the
baseline package and Fatmice enabled, then with the candidate and each Fatmice
setting. Use the same fixture name in each upgrade directory:

```sh
"$FACTORIO" --config "$SEED_CONFIG" --mod-directory "$SEED_MODS" --create "$SEED_SAVE"
"$FACTORIO" --config "$UPGRADE_CONFIG" --mod-directory "$UPGRADE_MODS" \
  --test-save "$SEED_SAVE" --test-ticks 10
```

Require `FATMICE_SAVE_SEEDED` and `FATMICE_SAVE_PASSED`, respectively, and exit
zero. Test baseline → candidate with the setting still on and switched off,
then candidate off → on and on → off. The last two transitions already have
the new migration recorded, so they exercise recurring configuration changes.
The fixture checks two forces and preservation of an unrelated disabled recipe
on same-setting upgrades. Startup changes can reset flags before mod callbacks,
so that assertion does not prescribe unrelated recipe state on a setting change.
It also checks existing machine/recipe quality, stored item counts/quality and fluids.
It deliberately preserves an already-selected legacy recipe; it does not
require destructive clearing of existing machines.

## Historical shaft recipes

Follow [the shaft save fixture](shafts/README.md). It checks both historical
naming schemes, a previously recorded migration, selected recipe and machine
quality, and exact rare item counts. The negative control must fail on the
baseline package. These are actual 2.1.24 saves seeded with historical names,
not native saves produced by an older Factorio executable.

## Transport tube loader placement

With Space Age enabled, copy `loader-placement/control.lua` to
`WRITE_DATA/scenarios/loader-placement/control.lua`. Run with and without
Miniloader (Redux) using `--test-scenario loader-placement --test-ticks 121`.
Expect `LOADER_PLACEMENT: passed`. The platform hub must feed four belts after
a fresh ghost build, two ghost turns and manual rotation. Existing loaders
must keep their filters, cargo and wires. A super-forced blueprint must keep
its input mode. On Factorio 2.1.28 or newer, the scenario also undoes and
redoes the stamp and checks a fifth belt fed by a redone ghost placement.

## Transport tube loader upgrades

Copy `loader-upgrades/control.lua` to `WRITE_DATA/scenarios/loader-upgrades/control.lua`.
Run on base and Space Age, each with and without Miniloader (Redux).
Repeat the Redux cases with Squeak Through 2 enabled at its default settings.
It shrinks the Redux inserters’ collision boxes. A mismatched target disappears
from **Select upgrade** and the first robot order fails at tick 3.

```sh
"$FACTORIO" --config "$CONFIG" --mod-directory "$MODS" \
  --test-scenario loader-upgrades --test-ticks 2401
```

For the compatibility regression, copy the `loader-variants` folder to the
test mod directory and enable it alongside Redux. This test-only mod gives
Fast its own collision box and adds a cursor item that could otherwise
replace the visible inserter and destroy its loaded parts. The scenario
checks that the item stays in the cursor and the assembly keeps its cargo.

Expect `LOADER_UPGRADES: passed`. The scenario checks the loader groups,
the orange-to-green default, planner orders in both directions between
Yuoki tiers and cursor swaps.
With Redux it also checks cursor cargo in both directions and orders
each visible miniloader tier to upgrade to each transport tube loader.
Canceling a separate ghost before mining must leave the loaded miniloader
in place with no removal order. For the remaining orders, robots
remove the old loaders before replacements arrive at tick 500. At tick 1200
the scenario orders each transport tube loader back to its original Redux
tier. At tick 2400 it checks the rebuilt miniloader’s filter and both cargo lanes.

For a graphical check, open an upgrade planner with Redux enabled. Select each
available miniloader tier in **From** and open **To**. Both the orange and green
transport tube loaders should appear. Start a new row and select each Yuoki
loader in **From**. The other Yuoki tier and every
available Redux tier should appear in **To**.

Factorio 2.1's stock loaders are hidden 1×2 entities. The scenario checks their groups and
exercises direct swaps and planner orders if a mod supplies visible 1×1
versions with matching collision masks.

## Miniloader fast replacement

Enable Miniloader (Redux) and Blueprint Sandboxes alongside Yuoki and Engines.
Copy `miniloader/control.lua` to `WRITE_DATA/scenarios/miniloader/control.lua`.
Run once with base and once with Space Age and Quality enabled.

```sh
"$FACTORIO" --config "$CONFIG" --mod-directory "$MODS" \
  --test-scenario miniloader --test-ticks 120
```

Expect `MINILOADER_CARGO: 16 cursor swaps passed`. The scenario uses physical
items and the sandbox remote cursor to replace loaded Fast and Express
miniloaders with both Yuoki tiers and back. It checks the placement preview,
item consumption, both lanes, both inserter hands, tool wear, and ground items.
Validated with Factorio 2.1.26, Miniloader (Redux) 2.2.4 and Blueprint Sandboxes 3.3.0.

For blueprint and construction-robot coverage, copy
`miniloader-blueprints/control.lua` to `WRITE_DATA/scenarios/miniloader-blueprints/control.lua`.
Use the same mod set and run `--test-scenario miniloader-blueprints --test-ticks 1201`.
Expect `MINILOADER_BLUEPRINTS: queued loader and configured robot replacement passed`.
The fixture also verifies belt output after a robot or queued sandbox builds a cursor ghost,
and checks that copying the ghost preserves the blueprint direction.

For the platform hub regression, enable Space Age and copy
`miniloader-platform/control.lua` to `WRITE_DATA/scenarios/miniloader-platform/control.lua`.
Run the following command on Factorio 2.1.20 and a newer supported version.

```sh
"$FACTORIO" --config "$CONFIG" --mod-directory "$MODS" --scenario2map miniloader-platform
```

Expect `MINILOADER_PLATFORM: all three blueprint snap modes passed`. This fixture calls the
capture handler on a blueprint of a real platform hub and a pending Yuoki loader. It checks
the exported entity positions, configured hub requests and snap settings with the hub’s
automatic construction requests both enabled and disabled.
