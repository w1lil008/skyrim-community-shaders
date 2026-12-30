"""Full timing set: 60 s standing and 60 s on a fixed route, city and wild, with 1% lows and video memory.

  python route_run.py --label cs_full [--runs 3] [--secs 60] [--only city_route ...]

The route moves the player through walls at a fixed height along fixed headings, so it is the same every time.
Works for ENB and CS. Saves first (BENCH_before_...) and loads that save again at the end."""
import argparse
from skyrim_bench import *
import perf_log
# place, start (x, y, z), units a second, legs of (heading, share of the time)
ROUTES = {"city": ("city", (19487, -7458, -3300), 450, [(75, .3), (20, .2), (200, .2), (260, .3)]),
          "wild": ("wild", (3267, -59044, 2600), 900, [(330, .4), (20, .35), (300, .25)])}


def place(n): return next(p for p in PLACES if p[0] == n)


def setto(b, cmd, want):
    """Run a console toggle until it reports the wanted state."""
    for _ in range(3):
        said = " ".join(b.con(cmd, capture=True)["lines"]).lower().rstrip(". ")
        if said.endswith(want): return
    raise RuntimeError(f"{cmd}: {said}")


def route(b, name, secs):
    """Glide along the legs by setting the position about ten times a second, so the path depends only on time."""
    _, (x0, y0, z0), speed, legs = ROUTES[name]
    pts = [(0.0, x0, y0, legs[0][0])]
    for h, share in legs:
        t, x, y, _ = pts[-1]; d = share * secs
        pts.append((t + d, x + math.sin(math.radians(h)) * speed * d, y + math.cos(math.radians(h)) * speed * d, h))

    def glide():
        t0 = time.perf_counter(); leg = -1; steps = 0
        while (t := time.perf_counter() - t0) < secs:
            i = next(k for k in range(1, len(pts)) if t < pts[k][0] or k == len(pts) - 1)
            if i != leg: leg = i; b.con(f"player.setangle z {pts[i][3]}")
            (ta, xa, ya, _), (tb, xb, yb, _) = pts[i - 1], pts[i]; f = (t - ta) / (tb - ta)
            b.con(f"player.setpos x {xa + (xb - xa) * f:.0f}"); b.con(f"player.setpos y {ya + (yb - ya) * f:.0f}"); b.con(f"player.setpos z {z0}"); steps += 1
            time.sleep(.05)
        glide.steps = steps
    for ax, v in zip("xyz", (x0, y0, z0)): b.con(f"player.setpos {ax} {v}")
    b.con("player.setangle x 0"); b.con(f"player.setangle z {legs[0][0]}"); time.sleep(4)
    return glide


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--label", required=True); ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--secs", type=float, default=60); ap.add_argument("--only", nargs="*"); ap.add_argument("--no-memory", action="store_true"); a = ap.parse_args()
    b = Bench(); b.connect()
    for _ in range(60):
        try:
            if "Loading Menu" not in b.call("menu", action="list")["openMenus"]: break
        except (RuntimeError, OSError): pass
        time.sleep(2)
    time.sleep(5); clear_popup(b); meta = info(b); cs = b if meta["renderer"] == "Community Shaders" else None
    assert not meta["renderdoc"], "RenderDoc is on"
    save = "BENCH_before_" + datetime.datetime.now().strftime("%H%M%S"); b.call("game", action="save", name=save); time.sleep(5)
    assert b.call("game", action="list", filter=save)["count"], "no safety save"
    b.call("game", action="setAlwaysActive", enabled=True); res = {"label": a.label, "meta": meta, "tests": {}}
    path = os.path.join(OUT, f"{datetime.datetime.now():%Y%m%d_%H%M%S}_{a.label}_perf.json")
    try:
        setto(b, "tgm", "enabled"); setto(b, "tcai", "off")
        for n in ("city", "wild"):
            for kind in ("still", "route"):
                t = f"{n}_{kind}"
                if a.only and t not in a.only: continue
                runs = res["tests"][t] = []
                for i in range(a.runs):
                    if kind == "still":
                        if i == 0: go(b, *place(n), 10, bool(cs))
                        r = perf_log.record(meta["pid"], a.secs, b=cs)
                    else:
                        go(b, *place(n), 5, bool(cs)); f = route(b, n, a.secs); r = perf_log.record(meta["pid"], during=f, b=cs); r["end"] = scene(b)["position"]; r["steps"] = f.steps
                    runs.append(r); f_ = r.get("pm") or r.get("cs") or {}; m = r["memory"] or {}
                    print(f"{t} {i + 1}: median {f_.get('median')} 1% {f_.get('low1_ms')} ms ({f_.get('low1_fps')} fps) worst {f_.get('worst')} stutters {f_.get('stutters')} | "
                          f"VRAM {m.get('local')} spilled {m.get('nonlocal')} for {m.get('spill_seconds')} s | {[round(x) for x in r.get('end', [])]} {r.get('pm_error', '')}{r.get('memory_error', '')}", flush=True)
                    json.dump(res, open(path, "w"), indent=1)
    finally:
        b.call("game", action="load", name=save); time.sleep(3); print("written", path)


if __name__ == "__main__": main()
