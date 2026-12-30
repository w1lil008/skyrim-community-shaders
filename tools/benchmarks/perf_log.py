"""Frame times (1% lows) and video memory residency for the running game, the same way for ENB and CS.

  python perf_log.py --start          start the frame recorder for this session (one Windows admin prompt)
  python perf_log.py --record 60      record 60 s of whatever is on screen and print the result

Frames come from Windows' own DXGI Present events (frame_session.ps1), so any renderer works. Memory comes from Windows' own counters:
  local      in video memory (resident)
  nonlocal   spilled into system memory
  committed  everything the game has asked for
"""
import argparse, csv, json, os, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); LOGS = os.path.join(HERE, "bench_results", "frames")
HOURS = 6; MB = 1024 * 1024


def start():
    os.makedirs(LOGS, exist_ok=True)
    ps = os.path.join(HERE, "frame_session.ps1")
    subprocess.run(["powershell", "-NoProfile", "-Command", f"Start-Process powershell -Verb RunAs -WindowStyle Minimized -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"{ps}\" -Hours {HOURS}'"])
    for _ in range(30):
        time.sleep(1)
        if ready(): return print("frame recorder ready")
    sys.exit("the frame recorder did not start")


def ready(): return os.path.exists(os.path.join(LOGS, "ready.flag"))
def _touch(n): open(os.path.join(LOGS, n), "w").close()


def etl_on():
    n = time.strftime("%Y%m%d%H%M%S"); _touch(f"go_{n}.txt")
    for _ in range(50):
        time.sleep(.2)
        if os.path.exists(os.path.join(LOGS, "on.flag")): return os.path.join(LOGS, n + ".etl")
    raise RuntimeError("the frame recorder did not respond")


def etl_off():
    _touch("stop.txt")
    for _ in range(50):
        time.sleep(.2)
        if not os.path.exists(os.path.join(LOGS, "on.flag")): return
    raise RuntimeError("the frame recorder did not stop")


def read_frames(etl, pid, t0, t1):
    """(perf_counter time, frame ms) for the swap chain the game presents on most, between t0 and t1."""
    out = etl[:-4] + ".csv"
    subprocess.run(["tracerpt", etl, "-o", out, "-of", "CSV", "-y"], capture_output=True)
    off = time.perf_counter() - time.time(); chains = {}
    with open(out, encoding="utf-8", errors="replace", newline="") as f:
        rd = csv.reader(f, skipinitialspace=True); head = [h.strip() for h in next(rd)]
        ip, ie, ic, iu = head.index("PID"), head.index("Event ID"), head.index("Clock-Time"), head.index("User Data")
        for r in rd:
            if len(r) <= iu or r[ie].strip() not in ("42", "55") or int(r[ip], 16) != pid: continue
            chains.setdefault((r[ie].strip(), r[iu].strip()), []).append(int(r[ic]) / 1e7 - 11644473600 + off)
    os.remove(out)
    if not chains: return []
    t = sorted(max(chains.values(), key=len))
    return [(x, (y - x) * 1000) for x, y in zip(t, t[1:]) if t0 <= x and y <= t1]


def frame_stats(ms):
    """1% low = average of the slowest 1% of frames, as fps from the mean time."""
    s = sorted(ms, reverse=True); n = len(s)
    if n < 100: raise RuntimeError(f"only {n} frames recorded")
    low = lambda q: sum(s[:max(1, int(n * q))]) / max(1, int(n * q))
    med = s[n // 2]
    return {"frames": n, "mean": round(sum(s) / n, 3), "median": round(med, 3), "p99": round(s[int(n * .01)], 3),
            "low1_ms": round(low(.01), 3), "low1_fps": round(1000 / low(.01), 1),
            "low01_ms": round(low(.001), 3), "low01_fps": round(1000 / low(.001), 1),
            "worst": round(s[0], 2), "stutters": sum(x > 2 * med for x in ms), "fps": round(1000 * n / sum(s), 1)}


class Memory(threading.Thread):
    """Samples the game's video memory once a second until stop()."""
    KEYS = {"local usage": "local", "non local usage": "nonlocal", "total committed": "committed"}

    def __init__(self, pid):
        super().__init__(daemon=True); self.rows = []; self.err = ""
        self.p = subprocess.Popen(["typeperf", "-si", "1"] + [rf"\GPU Process Memory(pid_{pid}_*)\{k}" for k in ("Local Usage", "Non Local Usage", "Total Committed")]
                                  + [r"\GPU Adapter Memory(*)\Dedicated Usage", r"\Process(SkyrimSE)\Working Set"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def run(self):
        head = None
        for line in self.p.stdout:
            r = next(csv.reader([line.strip()]), [])
            if not r or len(r) < 2: self.err += line; continue
            if head is None: head = [h.lower() for h in r]; continue
            v = {"t": time.perf_counter(), "local": 0, "nonlocal": 0, "committed": 0, "card": 0, "ram": 0}
            for h, x in zip(head[1:], r[1:]):
                try: x = float(x) / MB
                except ValueError: continue
                k = h.rsplit("\\", 1)[-1]
                if "process memory" in h: v[self.KEYS[k]] += x
                elif "adapter" in h: v["card"] = max(v["card"], x)
                else: v["ram"] = x
            self.rows.append(v)

    def stop(self):
        self.p.terminate(); self.join(3)
        return self.rows


def mem_stats(rows, base=None):
    if not rows: return None
    a = lambda k: [r[k] for r in rows]
    out = {k: {"avg": round(sum(a(k)) / len(rows)), "peak": round(max(a(k)))} for k in ("local", "nonlocal", "committed", "card", "ram")}
    out["samples"] = len(rows); base = min(a("nonlocal")) if base is None else base
    out["spill_seconds"] = sum(r["nonlocal"] > base + 100 for r in rows)  # over 100 MB above the lowest seen
    k = max(1, len(rows) // 5); out["drift_mb"] = round(sum(a("committed")[-k:]) / k - sum(a("committed")[:k]) / k)
    return out


def stutter_link(frames, mem):
    """How many of the slowest 1% of frames fall within a second of a rise in spilled memory over 20 MB."""
    if len(mem) < 3 or not frames: return None
    ups = [y["t"] for x, y in zip(mem, mem[1:]) if y["nonlocal"] - x["nonlocal"] > 20]
    slow = sorted(frames, key=lambda f: -f[1])[:max(1, len(frames) // 100)]
    return {"slow_frames": len(slow), "near_spill": sum(any(abs(t - u) < 1.5 for u in ups) for t, _ in slow), "spill_rises": len(ups)}


def record(pid, secs=60, during=None, b=None):
    """Record for secs, or for as long as during() runs. b: a Bench on CS, to record CS's own frame times too."""
    etl = etl_on() if ready() else None
    mem = Memory(pid); mem.start(); time.sleep(3)
    if b: b.call("communityshaders.frames", action="start")
    t0 = time.perf_counter()
    try: during() if during else time.sleep(secs)
    except BaseException:
        mem.stop(); etl and etl_off(); raise
    t1 = time.perf_counter(); out = {"seconds": round(t1 - t0, 1)}
    if b:
        b.call("communityshaders.frames", action="stop"); time.sleep(.5)
        r = b.call("communityshaders.frames", action="read"); out["cs"] = frame_stats(r["columns"]["frameMs"]); out["cs"]["full"] = r["full"]; g = r["columns"].get("frameGeneration") or [0]; out["cs"]["fg_share"] = round(sum(bool(x) for x in g) / len(g), 3)
    rows = [r for r in mem.stop() if t0 <= r["t"] <= t1 + 1]; out["memory"] = mem_stats(rows)
    if not rows: out["memory_error"] = mem.err[:300]
    if etl:
        etl_off(); fr = read_frames(etl, pid, t0, t1)
        if len(fr) >= 100:
            out["pm"] = frame_stats([d for _, d in fr]); out["link"] = stutter_link(fr, rows); os.remove(etl)
        else: out["pm_error"] = f"{len(fr)} frames in {etl}"
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--start", action="store_true"); ap.add_argument("--record", type=float); a = ap.parse_args()
    if a.start: start()
    if a.record:
        from skyrim_bench import Bench
        b = Bench(); b.connect(); pid = b.call("inspect", kind="state")["pid"]
        try: b.call("communityshaders.frames", action="status"); cs = b
        except RuntimeError: cs = None
        print(json.dumps(record(pid, a.record, b=cs), indent=1))
