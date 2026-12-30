"""Wild route 60 s, N runs, with frame and memory numbers, no save made.  python mem_abc.py LABEL [runs]"""
import sys
from skyrim_bench import *
import perf_log, route_run
label = sys.argv[1]; n = int(sys.argv[2]) if len(sys.argv) > 2 else 3; P = sys.argv[3] if len(sys.argv) > 3 else "wild"
b = Bench(); b.connect(); clear_popup(b); b.call("game", action="setAlwaysActive", enabled=True); pid = b.call("inspect", kind="state")["pid"]
go(b, *route_run.place(P), 6, True); route_run.setto(b, "tgm", "enabled"); route_run.setto(b, "tcai", "off")
for i in range(n):
    if i: go(b, *route_run.place(P), 5, True)
    g = route_run.route(b, P, 60); r = perf_log.record(pid, during=g, b=b); c, m = r["cs"], r["memory"]
    print(f"{label} {i+1}: median {c['median']} mean {c['mean']} 1% {c['low1_ms']} ms ({c['low1_fps']} fps) 0.1% {c['low01_ms']} worst {c['worst']} stutters {c['stutters']} | local {m['local']} spill {m['nonlocal']} committed {m['committed']}", flush=True)
    r["label"] = label; r["place"] = P; open("bench_results/mem_abc.jsonl", "a").write(json.dumps(r) + "\n")
