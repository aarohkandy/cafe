# Reviewer F: the pre-mission simulator's code since the last full review round (`git diff 8ecf0e7 8d137f7 -- cafe/pm config`)

Read: the whole diff of `cafe/pm/budget.py`, `pipeline.py`, `report.py`, `credibility.py`, `__main__.py`, `env/surface.py`, `stage3/pipeline_windows.py`, `config/assumptions.yaml`; `cafe/pm/stage3/rans.py` in full (1-203); `pipeline.py` `s_windows`, `s_refit`, `s_stage1b`, start of `s_emulator` (1340-1600); `stage3/refit.py` `refit`, `_sigma`, `_multiplier`; `physics/usv.py` 190-345 (`cf_ittc57`, `hull_resistance`, `_forces`, `_solve`); `stage1.py` `refit_drag` and how `drag` reaches the glider and USV (186-222, 508-560); `pipeline_windows.py` 200-320 (`_coef`, `glider_case`, `_keel_drag`, `usv_case`); `report.py` `_hull_warning`, `_fix`, `_stage3`, `_window_html`, `_stage3_html`, `_contribution*`; `budget.emulator_plan`; `env/environment.py` 96-160; `platforms/saildrone_explorer.yaml`; DECISIONS 1090-1113; `review/workorder/fin1.md`, `hr1.md`, `usv_rans.md`; `docs/PHYSICS.md` 1014-1015, `docs/CREDIBILITY.md` L15, `docs/RUNBOOK.md` 158.
Skimmed: `__main__._whatif`, `credibility.Facts`, `freesurface` gate helpers, `ladder_verdict.md`.
Not reached: `whatif.py` beyond `vehicle_rows`/`run_variant` signatures, the FEA child (`_fea`, `fea_window`), `cafe/cfd.py` internals, the tests of this diff.

## Numbers traced (computed, applied, printed, recorded): all agree

Each was recomputed by probe (`scratchpad/rev_f/resid.py` and hand arithmetic of the code's formulas with the yaml's values):

| Number | Computed | Applied | Printed | Record | Result |
|---|---|---|---|---|---|
| USV hull ratio cd / cd_hangar 0.8626 | `rans.row_fields` (whole-ellipsoid drag over solver rho, frontal 0.848 m2) / `usv_case` hull_rans `cd_h` (ITTC-57 at solver Re 3.22e6 x 1.2 x 17.03 m2 / 0.848) | `s_refit` via `refit.refit` (one window: mean = ratio) | refit reason "cd / cd_hangar 0.863" | 1108, hr1 | probe: cd_hangar = 0.0889, matches 0.088909 |
| drag share s 0.2296 | `usv_case`: r_plat (6.5 m2, Re_w, heel factor) / `_forces(...)['d']` at leeway 7.86, heel 4.21, Yr 0 | `_scope_to_share` | reason "23 %" and "1 + 0.230 x (0.863 - 1)" | 1109, hr1 | hand sum of `_forces` terms: hull 4.84 + keel 3.71 + keel induced 5.01 + rudder 0.41 + appendage 7.12 = 21.1 N, s = 0.2295 |
| multiplier 0.96846, sigma 0.02504 | `_scope_to_share` after pooling | `stage1.refit_drag` lognormal; USV `vpp_bias` x drag^-0.5 | report `_stage3_html` mean, sigma, change | 1109, hr1, STATUS | probe 0.968463; 0.02504 / 0.22961 = 0.1091 (unscaled), between 0.10 x 0.86265 |
| residuary share 0.00095, bound 1.04 m/s | `usv_case` | `_rans_submit` gate 0.01 | refusal sentence | assumptions.yaml, 1108 | probe: 0.000953 at 0.59, bound 1.037 m/s (Fr 0.1299); 0.19 % at 0.70 |
| glider multipliers 1.233 / 1.245 / 1.237 | `refit.refit` on body_rans | `speed_scale` x drag^-0.5 | page | 1105, fin1, hr1 | 0.3718/0.3014, 0.3536/0.2840, 0.3729/0.3014 agree |
| FEA utilisation 2.873 at 950 m, 0.764 at 500 m | `_sea_pressure_fea` at min(dive, rating) | not applied to any verdict (1101) | `_notes_html` line | 1101, fin1, hr1 | 950 / 330.62 (stored collapse depth, `config/fea_hull_mesh_study.json`) = 2.873 |
| plan holds 1,282.2 / 2,737.5 / 4,019.7 s; 295 s; 6,505 s | `budget.plan`, `rans_plan` | `_fea_submit`, `_rans_gate`, `_fs_gate` on the kept share | plan notes, gate sentences | 1100, 1110, hr1 | 2 x 641.1; 2 x 867 x 1.25 + 456 x 1.25; 10,800 - 4,019.7 = 6,780.3 < 7,075; old order kept 10,524.7, new 4,019.7 |
| emulator share on reach budgets | `emulator_share_s` | `s_emulator` | ledger note, report design line | 1106 | the four planned stage seconds sum to 0.95 B as stated |

The runtime share for the free-surface gate is the kept stage-3 share, so a USV case refused by the residuary gate frees 570 s that no free-surface case can use: as 1108 says.

## F-1 The contribution table on the first screen says "FEA yes" and "Emulator yes" with no caption, while neither fed the verdict
severity: minor.  wrong data to act on: yes
where: cafe/pm/report.py:940-946 (`_contribution_html`), :913-926 (`_contribution`), :2250
what: the table is printed straight after the Verdicts table with the headers "Vehicle or link | CFD | FEA | Emulator" and no title or sentence saying what "yes" means. For FEA, "yes" means only that a hull FEA ran (`fea.run`), and DECISIONS 1101 says the verdict is never capped by it: in fin1 and hr1 glider_eq reads "FEA yes" next to MARGINAL while that FEA says the hull fails (utilisation 2.873). For Emulator, "yes" means a fix candidate was EMULATED, including one whose band was not shown (`shown` False) or was marked invalid. The function's own docstring calls it "Which of CFD, FEA and the emulator contributed". A reader of the first screen takes "FEA yes" beside a verdict to mean the verdict used, or passed, the FEA. DECISIONS 1102 defines the cells, but the page does not.
evidence: read: `rows = "".join(f"<tr><td>{html.escape(i)}" + "".join(f"<td>{'yes' if r[k] else 'no'}" for k in ("cfd", "fea", "emulator")) ...` and `return (f"<div class=scroll><table><tr><th>Vehicle or link<th>CFD<th>FEA<th>Emulator</tr>{rows}</table></div>" + ...statements)`; the only statements are CONTRIB_ELLIPSOID, CONTRIB_USV, CONTRIB_UAS. fin1.md table: "glider_eq | yes | yes | no".
fix: add one fixed sentence above the table: "CFD: the refit used the vehicle's CFD in stage 1b. FEA: a hull FEA ran; it does not change the verdict. Emulator: it answered a fix candidate." That could break the HTML-matches-JSON check only if the sentence carried a number, and it carries none.

## F-2 The UAS base row of the training table is rebuilt from one batch even when no 3-D wind exists
severity: minor.  wrong data to act on: yes
where: cafe/pm/pipeline.py:1604-1608
what: DECISIONS 1098 says the base row is made again "when the environment has the 3-D wind". The code checks `hasattr(ctx.env, "use_3d")`, and every `GriddedEnv` sets `use_3d = True` in `__init__` (environment.py:102), whether or not `orca/wrf3d.zarr` exists (`self.w3` stays None without it, :150-152). So in every run with a UAS, the base row built from all n Stage-1b members (512 at overnight) is replaced by a row from `range(batch)` (16 to 32 members). On a cache without the 3-D wind, nothing needed to be made comparable, yet the emulator gets a base row that is 16 to 32 times noisier, and a batch of wall time is spent outside every share.
evidence: read: `if hasattr(ctx.env, "use_3d"):  # a UAS base row of res flew in the 3-D wind ...` / `base_members = list(range(ctx.plan["batch"]))`; environment.py:102 `self.use_3d = True`; :150-152 `self.w3 ... = None; p3 = cache / "orca" / "wrf3d.zarr"; if p3.exists(): ...`; whatif.py:388 `n_members=int(len(stage1.failed(r)))`.
fix: test `getattr(ctx.env, "w3", None) is not None and ctx.env.use_3d`, or ask whether stage 1 used the 3-D wind at all (`wind3d_points > 0`). A wrapped env (PerturbedEnv) must forward the attribute, so check how `ctx.env` is wrapped first.

## F-3 docs/PHYSICS.md still says the `hull` and `hull_fs` windows are refitted
severity: minor.  wrong data to act on: no
where: docs/PHYSICS.md:1014
what: the USV-window paragraph says the `hull` window's reference makes "the multiplier ... per unit of that surface (M-10)" and that "the wave-making resistance that is refitted is for 2.7 times the displacement". Since DECISIONS 1110, neither part sets the multiplier (`s_refit` candidates are `hull_rans`, `body`, `body_rans`; both get `BOX_KEEL`). The next paragraph, :1015, says the opposite, so the document contradicts itself.
evidence: read (both lines quoted in the grep above); pipeline.py `main = next((p for p in ("hull_rans", "body", "body_rans") ...`, `why = {"hull": BOX_KEEL, "hull_fs": BOX_KEEL, ...}`.
fix: in :1014, say that these parts are reported and do not set the multiplier (DECISIONS 1110). This is a document change only.

## F-4 DECISIONS 1097: "an old ledger with a relative path reruns" is false when the run is resumed from the same directory
severity: minor.  wrong data to act on: no
where: DECISIONS.md row 1097; cafe/pm/pipeline.py:101-104 `_other_table`
what: `_other_table` compares `pathlib.Path(i["source"]).resolve()` with `ctx.table.resolve()`. A relative source from an old ledger resolves against the current working directory, so a resume from the same directory with the same option reuses the stage. That behaviour is correct (it is the same file); the record's claim is the wrong part.
evidence: probe: `old_source='data/emulator/train.parquet'; table=Path('data/emulator/train.parquet'); print('rerun' if Path(old_source).resolve()!=table.resolve() else 'reuse')` printed `reuse`.
fix: amend the row: an old relative path is resolved against the current directory, so it reruns only if the cwd or the option differs.

## F-5 hr1.md: "These are the numbers of the stand-alone case hr_real1 ... to four figures" is false for some of the table
severity: minor.  wrong data to act on: no
where: review/workorder/hr1.md, the hull-case table and the sentence under it
what: the hr1 table gives 245 iterations, scatter 2.1e-5, and 1,888,790 / 286,535 cells. DECISIONS 1108 gives hr_real1's figures as 251 iterations, scatter 1.71e-5, and 1,888,769 / 286,507 cells. cd, ratio, share, multiplier and sigma do agree to four figures; the iterations and the scatter do not.
evidence: read: hr1.md "245 iterations of the 600 cap", "iterative scatter 2.1e-5"; DECISIONS 1108 "251 iterations", "scatter 1.71e-5".
fix: limit the sentence to the coefficients ("cd, ratio, share, multiplier and sigma agree with hr_real1 to four figures; the iteration count and scatter differ, as two runs of the solver do").

## Suspicions, not shown

- `budget.emulator_plan` sets `trains` from the best case (`max(refit, no_refit)`). Since 1106 the note drops "will not train" whenever `trains`, so on a run where the refit fires (now every CPU 4h or overnight run with a glider) the plan could promise training when `variants_refit` is short. With the demo's figures both counts reach the 119 cap, so I could not make it bite.
- The FEA cell is "yes" for a glider whose sea-pressure FEA ran even when the `_fea` result has `run` True but utilisation is not finite. I did not read `_fea`'s output contract.
- `whatif --run` maps `holdout.json` entries to `whatif.scopes(m)` keys by `e["scope"]`. I did not check that the two use the same scope string.
- The RANS rows print "Cells per boundary-layer thickness: n/a (BRIEF 2.6: 5 to 10); lattice viscosity raised: n/a", an LES-only line on a RANS card (cosmetic).

## What I did not review

`whatif.py` training and gate logic, the FEA child and `fea_window`, `cafe/cfd.py` (meshing, forces, GCI formula), `freesurface.py`, the tests added in this diff (whether each fails without its fix), and the free-surface pricing (`fs_plan`) beyond its order in the queue.
