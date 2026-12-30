# Performance results

Measured on 29 and 30 December 2026. Raw numbers: [route-timings.csv](route-timings.csv). Scripts: [tools/benchmarks](../../tools/benchmarks/README.md). Tests were run and written up by an AI assistant (Claude); see the [main README](../../README.md#how-ai-was-used).

**Setup:** i5-12400F, 32 GB DDR5, RTX 4060 Ti 8 GB, Windows 11, 1920 x 1080. Skyrim SE 1.5.97 with a mod list of about 3,000 mods. Community Shaders ran an ENB preset through Effects11, with DLSS Quality (720p internal).

## Read this first

- **ENB and Community Shaders are not like for like.** They draw different effects, and Community Shaders was upscaling from 720p while ENB used its own anti-aliasing setup. This shows which was faster to play on this PC, not which engine is more efficient.
- **There is no run of unmodified Community Shaders 2.2.0 on this mod list.** The first Community Shaders row already has five of the changes.
- **Part of the gain is a setting, not code.** Developer Mode was on by mistake in the first row. Turning it off saves 0.6 to 0.9 ms a frame.
- **Runs vary.** The same setup can differ by 8 fps in 1% lows between launches, and the first run after loading is usually the worst. Small differences mean nothing.
- One PC, one mod list, few runs.

## 60 second routes

The player glides along the same path each time. 1% low is the average of the slowest 1% of frames.

| Setup | City, median | City, 1% low | Wild, median | Wild, 1% low |
|---|---|---|---|---|
| ENB | 12.2 to 12.5 ms | 30 to 33 fps | 12.7 to 13.1 ms | 33 to 42 fps |
| Fork, first five changes, Developer Mode on | 13.8 to 14.0 ms | 28 to 29 fps | 14.2 ms (one run) | 24 fps |
| Fork, second round, Developer Mode off | 10.9 ms | 35 to 36 fps | 12.4 to 14.4 ms | 30 to 31 fps |
| Final build, 2048 shadow maps, 4K textures halved | 11.3 to 11.7 ms | 38 to 42 fps | 11.5 to 12.0 ms | 31 to 45 fps |

ENB and the first fork row were timed from Windows' own frame events, the others with Community Shaders' frame recorder. The two agreed when compared.

## What helped the wilderness stutters

The card ran out of memory. 1% lows for three runs in a row after a fresh launch:

| Setup | Run 1 | Run 2 | Run 3 | Graphics memory asked for |
|---|---|---|---|---|
| 4096 shadow maps | 22.5 | 29.3 | 34.6 | 12.7 GB |
| 2048 shadow maps | 28.4 | 41.6 | 37.0 | 12.5 GB |
| 2048, second launch | 35.7 | 42.6 | 40.8 | 12.4 GB |
| 4096, textures of 2K and up halved | 39.8 | 43.3 | 44.4 | 9.8 GB |
| 2048, textures of 2K and up halved | 41.9 | 45.5 | 44.9 | 9.5 GB |
| 2048, textures of 4K and up halved | 39.0 | 39.0 | 42.4 | 11.2 GB |

These are settings and texture changes, not code in this repository. Halving only 4K and larger textures showed no clear gain over smaller shadow maps alone.

## DLSS Frame Generation (`dlss-fg` branch)

Recorded while a person played. "Rendered" is what the game draws, "displayed" includes generated frames.

| Place | Rendered | Displayed | Rendered, 1% low |
|---|---|---|---|
| Helgen, run 1 | 66 fps | 132 fps | 37 fps |
| Helgen, run 2 | 68 fps | 136 fps | 45 fps |

There is no run with it off and none with AMD's version, so the cost in rendered frames is not known. In long play it filled the 8 GB card. That exposed a bug where the 720p image flashed up; the fix is on the branch but has not been confirmed in the game.

## What didn't work

- **Drawing far shadow updates in four strips over four frames.** Worked, looked right, improved the slowest city frames by about 0.2 ms. Dropped as not worth the code.
- **Limiting how many terrain tiles are drawn per frame.** No difference.
- **Skipping reflection draws, first version.** Hung the game twice, because the skipped call also had to empty a list. Fixed.
- **Dimming skin highlights from lights behind the head**, to remove a pale outline on faces. No effect. The cause was the skin fuzz strength, which is a setting (0.1 instead of 1).

## Stability

Rapid teleports between areas, about 170 loads with this fork: 4 crashes. ENB: one run of 28 loads, no crash, which would happen about half the time at the same rate. Three logged crashes share one address in the game's own actor setup code. The cause is unknown.
