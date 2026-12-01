# Hand-back, batch H (the Hangar's numbers), branch `fin-h`

Worktree `/Users/aaroh/Downloads/everything/cafe-fin-h`, cut from `mission-story` at `8d137f7`. Unchanged code: `../cafe-fin-h-base` (detached at
`8d137f7`), worker directory `pm_finh_b`; changed code: `pm_finh`. Every number below is from a run on `cafe-orca` (proot, 2 CPUs), from
`review/final_2026-12-01/probes/h_measure.py` (same script on both trees) and `probes/h_receipts.py`, unless marked "arithmetic". The stored designs are the
worker's copies in `~/cafe-worker/cafe/data/designs` (result files dated 2026-10-11 to 2026-10-28); homebase's live copies were not read.

## Follow-up after the lead's ruling (rule (b), surprise 2, L12)

**Rule (b), done.** `vehicle.study_ratio(study)` (the stored `refinement_ratio` or NaN) and `vehicle.grid_index(study, g)` (inf for a study that stored
no ratio, else `vv.gci_value(g)`) are the one rule. Everything reads indices through them: in `vehicle.build`, the on-axis drag directions of
`hangar["cfd"]`, `resistance_gci` of `hangar["fs"]` (the ratio is on the top level of the free-surface result, `cfd.py:759-760`, as for the others)
and `aoa_gci`; `hull_lift` (through `study_ratio`); and `hangar.grid_warning`. When any study it reads has no ratio, the warning is: "CFD grid study
not usable: this robot's CFD was run before the grid ratio was stored, so its grid index cannot be trusted: run its setup again to get one; until then
the mission takes the spread of an estimate, and a verdict for this vehicle is not decided by the CFD". A study that stores its ratio reads as before.
The `drag_sigma` line I gave you does not change under rule (b).

The six stored designs (`probes/h_measure.py designs`, on the worker's copies), `drag_sigma` and the grid warning:

| design | on `8d137f7` | after C-1 (`54417d0`) | after rule (b) | warning on `8d137f7` | warning now |
|---|---|---|---|---|---|
| auv-139894 | 0.1593 | 0.30 | **0.30** | none | the rule (b) sentence |
| Petrel | 0.2340 | 0.30 | **0.30** | none | the rule (b) sentence |
| Gnat | 0.1204 | 0.1204 | **0.30** | none | the rule (b) sentence |
| Tern | 0.1300 | 0.1300 | **0.30** | none | the rule (b) sentence |
| Remora | 0.1567 | 0.30 | **0.30** | none | the rule (b) sentence |
| Skiff | 0.1050 | 0.1050 | **0.30** | none | the rule (b) sentence |

All six are at 0.30, as you expected, and all six now show the warning.

**Test runs.** The 41 files of `probes/h_related.sh` on the final code (run `finh_rel3`): **3,761 passed, 2 failed**. The two failures are the C-2 cases
that wait for your `drag_sigma` line. `ruff check cafe/pm tests` is clean (rc=0). With your `drag_sigma` line applied in this worktree and then reverted,
the eight files that read the spread (`test_final_h`, `test_round20_m`, `test_round21_c`, `test_round21_d`, `test_round21_m`, `test_round22_d`,
`test_round22_m`, `test_round23_c`) gave **rc=0**.

**Surprise 2, done.** `hangar.run` writes "hull" or "full" to `hangar["cfd_aoa"]["part"]`. `vehicle.build` reads `part` first and falls back to the old
`mesh` string for stored results. Test: `test_s2_a_new_incidence_study_keeps_its_cell_count_and_mesh_check` (through `hangar.run`, with the CFD studies
monkeypatched) and `test_s2_build_reads_part_and_the_old_mesh_string_alike`.

**The new tests, on `8d137f7`** (`pm_finh_b`). All of them failed there:
- `test_rule_b_a_result_with_no_stored_ratio_has_no_index_and_the_hangar_says_why`: `assert 0.12036364545414042 == 0.3` (quad), `0.1603965126788981 ==
  0.3` (torpedo), `0.10496586050604245 == 0.3` (wigley).
- `test_rule_b_every_reader_goes_through_the_one_rule`: `KeyError: 'aoa_gci'`.
- `test_rule_b_only_the_study_without_a_ratio_is_named`: `TypeError: argument of type 'NoneType' is not iterable` (no warning at all).
- `test_s2_a_new_incidence_study_keeps_its_cell_count_and_mesh_check`: `assert ('full' == {'cells': 123456, 'failed_checks': 2})`.
- `test_s2_build_reads_part_and_the_old_mesh_string_alike`: `assert (False)` (`part` was not read).

**Moved fixtures and pins** (each now gives the study the ratio the test means; no test was special-cased):

Under rule (b) with the old fixtures (run `finh_rel2`), 37 tests failed in 16 test functions. Each fixture below now carries a ratio: 2.0 for the three
real results in `tests/fixtures/cfd_real` (that is the ratio their stored `gci`s were made at; the JSON files themselves are not edited), and 1.3 for the
hand-made studies (any stored ratio serves; the tests are about other things).
- `tests/test_round20_m.py`: the `torpedo` and `wigley` fixtures get 2.0. Failed before the move: `test_m3_a_direction_with_no_index_...` (3; every
  direction read inf, not one), `test_m3_a_speed_with_no_index_...` (3; the clean result's `resistance_gci` was inf). The `result()` dicts,
  `fs` and `cfd_aoa` of `test_m3_the_hangar_warns_...` get 1.3 (1 failed: the no-ratio sentence came instead of "GCI up to 45%").
- `tests/test_round21_c.py`: `cfd_result()`, and the `fs` and `cfd_aoa` cases of `test_m5_a_direction_with_no_gci_key_...` and of
  `test_m5_nothing_to_say_...`, get 1.3. Failed before the move: `..._no_gci_key_...` (5), `..._not_a_number_...` (5), `..._nothing_to_say_...` (1),
  `..._the_sentence_says_...` (1), `..._reads_its_limit_...` (1). All expected the per-index sentence.
- `tests/test_round21_d.py`: **the pin `test_m5_the_real_results_of_the_repo_give_the_spread_they_gave` (3) moves.** As stored, the three real results
  now give the estimate's spread (asserted); with `refinement_ratio=2.0` they give the spread they gave (the old assertions, unchanged). The real
  results in `..._gci_key_is_missing_...` (6 failed), `..._a_real_direction_with_a_wide_index_...` (1 failed) and
  `test_m5_a_speed_whose_gci_key_is_missing_...` (did not fail: it asserts inf and the estimate's spread, which it now got for the wrong reason) get 2.0.
- `tests/test_round21_m.py`: the dict in `test_the_branch_leaves_the_trusted_numbers_as_they_were` gets 1.3 (1 failed: the 0.3 bound warned). The
  dict in `test_any_untrusted_index_...` also gets 1.3: it did not fail (the new sentence also says "the spread of an estimate"), but it passed for
  the wrong reason.
- `tests/test_round22_m.py`: `wigley()` gets 1.3 (`test_a_finite_resistance_table_is_built_as_before` failed: `resistance_gci` was inf, not 0.02).
- `tests/test_round22_d.py`: `quad_external()` gets 2.0, and `incidence()` gets 1.3 plus `gci=0.05` per direction (the C-2 move I first listed for you).
  `test_m7_the_vehicles_lift_index_and_drag_spread_follow` failed (1). `tests/test_round23_c.py` imports both helpers; it passes.
- `tests/test_final_h.py` (mine): `quad()` gets 2.0. In `test_c2_the_warning_counts_the_lift_index`, the no-ratio case now expects the rule (b) sentence.
- `tests/test_round21_e.py` failed (1) on my first version, because it used `np.isfinite` where that file lists every finite test. The code now uses
  `jsonio.finite_real` (`vehicle.has_ratio`), and nothing in that list moves.


**What else rule (b) reaches (not my files, not changed):**
- `python -m cafe._seed` seeds the cache from `/work/runs/{q1,t1,w1}`, and none of them has `refinement_ratio` (checked on the worker; the copies in
  `tests/fixtures/cfd_real` have none either). A sample design whose CFD comes from the seeded cache keeps the "run its setup again" warning even after
  its setup is run again: running it again reads the same seeded entry. Either `_seed` should refuse a result with no ratio, or those three runs should
  be made again. As things stand, the warning's remedy is false for a seeded sample.
- `_site_data.gci_table` (`hull.json`) prints each stored `gci` as a number. It does not go through `grid_index`, so it shows the ratio-2 indices as if
  they could be trusted.
- `receipts.hull_lift_algebra_receipts` builds its planted study with `mesh="full"` and no ratio. The fallback reads it, and its receipts compare forces
  only, so nothing moves.

**L12, corrected sentence for `docs/CREDIBILITY.md`:** "GCI values stored before `9e0bdc7` were made at the nominal ratio 2: every direction of the six
stored designs solves to r = 2.0000, against cell-count ratios of 1.12 to 1.48. At those ratios the largest index per design is 0.41 (auv-139894), 0.34
(Remora), 0.12 (Petrel, on-axis), 0.17 (Gnat), 1.02 (Tern, resistance) and 0.27 (Skiff, resistance). Since the final review, a CFD result with no stored
`refinement_ratio` has no grid index (`vehicle.grid_index`), so each of these designs takes the estimate's 30 % drag spread, and the Hangar says to run
its setup again, until it is run again on the present code. The seeded validation runs (`/work/runs/q1`, `t1`, `w1`) have no ratio either."

**The drag estimate's limitation, a sentence for the record:** "With no CFD, a hull's drag is the Newtonian pressure estimate plus half the ITTC-57
friction. On prolate spheroids of D 0.19 m at 1.5 m/s it is within its own 30 % spread of Hoerner's streamlined-body drag only from about L/D 7 to 12: the
estimate over Hoerner is 3.20 at L/D 3.0, 2.37 at 4.0, 1.42 at 6.0, 0.96 at 8.4, 0.68 at 12.6, 0.59 at 16.8 and 0.55 at 21.1 (`review/final_2026-12-01/
probes/h_measure.py`), so a short hull's drag is overstated up to 3 times and a slender one's understated by up to half."

## First: what the measuring found that the rulings did not expect

1. **Every stored design's grid indices were made at the nominal ratio 2, not only the lift index.** None of the six stored results (`auv-139894`,
   `sample-petrel`, `-quad`, `-tern`, `-torpedo`, `-wigley`) has a `refinement_ratio`: they predate `9e0bdc7` (2026-10-28), when `cfd.gci` was called with
   the default ratio for drag and resistance too. Solving each stored on-axis `gci` for r (3 |eps| / (r^2 - 1)) gives r = 2.0000 for every direction of
   every design. At the cell-count ratio the code has used since (Celik; both cell counts are stored for the on-axis and free-surface studies):

   | design | cell ratio | largest stored index | the same at the cell ratio | drag spread now (after C-1) | the spread the cell ratio would give (drag_sigma's rule, not run) |
   |---|---|---|---|---|---|
   | auv-139894 | 1.384 | 0.124 | 0.407 | 0.30 | 0.30 |
   | Remora (sample-torpedo) | 1.432 | 0.121 | 0.345 | 0.30 | 0.30 |
   | Petrel (sample-petrel) | 1.451 | 0.045 (on-axis) | 0.123 | 0.30 | 0.30 (lift study: no ratio) |
   | Gnat (sample-quad) | 1.482 | 0.067 | 0.168 | 0.120 | 0.196 |
   | Tern (sample-tern), resistance | 1.115 | 0.083 | 1.021 | 0.130 | 0.30 |
   | Skiff (sample-wigley), resistance | 1.164 | 0.032 | 0.270 | 0.105 | 0.288 |

   (The free-surface rows assume the stored resistance index was made at 2 too: the code before `9e0bdc7` called `gci(R_fine, R_coarse)` with the default,
   and the coarse resistance is not stored, so r cannot be solved for from the file.) So after C-1 the three subs fail closed, while the Gnat, Tern and
   Skiff keep spreads 1.6 to 2.8 times too narrow. `docs/CREDIBILITY.md` L12 already names this ("the stored files ... were not opened here"); they now have
   been. Not fixed here (a forked choice, the lead's): (a) run the Hangar of the five sample designs again on the present code (it stores the ratio; hours
   of CFD each, the app server's designs), or (b) read any CFD result with no `refinement_ratio` as no index in `vehicle.build` (drag and resistance) and
   `grid_warning`, which puts all six at 0.30, or (c) rescale a stored index by 3 / (r^2 - 1) from its stored cell counts, which gives the last column.
   Sentence for L12: "The six stored designs' indices were all made at r = 2 (each solves to 2.0000); at the cell-count ratio the largest per design is
   0.41 (auv-139894), 0.34 (Remora), 0.12 (Petrel, on-axis), 0.17 (Gnat), 1.02 (Tern, resistance), 0.27 (Skiff, resistance). Since the final review a hull-lift
   index with no stored ratio is no index, so the three subs take the estimate's spread; the Gnat, Tern and Skiff do not until their Hangar is run again."
2. **(Fixed in the follow-up, above.) `hangar.run` overwrites the incidence study's `mesh`** (`hangar["cfd_aoa"]["mesh"] = which`, the string "hull" or "full", over
   `dict(cells, failed_checks)`), so no stored or future incidence study keeps its checkMesh result or its fine cell count. This is why C-5 below has no
   `failed_checks` for any incidence study, and why an old incidence study's ratio cannot be recovered. Not fixed (not in the batch; `vehicle.build` reads
   that key): the change is `hangar["cfd_aoa"]["part"] = which` in `hangar.run` and `hangar["cfd_aoa"].get("part", hangar["cfd_aoa"].get("mesh")) != "hull"`
   in `vehicle.build` (the fallback reads the stored results).
3. **B-4: the lead's three numbers hold, but only near that one slenderness.** Cd on the frontal area, spheroid L 1.6 m, D 0.19 m, 1.5 m/s, through
   `vehicle.build`'s own estimate: as coded **0.1109**, Hoerner **0.1156**, without the 0.5 **0.1647**. Over L/D (D 0.19 m, the same path), estimate over
   Hoerner: 3.20 at L/D 3.0, 2.37 at 4.0, 1.42 at 6.0, **0.96 at 8.4**, 0.68 at 12.6, 0.59 at 16.8, 0.55 at 21.1; without the 0.5: 3.52, 2.75, 1.86, 1.42,
   1.17, 1.08, 1.04. The estimate is within its own 30 % of Hoerner only from about L/D 7 to 12; a short hull (L/D 3 to 6) is 1.4 to 3.2 times Hoerner
   (the Newtonian pressure term), a slender one (L/D above 12) a third to a half low. The arithmetic is left as ruled; the comment at the line says this
   ceiling with the numbers. The stored subs are in the band (Remora L/D 7.0, Petrel's hull 6.8).
4. **C-7: the stored SUBOFF runs were not made with the default.** All three stored incidence results (`/work/runs/s1`, `s1_2grid`, `s1_10only`) carry
   `speed` 3.344, given on the command line (README line 182). So the reason given for keeping the 1.5 m/s default does not hold; the default is kept as
   ruled (changing it would move no stored number either).
5. **C-2 needs the lead's change to `mission.drag_sigma`.** The `tests/test_round22_d.py` fixture move it needs is now on this branch (follow-up, above).

## Per finding

### C-1: the lift index at the study's own refinement ratio: done
- `cafe/vehicle.py` `hull_lift`: `rr` is the result's `refinement_ratio` when it is a finite real number, else NaN; `gci(..., ratio=rr)`. NaN, a ratio not
  above 1, text or a bool give no index (`cfd.gci` gives NaN, `vv.worst_gci` reads it as inf). Docstring says so.
- Numbers (stored designs, `mission.drag_sigma`, before -> after): auv-139894 0.1593 -> 0.30 (lift index 0.0714 -> inf), Petrel 0.2340 -> 0.30 (0.2116 ->
  inf), Remora 0.1567 -> 0.30 (0.0853 -> inf); Gnat 0.1204, Tern 0.130, Skiff 0.105 unchanged (no incidence study). All three subs now get the Hangar's
  grid warning (none before). The cause is "no stored ratio" for all three (finding 1 above).
- Tests (`tests/test_final_h.py`), failed on `8d137f7` with:
  - `test_c1_the_lift_index_is_taken_at_the_studys_own_refinement_ratio`: `assert (0.19999999999999987 == 1.0666666666666667 ± 1.1e-06`
  - `test_c1_a_study_with_no_usable_ratio_has_no_lift_index` (6 cases: missing, nan, text, bool, 1.0, 0.8): `assert 0.019999999999999848 == inf`
  - `test_c1_an_untrusted_lift_index_gives_the_estimates_spread`: `assert (0.20000000000000037 == 1.0667 ± 1.0e-04`
  - control, passes both ways: `test_c1_the_on_axis_drag_index_is_still_the_one_the_study_stored`.
- Could break: any reader of `hull_lift`'s index. `receipts.suboff_receipts` and `_site_data` discard it (checked). The existing hull-lift tests
  (`test_round20_m`, `test_round22_d`) replace `cfd.gci` with a lambda taking `*a, **k`, so the new keyword reaches it: they pass (below).

### C-2: the warning and the spread read the same indices: done here; the `drag_sigma` half is the lead's
- `cafe/vehicle.py` `build`: `v.limits["aoa_gci"]` = `vv.worst_gci` over the incidence study's direction `gci`s (a missing one is inf, as everywhere).
- `cafe/hangar.py` `grid_warning`: also counts the hull-lift index (`vehicle.hull_lift(c, 0, 0)[1]`: its force coefficient depends on neither the CoG nor
  the added mass, so it is the index `build` stores), for an incidence result that has `planes` (the hand-made fixtures of older tests have none). Without
  this, C-1 makes the mismatch the other way round: the three stored subs would take the estimate's spread with no warning. The "no GCI at all" sentence
  gains "or the study stored no refinement ratio". The word `lift_gci` is still named only in `mission.py` and `vehicle.py` (`test_round22_d` holds that).
- **The lead's change to `cafe/mission.py` `drag_sigma`** (line 74), exactly:
  ```
  -        gcis = [c[3] for c in v.drag.values()] + ([v.limits["lift_gci"]] if "lift_gci" in v.limits else [])
  +        gcis = [c[3] for c in v.drag.values()] + [v.limits[k] for k in ("lift_gci", "aoa_gci") if k in v.limits]
  ```
  and in its docstring after "a missing `lift_gci` is no lift study, not a converged one": "`aoa_gci` (the incidence study's worst direction,
  `vehicle.build`) is read with them, so these are the indices `hangar.grid_warning` counts (final review C-2)."
- **Moved pin** with that change: `tests/test_round22_d.py::test_m7_the_vehicles_lift_index_and_drag_spread_follow` fails (`assert (0.2 == 0.2 and 0.3 ==
  0.223606797749979`) because its `incidence()` fixture has no `gci` per direction, which every real incidence result has; a missing one is no index, so
  the spread is the estimate's. Change, in `incidence()` of that file: `moment_coarse=list(rng.normal(size=3))) for lab in labels}` ->
  `moment_coarse=list(rng.normal(size=3)), gci=0.05) for lab in labels}`. The test's statement is unchanged (0.05 is below its 0.2).
- Measured with both changes applied in this worktree and then reverted (not committed): `tests/test_final_h.py` and `tests/test_round22_d.py` rc=0; with
  the `drag_sigma` change alone, the five files `test_final_h`, `test_round22_d`, `test_round20_m`, `test_round21_m`, `test_round21_c`: 436 passed, 1 failed
  (that pin).
- No stored design moves from C-2 alone: their incidence directions' largest indices are 0.153 (auv), 0.188 (Petrel), 0.122 (Remora), all trusted, and
  their spread is 0.30 from C-1 anyway.
- Tests, failed on `8d137f7` with:
  - `test_c2_the_warning_counts_the_lift_index`: `assert (None)`
  - `test_c2_build_stores_the_incidence_studys_worst_direction_index`: `KeyError: 'aoa_gci'`
  - `test_c2_the_warning_and_the_spread_read_the_same_indices[all converged]`: `assert 0.12036364545414042 == 0.15620499351813308 ± 1.6e-07`;
    `[an incidence direction]`: `assert (True == ... and (0.12036364545414042 == 0.3) == True)`; `[the lift index]`: `assert (False == ('the lift index' !=
    'all converged'))`; `[an on-axis direction]` is a control and passes both ways.
  - **On `fin-h` alone `[all converged]` and `[an incidence direction]` fail** (`0.146... == 0.156...`, `0.146... == 0.3`) until the `drag_sigma` change is
    merged; they pass with it (measured as above).

### C-3: the GM shown is the simulated one: done
- `cafe/geom.py` `report(m, kind, mass, kg=None)` passes `kg` to `hydrostatics`; `cafe/hangar.py` `run` builds `v0` first and calls
  `geom.report(..., kg=-v0.cog[2])` (the spec's CoG, or `build`'s waterline estimate when there is none). The draft, BEM and free-surface inputs do not
  depend on `kg` (unchanged).
- Shown GM, before -> after (the simulated `v.limits["gm_m"]` in brackets): **Tern 0.2257 -> 0.3240 m (0.3240); Skiff -0.0445 -> +0.0379 m (0.0379).**
  The stored `result.json` files keep the old values until each design's Hangar is run again (the page shows the stored one).
- Could break: a design whose `vehicle.build` raises now has no `geometry` in its failed result (it was written just before); `app.js` reads
  `r.geometry || {}`. No test pins `geometry.gm` (grep).
- Tests, failed on `8d137f7` with: `test_c3_the_hangar_shows_the_gm_the_dynamics_use` (through `hangar.run` with CFD, BEM and FEA skipped):
  `assert (-0.04447254284067026 == 0.03790973311160642 ± 1.0e-09`; `test_c3_report_with_no_kg_keeps_the_uniform_solid`: `TypeError: report() got an
  unexpected keyword argument 'kg'`.

### C-8: projected area by cell centres: done
- `cafe/geom.py` `projected_area`: the sample points are the cell centres `(i + 0.5) h + lo`. A face a x b now counts round(a/h) x round(b/h) cells.
- Areas (frontal, side, top, m^2), before -> after:
  - built-in Remora: 0.028572 -> 0.028573, 0.227801 -> 0.225325 (-1.09 %), same; Skiff: 0.063595 -> 0.063496 (-0.16 %), 0.767656 -> 0.765625 (-0.26 %),
    0.415664 -> 0.416875 (+0.29 %); SUBOFF: 0.202287 -> 0.202393 (+0.05 %), 1.890801 -> 1.892936 (+0.11 %), same; Gnat: 0.012262 -> 0.012290 (+0.23 %),
    0.014395 -> 0.014350 (-0.31 %), 0.030224 -> 0.030221.
  - stored meshes: auv-139894 0.031341 -> 0.031350, 0.289856 -> 0.289920, **0.285172 -> 0.289872 (+1.65 %)**; Petrel **0.048419 -> 0.046175 (-4.63 %)**,
    0.319542 -> 0.319598, 0.433420 -> 0.436373 (+0.68 %); Tern 0.282660 -> 0.281575 (-0.38 %), 1.066133 -> 1.066055, 1.490273 -> 1.487773 (-0.17 %).
  - exact boxes: +0.50 % / +2.78 % -> 0.00 %.
  - Not uniformly lower: the axisymmetric auv's side and top now agree (0.28992, 0.28987; before 0.28986, 0.28517), and the Petrel's frontal area (thin
    wings edge-on) drops 4.6 %. Why the old count missed 1.6 % of the auv's top view was not investigated.
- Receipt: REMUS frontal area 0.028572 -> 0.028573 against 0.0285 (+0.25 % -> +0.26 %, tolerance 3 %): passes both. The other 15 receipts of
  `geometry_receipts`, `dynamics_receipts`, `hull_lift_algebra_receipts` unchanged except the Wigley roll period (B-5).
- Readers: `report` (shown areas) and a boat's windage (`vehicle._proj`, 0.5 x the silhouette): the Tern's windage moves -0.38 % (frontal), -0.01 %,
  -0.17 %.
- Tests, failed on `8d137f7`: `test_c8_the_projected_area_of_a_box_is_its_face` (4 boxes) and `test_c8_a_face_whose_sides_are_whole_cells_is_exact`; the
  messages are in "Verification" below. `test_c8_the_projected_area_of_a_disc` is a control (a disc has no edge along the grid; it passed before too).

### C-7: the incidence CLI comment: done (comment only, no test)
- `cafe/cfd.py` `main`: "1.5 m/s unless a speed is given: Roddy 1990's drift tests ran at 6.5 kn, so pass 3.344 (README; the stored SUBOFF runs did). The
  water is FLUIDS["water"], sea water at about 15 C, not the tank's fresh water". A comment does not change the CFD cache key (`cfd.py` lines 37-45).
- The receipt label "SUBOFF resistance at 6.5 kn" is true for the stored files (3.344 m/s). Its Reynolds number is sea water's (1.22e7), as the reviewer
  said; not changed.

### B-5: a boat's propellers and skegs above the keel: done
- `cafe/vehicle.py` `default_actuators` (USV) `z = -0.1 * H` and the skegs in `build` at `-0.1 * Hz`: 0.1 H above the keel (FRD, keel origin).
- Positions (FRD, keel origin): Tern +0.180 -> -0.045 m (0.332 -> 0.107 m below its CoG); Skiff +0.122 -> -0.031 m (0.216 -> 0.063 m below its CoG). GM
  does not depend on them (Tern 0.3240, Skiff 0.0379 m, both ways).
- Flat water, 60 s from rest at the mission's 0.02 s step, `hangar.load_vehicle` of the stored designs, means over the last 20 s, before -> after:

  | | roll (deg) | pitch (deg) | speed (m/s) |
  |---|---|---|---|
  | Tern, both props 0.8 | -0.075 -> -0.042 | -0.358 -> -0.444 | 1.539 -> 1.541 |
  | Tern, turn (port 1.0, starboard 0.3) | -0.665 -> -0.280 (steady) | -0.395 -> -0.473 | 1.490 -> 1.488 |
  | Skiff, both 0.8 | +0.473 -> +0.212 | +0.173 -> +0.108 | 1.918 -> 1.918 |
  | Skiff, turn | +0.077 -> +0.048 (max abs 1.246 -> 0.048) | +0.197 -> +0.120 | 2.080 -> 2.081 |

  The heel in a turn halves (Tern) and the Skiff's roll oscillation in the turn is gone; trim moves bow-down by 0.07 to 0.09 deg as the thrust lever
  shrinks. Speeds do not move. No mission was run (weather files), so no verdict, `max_roll_deg_p50` or capsize count was measured.
- Receipt: Wigley free roll period 0.958 -> 0.9583 s against 0.9793 (2.2 % -> 2.1 %, tolerance 5 %).
- Ceiling: for a boat whose draft is under 0.1 H the props now sit above the water, and the dynamics do not check immersion (the samples' draft is 0.34 H
  and 0.51 H).
- Readers: `dyn` (forces and moments at `a_pos`), `ctrl` allocation (`np.cross(a.pos, f)`): both take the new positions. The sub and quad layouts are
  untouched.
- Test, failed on `8d137f7`: `test_b5_a_boats_propellers_and_skegs_are_above_its_keel` (Skiff and Tern hulls); message in "Verification".

### B-4: the half friction pinned: done (arithmetic unchanged, as ruled)
- Comment at the line in `cafe/vehicle.py` `build` (a `ponytail:` comment, with the measured ceiling of finding 3).
- `test_b4_the_estimates_half_friction_is_within_its_own_spread_of_hoerner`: the spheroid's estimate within 30 % of Hoerner (0.959), and the Cd
  0.111 +- 0.002. It is a pin, so it passes on `8d137f7` too; without the 0.5 it would fail (1.425 > 1.3, from the numbers above, not run that way).

### C-5 (no code): the stored CFD's convergence record
Per direction, from the stored results: `iters` against the cap (simpleFoam 1500 with residual control, so fewer means the residuals were met; interFoam
3000, no criterion), `force_std / |force|` on the largest force component (`resistance_std / resistance` for the free surface), `failed_checks`.
- auv-139894, on-axis (failed_checks 0): +x 342 it, 1.9e-5; -x 1500, 2.7e-3; +y 1500, 1.8e-3; -y 1500, 1.3e-3; +z 1500, 1.6e-3; -z 1500, 1.8e-3.
  Incidence (failed_checks lost, finding 2): +x 430, 2.8e-5; +y 1500, 1.8e-3; +z 1500, 1.7e-3; x+y5 1500, 5.2e-5; x+y10 1500, 6.0e-6; x+z5 161, 2.3e-5;
  x+z10 1500, 6.4e-6.
- Petrel, on-axis (0): all six 1500; 3.6e-5, 3.0e-3, 1.6e-3, 2.0e-3, 1.1e-3, 1.2e-3. Incidence (3 grids; lost): +x 149, 9.6e-7; **+y 1500, 2.6e-2**;
  +z 1500, 4.1e-3; x+y5 157, 3.1e-6; x+y10 149, 3.7e-6; x+z5 163, 1.3e-6; x+z10 145, 9.4e-6.
- Gnat (air, 0): all six 1500; +x 9.0e-3, -x 8.8e-3, **+y 1.5e-2**, -y 5.9e-3, **+z 1.3e-2**, -z 1.2e-6.
- Remora, on-axis (0): +x 155, 9.9e-6; -x 244, 7.6e-5; +y 1500, 3.4e-3; -y 1500, 3.0e-3; +z 1500, 6.0e-3; -z 1500, 5.5e-3. Incidence (lost): +x 1500,
  3.9e-5; +y 1500, 3.7e-3; +z 1500, 4.8e-3; x+y5 158, 2.3e-5; x+y10 175, 1.8e-4; x+z5 158, 2.7e-5; x+z10 175, 1.8e-4.
- Tern, free surface (**failed_checks 1**): 0.99, 1.48, 1.98 m/s all 3000; 4.6e-4, 4.7e-4, 7.4e-4.
- Skiff, free surface (0): all 3000; **1.2e-2**, 5.5e-3, 8.8e-4.
So: most side and vertical directions ran to the iteration cap without meeting residual control, their tail scatter is 0.1 to 2.6 % of the force, the
Tern's free-surface mesh failed one checkMesh test, and no incidence study kept its mesh check. `std` is over the last 20 % of iterations, so a slow
drift is not seen in it; nothing here measures drift.

## Verification
- `tests/test_final_h.py` on `8d137f7` (`pm_finh_b`): every test of a fix failed, with the messages above and:
  - `test_c8_the_projected_area_of_a_box_is_its_face`, all four boxes, e.g. `assert 5.0312499999998275e-05 <= (... 0.00025 * (0.1 + 0.1)) / 2 + ...)` (the
    old excess h (a + b) + h^2 against the bound h (a + b) / 2 + h^2 / 4), `assert 0.005031250000000043 <= ...` for the cube;
  - `test_c8_a_face_whose_sides_are_whole_cells_is_exact`: `assert 0.10278125000000002 == 0.1 ± 1.0e-10`;
  - `test_b5_a_boats_propellers_and_skegs_are_above_its_keel[wigley]`: `AssertionError: {'port': 0.1224, 'starboard': 0.1224, 'skeg_port': 0.1224,
    'skeg_stbd': 0.1224}` (FRD z, keel origin: under the keel); `[tern]`: the same with 0.18.
  - Passing both ways, by design: the controls `test_c1_the_on_axis_drag_index_is_still_the_one_the_study_stored`, `test_c2_..._read_the_same_indices[an
    on-axis direction]`, `test_c8_the_projected_area_of_a_disc`, and the B-4 pin.
- `tests/test_final_h.py` on `fin-h`: all pass except `test_c2_the_warning_and_the_spread_read_the_same_indices[all converged]` and `[an incidence
  direction]`, which wait for the lead's `drag_sigma` change (with it applied: rc=0, measured).
- The 41 test files that read what changed, on `fin-h` (`probes/h_related.sh`; `tests/test_stage3.py` left out, it reads only `hangar.fea_cases` and
  `KNOCKDOWN`): **3,754 passed, 2 failed**, the two above and nothing else.
- `ruff check cafe/pm tests`: clean (rc=0). `mypy cafe/pm` not run: nothing under `cafe/pm` changed.
- App receipts (`probes/h_receipts.py`, both trees): 16 rows, all PASS both ways; only the Wigley roll period moved (B-5).

## What it could break, and what was checked
- `geom.report` has one caller (`hangar.run`); `projected_area` two (`report`, `vehicle._proj`); `hull_lift` three (`build`, `receipts.suboff_receipts`,
  `_site_data`); `grid_warning` one (`hangar.run`). `app.js` reads `geometry.gm` and `geometry.draft` only.
- The CFD cache key is not touched (comments only in `cfd.py`). The receipts' code digest covers every `cafe/*.py`, so any edit (every builder's) makes
  the stored CFD files context rows until they are stamped again (`python -m cafe.receipts stamp FILE`): not new, but true of this branch.

## For DECISIONS.md (one row each)
- C-1: The hull-lift GCI is taken at the incidence study's own refinement ratio (`refinement_ratio`, the cell-count ratio its drag GCIs use); a study with
  no stored ratio has no lift index, so its vehicle samples the estimate's drag spread. The three stored subs move from 0.157, 0.159 and 0.234 to 0.30.
- C-2: `vehicle.build` puts the incidence study's worst direction GCI in `v.limits["aoa_gci"]`, `mission.drag_sigma` reads it, and `hangar.grid_warning`
  counts the hull-lift index: the warning and the spread read one set of indices.
- C-3: The Hangar's GM is computed with the KG the dynamics use (the spec's CoG, or the waterline estimate): Skiff -0.045 -> +0.038 m, Tern 0.226 -> 0.324 m.
- C-8: `projected_area` counts cells by their centres (the old count was h (a + b) + h^2 high on a box: +0.5 to +2.8 %).
- B-5: A boat's propellers and skegs sit 0.1 H above the keel (they were 0.4 H under it): the Tern's heel in a hard turn 0.67 -> 0.28 deg.
- B-4: The no-CFD drag estimate keeps half the ITTC friction: it offsets the Newtonian pressure term's overstatement near L/D 8 (spheroid Cd 0.111 against
  Hoerner's 0.116); it is within its 30 % spread only from about L/D 7 to 12.
- C-7: `python -m cafe.cfd incidence` keeps its 1.5 m/s default; its comment says to pass 3.344 for Roddy's 6.5 kn and that the water is sea water.

## For CHANGELOG.md
"Hangar (final review, batch H): the hull-lift grid index uses the study's refinement ratio, and a study without one has none (the stored subs now sample
the estimate's drag spread); the incidence study's indices feed the drag spread and the grid warning alike; the GM shown is the simulated one; projected
areas count cell centres; a boat's propellers and skegs sit above the keel; the estimate's half friction is documented and pinned."

## Not verified
- No mission was run on either tree (weather files): no verdict, roll statistic or capsize count is measured for B-5 or C-1.
- homebase's live designs were not read; the worker's copies may differ from them.
- The whole suite was not run (the lead's after merging); `tests/test_stage3.py` (it uses `hangar.fea_cases` and `KNOCKDOWN` only) was left out.
- C-2's `drag_sigma` change and the `test_round22_d` fixture change were run in this worktree and reverted; they are not on the branch.
