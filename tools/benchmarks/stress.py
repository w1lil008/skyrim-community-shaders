"""Repeat fast area loads until the game crashes or the time is up. Same order every time.  python stress.py --label cs --minutes 8"""
import argparse, subprocess
from skyrim_bench import *
ap = argparse.ArgumentParser(); ap.add_argument("--label", required=True); ap.add_argument("--minutes", type=float, default=8); ap.add_argument("--no-glide", action="store_true"); a = ap.parse_args()
b = Bench(); b.connect(); clear_popup(b); b.call("game", action="setAlwaysActive", enabled=True)
for _ in range(2):
    if " ".join(b.con("tgm", capture=True)["lines"]).lower().rstrip(". ").endswith("enabled"): break
SEQ = ["GuardianStones", "WhiterunOrigin", "GuardianStones", "WindhelmOrigin", "GuardianStones", "SolitudeOrigin", "WhiterunOrigin", "RiftenOrigin", "GuardianStones", "MarkarthOrigin"]
alive = lambda: "SkyrimSE.exe" in subprocess.run(["tasklist"], capture_output=True, text=True).stdout
def actors():
    try: return sum(x["formType"] == "ACHR" for x in b.call("inspect", kind="refs", formType="ACHR")["refs"])
    except Exception: return None
t0 = time.time(); n = 0; log = []; crashed = False
def glide(secs=10, speed=900):
    p = scene(b)["position"]; s = time.time()
    while (t := time.time() - s) < secs: b.con(f"player.setpos y {p[1] + speed * t:.0f}"); b.con(f"player.setpos z {p[2] + 1200:.0f}"); time.sleep(.05)
try:
    while time.time() - t0 < a.minutes * 60:
        c = SEQ[n % len(SEQ)]; s = time.time(); b.con(f"coc {c}"); time.sleep(2); wait_loaded(b, c, 60); n += 1
        if c == "GuardianStones" and not a.no_glide: glide()
        else: time.sleep(1.5)
        log.append((n, c, round(time.time() - s, 1), actors()))
except Exception as e:
    time.sleep(12); crashed = not alive(); print("stopped at", n + 1, SEQ[n % len(SEQ)], "crashed" if crashed else "still running", str(e)[:160])
r = {"actors": log[-12:], "max_actors": max((x[3] or 0 for x in log), default=0), "label": a.label, "loads": n, "minutes": round((time.time() - t0) / 60, 1), "crashed": crashed}; print(r)
open(os.path.join(OUT, "stress.jsonl"), "a").write(json.dumps(r) + "\n")
