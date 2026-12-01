# Batch P hand-back (final review, 2026-12-01): the pre-mission simulator

Branch `fin-p` (from `mission-story` 8d137f7), worktree `../cafe-fin-p`; the unchanged code in `../cafe-fin-p-base`. Worker: orca (proot), directories
`pm_finp` (changed) and `pm_finp_b` (unchanged). Probes and their outputs are in `review/final_2026-12-01/probes/`.

**No ruling was overturned by measurement.** One thing the lead should know first: **G-1 is confirmed by the firmware.** With the accelerometer in the
body frame the SITL sortie flies clean three times out of three (no "GPS Glitch or Compass error", touchdown 0.08 m from the ship); see G-1 below for
the unchanged code's three trials. The L10 wording, the `sitl_params` docstring and the receipt's context text were **not** changed (the lead's
instruction); the sentences the measurement supports are given below.

**G-1 measured (ArduCopter SITL on orca, the receipt's sortie: hover, 60 m east, hold 15 s, return, descent, no wind; probe `p_g1_sitl.py`,
three trials each side, outputs `p_g1_sitl_before.txt` and `p_g1_sitl_after.txt`):**

| | unchanged code (3 trials) | changed code (3 trials) |
|---|---|---|
| "GPS Glitch or Compass error" | in all 3 (3 to 4 times each, first at 56.7 to 58.8 s), with "EKF3 emergency yaw reset" in all 3 and "EKF variance" in 2 | none in any |
| touchdown, horizontal distance from the ship | 200.2, 6.2, 163.4 m | 0.08, 0.08, 0.08 m |
| leg-end hold error (median) | 2.86, 3.14, 3.16 m | 0.13, 0.13, 0.13 m |
| ArduPilot's tilt estimate minus the attitude sent (mean) | 4.47, 3.92, 6.89 deg | 0.27, 0.21, 0.21 deg |
| flight ends at | 240.0 (the cap), 222.0, 240.0 s | 95.7, 93.7, 93.8 s |

The glitch and the return drift are ours, not the firmware's. The sentences this supports (the lead writes them; I changed none of them):
- `uas.sitl_params` docstring: "WP_YAW_BEHAVIOR=0 keeps the nose where it is." The reason it gives (the EKF glitch with the firmware turning toward each
  leg) was measured with the world-frame accelerometer; whether turning toward each leg now flies clean was **not** measured, so whether
  `WP_YAW_BEHAVIOR=0` is still needed is open.
- The receipt's context text ("its EKF flags a GPS/compass glitch at the first acceleration") and the touchdown row's text ("the firmware's EKF drifts
  on the return, 4 m to 160 m in 4 trials"): with the body-frame accelerometer no glitch was flagged and the touchdown was 0.08 m from the ship in 3 of 3
  trials (the drift was the bridge sending the world-frame accelerometer, final review G-1).
- `docs/PHYSICS.md` section 11 "**The SITL return and landing are unreliable.** ..." and CREDIBILITY L10 ("holds: touchdown 4 to 160 m from the ship in
  4 trials"): retired by measurement as far as three no-wind trials go: "touchdown 0.08 m from the ship in 3 of 3 trials, no EKF glitch, after the
  accelerometer was sent in the body frame (final review G-1); three trials, no wind, not a statistic."

**A fix the G-1 fix needed (found by the receipts):** once the descent reached the deck, the commander stopped within 0.3 m of it, and the SITL
receipt row "SITL completes the descent (touchdown height above the deck)" read the track's last 1 s record, taken up to a second earlier: **+0.77 m,
FAIL** (bracket -0.5 to 0.5) in `test_uas.py::test_receipts_pass_and_include_arducopter_when_it_is_installed` on the first changed commit (`+0.61` to
`+0.66` m in the probe). Before G-1 the descent never reached the ship within 2 m, so the flight ran to the cap sitting on the deck and the last record
was 0. `fly_sitl` now appends the state the flight ended in as the track's last sample (`record()`, `uas.py`); the receipt rows of both sides are in
`p_g1_receipt_before.txt` / `p_g1_receipt_after.txt` (RECEIPT_PLACEHOLDER).

## H-1: the mooring humidity was given the pressure in Pa (done)

- **Change.** `cafe/pm/env/tao.py` `wind_to_10m`: `coare.qair(ta - 273.15, p / 100.0, rh)` (`air['p']` stays Pa, as `coare35` takes it and as
  `_air_at` documents); the two receipt calls `coare.qair(28.0, 1010.0, ...)`. The pressure handed to `coare35` is unchanged (Pa).
- **Sweep.** Every caller of `qsat`, `qsea`, `qair` and every pressure that crosses a function boundary in `cafe/pm/env` and its readers:
  `coare.py:439, 460` (`qsea(..., 1010.0)`, `coare35(..., 101000.0)`), `coare.py:478, 495` (`qair(tc, 1010)`, `coare35(p * 100)`), `surface.py:53, 93`
  (WRF `PSFC` in Pa to `coare35` / `warm_layer`), `subgrid.theta_e` (Pa, divides by 100 itself; `stage1.py:317` passes `psfc` Pa), `uas.air_density`
  (Pa; `uas.py:498`, `pipeline_windows.py:362`), `protocol.AnalyticEnv.air` (`psfc` 101000 Pa). All consistent; the three `tao.py` calls were the only
  ones wrong. No caller outside `cafe/pm` uses these functions.
- **Test.** `tests/test_final_p.py::test_h1_the_mooring_lift_gives_qair_the_pressure_in_mb_so_saturated_air_at_the_sea_temperature_lifts_as_neutral`.
  Before: `assert 0.977392188775317 == 1.0 ± 0.005` (COARE lift / neutral lift at 6 m/s, 98 % humidity, air = SST). After: 1.0012.
- **Measured on the demo's own data** (probe `p_h1_fit.py`, the TAO manifest copy of run hr1, the demo's WRF, outputs `p_h1_fit_before.txt` and
  `p_h1_fit_after.txt`; the unchanged code reproduces hr1's stored `wind_speed_bias` exactly, -0.45997 / 0.56886):

| | before | after |
|---|---|---|
| specific humidity COARE gets (median, 7 moorings with an air state) | 0.00026 kg/kg | 0.0198 kg/kg |
| 4 m -> 10 m lift, median over the 5,588 samples with an air state | 1.04722 | 1.06006 (+1.23 %) |
| the same, mean | 1.04691 | 1.05944 |
| neutral log lift on the same samples (unchanged) | 1.07659 | 1.07659 |
| COARE / neutral - 1, median (10th, 90th percentile) | -2.70 % (-4.05, -1.95) | -1.53 % (-2.86, -0.77) |
| pooled WRF-minus-mooring speed bias (`tao_compare.json` ALL) | +0.46922 m/s | +0.43765 m/s |
| `wind_speed_bias` mean (mooring minus WRF, what every member flies) | -0.45997 m/s | -0.42997 m/s (+0.0300) |
| `wind_speed_bias` persistent sd / 95 % bound | 0.56886 / 0.95721 | 0.56175 / 0.94814 |
| `wind_speed_noise` sd / tau | 1.46085 m/s / 5.5232 h | 1.46417 / 5.5131 h |
| `wind_direction_bias` mean / sd | +6.37970 / 5.24557 deg | +6.37980 / 5.24417 deg |
| per-mooring speed bias, moorings with an air state | T0N165E +0.665, T0N180W +0.868, T2N165E +0.954, T5N165E +1.142, T5N180W +0.815, T5S165E -1.482, T5S180W +1.116 | +0.605, +0.785, +0.895, +1.105, +0.745, -1.538, +1.061 |

  The other 7 moorings (no AIRT/RH) are unchanged. The reviewer's estimate (+0.025 to +0.06 m/s) holds: +0.030 m/s on the fitted mean.
- **Quick demo both ways** (`--budget quick --gpus 0 --fresh`, orca, `PM_CPUS=6 PM_MEM=24g`, one at a time; `/data/runs/finp_demo_b` on 8d137f7,
  `/data/runs/finp_demo_a` on DEMO_SHA; compared by `p_demo_cmp.py`, output `p_demo_cmp.txt`):

DEMO_PLACEHOLDER

- **Could break.** The stored receipt rows in `runs/receipts.json` (the TAO context row 1.0540 -> 1.0684; the Cdn10 row's max relative difference
  0.00618 -> 0.00662, tolerance 0.05, still a pass); every run's `priors_fitted.json` and `tao_compare.json` (ingest reruns: its hash includes the
  code digest); the stored figures quoted in PHYSICS, DECISIONS, CREDIBILITY L19 and QUESTIONS 22 (all measured with the bug; see "documents" below).
  Tests checked: every test file that reads `wind_to_10m`, `wind10`, `_air_at`, `compare`, `receipts`, the fit or the ci fixture's TAO (the list is
  `probes/p_tests.txt`); no pin moved for H-1 (the ci fixture's assertions are bands that the 1 % move stays inside).

## H-2: the receipt comment and the "2 to 3 %" (done)

- `tao.py` module docstring, the receipt's comment and the context row's source text, `docs/PHYSICS.md` (the 'log' line of the height adjustment
  block) now state the measured values: the neutral lift is **0.9 %** above COARE's at 6 m/s, 80 % humidity, air = SST (receipt context: COARE
  1.06844 against neutral 1.07845; it was 1.05405 with the bug), and a median **1.5 %** (10th to 90th percentile 0.8 to 2.9 %) on the demo window's
  5,588 samples of the 7 moorings that have an air state (2.7 % with the bug). The receipt's 98 % humidity case is now what its comment said: zeta(4 m)
  = +0.0018 (it was -0.181 with the bug), lift 1.07970 against neutral 1.07845.
- Test `test_h2_the_receipts_lift_the_humid_air_with_the_pressure_in_mb_and_the_docstring_states_the_measured_gap`. Before:
  `assert 1.054047647805701 == 1.0684 ± 2.0e-04`.
- PHYSICS gains one paragraph after the 14-mooring fit (the fit with H-1 fixed, from the probe) and a note on the 'coare' line; the older fits it
  quotes (q5, q10, q10lb, q14la) are left as the records of those runs. **Not measured again:** the leave-one-out figures (0.1545, 0.562 to 0.610,
  `review/round_14/m43/`); `tests/test_config_docs.py::test_r14_m43_...` pins them from the committed log, so they stay as recorded.

## F-2: one test for "has the 3-D wind" (done; no demo number moves)

- `whatif.has_3d_wind(env)`: `getattr(env, "w3", None) is not None and use_3d`. Used at all five places: `pipeline.py` (`s_emulator`, the UAS base
  row), `whatif.wind_2d`, `flip_search` (`uas_3d`), `answer` (the baseline and the `wind_model` note). `PerturbedEnv` forwards both attributes through
  `__getattr__` (it overrides neither), and none of the five is handed a `PerturbedEnv` (they get `ctx.env`, a `GriddedEnv`); the test checks the
  forwarding anyway. All five sites are outside any `wind_2d` block, so `use_3d` is never read switched off there.
- Tests: `test_f2_the_3d_wind_test_asks_for_the_fields_and_the_switch_and_a_wrapper_forwards_both` (before: `AttributeError: module
  'cafe.pm.whatif' has no attribute 'has_3d_wind'`), `test_f2_without_3d_fields_the_uas_base_row_of_the_training_table_is_the_runs_own` (before:
  `assert [['uas']] == []`: the old test rebuilt the base row from one batch with no 3-D fields).
- **Test fixtures changed:** `tests/test_whatif.py::Env3D` and `tests/test_round18_a.py::Env3D` gain `w3 = {}` (they stand for an environment that
  has the 3-D fields; with only `use_3d` they no longer pass the new test). Every test that uses them (test_whatif, test_round18_a, test_round19_c,
  test_wo_emu) asserts what it asserted before.
- **The demo's cache has `orca/wrf3d.zarr`** (`~/cafe-worker/cafe/pmdata/cache/tepex_c_demo/orca/wrf3d.zarr`), so no demo number moves. On a cache
  without it, the UAS base row of the training table would be the run's own (all n stage-1b members) instead of a re-flown `range(batch)` of 16 to
  32, a what-if UAS answer would carry no `wind_model` note and take the report's base, and one batch of wall time outside every share is saved.

## F-1: the contribution table's caption (done)

- `report.CONTRIB_CAPTION`, printed in a `<p>` straight above the table: "What a yes means. CFD: the refit in stage 1b used the vehicle's CFD (a link:
  that of one of its ends). FEA: a hull FEA ran; it does not change the verdict. Emulator: it answered a fix candidate." No number (only the stage name
  "1b"), so `check_rendered` is not affected.
- Test `test_f1_the_contribution_table_has_a_caption_that_says_what_a_yes_means`. Before: `AttributeError: module 'cafe.pm.report' has no attribute
  'CONTRIB_CAPTION'`.

## H-4: the failure instants (done)

- `report._env` no longer copies `failed_at` into each window of `report.json`; it stores once per vehicle `failed` = {`n` (members), `first`,
  `last`} from the vehicle's list (which `s_windows` writes identically into each of its windows), or None. `_env_html` prints, after the windows,
  "<n> members failed in all, the first at <t> and the last at <t>." `windows/windows.json` is unchanged (its `failed_at` list stays for any reader).
- **Moved pin:** `tests/test_report.py::test_the_worst_window_forcing_is_labelled_as_the_analysis_field_and_names_when_the_members_failed` checked the
  per-window list and the sentence "those members failed at ..."; it now checks the `failed` node (2 members, first and last) and the new sentence.
  Reason: H-4 removes the per-window list by design.
- New test `test_h4_the_failed_members_are_counted_once_per_vehicle_not_listed_under_every_window` (three failures, two windows): before, the page did
  not contain the count sentence (`AssertionError: assert '3 members failed in all, ...' in ...`). `check_rendered` and `check_traceability` pass on it.
- Could break: anything reading `report.json` `environment.forcing_at_windows.*.windows[*].failed_at`; grep finds no reader in `cafe/` or
  `cafe/static/app.js` (the app does not read the pm report). `report --run` on an old run rebuilds `report.json` from `windows.json`, so old runs
  get the new form.

## F-3, F-5: two documents (done)

- `docs/PHYSICS.md:1014`: the `hull` window's ratio is per unit of the ellipsoid's surface, and "Since DECISIONS 1110 neither this window nor `hull_fs`
  sets the multiplier: both carry the box keel and are reported only"; "the wave-making resistance that is refitted" became "in its row".
- `review/workorder/hr1.md`: "The coefficients (cd, the ratio, the share, the multiplier and sigma) and the GCI are those of the stand-alone case
  `hr_real1` (DECISIONS 1108, 1109) to four figures; the iteration count, the iterative scatter and the cell counts are not (`hr_real1`: 251
  iterations, scatter 1.71e-5, 1,888,769 and 286,507 cells), as two runs of the solver differ." Checked against DECISIONS 1108/1109 (cd 0.076697,
  `cd_hangar` 0.088909, ratio 0.86265, share 0.22961, multiplier 0.96846, sigma 0.02504, GCI 0.0590).
- No test (documents only); `test_config_docs.py` runs in the affected set.

## H-3: the member's turbulence and gust directions (not done: no two-line fix; for the lead to record)

- **Where:** `stage1._uas_forcing` takes the Mann turbulence's along-wind axis (`wdir`, `stage1.py:308`) and the gust fronts' direction (`wto`,
  `:315`) from `env.u10`, which `PerturbedEnv` does not override, so they are the analysis wind's; the advection speed `U` on line 304 is already the
  member's (`env.wind`). Separately, `SurfaceLayer.current_extra` (the diurnal jet, `surface.py:294`) and the rain lens (`surface.py:304`, its wind
  speed) read `env.u10` of the **inner** `GriddedEnv`: `PerturbedEnv.current` calls the wrapped environment, which calls its own surface layer with
  itself, so overriding `u10` on the wrapper would not reach them.
- **What it would take:** in `_uas_forcing`, take the direction per member from `env.wind(..., 10.0, t)` (an (M, 2) array) and give `gust_enu` and
  `gust_fronts` a per-member direction (both take one direction now); for the jet and the rain lens, pass the member's 10 m wind into
  `current_extra` / `rain_lens` through `PerturbedEnv.current`. It changes `stage1.py`, `subgrid.py`, `surface.py` and `perturb.py`, none of them in
  this batch, and moves the common-random-number pins of the UAS turbulence tests.
- **What it could move:** the angle between the turbulence axes or the gust fronts and the member's mean wind: the fitted direction bias (+6.4 deg
  mean, persistent sd 5.2 deg) plus the hourly noise (sd 24.6 deg, tau 8.6 h). A 1 to 3 m/s fluctuation misaligned by that much; no verdict is expected
  to move, not measured. The jet and rain lens use the unperturbed wind speed too (the member's +-0.56 m/s persistent and 1.46 m/s hourly speed errors
  do not reach them).

## G-1, G-2: the SITL accelerometer (done)

- `uas._Sim1.reply`: `ab = [sf . xb, sf . yb, sf . zb]` (`_axes(q)`, the body axes in the world frame), then the FLU -> FRD flip
  `[ab0, -ab1, -ab2]`. On the deck (`sf` = (0, 0, g), level) the value is unchanged.
- Test `test_g1_the_sitl_accelerometer_is_sent_in_the_body_frame_whatever_the_attitude`: facing north, accelerating east at 2 m/s2 reads
  [0, 2, -g]; facing east, nose 20 deg down, a vertical specific force g / cos 20 reads [-g tan 20, 0, -g]. Before: `assert False` from
  `np.allclose([2.0, -0.0, -9.80665], [0, 2, -g])`.
- **G-2 is half right, and a pin moved.** `test_uas.py::test_reply_is_ned_frd_with_the_field_order_the_parser_needs` uses the identity attitude and
  passes unchanged. `test_uas_exact.py::test_reply_is_the_state_in_ned_frd_with_the_clock_and_the_battery` does not: its `air()` keeps `_Sim1`'s start
  attitude, facing north, so it pinned the world vector with the flip, [0.5, -0.6, -g]. It failed on the change (`np.allclose([0.6, 0.5, -9.80665],
  [0.5, -0.6, -9.80665])` False) and now pins [0.6, 0.5, -g], the body-frame value (world east 0.5, north 0.6 is forward 0.6, right 0.5 facing north).
  Reason: G-1; the old value was the bug.
- This path feeds only the SITL receipts and L10; no stage flies a SITL member, no verdict moves.

## G-3: a Slocum pitch the model cannot fly (done)

- `glider.REQUIRED["slocum"]` gives `pitch_deg` the kind `range:0.05:60` (closed, as `slocum_steady`'s `ok`), so a Slocum file with a pitch outside
  0.05 to 60 degrees is a load-time `ValueError`: "slocum.yaml:params.pitch_deg: 65.0 must be a finite number from 0.05 to 60". The Seaglider keeps
  `angle90` (its path has no 60 degree cap); the shipped Slocum (26 deg) loads as before.
- Tests `test_g3_a_slocum_pitch_outside_the_flown_range_is_refused_at_load_naming_the_field[65.0, 89.0, 0.01]` (before: `Failed: DID NOT RAISE
  ValueError` for each) and `test_g3_the_shipped_slocum_and_a_seaglider_above_60_degrees_still_load` (passes before and after: the bound itself, 60,
  loads and flies; a Seaglider at 65 loads).
- **Moved pin:** `tests/test_platform_required.py` `CASES_R8_L1` row `("slocum", pitch_deg 120.0)`: the message's bound "above 0 and below 90" ->
  "from 0.05 to 60". Reason: the Slocum's kind changed by design. `test_r8_l1_every_angle_in_a_shipped_platform_file_has_a_bounded_kind` holds (a
  `range` kind is bounded).

## G-4: the `ensemble_stop` docstring (done)

- `cafe/pm/stats/sequential.py`: "`n_min` (`budget.N_MIN`: 73 for 4h and overnight, 32 for quick, 8 for ci, and lowered to `n_max` by the planner when
  the cap is smaller) stops it ending before that size".
- Test `test_g4_the_ensemble_stop_docstring_gives_the_minimum_sizes_the_budgets_have` (it also pins `budget.N_MIN`). Before:
  `AssertionError: assert ('73 for 4h and overnight, 32 for quick, 8 for ci' in ...)`.

## Verification

GATES_PLACEHOLDER

## For the lead's records

DECISIONS rows (one per decision):
1. H-1: The TAO mooring lift gives `coare.qair` the pressure in mb (`air['p'] / 100`); it was given Pa, so the mooring air was about 75 times too dry
   (q 0.00026 for 0.0198 kg/kg) and COARE's 4 -> 10 m lift 1.2 % low (median 1.0472 for 1.0601 on the demo window's 5,588 samples with an air state).
   On the hr1 TAO copy the fitted `wind_speed_bias` goes from N(-0.460, 0.569) to N(-0.430, 0.562) m/s (bound 0.957 -> 0.948; noise 1.461 -> 1.464
   m/s, tau 5.52 -> 5.51 h; direction unchanged to 1e-3 deg); DEMO_ROW_SENTENCE Test `tests/test_final_p.py::test_h1_...`.
2. H-2: The stability effect the TAO docstring, receipt and PHYSICS stated (neutral lift 2 to 3 % too large) was measured with H-1's humidity; it is
   0.9 % at the receipt's 6 m/s, 80 %, air = SST and a median 1.5 % (0.8 to 2.9 %) on the demo's mooring samples. Test `test_h2_...`.
3. F-2: One test, `whatif.has_3d_wind` (fields present and switch on), serves the five places that treat a UAS in the 3-D wind differently (amends
   1098: "when the environment has the 3-D wind" is now what the code tests). No demo number moves (its cache has `wrf3d.zarr`).
4. F-1: The contribution table has a fixed caption saying what each "yes" means (extends 1102).
5. H-4: The report prints a vehicle's failed members once, as a count with the first and last failure, not every instant under every window;
   `report.json` holds `forcing_at_windows.<vid>.failed` and no per-window `failed_at` (amends 219).
6. G-1: The SITL bridge sends the accelerometer in the body frame (it sent the world-frame specific force with only the FLU -> FRD flip).
   G1_ROW_SENTENCE
7. G-3: A Slocum `pitch_deg` outside 0.05 to 60 degrees is refused at load (the flight model's range); the Seaglider keeps (0, 90).
8. G-4: docstring only (no row needed; a CHANGELOG line).

CHANGELOG line: "Final review batch P: the TAO mooring wind is lifted to 10 m with the humidity in the right unit (the fitted wind bias moves by
+0.03 m/s); the 3-D wind test is one helper; the report captions the contribution table and counts failed members once; the SITL accelerometer is in
the body frame; a Slocum pitch above 60 degrees is refused at load."

**Documents outside my list that are now wrong** (the lead's to change):
- `docs/CREDIBILITY.md` L10 ("holds: touchdown 4 to 160 m from the ship in 4 trials"): see G-1 above for the sentence the measurement supports.
- `docs/CREDIBILITY.md` L19 and `QUESTIONS_FOR_LAB.md:89` quote the 14-mooring fit (0.569, bound 0.957): with H-1 fixed it is 0.562, bound 0.948, mean
  -0.430 (the per-run figure the page prints comes from the run's own fit, so new runs are right by themselves).
- DECISIONS rows that quote the fitted means (182, 209, 589, 804, 805 and the demo rows) are records of those runs and stay; the new row says they
  were measured with H-1.

## Not verified

NOT_VERIFIED_PLACEHOLDER
