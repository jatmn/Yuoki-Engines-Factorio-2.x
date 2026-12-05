# Yuoki Industries - Engines (Addon)

This branch targets **Factorio 2.1**. The current Engines version is declared in [info.json](info.json). It requires Factorio **2.1.20 or newer** and **Yuoki Industries 1.3.3 or newer**. This branch does not target Factorio 2.0.

## Installation

Install and enable both `Yuoki` and `yi_engines`. For a source checkout, put the source files in a `yi_engines` directory inside Factorio's mods directory, with `info.json` directly inside it. Use a compatible [Yuoki Industries release](https://github.com/jatmn/Yuoki-Factorio-2.x) alongside it.

Space Age is optional; when enabled, it must also be 2.1.20 or newer. With Space Age, the green transport tubes require tungsten plates and a foundry. Back up existing saves before upgrading the game and mods together.

See the [official download page](https://factorio.com/download) for the current game releases. As of October 8, 2026, 2.1.21 is experimental; 2.0.77 remains stable.

## Compatibility verification

Historically checked during the initial 2.1 port against the [Factorio 2.1.21 API](https://lua-api.factorio.com/2.1.21/) and the official 2.1.21 headless engine using Yuoki 1.3.0 (before the minimum Yuoki dependency was raised to 1.3.3 for parent locale coverage; headless verification has not been re-run against Yuoki 1.3.3). Fresh map creation, save loading, a 600-tick simulation, and prototype data generation passed in these configurations:

| Configuration (all include Yuoki and Engines) | Result |
| --- | --- |
| Base game | Pass |
| Base + Recycler + Quality | Pass |
| Space Age + Elevated Rails + Recycler + Quality | Pass |
| Space Age + Elevated Rails + Recycler, Quality disabled | Pass |

The port updates recipe and fuel categories, factory module inventories and assembler pictures, generator pictures, and shaft connection overlays. It preserves the existing 1000-degree steam production used by Rheinsberg and the turbine recipes.

Headless checks do not verify rendered graphics, migration of an existing 2.0 save, complete production-chain balance, or third-party mod combinations. Active prototypes have since been audited against the [Factorio 2.1.26 API](https://lua-api.factorio.com/2.1.26/) to remove silently-ignored legacy prototype fields and shadowed duplicate recipe definitions while preserving `base >= 2.1.20` compatibility.

Contributor checks and CI: [CONTRIBUTING.md](CONTRIBUTING.md) and
[development guide](docs/development.md).
Pullfrog usage and maintenance: [owner commands](docs/pullfrog.md).
