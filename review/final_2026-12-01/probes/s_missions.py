"""Batch S: the user-visible numbers before and after, from real missions on the worker's weather (/work/wrf, 2023-03-07 17:00) and sample designs.
Run the same file from the unchanged checkout and from fin-s: `python review/final_2026-12-01/probes/s_missions.py <name>...`. CAFE_OCEAN=0 (set
here): no HYCOM or WW3 download, so nothing is written under the shared /work; each run then draws a random current (the nominal run has none)."""
import collections, json, os, sys, time

import numpy as np

os.environ["CAFE_OCEAN"] = "0"
from cafe import hangar, mission  # noqa: E402

W = "/work/designs/"
LA, LO = 10.0, -95.0
MISSIONS = dict(
    example=dict(max_hours=0.25, samples=8, drones=[      # the app's example, as in 8740-00d5c652
        dict(id="remora", design="sample-torpedo", start=[LA, LO, 20], legs=[dict(type="goto", to=[10.004, LO, 20]), dict(type="hold", minutes=3)]),
        dict(id="tern", design="sample-tern", start=[LA, -95.001, 0], legs=[dict(type="goto", to=[10.004, -95.001, 0]), dict(type="hold", minutes=2)]),
        dict(id="gnat", design="sample-quad", start=[LA, -95.002, 30], legs=[dict(type="goto", to=[10.004, -95.002, 30]), dict(type="goto", to="start")])]),
    glider=dict(max_hours=0.5, samples=4, drones=[
        dict(id="petrel", design="sample-petrel", start=[LA, LO, 5], legs=[dict(type="goto", to=[10.018, LO, 100])])]),
    quadhold=dict(max_hours=0.2, samples=8, drones=[
        dict(id="gnat", design="sample-quad", start=[LA, LO, 30], legs=[dict(type="hold", minutes=10)])]),
    followhold=dict(max_hours=0.2, samples=4, drones=[
        dict(id="tern", design="sample-tern", start=[LA, -95.001, 0], legs=[dict(type="goto", to=[10.004, -95.001, 0])]),
        dict(id="gnat", design="sample-quad", start=[LA, -95.0015, 30], legs=[dict(type="follow", target="tern", offset=[0, 0, 30], minutes=4),
                                                                             dict(type="hold", minutes=3)])]),
    followhold2=dict(max_hours=0.25, samples=4, drones=[          # a slow robot: the boat follows the sub, then holds
        dict(id="remora", design="sample-torpedo", start=[LA, LO, 20], legs=[dict(type="goto", to=[10.006, LO, 20])]),
        dict(id="tern", design="sample-tern", start=[LA, -95.0003, 0], legs=[dict(type="follow", target="remora", minutes=5),
                                                                        dict(type="hold", minutes=3)])]),
    shorthold=dict(max_hours=0.1, samples=4, drones=[
        dict(id="gnat", design="sample-quad", start=[LA, LO, 30], legs=[dict(type="goto", to=[10.001, LO, 30]), dict(type="hold", minutes=0.5)])]))


def tele(track):
    t = [r for r in track if "f" in r]
    thr = collections.Counter("none" if r.get("thr") is None else "full" if r["thr"] >= 0.98 else "part" for r in t)
    mean = lambda k: round(sum(r[k] for r in t) / max(len(t), 1), 3)       # noqa: E731
    return dict(rows=len(t), thr=dict(thr), spd_mean=mean("spd"), spd_w_mean=mean("spd_w"),
                surf_rows=sum(1 for r in t if any(r["f"].get("surf") or [])))


for name in sys.argv[1:]:
    m = dict(MISSIONS[name], t0="2023-03-07T17:00", seed=0, reserve=0.15)
    for x in m["drones"]:
        x["vehicle"] = hangar.load_vehicle(W + x["design"])
    t = time.time()
    r = mission.run(m)
    print(f"=== {name} ({time.time() - t:.0f} s wall)")
    for did, d in r["drones"].items():
        out = dict(verdict=d["verdict"], p=round(d["p_success"], 3), nominal=d["nominal_reason"], reasons=d["reasons"],
                   legs=[{k: (round(v, 2) if isinstance(v, float) else v) for k, v in leg.items()} for leg in d["legs"]],
                   saturated_frac=round(d["saturated_frac"], 4), peaks=d["peaks"], tele=tele(d["track"]), kind=d.get("kind"), battery_wh=d.get("battery_wh"),
                   events=[f"{e['t']:.0f} {e['kind']}: {e['text']}" for e in d["events"]],
                   end_m_from_start=round(mission.EARTH * float(np.hypot(np.radians(d["track"][-1]["lat"][0] - d["track"][0]["lat"][0]),
                                                                         np.radians(d["track"][-1]["lon"][0] - d["track"][0]["lon"][0]) * np.cos(np.radians(LA)))), 1))
        print(did, json.dumps(out, default=str))
    print("fleet", json.dumps(r["fleet"], default=str))
