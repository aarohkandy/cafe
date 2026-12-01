"""Batch H's numbers, on whichever code tree it runs in (the unchanged one and the changed one print the same lines).

python review/final_2026-12-01/probes/h_measure.py [designs|areas|spheroid|boats|cfd|ratios] ...  (no argument: all of them)
designs: per stored design in /work/designs, the drag spread, the lift and incidence grid indices, the grid warning, the GM shown and the GM simulated.
areas: projected areas of the built-in samples, the stored meshes and exact boxes. spheroid: B-4's three drag numbers. boats: B-5's straight run and turn.
cfd: C-5, per direction of every stored CFD result, iterations, force scatter over force, failed mesh checks.
"""
import inspect
import json
import pathlib
import sys

import numpy as np
import trimesh

from cafe import dyn, geom, hangar, mission, vehicle
from cafe.receipts import CALM, _still

W = pathlib.Path("/work/designs")
WHAT = sys.argv[1:] or ["designs", "areas", "spheroid", "boats", "cfd", "ratios"]


def designs():
    for d in sorted(W.iterdir()):
        spec = json.loads((d / "spec.json").read_text())
        res = json.loads((d / "result.json").read_text())
        kind, h = spec["kind"], res.get("hangar", {})
        m = trimesh.load(d / "mesh.stl", force="mesh")
        v = hangar.load_vehicle(d)
        v0 = vehicle.build(kind, m, spec)
        kw = {"kg": -v0.cog[2]} if "kg" in inspect.signature(geom.report).parameters else {}
        rep = geom.report(m, kind, spec["mass"], **kw)
        aoa = h.get("cfd_aoa") or {}
        print("DESIGN", json.dumps(dict(
            design=d.name, kind=kind, layout=spec.get("layout"), drag_sigma=round(mission.drag_sigma(v), 4),
            lift_gci=v.limits.get("lift_gci"), aoa_gci=v.limits.get("aoa_gci"), aoa_refinement_ratio=aoa.get("refinement_ratio"),
            aoa_dir_gci={k: r.get("gci") for k, r in aoa.get("dirs", {}).items()}, cfd_dir_gci={k: r.get("gci") for k, r in (h.get("cfd") or {}).get("dirs", {}).items()},
            warns=hangar.grid_warning(h) is not None, warning=(hangar.grid_warning(h) or "")[:90], gm_shown_stored=res.get("geometry", {}).get("gm"), gm_shown_now=rep.get("gm"), gm_simulated=v.limits.get("gm_m"),
            frontal=rep["frontal_area"], side=rep["side_area"], top=rep["top_area"],
            acts={a.name: np.round(a.pos + v.cog, 4).tolist() for a in v.actuators if kind == "usv"}), default=float))


def areas():
    for name, s in geom.SAMPLES.items():
        m = s["make"]()
        print("AREA", name, [round(geom.projected_area(m, ax), 6) for ax in range(3)])
    for ext in ([1.0, 0.1, 0.1], [2.5, 0.7, 0.45], [1.0, 1.0, 1.0]):
        b = trimesh.creation.box(ext)
        got = [geom.projected_area(b, ax) for ax in range(3)]
        exact = [np.prod([ext[i] for i in range(3) if i != ax]) for ax in range(3)]
        print("BOX", ext, [f"{g:.5f} vs {e:.5f} ({100 * (g / e - 1):+.2f} %)" for g, e in zip(got, exact)])
    t = geom.sample_torpedo()
    print("RECEIPT REMUS frontal area", geom.projected_area(t, 0), "vs 0.0285, error", f"{100 * (geom.projected_area(t, 0) / 0.0285 - 1):+.2f} %, tol 3 %")


def spheroid():
    """Prolate spheroids of D 0.19 m (L 1.6 m is the lead's), through `vehicle.build`'s own estimate path (1.5 m/s, sea water)."""
    for L in (0.57, 0.76, 1.14, 1.6, 2.4, 3.2, 4.0):
        one(L, 0.19)


def one(L, D):
    m = trimesh.creation.icosphere(subdivisions=5)
    m.apply_scale([L / 2, D / 2, D / 2])
    m = geom.normalize(m, "uuv")
    v = vehicle.build("uuv", m, dict(mass=1.0, power_w=100.0))
    mf = m.copy()
    mf.apply_transform(np.block([[vehicle.FLU2FRD, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    Fp, _ = vehicle.newtonian_drag(mf.triangles_center, mf.face_normals, mf.area_faces, np.array([1.0, 0, 0]))
    A, S = np.pi * D ** 2 / 4, mf.area
    Re = 1.5 * L / vehicle.NU["water"]
    cf = 0.075 / (np.log10(Re) - 2) ** 2
    cd_code = -v.drag["+x"][0][0] / A
    cd_full = (-Fp[0] + cf * S) / A
    hoerner = cf * (1 + 1.5 * (D / L) ** 1.5 + 7 * (D / L) ** 3) * S / A
    print("SPHEROID", f"L/D {L / D:.1f}: S {S:.4f} m2, A {A:.5f} m2, Re {Re:.3g}, Cf {cf:.5f}, pressure Cd {-Fp[0] / A:.4f}, friction Cd (full) {cf * S / A:.4f}")
    print("SPHEROID", f"L/D {L / D:.1f}: Cd as coded {cd_code:.4f}; Hoerner {hoerner:.4f}; without the 0.5 {cd_full:.4f}; coded/Hoerner {cd_code / hoerner:.3f}")


def boats():
    """Straight run (both props 0.8) and a turn (port 1.0, starboard 0.3), 60 s each from rest in flat water, the mission's 0.02 s step."""
    for name in ("sample-tern", "sample-wigley"):
        d = W / name
        spec = json.loads((d / "spec.json").read_text())
        v = hangar.load_vehicle(d)
        m = trimesh.load(d / "mesh.stl", force="mesh")
        draft = geom.hydrostatics(m, spec["mass"])["draft"]
        kg = -v.cog[2]
        props = [i for i, a in enumerate(v.actuators) if a.kind == "prop"]
        print("BOAT", name, "gm_m", round(v.limits["gm_m"], 4), "draft", round(draft, 4), "kg", round(kg, 4),
              {a.name: np.round(a.pos, 4).tolist() for a in v.actuators})
        for label, c in (("straight", (0.8, 0.8)), ("turn", (1.0, 0.3))):
            D = dyn.Dynamics(v, 1)
            st = dyn.State(1, len(v.actuators), p=[0, 0, draft - kg])
            cmd = np.zeros((1, len(v.actuators)))
            cmd[0, props] = c
            rows = []
            for k in range(3000):
                D.step(st, cmd, _still(1), 0.02, CALM)
                if k >= 2000:
                    e = np.degrees(dyn.quat_to_euler(st.q)[0])
                    rows.append([e[0], e[1], np.linalg.norm(st.v[0]), st.p[0, 2]])
            r = np.array(rows)
            print("BOAT", name, label, f"last 20 s: roll mean {r[:, 0].mean():+.3f} deg (max |{np.abs(r[:, 0]).max():.3f}|), pitch mean {r[:, 1].mean():+.3f} deg, "
                  f"speed {r[:, 2].mean():.3f} m/s, CoG depth {r[:, 3].mean():.4f} m, alive {bool(st.alive[0])}")


def cfd():
    for d in sorted(W.iterdir()):
        res = json.loads((d / "result.json").read_text())
        for key, c in (res.get("hangar") or {}).items():
            if key not in ("cfd", "cfd_aoa", "fs") or not c:
                continue
            print("CFDTOP", d.name, key, json.dumps({k: x for k, x in c.items() if k not in ("dirs", "speeds")}, default=float)[:600])
            items = c.get("dirs") or c.get("speeds") or {}
            for k, r in items.items():
                f = np.asarray(r.get("force") or [np.nan] * 3, float)
                fs = np.asarray(r.get("force_std") or [np.nan] * 3, float)
                big = int(np.nanargmax(np.abs(f))) if np.isfinite(f).any() else 0
                ms = c.get("mesh") if isinstance(c.get("mesh"), dict) else {"overwritten by hangar.run": c.get("mesh")}
                print("CFD", d.name, key, k, json.dumps(dict(
                    iters=r.get("iters"), grids=c.get("grids"), cells=ms.get("cells"), failed_checks=ms.get("failed_checks", ms),
                    force_std_over_force=float(fs[big] / abs(f[big])) if abs(f[big]) > 0 else None,
                    cap=3000 if key == "fs" else 1500,
                    resistance_std_over_resistance=r["resistance_std"] / abs(r["resistance"]) if r.get("resistance") and r.get("resistance_std") is not None else None,
                    keys=sorted(r)), default=float))



def ratios():
    """The stored studies have no `refinement_ratio`: which ratio made their stored `gci` (3 |eps| / (r^2 - 1), solved for r), and what the index is at the
    cell-count ratio (Celik) the code has used since 2026-10-28, where both cell counts are stored (the incidence study's fine count is not: `hangar.run`
    overwrites its `mesh`)."""
    from cafe.cfd import dvec, ratio_from_cells
    for d in sorted(W.iterdir()):
        h = json.loads((d / "result.json").read_text()).get("hangar", {})
        for key in ("cfd", "cfd_aoa"):
            c = h.get(key)
            if not c:
                continue
            ms = c.get("mesh") if isinstance(c.get("mesh"), dict) else None
            rr = ratio_from_cells(ms["cells"], c["coarse_cells"]) if ms else None
            out = {}
            for k, r in c["dirs"].items():
                df, dc = -np.dot(r["force"], dvec(k)), r["drag_coarse"]
                eps = abs((dc - df) / df)
                out[k] = (round(float(np.sqrt(3 * eps / r["gci"] + 1)), 4), round(r["gci"], 4), round(3 * eps / (rr ** 2 - 1), 4) if rr else None)
            print("RATIO", d.name, key, "cells ratio", rr, "dir: (implied ratio, stored gci, gci at the cells ratio)", json.dumps(out))
        fs = h.get("fs")
        if fs:
            rr = ratio_from_cells(fs["mesh"]["cells"], fs["coarse_cells"])
            print("RATIO", d.name, "fs cells ratio", rr, json.dumps({k: (round(r["gci"], 4), round(r["gci"] * 3 / (rr ** 2 - 1), 4)) for k, r in fs["speeds"].items()}),
                  "(stored gci, the same |eps| at the cells ratio, if it was made at 2)")


for w in WHAT:
    globals()[w]()
