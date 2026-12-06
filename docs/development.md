# Development checks

The lightweight CI ports the parent mod's merged
[Pullfrog PR #14](https://github.com/jatmn/Yuoki-Factorio-2.x/pull/14) and
[CI PR #16](https://github.com/jatmn/Yuoki-Factorio-2.x/pull/16), adapted for
Yuoki Engines. It runs on pull requests and pushes to `main` and `release/1.3.0`. The dispatcher reads the
complete Git diff and calls only affected reusable workflows. It avoids
GitHub's capped event path filters, does not duplicate runs on topic-branch
pushes, and cancels superseded runs for the same PR. Each `main` or `release/1.3.0` push has a
separate concurrency group so a later documentation-only push cannot cancel
an earlier push's full Lua checks. The router is loaded from the
comparison revision, so edits to the PR's router cannot disable their own
validation. Initial installation runs all checks when that revision has no router.
A final `CI result` job always runs and fails if any selected check failed or was
cancelled; it is the stable check name to require in branch rules, because routed
jobs are reported under different names when they run or are skipped.

## Which checks run

| Changed surface | Checks |
| --- | --- |
| Shipped Lua | Lua syntax, Luacheck, StyLua and packaging |
| Test-only Lua | Lua checks |
| Python or `.ruff.toml` | Python AST syntax, Ruff lint and CI/Pullfrog/package/release regressions |
| Release Please config | Python checks, including release-contract validation |
| Release Please manifest or version file | Python checks and packaging |
| Pullfrog helper or its tests | Python checks and actionlint |
| Package builder, validator or changelog/release tools | Python checks and packaging |
| Player-note fragments | Packaging and fragment validation |
| Metadata, locale, graphics and other shipped files | Packaging |
| `.luacheckrc` or `.stylua.toml` | Lua checks/configuration probes |
| A workflow | actionlint, Python regressions and the affected validation workflow |
| Dispatcher (`ci.yml`) or `tools/ci_changes.py` | All four workflows |
| `docs/` or `CONTRIBUTING.md` | Change detection only |

The README, assembled Factorio changelog and license/acknowledgment files
ship, so changes to them select packaging. The package job on the release PR
requires finalized notes and matching release metadata. Mixed changes run the
union of checks. Renames consider both old and new paths, and deletions select
their affected surface. Missing comparison
revisions fail CI. The change job also checks diff whitespace.

Lua checks use **Lua 5.2**, **Luacheck 1.2.0**, and **StyLua 2.5.2**. They check
all tracked Lua files on relevant pushes to `main` and `release/1.3.0`, and on PRs that
change `.luacheckrc`, `.stylua.toml` or `.github/workflows/lua.yml`, so lint, formatter
or tool-version changes are validated against the baseline. Other pull requests check
only added/modified Lua files, including renamed files and regular-file/symlink type
changes. Luacheck and StyLua run as separate jobs so PR checks show which one failed. Deleted Lua files are excluded from the file manifest on both events.
Configuration is parsed even when no Lua files changed. Filenames are passed
as NUL-delimited data rather than shell source, with option termination for tools.

The repository-wide formatting and lint baseline is complete. Factorio stage
globals and intentional Engines exports are declared in `.luacheckrc`; an
exact-file declaration also preserves the archived data-stage script's optional
electric-machine flags. Other warnings remain actionable; no blanket warning
suppression is used.

## Local commands

Install the versions above plus **actionlint 1.7.12**, **Ruff 0.17.3** and Python 3. Run from the
repository root, substituting your changed Lua paths:

```sh
git diff --check
luac5.2 -p .luacheckrc
luac5.2 -p data.lua
luacheck data.lua
stylua --config-path .stylua.toml data.lua
stylua --check --config-path .stylua.toml data.lua
actionlint
git ls-files -z -- '*.py' | xargs -0 -r ruff check --config .ruff.toml --
python3 tools/test_ci_changes.py
python3 tools/test_pullfrog_command.py
python3 tools/test_package.py
python3 tools/test_prepare_release.py
python3 tools/package.py
python3 tools/validate_package.py
```

To reproduce the full baseline enforced by relevant `main` and `release/1.3.0` pushes:

```sh
git ls-files -z -- '*.lua' | xargs -0 -r -n1 luac5.2 -p --
git ls-files -z -- '*.lua' | xargs -0 -r luacheck --
git ls-files -z -- '*.lua' | xargs -0 -r stylua --check --config-path .stylua.toml --
```

Python CI parses every tracked `.py` file with `ast.parse` without importing
game code, then lints them with Ruff's correctness rules from `.ruff.toml` (E9 + Pyflakes)
(syntax errors, undefined names, unused imports/variables; no style rules). Its syntax block in `.github/workflows/python.yml` can also be run
locally. Routing regressions use real Git histories, including a Lua change
after 3,500 documentation files, unusual filenames, renames, deletions,
missing revisions, router self-disable attempts, and both file-type transition
directions on both events. Selection tests also prove that an untouched Lua
syntax error fails push checks and lint/formatter/workflow configuration PRs but is
excluded from other PR checks, and that untracked files are excluded. Lua CI runs the focused file-selection and compiler
tests even on Lua-workflow-only changes, including filenames beginning with `-`.
Every workflow edit retains the existing Pullfrog authorization regression gate;
Pullfrog helper edits also retain workflow linting.

## Installable package

`tools/package.py` builds `build/dist/yi_engines_<version>.zip` and `SHA256SUMS` from
tracked release sources. Ordering, timestamps and file modes are deterministic.
It preserves `LICENSE.md` (including acknowledgments), gameplay sources, migrations,
locale and graphics. It excludes hidden files, developer docs/tools/tests,
contributor/agent guidance and generated output. Untracked files never ship;
stage new release files before building a local development ZIP. Both package
tools require regular source files contained within the checkout, including
metadata, and reject symlinks, backslashes, drive prefixes and traversal paths.
The builder checks the mod name and version against the validator's rules
before deriving or opening the output ZIP, so malformed metadata cannot
overwrite files outside the requested output directory.

Tracked player-note fragments are folded into a development snapshot using
the next valid version inside the ZIP. Fragments and the generated GitHub
changelog stay outside the package. The validator checks metadata, the versioned archive root,
exact tracked release membership and source or generated bytes, required
entrypoints and notices, CRC integrity and the SHA256 checksum.
Python CI also tests source escapes and archive-path
safety through both real tools. CI attaches the ZIP/checksum for seven days;
reruns replace the same run's artifact. It does not publish releases or change
mod versions.

CI has read-only contents permissions and downloads no Factorio binaries or
dependency mods. These checks do not prove game API compatibility, save
migration, recipe correctness, graphics or gameplay. Engine validation remains
local and must use the appropriate Factorio/mod versions for behavioral work.
The separate [Pullfrog workflow](pullfrog.md) retains its owner-command policy.

## Item colors

`prototypes/ye_item_colors.lua` declares each Yuoki Engines item's color for mods that color
things by item, as the mod-data prototype `yi-engines-item-colors` (`data_type = "item-colors"`,
`data.items[item] = Color`). Factorio items have no color, and mods can't read icon pixels while
loading, so `tools/item_colors.py` reads them from the icons ahead of time. Regenerate the file
when an item or its icon changes, from `--dump-data` runs with `Yuoki` and `yi_engines` enabled
(base only and with Space Age + Quality + Recycler + Elevated Rails, so items that exist only
with those are included):

```sh
"$FACTORIO_BIN" -c "$TEST_DIR/config.ini" --mod-directory "$TEST_DIR/mods" --dump-data
cp "$TEST_DIR/script-output/data-raw-dump.json" base-dump.json
# Enable the expansion mods in mod-list.json, then dump again.
"$FACTORIO_BIN" -c "$TEST_DIR/config.ini" --mod-directory "$TEST_DIR/mods" --dump-data
python3 tools/item_colors.py base-dump.json "$TEST_DIR/script-output/data-raw-dump.json"
```

An icon's color is the average of its visible pixels without the darkest 30% (outline and
shading) and the brightest 5% (highlights). Clearly colored icons are then made more saturated
and at least mid-bright, so a dark brown block still reads as brown, and vivid icons take the
brightness of their lit faces (the 90th percentile), so an orange block stays orange rather than
brown; grey and black icons keep their color. Check the result against the icons; the dumps stay
out of Git.
