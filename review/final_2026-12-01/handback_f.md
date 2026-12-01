# Hand-back, batch F (fin-f): the structure checks

Files changed: `cafe/fea.py` (`solve`), `cafe/hangar.py` (`fea_cases` only), `tests/test_final_f.py`, probe `review/final_2026-12-01/probes/f_arm.py`. `cafe/shapes.py` was not needed.

## C-4: done (with one change for the lead outside my files)
- `fea.solve` raises `ValueError("a pressure load needs a shell: ... a solid part is not checked against pressure")` for any pressure on a non-shell, before gmsh (the check sits beside the thickness check). Its docstring says so.
- `hangar.fea_cases`: for `uuv` and `usv` with `structure == "solid"` it raises at once: "a solid part is not checked against pressure, so the depth limit and the slamming check are not applied: build the hull as a hollow shell to check it". Nothing is solved (the wing cases of a glider are lost with it: the depth case's result is the key the caller reads, `res["fea"]["crush_depth"]`, so a partial summary would make the caller fail on a missing key).
- NOT in my files: the caller (`hangar.py` line ~365, the `except` of the job) wraps every error as "structure NOT checked: FEA failed (ValueError: <message>); no depth limit applied". The sentence is true and now names the cause, but it still starts with "FEA failed". To drop that, the builder of the rest of the file can special-case it, e.g. `msg = f"structure NOT checked: {e}" if isinstance(e, ValueError) and "not checked against pressure" in str(e) else <the old text>`. I did not touch it.
- Tests (`tests/test_final_f.py`), each seen failing on the unchanged code (`../cafe-fin-f-base`, `pm_finf_b`):
  - `test_c4_fea_solve_refuses_a_pressure_load_on_a_solid_before_meshing`: before, "Failed: the solid was meshed".
  - `test_c4_a_solid_sub_or_boat_says_it_is_not_checked_against_pressure[uuv]` and `[usv]`: before, "Failed: a solid hull was solved" (the hull was solved with the load dropped; the reviewer's ZeroDivisionError was not run, ccx was not asked to solve an unloaded hull here).
- Could break: any caller passing pressure with a solid: grep of `cafe/` and `tests/` finds only `hangar.py` (both cases above) and the receipts, which pass `"shell"`. The form still offers "Solid part" for a sub or a boat (the form's builder is not removing it): such a design now gets the warning on every run and no hull check.

## C-6: done, measured both ways on the worker (orca, proot, real CalculiX)
Default quad from `shapes.build("quad", shapes.defaults("quad"))` (wheelbase 0.45, arm 0.016, body 0.15), the sample "Gnat" spec (cfrp, 3 mm wall), arm case 15.117 N at the motor; probe `probes/f_arm.py` (it solves the old rule too in one run; the unchanged checkout gives the old numbers through `fea_cases`, so the two agree):

| | arm stress p99 | safety factor | tip deflection | clamp reaction |
|---|---|---|---|---|
| before (first 2 % from the centre) | 8.278 MPa | 54.36 | 0.4125 mm | 15.117 N |
| after (nodes inside the body box) | 5.133 MPa | 87.67 | 0.1139 mm | 15.1175 N |

Stress falls to 0.620 of before (1.61 times too high before; the reviewer's arithmetic said 1.52, the mesh's p99 says 1.61); the deflection to 0.276 (the free length cubed: (0.1455/0.2205)^3 = 0.287). The reaction equals the thrust both ways. The sizing consequence: an arm sized to this case's safety factor was over-built (by this case; the frame case is separate).
- Rule: if a `body` part exists and at least one arm vertex lies in its bounds, `fixed` is every node inside the body box; otherwise (no body part, or a body that does not touch the arm: an uploaded design) the old 2 % rule. The arm's own start ring is inside the box on every quad `shapes` builds (wheelbase must exceed 1.5 body).
- Tests: `test_c6_the_arm_is_clamped_where_it_leaves_the_body` (before: the node half way to the exit is not clamped), `test_c6_the_arm_stress_and_deflection_fall_by_the_length_that_is_no_longer_free` (real ccx; before: stress ratio 1.0, "assert (8.28e6 / 8.28e6) < 0.75"), and two that pass before and after and pin the fallbacks (`..._no_body_part_...`, `..._does_not_touch_the_arm_...`).
- Could break: the stored sample designs' results (a new quad run gives the new numbers; stored `result.json` of the quad keeps the old stress), and any document quoting the quad's arm safety factor. I grepped `cafe/static/app.js`: it only prints the case rows.

## What ran
On `pm_finf` (changed) and `pm_finf_b` (unchanged): `tests/test_final_f.py` 7 passed after, 5 failed before (the 2 fallback pins pass before, as intended). Also green (exit 0, no FAILED lines): `tests/test_wo_fea.py`, `tests/test_receipts.py`, `tests/test_round15_a.py`, `tests/test_round18_f.py`, and from `tests/test_stage3.py` the two hangar `fea_cases` tests (`test_r15_m14_...`, `test_r14_m31_...`). `ruff check cafe/fea.py tests/test_final_f.py`: clean (`hangar.py` is not in ruff's include list).

## For DECISIONS.md and CHANGELOG.md
- DECISIONS: "A pressure load on a solid part is refused by `fea.solve` (it was dropped, so the stress read 0); the Hangar's hull checks of a solid sub or boat say the part is not checked against pressure and apply no depth limit." And: "The quad arm case is clamped where the arm leaves the body part (every node inside the body's bounds), the old 2 % from the centre only when there is no body part or it does not touch the arm; on the default quad the arm stress is 5.13 MPa (was 8.28) and the safety factor 87.7 (was 54.4)."
- CHANGELOG: same two lines.

## Not verified
- The full suite and `mypy` (not touched `cafe/pm`); `test_stage3.py` and the other 15 test files that mention `hangar` or `fea` were not run whole, only the ones named above.
- The unloaded-solid ZeroDivisionError the reviewer predicted (the unchanged code was only shown to mesh and solve the hull).
- The arm number is for the default quad and the Gnat's material and wall; other quads (arm diameter, body size) move by their own free length.
