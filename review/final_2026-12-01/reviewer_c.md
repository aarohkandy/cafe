# Reviewer C: the app's CFD, FEA, geometry and emulator
Read: in full `cafe/cfd.py` (1-809), `cafe/fea.py` (1-653), `cafe/geom.py` (1-284), `cafe/shapes.py` (1-226), `cafe/hangar.py` (1-418), `cafe/emulator.py` (1-404), `cafe/receipts.py` (1-703). Read for the consumers: `cafe/vehicle.py` 160-462 (actuator layouts, `build`, `hull_lift`, `_panels`), `cafe/mission.py` 55-95 (`drag_sigma`), `cafe/pm/vv.py` 154-190 (the GCI helpers), `cafe/static/app.js` 625-669 and 715-735 (the Hangar page and the design form), `cafe/app.py` 10-30, 55-75, 104-131, `cafe/static/index.html` line 205. Skimmed: `README.md` 182, `REVIEW.md` 28, the limitation rows of `docs/CREDIBILITY.md`, `STATUS.md` and `QUESTIONS_FOR_LAB.md` (by grep for residual, convergence, solid). Probes in `/private/tmp/claude-501/-Users-aaroh--claude-spares-spare-clEzYf/381b19ad-4f0f-4ee3-9a28-c65458b89c3c/scratchpad/rev_c/` (laptop Python 3.9 with trimesh 4.12, no shapely or networkx, so the slicer and `fix_normals` could not be run; OpenFOAM, CalculiX, gmsh and Capytaine were not run).

## C-1 The hull-lift GCI that sets the Monte Carlo drag spread assumes a refinement ratio of 2; the same grids' drag GCI uses the cell-count ratio
severity: major.  wrong data to act on: yes
where: cafe/vehicle.py:417 (with cafe/cfd.py:447, 458-461, 479-484; cafe/mission.py:74-79)
what: For a UUV with an incidence study, `hull_lift` computes the GCI of the normal-force coefficient with `gci(KF[ax], coarse)`, i.e. the default `ratio=2.0`. The study's own drag GCIs on the same two grids use `ratio_from_cells` (Celik: `(N_f/N_c)^(1/3)`, which the code itself says is 1.16 to 1.3 for one level of refinement boxes) and the result even stores it as `refinement_ratio`. With p = 2 the denominator is r^2 - 1 = 3 at r = 2 against 0.35 to 0.69 at r = 1.16 to 1.3, so the lift index is 4.3 to 8.7 times too small. `lift_gci` goes into `mission.drag_sigma`, so an untrusted lift study (which should give the estimate's 0.30 spread) is read as a trusted, narrow one.
evidence: read: `gcis.append(gci(KF[ax], k("force_coarse", "moment_coarse")[0][ax]))` (vehicle.py:417); `def gci(fine, coarse, ratio=2.0, p=2.0, fs=3.0)` (cfd.py:447); `r["gci"] = gci(drag_f, drag_c, ratio=rr)` (cfd.py:484); `gcis = [c[3] for c in v.drag.values()] + ([v.limits["lift_gci"]] ...)` (mission.py:74). Probe `gci_probe.py` (copy of `vv.gci_two_grid` and the `drag_sigma` combination), K fine 1.00, coarse 1.20:
```
ratio 2.0: gci 0.200 trusted True drag_sigma 0.224
ratio 1.3: gci 0.870 trusted False drag_sigma 0.300
ratio 1.25: gci 1.067 trusted False drag_sigma 0.300
ratio 1.16: gci 1.736 trusted False drag_sigma 0.300
```
fix: pass `ratio=c.get("refinement_ratio", nan)` in `hull_lift` (a missing ratio then gives NaN, i.e. untrusted). Could break: cached incidence results written before `refinement_ratio` existed become untrusted (spread 0.30), and any test that pins the old lift GCI.

## C-2 The "grid study not converged" warning says the mission uses the estimate's spread when the bad index is in the incidence study, but `drag_sigma` never reads those indices
severity: major.  wrong data to act on: yes
where: cafe/hangar.py:257-265 against cafe/mission.py:71-79 and cafe/vehicle.py:283-311
what: `grid_warning` collects the drag GCIs of `hangar["cfd"]` AND `hangar["cfd_aoa"]` (every incidence direction, "+x", "+y", "x+y5", ...). If only an incidence direction is above 0.3 (realistic: the incidence study meshes the bare hull at an angle, and its third grid is not checked again), the Hangar prints "the mission takes the spread of an estimate instead, and a verdict for this vehicle is not decided by the CFD". But `drag_sigma` reads only the six on-axis GCIs of `hangar["cfd"]` plus `lift_gci` (which C-1 understates), so the mission samples the narrow CFD spread `hypot(0.10, worst)` and the verdict IS decided by the CFD. The sentence is false for that vehicle.
evidence: read: `gcis = [r.get("gci") for c in (hangar.get("cfd"), hangar.get("cfd_aoa")) if c for r in c["dirs"].values()]` (hangar.py:257); `"the mission takes the spread of an estimate instead, and a verdict for this vehicle is not decided by the CFD. "` (hangar.py:264); `gcis = [c[3] for c in v.drag.values()] + ([v.limits["lift_gci"]] if "lift_gci" in v.limits else [])` (mission.py:74), where `v.drag` is filled only from `hangar["cfd"]` (vehicle.py:283-292).
fix: one list for both: have `vehicle.build` put the worst `cfd_aoa` direction GCI into `v.limits` (or into `lift_gci`) and let `grid_warning` and `drag_sigma` read the same set. Could break: vehicles whose incidence study is poor move to the 0.30 spread, which changes their sampled members.

## C-3 The Hangar's "stability (GM)" uses a uniform-solid KG and ignores the design's CoG; the shipped Skiff shows a negative GM where the simulator uses a positive one
severity: major.  wrong data to act on: yes
where: cafe/geom.py:82-83, 136 (shown by cafe/static/app.js:641)
what: `geom.report` calls `hydrostatics(m, mass)` without `kg`, so KG is the centroid of the whole closed hull as a uniform solid (topsides and deck included), which `vehicle.build` itself calls "far higher than any real boat". The simulator uses `kg = -cog[2]` (the spec's CoG, or the waterline estimate) for `v.limits["gm_m"]`. The page prints the report's value as "draft / stability (GM)". For the seeded example Skiff (`geom.SAMPLES["wigley"]`, spec cog z = -0.094, its comment "KG = 0.6 draft (KM 0.124)") the shown GM is negative, i.e. the page tells the user the example boat capsizes, while the dynamics run it with GM about +0.03 m. Any boat with an entered CoG shows a GM that is not the simulated one.
evidence: read: `r.update(hydrostatics(m, mass))` (geom.py:83); `kg = m.center_mass[2] if kg is None else kg` (geom.py:136); `hs = hydrostatics(mesh_flu, mass, kg=-cog[2]); v.limits["gm_m"] = hs.get("gm")` (vehicle.py:357-358); `fact("draft / stability (GM)", ... fmt(g.gm, 3) ...)` (app.js:641). Probe `gm_probe3.py` (copies of `loft`, `normalize`, `sample_wigley`; KB and BM analytic for the Wigley, BM by geom's own self-test formula, because the slicer needs shapely):
```
watertight-ish volume 0.1057; KB 0.0975 BM 0.0343 KM 0.1318
GM shown by the Hangar (KG = solid centroid 0.1765): -0.0446 m
GM the simulator uses (spec KG 0.094):                 +0.0378 m
```
(With geom's own mesh KM of 0.124 the shown value is -0.053 m; the sign does not depend on which KM.)
fix: show `performance`/`v.limits["gm_m"]` (the GM the dynamics use) or pass `kg` from the spec's CoG (and the same waterline estimate `vehicle.build` uses) into `geom.report`. Could break: tests that pin `geometry.gm`.

## C-4 "Built as: Solid part" for a sub or a boat drops every pressure load, so the hull FEA always fails
severity: major.  wrong data to act on: no
where: cafe/fea.py:336-347 with cafe/hangar.py:173, 205
what: The design form offers "Solid part" for every kind (index.html:205; `SPEC_CHOICES` allows it). For a UUV, `fea_cases` then calls `fea.solve(..., "solid", pressure=...)`; for a USV the slamming case passes `structure` ("solid"). `_solve` applies `pressure` only inside `if structure == "shell"`, so the solid hull is solved with no load at all (no CLOAD, no DLOAD, no d'Alembert loads since F_total = 0). The static stress is zero, so `REF_DEPTH * yield / r["vm_p99"]` (hangar.py:175) or `yield / r["vm_p99"]` (hangar.py:206) divides by 0.0, or the unloaded *BUCKLE step fails first; either way the case raises and the Hangar says "structure NOT checked: FEA failed (...); no depth limit applied". The warning is true, but the cause (a load silently dropped) is never said and the option can never work for these kinds. The docstring's "(shells only)" is the only record.
evidence: read: `if structure == "shell": cen, nrm, area = ...; if pressure is not None: p = pressure(cen, nrm) ...` and `else: vol_struct = abs(...)` with no pressure branch (fea.py:336-347); `r = run("depth", hull, "shell" if structure == "shell" else "solid", pressure=lambda c, n: ...` (hangar.py:173); `r = run("slamming", hull, structure, pressure=press, ...)` (hangar.py:205); `<option value="solid">Solid part</option>` (index.html:205). ccx was not run, so whether the ZeroDivisionError or the buckling error comes first is not shown.
fix: in `fea.solve`, raise a ValueError when `pressure` is given for a solid (before gmsh), and have `fea_cases` use "shell" for pressure cases (or refuse `structure=solid` for uuv/usv in `app.py`). Could break: nothing that works today.

## C-5 The app's CFD never checks iterative convergence or the mesh check: an unconverged or bad-mesh solve is stored and used as the drag table
severity: major.  wrong data to act on: yes
where: cafe/cfd.py:198-201, 416-423, 727-734 (consumers: cafe/vehicle.py:283-294, 341-350)
what: `simpleFoam` runs to `iters` (1500) with `residualControl`; `interFoam` to 3000 with no criterion. Whether residual control was met (the run stopped early) or the cap was hit, and whether `checkMesh` reported failed checks, is recorded (`iters`, `force_std`, `resistance_std`, `mesh.failed_checks`) and read by no code: grep finds no consumer of `iters`, `failed_checks`, `force_std` or `resistance_std` outside `cafe/cfd.py`. The tail mean of the last 20 % of a still-drifting force history becomes the drag, the resistance curve and the GCI input, labelled "cfd" in the sources. The only guard is the GCI, which compares two grids that may both be unconverged. The pre-mission side has drift and scatter checks (CREDIBILITY line 116, PHYSICS 1008); the app has none, and no limitation row says so.
evidence: read: `res = dict(force=tot.tolist(), force_std=std.tolist(), ..., iters=int(f["force"]["it"][-1]), ...)` (cfd.py:419-423); `return dict(cells=cells, failed_checks=...)` (cfd.py:201); `grep -n "iters\|failed_checks\|force_std\|resistance_std" cafe/*.py cafe/static/app.js` outside cfd.py: no hits.
fix: in `external`/`free_surface`, mark a direction or speed `converged=False` when `iters` reaches the cap (simpleFoam) or the tail drift/scatter exceeds a stated limit, and when `failed_checks > 0`; have `vv.gci_value` (or `drag_sigma` and `grid_warning`) treat such a direction as no index. Could break: cached results (no flag) need a default; choose "not converged" to fail closed.

## C-6 The quad arm case clamps the arm at the centre of the body, not at the body's edge: its stress is about 1.5 times too high
severity: major.  wrong data to act on: yes (conservative)
where: cafe/hangar.py:222-230 with cafe/shapes.py:166-170
what: The arm part runs from the body centre (origin) to the motor (`tc.cylinder(height=r)` translated by `u*r/2`). `_ends` gives r0 at the origin, and the clamp holds only the first 2 % of the arm from there, so the whole arm, including the length inside the body box, is a cantilever. On the default quad (wheelbase 0.45, body 0.15: box 0.15 x 0.1125 x 0.06) the arm leaves the box at 0.0795 m from the centre, so the free length is 0.1455 m but the model's is 0.2205 m: the root moment, and the bending stress the case reports, are 1.52 times the real one, and the safety factor shown for "Arm at full thrust ... clamped at the body" is 1/1.52 of what the stated model gives. A user resizing arms to this number over-builds them.
evidence: read: `root = lambda nd: (nd - r0) @ axis <= 0.02 * np.linalg.norm(r1 - r0)` (hangar.py:226); `arm = tc.cylinder(radius=arm_d / 2, height=r, sections=20); ...; arm.apply_translation(u * r / 2)` (shapes.py:168-170); the exit distance is arithmetic: 0.1125/2 / sin 45 deg = 0.0795 m, (0.225 - 0.0045) / (0.225 - 0.0795) = 1.52.
fix: clamp where the arm leaves the body (`fixed` = nodes inside the `body` part's bounds, which `quad_parts` already returns as `parts["body"]`). Could break: uploaded designs with an `arm` part but no `body` part need the old rule as a fallback.

## C-7 `python -m cafe.cfd incidence` defaults to 1.5 m/s in sea water while its comment and the receipt say 6.5 kn in the tank's fresh water
severity: minor.  wrong data to act on: no
where: cafe/cfd.py:790-792, cafe/receipts.py:462
what: The comment says "model-scale tow speed (Roddy 1990 drift tests at 6.5 kn), fresh-water viscosity of the tank", but without a fourth argument the speed is 1.5 m/s (not 3.344), and the fluid is `FLUIDS["water"]` (nu 1.19e-6, rho 1025: sea water at about 15 C), not fresh water. The receipt row is labelled "SUBOFF resistance at 6.5 kn (C_T x1e3, finest grid)" whatever speed the stored file was run at. README 182 passes 3.344, so the documented run is at 6.5 kn, but at Re 1.22e7 (sea-water nu), not the tank's.
evidence: read: `speed = float(argv[3]) if len(argv) > 3 else 1.5` and `characterize_incidence(stl, work / sample, "water", speed, ...)` (cfd.py:791-792); `FLUIDS = {"water": dict(rho=1025.0, nu=1.19e-6), ...}` (cfd.py:18).
fix: default the speed to 6.5 * 0.514444 and correct the comment to "sea-water viscosity"; or print the run's speed and Re in the receipt label. Could break: nothing stored.

## C-8 `projected_area` counts grid points, not cells, so every area is biased high by (n+1)/n per axis (up to 3 %)
severity: minor.  wrong data to act on: no
where: cafe/geom.py:87-103
what: The grid holds points at `lo + i*h` including both edges, and the area is `count * h^2`, so an exact rectangle of a x b reads (a/h + 1)(b/h + 1) h^2. The docstring says "exact enough"; the bias is +0.5 % on a square and +2.8 % on a 10:1 silhouette. It feeds `frontal_area`, `side_area`, `top_area` in the report and the USV windage (`vehicle._proj`).
evidence: probe `proj_probe.py` (copy of the function on trimesh boxes):
```
[1.0, 0.1, 0.1] axis 1 got 0.10278 exact 0.10000  err +2.78%
[2.5, 0.7, 0.45] axis 1 got 1.14363 exact 1.12500  err +1.66%
[1.0, 1.0, 1.0] axis 0 got 1.00503 exact 1.00000  err +0.50%
```
fix: test the cell centres `(i + 0.5) * h + lo`. Could break: the REMUS frontal-area receipt (3 % tolerance) moves by about -0.5 %.

## Suspicions, not shown
- A NaN force from a diverged `interFoam`/`simpleFoam` that exits 0 would be stored; `vehicle.build` then raises "resistance is not a finite number" inside the FEA `try` (so the warning blames the FEA, hangar.py:351, 365) and again at hangar.py:378 outside any `try`, failing the whole design instead of falling back to estimates. Not shown that OpenFOAM can exit 0 with NaN forces.
- The USV slamming case is a free body whose net slamming force is balanced by the inertia of the skin alone (no `density=` override, unlike the lifting case), so the balancing d'Alembert load (thousands of m/s^2 on a light skin) sits on the topsides and deck. Whether that changes `vm_p99` materially was not run.
- The wing cases mesh at `h = 1.5 x` the wing thickness (about one quadratic tet through the thickness); the receipt that validates the slab cantilever uses `h` = 0.4 x the thickness. Not run.
- In clamped solves `reaction` subtracts only point loads at the clamp nodes, not the GRAV load on them (fea.py:433-434). The reaction is not shown on the page.
- `symmetric_y` samples the hull at random with no seed, so a hull near the threshold can get a half or full free-surface domain from run to run (and the cache then fixes whichever came first).
- The emulator's result names the ArduPilot binary as the firmware even for a drone flown by `"external": true` firmware (emulator.py:380); `app.py` never sets `external`, so it is reachable only from a hand-written `emulation.json`.

## What I did not review
- The OpenFOAM dictionaries beyond their numbers (snappy, layer and LTS settings, boundary-condition choices), Capytaine's API semantics and the CalculiX `.dat`/`.frd` formats: none could be run here; `_frd`, `_frd_modes`, `_buckling_factors` and the eigenvalue regex were read against their comments only.
- `lobe_count`, `_follower_buckling` and `_mean_rigid_equations` beyond the algebra (checked: the d'Alembert loads cancel the applied force and moment about the centre of mass; the six dependent (node, dof) pairs are distinct).
- `cafe/pm` (scopes F to H), the dynamics in `cafe/dyn.py` that consume the drag table, and the emulator's MAVLink timing against a real SITL.
