"""Batch L: a boat's launch pose. Real weather on the worker (/work/wrf, 2023-03-07 17:00, 10 N 95 W), the sample designs, CAFE_OCEAN=0
(nothing written under /work), seed 0, 8 samples: a goto of 200 m north and a 2 min hold. Run the same file from the unchanged checkout and
from fin-l: `python review/final_2026-12-01/probes/l_launch.py [skiff] [tern]`.
Per sample: the wave elevation at the start point at t = 0, the CoG's height above that surface against its calm-water value, the largest
roll in the first 10 s and after, the largest vertical fluid force over the weight in the first second, when it failed and why; then the
mission's verdict, reasons and median maximum roll.
An argument `v=<a>+<b>` picks a variant on fin-l: `launch` keeps the launch on the sea (mission._launch_on_sea; without it the boat is set down
as the unchanged code sets it), `depth` replaces mission._float_depth by the same bisection without the stale wave cache (see l_forces.py)."""
import json, os, sys, time

import numpy as np

os.environ["CAFE_OCEAN"] = "0"
from cafe import dyn, hangar, mission  # noqa: E402

LA, LO = 10.0, -95.0
DESIGN = dict(skiff="sample-wigley", tern="sample-tern")

VARIANT = next((a[2:].split("+") for a in sys.argv[1:] if a.startswith("v=")), None)


def float_depth_fresh(v):
    """mission._float_depth with the panel-force cache cleared at every bisection step (the same 50 steps and bracket)."""
    c = v.panels[0]
    lo, hi = c[:, 2].min() - 1, c[:, 2].max() + 1
    calm = mission.envm.Waves(0.0, 1.0, 0.0)
    d = dyn.Dynamics(v, 1)
    for _ in range(50):
        z = (lo + hi) / 2
        d._wave = None
        F = d.panel_forces(dyn.State(1, len(v.actuators), p=[0, 0, z]), np.eye(3)[None], calm, 0.0)[0]
        lo, hi = (z, hi) if -F[0, 2] < v.mass * mission.G else (lo, z)
    return (lo + hi) / 2


if VARIANT is not None:
    print("variant", VARIANT)
    if "launch" not in VARIANT:
        mission._launch_on_sea = lambda st, waves: None
    if "depth" in VARIANT:
        mission._float_depth = float_depth_fresh

for rid in [a for a in sys.argv[1:] if not a.startswith("v=")] or ["skiff", "tern"]:
    veh = hangar.load_vehicle("/work/designs/" + DESIGN[rid])
    m = dict(t0="2023-03-07T17:00", seed=0, reserve=0.15, samples=8, max_hours=0.25,
             drones=[dict(id=rid, vehicle=veh, start=[LA, LO, 0], legs=[dict(type="goto", to=[LA + 0.0018, LO, 0]), dict(type="hold", minutes=2)])])
    t_wall = time.time()
    w = mission.World(m)
    d = w.drones[0]
    B = w.B
    fd = mission._float_depth(veh)                       # calm-water NED z of the CoG (as this variant computes it)
    eta0 = d.waves.eta(d.st.p[:, None, 0], d.st.p[:, None, 1], 0.0)[:, 0]
    st_c = dyn.State(1, len(veh.actuators), p=[0, 0, fd])
    calm_up = -dyn.Dynamics(veh, 1).panel_forces(st_c, np.eye(3)[None], mission.envm.Waves(0.0, 1.0, 0.0), 0.0)[0][0, 2] / (veh.mass * mission.G)
    z_up = -d.st.p[:, 2]
    v0 = dyn.bmv(dyn.quat_to_R(d.st.q), d.st.v)
    orb0 = d.waves.orbital(d.st.p[:, None, 0], d.st.p[:, None, 1], z_up[:, None], 0.0)[0][:, 0] * [1, 1, -1]
    weight = veh.mass * mission.G
    roll10, roll_after, fz1, t_fail = np.zeros(B), np.zeros(B), np.zeros(B), np.full(B, np.nan)
    fz_first = None
    while not w.finished:
        w.tick()
        roll = np.abs(np.degrees(dyn.quat_to_euler(d.st.q)[:, 0]))
        if w.t <= 10.0 + 1e-9:
            roll10 = np.maximum(roll10, roll)
        else:
            roll_after = np.maximum(roll_after, np.where(np.isnan(t_fail), roll, 0.0))
        fz = -d.last["forces"]["fluid"][:, 2] / weight   # body z down: buoyancy is negative
        if fz_first is None:
            fz_first = fz.copy()
        if w.t <= 1.0 + 1e-9:
            fz1 = np.maximum(fz1, fz)
        new = np.isnan(t_fail) & (d.fail != "")
        t_fail[new] = w.t
    r = w.result()["drones"][rid]
    print(f"=== {rid} ({time.time() - t_wall:.0f} s wall), calm CoG z (NED) {fd:.3f} m, weight {weight:.0f} N, "
          f"calm-water buoyancy there (fresh cache) {calm_up:.3f} x weight")
    for b in range(B):
        print(json.dumps(dict(b=b, hs=round(float(d.hs[b]), 2), eta0=round(float(eta0[b]), 3), cog_up0=round(float(z_up[b]), 3),
                              cog_above_surface_minus_calm=round(float(z_up[b] - eta0[b] + fd), 3),
                              v0_ned=np.round(v0[b], 3).tolist(), orbital0_ned=np.round(orb0[b], 3).tolist(),
                              fluid_up_over_weight_first_step=round(float(fz_first[b]), 2), fluid_up_over_weight_max_1s=round(float(fz1[b]), 2),
                              max_roll_0_10s=round(float(roll10[b]), 1), max_roll_after_10s_alive=round(float(roll_after[b]), 1),
                              t_fail=None if np.isnan(t_fail[b]) else round(float(t_fail[b]), 2), fail=str(d.fail[b]))))
    print("summary", json.dumps(dict(verdict=r["verdict"], p=round(r["p_success"], 3), nominal=r["nominal_reason"], reasons=r["reasons"],
                                     max_roll_deg_p50=round(r["max_roll_deg_p50"], 1), hs_p50=round(r["hs_p50"], 2)), default=str))
