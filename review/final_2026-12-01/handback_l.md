# Hand-back, batch L: a boat's launch pose (final review 2026-12-01)

Branches: `fin-l` (the launch pose, as ruled) and `fin-l-depth` (cut from `fin-l`, one more commit: the second cause, below). Worktrees
`../cafe-fin-l`, `../cafe-fin-l-depth`; unchanged code `../cafe-fin-l-base` (mission-story at 1857a3f).

## First, the deviation: the launch pose is half the cause; the bigger half is `_float_depth`

Measured, not assumed (`probes/l_forces.py`, `probes/l_forces.txt`): **in calm water, at the depth `_float_depth` gives, the Skiff is lifted by
2.15 times its weight, the Tern by 1.19 times.** `_float_depth` bisects the CoG depth with one `dyn.Dynamics`, calling `panel_forces(..., calm, 0.0)`
at every step. `panel_forces` caches the wave field, including which panels can be wet (`live`, those below the crest at the pose of the refresh),
for `WAVE_EVERY` = 0.15 s of simulated time. Every bisection step is at t = 0 with the same `calm` object, so the cache of the first pose (CoG
0.06 m above the surface) is kept for all 50 steps: the panels dry there stay dry (`eta = -inf`, pressure 0) however deep the hull goes, and the
bisection settles where the remaining panels carry the weight. Result: the Skiff's CoG at 0.183 m (NED) instead of 0.065 m, which leaves its deck
(0.212 m above the CoG) 0.03 m above the surface instead of about 0.15 m: it starts nearly awash. The Tern: 0.019 m instead of 0.001 m. Cleared cache: 0.0647 m, where calm water
lifts exactly its weight (1.000) and which matches its geometry, draft - KG = 0.062 m (`geom.hydrostatics`).

So at t = 0 the Skiff is pushed up by 2 to 2.4 times its weight even where the sea at its start is level (samples 1 and 5 below, wave elevation
-0.014 m and -0.010 m: 1.93 and 2.06 times its weight), and the crest samples (+0.14 m) are pushed under further, to 2.24 and 2.38: those two capsized.

What each remedy does, same mission, same weather, same seeds (`probes/l_launch.py`, the four `probes/l_launch_*.txt`):

| Skiff, 8 samples | unchanged | launch pose only (`fin-l`) | depth only | depth + launch pose (`fin-l-depth`) |
|---|---|---|---|---|
| capsized | 2 / 8, both at t = 0.44 s | 0 / 8 | 0 / 8 | 0 / 8 |
| vertical water force at the first step / weight | 0.30 to 2.38 | 1.89 to 2.63 | 0.05 to 2.27 | 0.79 to 1.48 |
| largest roll in the first 10 s, per sample | 3.6 to 73.4 deg | 3.6 to 56.9 | 4.9 to 51.0 | 4.6 to 15.2 |
| median of the maximum roll (`max_roll_deg_p50`) | 26.9 deg | **37.2** | 26.0 | 12.3 |
| verdict, reasons | NO-GO; hold error over 10 m 86 %, capsized 14 % | NO-GO; hold error 100 % | NO-GO; hold error 100 % | NO-GO; hold error 100 % |

The launch pose alone removes the two capsizes here but not their cause: the Skiff still starts at twice its weight of lift in every sample, its
first-10 s roll still reaches 57 degrees, and its median maximum roll gets worse (26.9 to 37.2), because the boat, still 0.12 m too deep, is now
also carried into each trough instead of sometimes sitting above it. **I recommend merging `fin-l-depth` (which holds `fin-l`), not `fin-l` alone.**
You said not to add a second remedy and to change nothing when the cause is something else, so the `_float_depth` change is on its own branch with
its own test, not in `fin-l`; it is one line.

## The measurements

Real weather on the worker (`/work/wrf`, 2023-03-07 17:00, 10 N 95 W), the stored designs `/work/designs/sample-wigley` and `sample-tern`,
`CAFE_OCEAN=0` (nothing written under `/work`), seed 0, 8 samples, a goto of 200 m north and a 2 min hold, `max_hours` 0.25. Without the wave
model (`CAFE_OCEAN=0`) the sea is the wind sea, Hs 0.32 to 1.19 m (median 0.81), not the 1.76 m of your staging run; I did not run with the wave
model because it downloads into the shared `/work`.

Per sample, unchanged code (`l_launch_before.txt`): wave elevation at the start at t = 0, the CoG's height (up) against mean sea level, vertical
water force at the first step over the weight, largest roll in the first 10 s and after (while alive), and the failure.

| b | Hs | eta(0) | CoG up | lift / weight | roll 0-10 s | roll after | failed |
|---|---|---|---|---|---|---|---|
| Skiff 0 | 0.75 | +0.146 | -0.183 | 2.38 | 73.4 | - | capsized at 0.44 s |
| Skiff 1 | 0.88 | -0.014 | -0.183 | 1.93 | 26.8 | 9.0 | |
| Skiff 2 | 1.19 | -0.114 | -0.183 | 1.06 | 7.1 | 15.8 | |
| Skiff 3 | 0.71 | +0.138 | -0.183 | 2.24 | 72.4 | - | capsized at 0.44 s |
| Skiff 4 | 0.61 | -0.237 | -0.183 | 0.30 | 27.0 | 16.4 | |
| Skiff 5 | 1.02 | -0.010 | -0.183 | 2.06 | 43.7 | 13.1 | |
| Skiff 6 | 0.32 | -0.139 | -0.183 | 0.94 | 4.5 | 8.3 | |
| Skiff 7 | 1.06 | -0.059 | -0.183 | 1.34 | 6.8 | 10.0 | |
| Tern 0 | 0.75 | +0.146 | -0.019 | 2.49 | 5.2 | 8.6 | |
| Tern 1 | 0.88 | -0.014 | -0.019 | 0.92 | 8.9 | 10.1 | |
| Tern 2 | 1.19 | -0.114 | -0.019 | 0.33 | 3.6 | 6.2 | |
| Tern 3 | 0.71 | +0.138 | -0.019 | 2.29 | 8.8 | 12.1 | |
| Tern 4 | 0.61 | -0.237 | -0.019 | 0.22 | 10.0 | 13.5 | |
| Tern 5 | 1.02 | -0.010 | -0.019 | 1.09 | 8.0 | 10.7 | |
| Tern 6 | 0.32 | -0.139 | -0.019 | 0.14 | 7.3 | 11.7 | |
| Tern 7 | 1.06 | -0.059 | -0.019 | 0.31 | 5.4 | 8.6 | |

Depth + launch pose (`fin-l-depth`, `l_launch_depth_launch.txt`): the CoG starts at the surface's height (CoG up = eta(0) - 0.065 for the Skiff,
eta(0) - 0.001 for the Tern) with the water's velocity (equal to the orbital velocity to the printed 3 decimals in every sample).

| b | Skiff CoG up | lift / weight | roll 0-10 s | roll after | Tern CoG up | lift / weight | roll 0-10 s | roll after |
|---|---|---|---|---|---|---|---|---|
| 0 | +0.081 | 0.91 | 4.6 | 11.3 | +0.145 | 0.82 | 4.3 | 9.1 |
| 1 | -0.078 | 0.92 | 4.9 | 9.0 | -0.014 | 0.87 | 8.5 | 10.7 |
| 2 | -0.178 | 1.02 | 10.3 | 14.2 | -0.114 | 1.07 | 4.9 | 6.8 |
| 3 | +0.074 | 0.92 | 11.1 | 16.2 | +0.138 | 0.78 | 7.2 | 12.3 |
| 4 | -0.302 | 1.48 | 15.2 | 13.9 | -0.238 | 1.65 | 9.0 | 14.4 |
| 5 | -0.075 | 1.02 | 7.9 | 13.2 | -0.011 | 1.01 | 6.0 | 10.6 |
| 6 | -0.204 | 1.16 | 5.5 | 8.8 | -0.140 | 1.24 | 5.3 | 9.7 |
| 7 | -0.124 | 0.79 | 6.2 | 10.2 | -0.060 | 0.68 | 3.8 | 8.4 |

No sample capsizes in either robot on either branch, at any time in the run. The Skiff's largest roll after the first 10 s is 8.8 to 16.2 degrees.
The lift at the first step is not exactly 1 in the deep troughs (sample 4, 1.48 and 1.65): below mean sea level the wave model's dynamic pressure
decays with depth (`exp(k z)` per component, with components up to 3.5/Tp), so in a trough the pressure on the hull is more than the hydrostatic
pressure under the local surface. That is the wave model, which I did not touch.

Mission verdicts and median maximum roll, the four variants:

| | unchanged | launch only | depth only | depth + launch |
|---|---|---|---|---|
| Skiff | NO-GO, p 0; nominal "capsized"; hold error over 10 m 86 %, capsized 14 %; roll p50 26.9 | NO-GO, p 0; hold error 100 %; 37.2 | NO-GO, p 0; hold error 100 %; 26.0 | NO-GO, p 0; nominal "hold error over 10 m"; hold error 100 %; 12.3 |
| Tern | MARGINAL, p 0.857; hold error 14 %; 10.4 | MARGINAL, 0.857; 10.6 | MARGINAL, 0.857; 10.4 | MARGINAL, 0.857; hold error 14 %; 10.2 |

The Skiff stays NO-GO after both fixes: every sample misses its 2 min hold by more than 10 m. I did not look into why (outside this batch); its
spec says `design_category="D"`, "a tank model, so sheltered water only", and this sea is open water at Hs 0.3 to 1.2 m.

## Changes

`fin-l`, commit b6f16f5:
- `cafe/mission.py`: new `_launch_on_sea(st, waves)`, called by `World.__init__` for a boat right after its waves are built: CoG depth shifted
  by the wave elevation at its position at `st.t` (0), and body velocity set to the orbital velocity there, evaluated exactly as `World.tick`
  evaluates the flow (at the CoG's height, NED). Orientation stays level (the wave slope at the start is not followed; about 4 degrees at most
  for these seas, not measured).
- `cafe/emulator.py`: `Sim.__init__` calls the same function for a boat after its waves are built (the same two lines). `self.home` stays the
  calm-water point.
- `cafe/live.py`: builds a `World`, so it has the fix with no change. Same defect before: yes (and the `_float_depth` one).

`fin-l-depth`, one commit on top: `mission._float_depth` sets `d._wave = None` before each `panel_forces` call. It reaches `World` (every boat),
`emulator.Sim` (every boat in the SITL emulator) and `tests/test_final_s.py::test_a7` (which sets a Skiff at `_float_depth`; it still passes).

## Tests (`tests/test_final_l.py`), each seen failing on the unchanged code (`../cafe-fin-l-base`, worker directory `pm_finl_b`)

| test | before |
|---|---|
| `test_l1_a_boat_in_a_world_starts_on_the_surface_at_its_position_moving_with_the_water` (Skiff, Hs 1.76 m, 8 samples) | `Mismatched elements: 8 / 8`, CoG at -0.1824 m in every sample against the surface heights 0.159, -0.210, ... |
| `test_l2_the_tender_skiff_is_not_thrown_over_in_its_first_seconds` (seed 3, Hs 1.76 m, the first 3 s) | `(array(['', '', '', '', '', '', '', 'capsized']), array([ 6.8, 24.1, 9., 9., 4.3, 10.3, 18.7, 74. ]))` |
| `test_l3_the_emulator_starts_a_boat_the_same_way` | `Mismatched elements: 1 / 1`: -0.1824 against 0.4569 |
| `test_l4_a_boat_set_at_its_calm_water_depth_floats_at_its_weight` (`fin-l-depth` only) | `np.float64(2.1520365015714447)`: calm water lifts 2.15 times the weight |

The seed for l2 comes from `probes/l_search.py` (`l_search.txt`): over Hs 0.75 and 1.76 m and mission seeds 0 to 3, the synthetic sea (no wind,
no current) capsized the Skiff in its first 3 s once (Hs 1.76, seed 3, 1 of 8, 74 degrees); launch only 17, depth only 61, both 19 degrees there.
l2 would also pass with the depth fix alone; l1 and l3 pin the launch pose.

Test runs (`probes/l_readers.sh`: every test file that reads `cafe.mission`, `cafe.emulator` or `cafe.live`, directly or through `app`, `story`,
`reach`, `receipts` or `uas`: `test_final_l`, `test_final_s`, `test_final_h`, `test_final_v`, `test_reach`, `test_receipts`, `test_story`, `test_dyn`,
`test_uas`, `test_audit`, `test_round16_pb`, `test_round17_c`, `test_round20_m`, `test_round21_c`, `test_round21_d`, `test_round21_e`, `test_round21_m`,
`test_round22_d`, `test_round23_d`), then `ruff check cafe/pm tests`:
- `fin-l`: 1,773 passed, 0 failed, pytest rc 0; ruff rc 0 (`probes/l_readers_fin-l.txt`).
- `fin-l-depth`: 1,774 passed (l4 added), 0 failed, pytest rc 0; ruff rc 0 (`probes/l_readers_fin-l-depth.txt`).

## What it could break, and what I checked

- Boats ignore the target depth (`ctrl.velocity_cmd` zeroes the z error for a USV), so a goto's `_p[2]` and `hold_at[2]`, still the calm-water
  depth, steer nothing.
- The boat's speed at t = 0 is now the water's (up to 0.85 m/s in heave at Hs 1.2 m): the telemetry `spd` of the first row and anything
  that reads `st.v` at the start see it. `story.SETTLE_S` keeps the first 10 s out of the peaks either way.
- `emulator.Sim`: the position reported to the autopilot is relative to `home` (the calm-water point), so a boat now reports a height of eta(0)
  at the start instead of 0; ArduRover does not hold a height.
- The probes' wall times: 133 s / 75 s (Skiff / Tern) unchanged, 84 s / 110 s launch only, 81 s / 108 s depth + launch; noisy on a shared machine, not a measurement of cost.

## Siblings

- `emulator.py`: same defect (both), fixed by the same calls.
- `live.py`: through `World`, fixed.
- `receipts.py:160` calls `panel_forces(..., CALM, 0.0)` once on a fresh `Dynamics`: not affected. `receipts.py` receipt 6 sets the Skiff at
  `draft - KG` from `geom.hydrostatics`, not at `_float_depth`, which is why the receipts never showed it.
- `dyn.Dynamics.panel_forces` in a run: the same cache keeps the set of panels that can be wet for 0.15 s. In a run that is the intended
  trade (a panel above 1.1 times the largest crest cannot be wet), but a panel that is above it at a refresh and goes under it before the next
  one gets no pressure until then. I did not measure whether that ever happens (a boat would have to sink by more than the gap above the crest
  in 0.15 s). Not changed.

## For DECISIONS.md and CHANGELOG.md

- DECISIONS (launch pose): "A boat starts on the sea it is in: at its calm-water depth below the instantaneous surface at its start point and
  moving with the water there (`mission._launch_on_sea`, from `World.__init__` and `emulator.Sim`), not at mean sea level at rest. Before, the
  Skiff, set 0.15 m under a crest, capsized at 0.44 s in 2 of 8 samples of a 200 m goto at 10 N 95 W on 2023-03-07 17:00."
- DECISIONS (`_float_depth`, if `fin-l-depth` is merged): "`_float_depth` clears the panel-force cache at every bisection step. It kept the wet
  panel set of its first pose for all 50 steps, so the Skiff floated 0.118 m too deep (calm water lifting 2.15 times its weight, 0.03 m of freeboard) and
  the Tern 0.018 m (1.19 times); now 1.000 for both, and the Skiff within 1 cm of draft - KG from `geom.hydrostatics` (test l4)."
- Amend 1115 (if both are merged): "The first-step lift on a boat is now 0.8 to 1.5 times its weight (Skiff and Tern, 8 samples, Hs 0.3 to
  1.2 m), from 0.1 to 2.5 before; the first-10 s roll of the Skiff is at most 15 degrees, from 73. The settling that remains is the rotors'
  spin-up and the wave model's trough pressure; `SETTLE_S` is unchanged." (If only `fin-l` is merged: the Skiff's first-step lift is 1.9 to
  2.6 times its weight; the settling is not removed.)
- CHANGELOG: "Boats start on the wave surface at their position, moving with the water, and at the depth where calm water carries their
  weight: the example Skiff no longer capsizes in its first second (batch L)."

## Documents outside my list that now say something wrong

- `HANDOFF.md`: "capsizes in its first second in the nominal run ... seen, not looked into" -> "the Skiff's first-second capsize was the start
  pose: set 0.12 m too deep by `_float_depth` (a stale panel-force cache) and at mean sea level at rest in a wave (DECISIONS <n>); fixed. It is
  still NO-GO: every sample misses its 2 min hold by more than 10 m (not looked into)."
- `DECISIONS.md` 1115 and `docs/MISSION_DATA.md:75`: "a boat set down on a wave read 5,590 N and 2 g at t = 0" describes the old start; with
  both branches, a boat is set on the wave. Suggested: "(a boat starts on the wave at its calm-water depth, but the wave model's trough pressure
  still lifts it by up to 1.5 times its weight at t = 0; rotors spin up)".

## Not verified

- The staging run's sea (Hs 1.76 m from the wave model): not reproduced on the worker (it would download into `/work`). The tests use a
  synthetic Hs 1.76 m sea instead.
- `mypy cafe/pm`: not run, no file under `cafe/pm` changed.
- The SITL emulator with a boat was not run end to end; only `Sim.__init__` is tested (l3).
- Other boat designs than the two samples (any user design goes through the same `_float_depth`; how far each moves is not measured).
