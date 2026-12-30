"""Controlled Skyrim benchmark through devbench (http://127.0.0.1:8920/mcp).

Same three places, time, weather, camera and run length every time.

  python skyrim_bench.py --label cs_baseline            full run
  python skyrim_bench.py --label test --quick           one short run per place
  python skyrim_bench.py --compare a.json b.json        difference between two results
  python skyrim_bench.py --check                        connection and settings only

It makes a save first (name starts with BENCH_before) and loads it again at the end,
so the character goes back where they were. It never deletes saves and never writes
game files or Community Shaders settings.

Timing:
  frames  Community Shaders' per-frame recorder (median, p95, p99). CS only.
  draws   devbench's own counters (average frame and GPU ms). Any renderer, so this
          is the number to use for ENB against CS.
"""
import argparse
import datetime
import json
import math
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:8920/mcp"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench_results")

# name, coc target, heading in degrees, exact spot (coc alone is not repeatable:
# from inside the same cell it arrives somewhere else)
PLACES = [
    ("interior", "WhiterunBanneredMare", 0, (342, -407, 68)),
    ("city", "WhiterunOrigin", 0, (19487, -7458, -3642)),
    ("wild", "GuardianStones", 0, (3267, -59044, 1446)),
]
HOUR = 12
WEATHER = "81a"  # clear; NAT renames it SunnyPF
LOD_INI = [
    "fBlockLevel0Distance:TerrainManager",
    "fBlockLevel1Distance:TerrainManager",
    "fTreeLoadDistance:TerrainManager",
    "fShadowDistance:Display",
]


class Bench:
    def __init__(self):
        self.sid = None
        self.n = 0

    def _post(self, body, timeout):
        head = {"Content-Type": "application/json",
                "Accept": "application/json, text/event-stream"}
        if self.sid:
            head["Mcp-Session-Id"] = self.sid
        req = urllib.request.Request(URL, json.dumps(body).encode(), head)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            self.sid = r.headers.get("Mcp-Session-Id") or self.sid
            text = r.read().decode("utf-8", "replace")
        return json.loads(text[text.index("{"):]) if "{" in text else None

    def connect(self, tries=15):
        """The game answers 503 now and then, for example while it drops an idle session; that passes in seconds."""
        for i in range(tries):
            try: return self._connect()
            except urllib.error.HTTPError as e:
                if e.code != 503 or i == tries - 1: raise
                time.sleep(1)

    def _connect(self):
        self.sid = None
        self._post({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {},
            "clientInfo": {"name": "skyrim_bench", "version": "1"}}}, 10)
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, 10)

    def call(self, tool, timeout=40, **args):
        self.n += 1
        body = {"jsonrpc": "2.0", "id": self.n, "method": "tools/call",
                "params": {"name": tool, "arguments": args}}
        try:
            res = self._post(body, timeout)
        except urllib.error.HTTPError as e:
            if e.code != 404:  # 404: the session expired, so the call never ran
                raise
            self.connect()
            res = self._post(body, timeout)
        if "error" in res:
            raise RuntimeError(f"{tool}: {res['error']}")
        text = res["result"]["content"][0]["text"]
        if res["result"].get("isError"):
            raise RuntimeError(f"{tool} {args}: {text[:400]}")
        try:
            return json.loads(text)
        except ValueError:
            return text

    def con(self, cmd, capture=False):
        return self.call("console", command=cmd, capture=capture)


def stats(v):
    s = sorted(v)
    n = len(s)
    pick = lambda q: round(s[min(n - 1, int(n * q))], 2)
    return {"n": n, "mean": round(sum(v) / n, 3), "median": pick(.5), "p95": pick(.95), "p99": pick(.99)}


def scene(b):
    return b.call("inspect", kind="scene")


def wait_loaded(b, cell, limit=90):
    """Wait until the player is loaded in the target cell and no menu is open."""
    end = time.time() + limit
    last = None
    while time.time() < end:
        try:
            last = scene(b)
            menus = b.call("menu", action="list")["openMenus"]
            if cell.lower() in json.dumps(last).lower() and "Loading Menu" not in menus:
                return last
        except (RuntimeError, OSError):
            pass
        time.sleep(1)
    raise RuntimeError(f"did not arrive in {cell}; last scene: {json.dumps(last)[:400]}")


def ini_values(b):
    out = {}
    for k in LOD_INI:
        r = b.con(f'getini "{k}"', capture=True)
        out[k] = " ".join(r.get("lines", [])) if isinstance(r, dict) else str(r)
    return out


def renderdoc_loaded(pid):
    r = subprocess.run(["tasklist", "/m", "renderdoc.dll", "/fi", f"PID eq {pid}"],
                       capture_output=True, text=True)
    return "renderdoc" in r.stdout.lower()


def info(b):
    st = b.call("inspect", kind="state")
    mods = b.call("inspect", kind="mods")
    out = {"time": datetime.datetime.now().isoformat(timespec="seconds"),
           "pid": st.get("pid"), "windowFocused": st.get("windowFocused"),
           "plugins": mods.get("total"), "renderdoc": renderdoc_loaded(st.get("pid"))}
    try:
        b.call("communityshaders.frames", action="status")
        out["renderer"] = "Community Shaders"
        out["upscaling"] = b.call("communityshaders.feature", action="get", shortName="Upscaling")
        feats = b.call("communityshaders.feature", action="list")
        out["features_on"] = sorted(f["shortName"] for f in feats if f.get("loaded"))
    except RuntimeError:
        out["renderer"] = "not Community Shaders"
    return out


def gpu():
    r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                       capture_output=True, text=True)
    return int(r.stdout.split()[0]) if r.returncode == 0 else None


def clear_popup(b):
    """Say No to the Survival Mode question. Any other message box stops the run,
    because a message box pauses the game and makes the timing wrong."""
    for _ in range(3):
        m = b.call("menu", action="describe") if b.call("menu", action="list")["messageBoxOpen"] else None
        if not m:
            return
        if "Survival Mode" not in m.get("bodyText", "") or "No" not in m["buttons"]:
            raise RuntimeError(f"a message box is open: {json.dumps(m)[:300]}")
        b.call("menu", action="accept", index=m["buttons"].index("No"))
        time.sleep(1.5)
    raise RuntimeError("the message box would not close")


def shot(path):
    """Screenshot, only if the game window is in front."""
    os.makedirs(OUT, exist_ok=True)
    ps = """Add-Type -AssemblyName System.Drawing
Add-Type 'using System;using System.Runtime.InteropServices;public class W{[DllImport("user32.dll")]public static extern IntPtr GetForegroundWindow();[DllImport("user32.dll")]public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);}'
$i=0;$null=[W]::GetWindowThreadProcessId([W]::GetForegroundWindow(),[ref]$i)
if((Get-Process -Id $i).Name -eq 'SkyrimSE'){$b=New-Object Drawing.Bitmap 1920,1080;$g=[Drawing.Graphics]::FromImage($b);$g.CopyFromScreen(0,0,0,0,$b.Size);$b.Save($env:SHOT)}"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=dict(os.environ, SHOT=path),
                   capture_output=True, timeout=20)
    time.sleep(2)


def record_frames(b, secs):
    b.call("communityshaders.frames", action="start")
    time.sleep(secs / 2)
    load = gpu()
    time.sleep(secs / 2)
    b.call("communityshaders.frames", action="stop")
    for _ in range(20):
        if not b.call("communityshaders.frames", action="status")["recording"]:
            break
        time.sleep(.1)
    c = b.call("communityshaders.frames", action="read")["columns"]
    return {"frame": stats(c["frameMs"]), "process_cpu": stats(c["processCpuMs"]),
            "gpu_load": load, "frame_generation": any(c["frameGeneration"])}


def record_draws(b, secs):
    b.call("inspect", kind="draws", reset=True)
    time.sleep(secs)
    d = b.call("inspect", kind="draws")
    out = {k: d.get(k) for k in ("source", "frames", "fps", "frameMs", "gpu")}
    out["objects"] = {p["pass"]: p.get("objects") for p in d.get("passes", [])}
    return out


def go(b, name, cell, heading, spot, settle, cs):
    """Take the player to a fixed spot, view, time and weather, and check all four."""
    print("going to", cell, flush=True)
    b.con(f"coc {cell}")
    time.sleep(3)
    wait_loaded(b, cell)
    for axis, v in zip("xyz", spot):
        b.con(f"player.setpos {axis} {v}")
    b.con("set timescale to 0")
    b.con(f"set gamehour to {HOUR}")
    b.con(f"fw {WEATHER}")
    b.call("camera", action="setPov", pov="first")
    b.con("player.setangle x 0")
    b.con(f"player.setangle z {heading}")
    time.sleep(settle)
    clear_popup(b)
    time.sleep(2)
    if cs:
        for _ in range(60):
            s = b.call("communityshaders.inspect", kind="shadercache")
            if not s["compiling"] and not s["standalonePending"]:
                break
            time.sleep(1)
    now = scene(b)
    if name != "interior" and int(now["weather"]["formId"], 16) != int(WEATHER, 16):
        raise RuntimeError(f"weather is {now['weather']}, not {WEATHER}")
    for _ in range(5):  # the game can turn the player after arrival
        yaw = b.call("camera", action="get")["camYaw"]
        turn = abs((yaw - math.radians(heading) + math.pi) % (2 * math.pi) - math.pi)
        if turn < .02:
            break
        b.con("player.setangle x 0")
        b.con(f"player.setangle z {heading}")
        time.sleep(3)
    else:
        raise RuntimeError(f"{name}: camera heading is {yaw}, not {heading} degrees")
    off = max(abs(q - w) for q, w in zip(now["position"], spot))
    if off > 60:
        raise RuntimeError(f"{name}: {off:.0f} units from the set spot: {now['position']}")
    return now


def run(b, a):
    meta = info(b)
    if meta["renderdoc"]:
        sys.exit("RenderDoc is loaded. Turn it off first, or the numbers are useless.")
    cs = meta["renderer"] == "Community Shaders"
    runs, secs, settle = (1, 5, 8) if a.quick else (3, 10, 15)
    save = "BENCH_before_" + datetime.datetime.now().strftime("%H%M%S")
    active = b.call("game", action="getAlwaysActive").get("alwaysActive")
    clear_popup(b)
    print("saving as", save, flush=True)
    b.call("game", action="save", name=save)
    time.sleep(4)
    if not b.call("game", action="list", filter=save)["count"]:
        sys.exit("The safety save did not appear, so nothing was moved.")
    b.call("game", action="setAlwaysActive", enabled=True)
    result = {"label": a.label, "quick": a.quick, "meta": meta, "places": {}}
    old = None
    try:
        if cs and a.taa:  # this session only, never saved; put back below
            old = meta["upscaling"]["upscaleMethod"]
            b.call("communityshaders.feature", action="set", shortName="Upscaling",
                   settings=dict(meta["upscaling"], upscaleMethod=1))
            time.sleep(2)
            got = b.call("communityshaders.feature", action="get", shortName="Upscaling")
            if got["upscaleMethod"] != 1:
                raise RuntimeError(f"TAA was not applied: {got['upscaleMethod']}")
            meta["upscaling"] = got
        for name, cell, heading, spot in PLACES:
            if a.only and name != a.only:
                continue
            now = go(b, name, cell, heading, spot, settle, cs)
            shot(os.path.join(OUT, f"{a.label}_{name}.png"))
            place = {"scene": now, "camera": b.call("camera", action="get"),
                     "ini_before": ini_values(b), "runs": []}
            for _ in range(runs):
                r = {}
                if cs:
                    r["frames"] = record_frames(b, secs)
                r["draws"] = record_draws(b, secs)
                place["runs"].append(r)
            if cs:
                p = b.call("communityshaders.inspect", kind="profiler")
                place["cs_gpu_ms"] = p["totalGpuMs"]
                place["cs_top"] = [[x["name"], round(x["gpuAvgMs"], 3)] for x in
                                   sorted(p["passes"], key=lambda x: -x["gpuAvgMs"])[:12]]
            place["ini_after"] = ini_values(b)
            menus = b.call("menu", action="list")["openMenus"]
            if menus != ["HUD Menu"]:
                raise RuntimeError(f"{name}: a menu was open: {menus}")
            place["camera_after"] = b.call("camera", action="get")
            if abs(place["camera_after"]["camYaw"] - place["camera"]["camYaw"]) > .02:
                raise RuntimeError(f"{name}: the camera turned during the run")
            result["places"][name] = place
            show(name, place)
    finally:
        print("loading", save, flush=True)
        try:
            if old is not None:
                b.call("communityshaders.feature", action="set", shortName="Upscaling",
                       settings=dict(meta["upscaling"], upscaleMethod=old))
            b.call("game", action="load", name=save)
        finally:
            b.call("game", action="setAlwaysActive", enabled=bool(active))
        os.makedirs(OUT, exist_ok=True)
        path = os.path.join(OUT, f"{datetime.datetime.now():%Y%m%d_%H%M%S}_{a.label}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        print("written", path, flush=True)


def show(name, p):
    for i, r in enumerate(p["runs"], 1):
        f, d = r.get("frames"), r["draws"]
        line = f"  {name} run {i}: "
        if f:
            line += (f"median {f['frame']['median']} p95 {f['frame']['p95']} p99 {f['frame']['p99']} ms, "
                     f"GPU {f['gpu_load']}% | ")
        line += f"draws window: frame {d['frameMs']} ms, gpu {d['gpu']}"
        print(line, flush=True)
    if p["ini_before"] != p["ini_after"]:
        print("  WARNING: view distances changed during the run", flush=True)


def summary(path):
    with open(path, encoding="utf-8") as f:
        r = json.load(f)
    out = {}
    for name, p in r["places"].items():
        v = {}
        if "frames" in p["runs"][0]:
            for k in ("median", "p99"):
                x = sorted(q["frames"]["frame"][k] for q in p["runs"])
                v["frames_" + k] = x[len(x) // 2]
        x = sorted(q["draws"]["frameMs"] for q in p["runs"])
        v["draws_frame"] = round(x[len(x) // 2], 2)
        out[name] = v
    return r["label"], out


def compare(x, y):
    (la, a), (lb, b) = summary(x), summary(y)
    rx, ry = (json.load(open(f, encoding="utf-8")) for f in (x, y))
    for k in ("renderer", "upscaling", "features_on", "plugins"):
        if rx["meta"].get(k) != ry["meta"].get(k):
            print("NOTE: different", k)
    for n in rx["places"]:
        q, s = rx["places"][n], ry["places"].get(n)
        if s and (q["ini_before"], q["ini_after"]) != (s["ini_before"], s["ini_after"]):
            print("NOTE: different view distances in", n)
    print(f"{'place':10}{'measure':16}{la:>16}{lb:>16}{'change':>10}")
    for name in a:
        for k in a[name]:
            if k in b.get(name, {}):
                p, q = a[name][k], b[name][k]
                print(f"{name:10}{k:16}{p:16.2f}{q:16.2f}{(q - p) / p * 100:9.1f}%")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="run")
    ap.add_argument("--only", choices=[x[0] for x in PLACES], help="one place only")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--taa", action="store_true", help="CS only: use TAA for this run")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--compare", nargs=2)
    a = ap.parse_args()
    if a.compare:
        compare(*a.compare)
        sys.exit()
    b = Bench()
    b.connect()
    if a.check:
        print(json.dumps({"info": info(b), "scene": scene(b), "ini": ini_values(b)}, indent=1))
    else:
        run(b, a)
