"""Real and shown frames side by side while someone plays; never touches the game's controls.
python fg_watch.py --label dlss [--secs 60] [--runs 1]     real = frames the game rendered (CS recorder), shown = frames sent to the screen (Windows DXGI events)
'shown' needs the frame recorder: python perf_log.py --start  (one Windows admin prompt)"""
import argparse, json, time
from skyrim_bench import Bench
import perf_log
ap = argparse.ArgumentParser(); ap.add_argument("--label", required=True); ap.add_argument("--secs", type=float, default=60); ap.add_argument("--runs", type=int, default=1); a = ap.parse_args()
b = Bench()
for _ in range(20):
    try: b.connect(); pid = b.call("inspect", kind="state")["pid"]; break
    except Exception as e: err = e; time.sleep(2)
else: raise err
BUSY = {"Journal Menu", "Loading Menu", "Main Menu", "InventoryMenu", "MapMenu", "Console", "RaceSex Menu", "MessageBoxMenu", "TweenMenu", "Dialogue Menu", "StatsMenu", "MagicMenu"}
def busy():
    try: return BUSY & set(b.call("menu", action="list")["openMenus"])
    except Exception: return {"no answer"}
t = time.time()
while (m := busy()) and time.time() - t < 60: time.sleep(1)
print("waited", round(time.time() - t), "s; open menus:", m or "none", flush=True)
if not perf_log.ready(): print("frame recorder is off: only real frames will be recorded")
for i in range(a.runs):
    menus = b.call("menu", action="list")["openMenus"]; r = perf_log.record(pid, a.secs, b=b); c, p, m = r["cs"], r.get("pm"), r["memory"]
    fg = f"on for {c['fg_share']:.0%} of frames"
    line = f"{a.label} {i+1}: real {c['fps']} fps (median {c['median']} ms, 1% low {c['low1_fps']} fps, stutters {c['stutters']})"
    line += f" | shown {p['fps']} fps (median {p['median']} ms, 1% low {p['low1_fps']} fps), {p['fps']/c['fps']:.2f} shown per real" if p else f" | shown: {r.get('pm_error', 'not recorded')}"
    print(line, f"| graphics memory {m['local']['avg']} MB, spilled {m['nonlocal']['avg']} MB, frame generation {fg}", flush=True)
    r.update(label=a.label, time=time.strftime("%F %T"), fg=fg, loading="Loading Menu" in menus); open("bench_results/fg_watch.jsonl", "a").write(json.dumps(r) + "\n")
