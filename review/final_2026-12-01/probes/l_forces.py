"""Batch L: the vertical water force on a boat at t = 0, split by source, for the pose the unchanged code starts it in (calm-water depth, at rest)
and for the launched pose (calm-water depth shifted by the wave elevation at the start point). Same mission and weather as l_launch.py; it
computes both poses itself, so it gives the same numbers from either checkout."""
import json, os, sys

import numpy as np

os.environ["CAFE_OCEAN"] = "0"
from cafe import dyn, env as envm, hangar, mission  # noqa: E402

LA, LO = 10.0, -95.0
DESIGN = dict(skiff="sample-wigley", tern="sample-tern")

for rid in sys.argv[1:] or ["skiff", "tern"]:
    veh = hangar.load_vehicle("/work/designs/" + DESIGN[rid])
    m = dict(t0="2023-03-07T17:00", seed=0, reserve=0.15, samples=8, max_hours=0.25,
             drones=[dict(id=rid, vehicle=veh, start=[LA, LO, 0], legs=[dict(type="goto", to=[LA + 0.0018, LO, 0]), dict(type="hold", minutes=2)])])
    w = mission.World(m)
    d = w.drones[0]
    W = veh.mass * mission.G
    fd = mission._float_depth(veh)
    c, n, a = veh.panels
    print(f"=== {rid}: weight {W:.0f} N, calm CoG z {fd:.3f} m, hull z span {c[:, 2].min():.3f}..{c[:, 2].max():.3f} m (body, down), "
          f"x span {c[:, 0].min():.2f}..{c[:, 0].max():.2f} m, A33 {d.dyn.A[2, 2]:.1f} kg")
    calm = envm.Waves(0.0, 1.0, 0.0)
    for name, z in (("start_unchanged", np.full(w.B, fd)), ("start_launched", fd - d.waves.eta(d.st.p[:, None, 0], d.st.p[:, None, 1], 0.0)[:, 0])):
        st = dyn.State(w.B, len(veh.actuators), p=d.st.p.copy())
        st.p[:, 2] = z
        R = dyn.quat_to_R(st.q)
        Fc = dyn.Dynamics(veh, w.B).panel_forces(st, R, calm, 0.0)[0][:, 2]
        Fw = dyn.Dynamics(veh, w.B).panel_forces(st, R, d.waves, 0.0, np.full(w.B, 1025.0))[0][:, 2]
        xw = st.p[:, None, :] + c[None] @ R.transpose(0, 2, 1)
        eta_p = d.waves.eta(xw[..., 0], xw[..., 1], 0.0)
        _, acc = d.waves.orbital(st.p[:, None, 0], st.p[:, None, 1], -st.p[:, None, 2], 0.0)
        Fa = d.dyn.A[2, 2] * (-acc[:, 0, 2])          # NED z component of A @ a_fluid (body = NED at t = 0)
        for b in range(w.B):
            print(name, json.dumps(dict(b=b, hs=round(float(d.hs[b]), 2), tp=round(float(d.waves.tp[b]), 2), cog_z=round(float(z[b]), 3),
                                        eta_over_hull_min_max=[round(float(eta_p[b].min()), 3), round(float(eta_p[b].max()), 3)],
                                        up_calm_over_W=round(float(-Fc[b] / W), 3), up_waves_over_W=round(float(-Fw[b] / W), 3),
                                        up_added_mass_over_W=round(float(-Fa[b] / W), 3))))
