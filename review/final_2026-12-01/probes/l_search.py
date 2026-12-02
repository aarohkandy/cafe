"""Batch L: first-3-s capsizes of the Skiff (geom.SAMPLES["wigley"], built as the tests build it) in a small World over a synthetic sea
(calm air, slack water, no land), per launch variant, mission seed and Hs: the case a regression test can be built on. Run from fin-l."""
import sys

import numpy as np

from cafe import env as envm, geom, mission, vehicle

sys.path.insert(0, "tests")
import test_final_l as T  # noqa: E402

s = geom.SAMPLES["wigley"]
v = vehicle.build(s["kind"], s["make"](), s["spec"])
launch, depth = mission._launch_on_sea, mission._float_depth


def float_depth_fresh(v):
    c = v.panels[0]
    lo, hi = c[:, 2].min() - 1, c[:, 2].max() + 1
    calm = envm.Waves(0.0, 1.0, 0.0)
    d = mission.dyn.Dynamics(v, 1)
    for _ in range(50):
        z = (lo + hi) / 2
        d._wave = None
        F = d.panel_forces(mission.dyn.State(1, len(v.actuators), p=[0, 0, z]), np.eye(3)[None], calm, 0.0)[0]
        lo, hi = (z, hi) if -F[0, 2] < v.mass * mission.G else (lo, z)
    return (lo + hi) / 2


envm.Env = T.WavySea
print("calm CoG z: cached", round(depth(v), 4), "fresh", round(float_depth_fresh(v), 4))
for hs in (0.75, 1.76):
    T.HS = hs
    for seed in range(4):
        row = []
        for name, lf, df in (("unchanged", lambda st, w: None, depth), ("launch", launch, depth), ("depth", lambda st, w: None, float_depth_fresh),
                             ("depth+launch", launch, float_depth_fresh)):
            mission._launch_on_sea, mission._float_depth = lf, df
            w = mission.World(dict(t0="2023-03-07T17:00", drones=[dict(id="skiff", vehicle=v, start=[10.0, -95.0, 0], legs=[dict(type="hold", minutes=1)])],
                                   samples=8, max_hours=0.1, seed=seed), 8)
            d = w.drones[0]
            while w.t < 3.0:
                w.tick()
            row.append(f"{name}: capsized {int((d.fail == 'capsized').sum())}/8, max roll {d.max_roll.max():.0f}")
        print(f"hs {hs} seed {seed}: " + "; ".join(row), flush=True)
