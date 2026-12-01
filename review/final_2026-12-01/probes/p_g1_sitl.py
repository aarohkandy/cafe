"""Final review, batch P, G-1: ArduCopter SITL flying the receipt's sortie (`uas._sitl_receipts`: hover, a 60 m leg east, hold 15 s, return, descent;
no wind), N times, with the code of this checkout. Prints, per trial, the firmware's STATUSTEXT messages that name a glitch or an EKF problem, the
leg-end hold error, the tilt difference between ArduPilot's estimate and the attitude sent, and the touchdown distance from the ship.
Run in the unchanged and the changed checkout: bin/pmx.sh python review/final_2026-12-01/probes/p_g1_sitl.py 3"""
import math
import sys

import numpy as np

from cafe.pm.env.protocol import AnalyticEnv
from cafe.pm.physics import uas

P = uas.load_platform()
n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
wp = np.array([[0.0, 0.0, 10.0], [60.0, 0.0, 10.0]])
for k in range(n):
    try:
        s = uas.fly_sitl(AnalyticEnv(wind=(0.0, 0.0)), uas.steaming(), 0.0, origin=(-165.0, 0.0), plat=P, wp=wp, hold_s=15.0, max_s=240.0)
    except Exception as e:                                                       # noqa: BLE001  report it and go on to the next trial
        print(f"trial {k}: {type(e).__name__}: {e}")
        continue
    tr = s["track"]
    pos = tr["pos_rel"][0]
    near = (np.hypot(pos[:, 0] - 60.0, pos[:, 1]) < 6.0) & (np.abs(pos[:, 2] - 10.0) < 3.0)
    err = float(np.median(np.linalg.norm(pos[near] - wp[1], axis=1))) if near.sum() > 5 else float("inf")
    att = s["sitl"]["attitude"]
    a = att[att[:, 0] > 50.0]
    dtilt = float(np.degrees(np.abs(np.hypot(a[:, 1], a[:, 2]) - np.hypot(a[:, 4], a[:, 5]))).mean()) if len(a) else math.inf
    msgs = s["sitl"]["messages"]
    bad = [m for m in msgs if any(w in m.lower() for w in ("glitch", "compass", "ekf", "variance", "yaw reset", "lane switch"))]
    print(f"trial {k}: t_end {float(s['t_end'][0]):.1f} s, landed {bool(np.asarray(s['landed']).all())}, leg-end hold error {err:.2f} m, "
          f"tilt estimate - sent {dtilt:.3f} deg, touchdown {float(np.hypot(pos[-1, 0], pos[-1, 1])):.2f} m from the ship at height {float(pos[-1, 2]):+.2f} m; "
          f"messages {len(msgs)}, naming a glitch/compass/EKF problem {len(bad)}")
    for m in bad:
        print(f"    {m}")
    print("    all messages: " + " | ".join(msgs))
