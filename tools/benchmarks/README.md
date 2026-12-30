# Benchmark scripts

The scripts behind [docs/performance](../../docs/performance/README.md), as they were used. AI-written, made for one PC, and not polished. They steer a running game through [devbench](https://www.nexusmods.com/skyrimspecialedition/mods/181326) on `127.0.0.1:8920`. **They teleport the player and turn on god mode, so use a throwaway save.**

- `route_run.py`: full timing set, city and wild, standing and moving
- `mem_abc.py LABEL runs [wild|city]`: one 60 second route with frame times and graphics memory
- `fg_watch.py --label NAME`: rendered and displayed frames side by side while someone plays
- `stress.py --label NAME --minutes 8`: rapid teleports until it crashes or time runs out
- `perf_log.py --start`: starts Windows' own frame recorder, which needs one admin prompt
- `skyrim_bench.py`: shared connection and place helpers

Python 3.12 on Windows. No packages needed. Create a `bench_results\frames` folder beside the scripts first.
