"""Final review, batch P, H-1: with the code of this checkout, on the demo's real TAO data (the manifest copy run hr1 recorded) and its WRF:
(1) the 4 m -> 10 m lift the mooring winds get (COARE where the mooring has its air state, neutral log elsewhere), per mooring and pooled,
(2) the specific humidity COARE is given, (3) the fitted wind priors exactly as `pipeline._tao` makes them, (4) the TAO receipts' COARE rows.
Run it in the unchanged and the changed checkout (bin/pmx.sh python review/final_2026-12-01/probes/p_h1_fit.py) and compare."""
import importlib
import pathlib

import numpy as np

from cafe.pm import pipeline
from cafe.pm.env import tao
from cafe.pm.jsonio import load_json

coare = importlib.import_module("cafe.pm.env.coare")
ctx = pipeline.Context("missions/tepex_c_demo.yaml", None, 0, "/app/probe_run_h1")
t0, t1 = ctx.window_s()
man = load_json(pathlib.Path("/data/runs/hr1/ingest/tao_manifest.json"))
moor = tao.load_tao(tao.cache_dir(pipeline.DATA), t0, t1, man=man)

print("== lift 4 m -> 10 m on the mooring samples (speed >= 1 m/s); coare = samples with AIRT, RH and SST within the gap")
allc, alll, allq = [], [], []
for name, m in sorted(moor.items()):
    if "wind" not in m:
        continue
    t, u, v = (np.asarray(m["wind"][k], float) for k in ("t", "u", "v"))
    sp = np.hypot(u, v)
    _, u10, v10 = tao.wind10(m)
    lift = np.hypot(u10, v10) / np.where(sp > 0, sp, np.nan)
    neutral = tao.wind_to_10m(sp, m["wind"]["z"]) / np.where(sp > 0, sp, np.nan)
    has = all(k in m for k in ("airt", "rh", "sst"))
    ok = sp >= 1.0
    if has:
        air = tao._air_at(m, t)
        ok_air = ok & np.isfinite(air["t"]) & np.isfinite(air["rh"]) & np.isfinite(air["sst"])
        p = np.broadcast_to(np.asarray(air["p"], float), t.shape)
        q_bug = coare.qair(air["t"][ok_air] - 273.15, p[ok_air], air["rh"][ok_air])
        q_mb = coare.qair(air["t"][ok_air] - 273.15, p[ok_air] / 100.0, air["rh"][ok_air])
        allc.append(lift[ok_air]); alll.append(neutral[ok_air]); allq.append(q_mb)
        print(f"{name}: z {m['wind']['z']} m, samples >= 1 m/s {int(ok.sum())}, with air state {int(ok_air.sum())}; lift median {np.median(lift[ok_air]):.5f} "
              f"mean {np.mean(lift[ok_air]):.5f}; neutral median {np.median(neutral[ok_air]):.5f}; coare/neutral - 1 median {np.median(lift[ok_air] / neutral[ok_air] - 1):+.5f}; "
              f"qair(p Pa) median {np.median(q_bug):.6f}, qair(p mb) median {np.median(q_mb):.6f}; air T median {np.median(air['t'][ok_air]) - 273.15:.2f} C, "
              f"RH {np.median(air['rh'][ok_air]):.3f}, SST-air {np.median(air['sst'][ok_air] - air['t'][ok_air]):+.2f} K")
    else:
        print(f"{name}: z {m['wind']['z']} m, no air state: neutral lift median {np.median(neutral[ok]):.5f}")
c, n_ = np.concatenate(allc), np.concatenate(alll)
print(f"POOLED coare samples {c.size}: lift median {np.median(c):.5f} mean {np.mean(c):.5f}; neutral median {np.median(n_):.5f}; "
      f"coare/neutral - 1: median {np.median(c / n_ - 1):+.5f}, 10th {np.percentile(c / n_ - 1, 10):+.5f}, 90th {np.percentile(c / n_ - 1, 90):+.5f}; "
      f"q (p in mb) median {np.median(np.concatenate(allq)):.5f}")

print("== the fit, as pipeline._tao makes it")
hours = np.arange(t0, t1 + 1, 3600.0)
wrf = {}
for name, m in moor.items():
    if ctx.env.inside(m["lon"], m["lat"]):
        lo, la = np.full(hours.size, float(m["lon"])), np.full(hours.size, float(m["lat"]))
        wrf[name] = dict(t=hours, wind10=ctx.env.u10(lo, la, hours), sst=ctx.env.sst(lo, la, hours).value)
cmp = tao.compare(wrf, moor)
a = cmp["ALL"]
print(f"compare ALL: n {a['n']} speed_bias {a['speed_bias']:+.5f} speed_rmse {a['speed_rmse']:.5f} dir_bias {a['dir_bias_deg']:+.4f} dir_rmse {a['dir_rmse_deg']:.4f}")
res = pipeline._wind_residuals(wrf, moor)
for j, key in ((0, "speed"), (1, "direction")):
    s = pipeline.fit_wind_error({k: v[:, j] for k, v in res.items()})
    print(f"wind_{key}_bias mean {-s['mean']:+.5f} persistent {s['persistent']:.5f} hi95 {s['persistent_hi95']:.5f}; noise {s['noise']:.5f} tau_h {s['tau_h']:.4f} "
          f"moorings {int(s['moorings'])}")
for name in sorted(k for k in cmp if k != "ALL"):
    print(f"  {name} speed_bias {cmp[name]['speed_bias']:+.5f}")
stored = load_json(pathlib.Path("/data/runs/hr1/ingest/priors_fitted.json"))
print(f"hr1 stored wind_speed_bias mean {stored['wind_speed_bias']['mean']:+.5f} value {stored['wind_speed_bias']['value']:.5f}")

print("== the receipts' COARE rows (6 m/s at 4 m, air = SST = 301.15 K, P 101000 Pa to coare35), both pressures given to qair")
for rh in (0.98, 0.8):
    for pq in (101000.0, 1010.0):
        q = coare.qair(28.0, pq, rh)
        r = coare.coare35(np.array([6.0]), 4.0, 301.15, 4.0, q, 4.0, 101000.0, 301.15, 0.0, 370.0, 0.0, jcool=0)
        print(f"rh {rh} qair p {pq:>8}: q {float(q):.5f} zeta(4 m) {float(r['zeta'][0]):+.4f} L {float(r['L'][0]):+.2f} hlb {float(r['hlb'][0]):.1f} "
              f"lift10/4 {float(coare.profile(r, 10.0)[0] / coare.profile(r, 4.0)[0]):.5f}")
print(f"neutral lift at 6 m/s: {float(tao.wind_to_10m(6.0, 4.0)) / 6.0:.5f}")
u = np.array([3.0, 6.0, 9.0, 12.0])
for pq in (101000.0, 1010.0):
    q = coare.qair(28.0, pq, 0.98)
    res4 = coare.coare35(u, 4.0, 301.15, 4.0, q, 4.0, 101000.0, 301.15, 0.0, 370.0, 0.0, jcool=0)
    print(f"Cdn10 receipt with qair p {pq}: max rel diff {float(np.max(np.abs(tao.cd10n(res4['u10n']) / res4['Cdn10'] - 1))):.5f} (tol 0.05)")
