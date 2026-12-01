# Batch S hand-back: the story, the telemetry and the mission rules

Branch `fin-s` (cut from `mission-story` at 8d137f7), worktree `/Users/aaroh/Downloads/everything/cafe-fin-s`. Files changed: `cafe/story.py`,
`cafe/mission.py`, `cafe/dyn.py`, `cafe/ocean.py`, `cafe/app.py` (only `_add_story`, `drone_csv` and a new helper `_robot` between them, inside lines
493 to 553), `docs/MISSION_DATA.md`, `tests/test_story.py`, new `tests/test_final_s.py`, probes in `review/final_2026-12-01/probes/s_*`.

## Deviations from the ruling

None in the code. Two measured facts to know before the records are written:

- **B-1 does not always fail the run.** The reviewer read "every run fails"; measured, that is true only for a slow robot. A quad that follows a boat
  for 4 min and then holds flies back to its start (168 m) inside the 30 s settling window, so its hold error was 0.25 m before and after and the
  verdict did not move; only where it holds moved (0.0 m from its start before, 168.3 m after). A boat that follows a sub for 5 min and then holds had
  a hold error (p95, median of runs) of 345.0 m before and 8.7 m after (nominal 359.0 m to 9.2 m). In that mission the verdict stayed NO-GO both ways,
  because the boat's follow leg fails first ("follow error over 10 m", follow err95 19.4 m), which hides the hold leg's reason.
- **B-7 did not move a hovering quad's hold error.** Hovering, the airspeed is about the wind speed, so the two arguments agree: quad hold 10 min in
  the real weather, err95 p50 0.23 m and nominal 0.25 m, before and after. It changes the gust realisation of a quad that flies (see the numbers moved).

## Per finding

| finding | state | what changed |
|---|---|---|
| A-1, B-6 | done | `mission._telemetry`: `thr` is the largest **propeller** command (`d.dyn.a_prop`), `None` with no propeller (0 for a dead or held robot with one). `World.tick`: `d.sat` counts propellers only, and only samples alive and not parked (a dead robot's command is zeroed by `dyn.step`, a parked one is put back: neither flies with it). `story.events` takes a null `thr`; texts "A motor is at full power" / "No motor is at full power any more". `saturated_frac` is read by nothing (grep of `cafe/`, `cafe/static/`, `tests/`, docs: only `mission.py`). |
| A-7 | done | `Dynamics.actuator_forces` sets `self._fprop` (the propellers' summed force, a quad's rotor drag included) in its propeller branch; `step` zeroes it first (so `tests/test_dyn.py`'s `Forced` subclass, which overrides `actuator_forces`, still runs) and returns `thrust=self._fprop`, `surf=Fa - self._fprop`. No arithmetic of the dynamics changed: `Fa` is used exactly as before. Track `f` gains `surf`; CSV gains `surfaces_{x,y,z}_n` after the drag columns. |
| A-2 | done | `story.REASONS`: one tuple of (reason start, ends the run) pairs for the 8 reasons `_limits` sets. "Stopped: <reason>" only for capsized, ran aground, battery empty, hit the water; otherwise "Fails here: <reason>. It carries on."; an unclassified reason (none today) reads "Fails here: <reason>" with no claim either way. The test parses `_limits` with `ast` and fails on a reason that is not classified, or a class no reason uses. An `end` line follows a carry-on failure when the legs finish; after any failure with unfinished legs there is still no "Ran out of time" line (unchanged, as before). |
| A-3 | done | `spd` = horizontal speed of `R(q) v` (world frame). `spd_w` unchanged (3-D through the fluid). |
| A-4 | done | Held (zeros, `g` null): a parked robot and a dead quad. A dead boat or sub: real `spd`, `spd_w`, `g`, `f`; `pw` 0; `thr` 0 (null with no propeller). Docstring and document corrected. |
| A-6 | done | "Deepest point" for any sub whose deepest point is more than 2 m down; "Dives below 2 m" only when it starts above 2 m. |
| A-11, E-2 | done | `_summary` stores `kind=v.kind` and `battery_wh=float(cap[0])`. `app._robot(r, spec)` reads them first and falls back to the design's `spec.json`; used by `_add_story` and `drone_csv`. |
| A-13 | done | `events` starts from leg 0 at the first row: a leg that ended in the first tick gets its `leg` and `arrive` lines at the first row. |
| B-1 | done | `_advance_legs`: `hold_at` is set when a goto **or a follow** leg finishes. A hold after a hold keeps the same point (unchanged). |
| B-3 | done | `_summary`: a sample with no error point for a hold or follow leg (`per` NaN) is not judged (`nan_to_num(per, nan=-inf)`); `err95_m_p50` stays `None`. Only samples that finished every leg reach this test with an empty reason, so a sample that never reached the leg keeps its own reason. |
| B-7 | done | `World.tick`: `Gusts.step` is given `|R(q) v - wind|`, the quad's airspeed. |
| B-8 | done | `ocean.currents`: the floor is the level above the first dry one (the last wet level); land (no wet level) stays level 0 as before. Message: "hit the seafloor (the ocean model's last wet level here is about N m)". The cached slices store no floor (it is computed after the cache), so cached boxes get the new floor at once. |
| A-5, A-9, A-12 | done (document) | `docs/MISSION_DATA.md`: peaks are the largest of the once-a-second readings (a lower bound; `max_roll_deg_p50` can be larger); the nominal run has no Monte Carlo errors but one random realisation of waves and gusts; weight is `(mass + trim) * 9.81` along world down, with a glider's launch trim. |
| A-8 | not mine | README sentence below, for the lead. |
| A-10 | done | `tests/test_final_s.py`: `rows` against `COLUMNS` with a distinct value per column, `_telemetry` on stubs (running, dead boat, dead quad, parked, glider, fin hard over), small-`World` runs (glider, short hold, gusts). `tests/test_story.py`: the sort assertion that could not fail is replaced by the exact order of the kinds; a new test where every peak series varies and peaks at its own second. |

## Tests: each failed on the unchanged code (8d137f7, worker directory `pm_fins_b`) with

All 30 new or changed failing tests were run against the unchanged checkout; 13 pass there (the "Stopped" cases that stay "Stopped", the shallow-sub
and older-run checks, and the unchanged tests of `test_story.py`), which is right: they guard what must not move.

| test | message before |
|---|---|
| `test_a1_throttle_is_the_largest_propeller_command_not_a_fin_hard_over` | `assert 1.0 == 0.4` |
| `test_a1_a_robot_with_no_propeller_has_no_throttle` | `assert 1.0 is None` |
| `test_a1_a_glider_in_a_small_world_has_no_throttle_no_full_power_and_no_saturation` | `assert (30 >= 25 and False)` (thr 1.0 on every row) |
| `test_a1_a_track_with_a_null_throttle_gets_no_limit_lines_and_no_error` | `story.py:138: TypeError: '>=' not supported between instances of 'NoneType' and 'float'` |
| `test_a1_the_limit_lines_make_no_claim_of_a_cause`, `test_story.py::test_full_power_stretches_and_peaks` | the old "Motors at full power: it cannot go faster here" texts |
| `test_a7_thrust_plus_surfaces_is_the_old_actuator_force[torpedo, glider, wigley, quad]` | `KeyError: 'surf'` |
| `test_a2_every_reason_limits_can_set_is_classified_once_and_no_class_is_stale` | `AttributeError: module 'cafe.story' has no attribute 'REASONS'` |
| `test_a2_the_fail_line_says_stopped_only_...[rated depth, statically unstable, seafloor]` | `assert [(100.0, 'Sto...')] == [(100.0, 'Fai...carries on.')]` |
| `test_a3_speed_over_the_ground_is_horizontal_in_the_world_frame` | `assert 5.0 == 3.0` |
| `test_a4_a_dead_boat_drifts_and_shows_it_with_no_power_and_no_throttle` | `assert (0.0 == 3.0)` (spd 0 while drifting) |
| `test_a4_a_parked_robot_and_a_dead_quad_are_held[3 cases]` | the `f` dict lacks `surf` (the held values themselves were already right) |
| `test_a4_a_running_robot_reports_power_and_every_force` | `KeyError: 'surf'` |
| `test_a6_a_sub_that_starts_below_2_m_gets_its_deepest_point` | `assert [] == [(20.0, 'Deep...the surface')]` |
| `test_a13_a_leg_finished_before_the_first_record_gets_its_arrive_line_at_the_first_row` | the list at t = 1 lacked the `leg` and `arrive` lines of leg 0 |
| `test_a10_rows_put_every_value_under_its_own_column` | the column lists differ (no `surfaces_*`) |
| `test_a10_an_old_row_has_empty_surfaces` | `KeyError: 'surfaces_x_n'` |
| `test_a11_a_run_whose_design_was_deleted_keeps_its_kind_and_battery` | `'Starts at 10...00, -95.00000' == 'Starts at 10...w the surface'` (kind lost) |
| `test_a11_summary_stores_the_kind_and_the_nominal_capacity` | `KeyError: 'kind'` |
| `test_b1_a_hold_after_a_follow_holds_where_the_follow_ended` | `assert (1 == 1 and False)` (hold_at stayed at the start) |
| `test_b3_a_hold_of_30_s_or_less_is_not_judged` | `assert (True and False)` (nominal_ok False: "hold error over 3 m") |
| `test_b7_the_gust_process_is_given_the_quads_airspeed` | `assert 0.0 > 3.0` |
| `test_b8_the_seafloor_is_the_last_wet_level` | `array([[20., nan,  0.]])` (20 m, the first dry level) |

After the change: `tests/test_final_s.py` and `tests/test_story.py`, 43 passed, rc 0; `ruff check cafe/pm tests` clean. `mypy cafe/pm`: not run, no
file under `cafe/pm` changed. The readers of the changed names, run together on the changed code (`probes/s_readers.sh`): `test_final_s`, `test_story`, `test_dyn`, `test_reach`,
`test_round22_d`, `test_round23_d`, `test_round21_c`, `test_round21_e`, `test_round20_m`, `test_round21_d`, `test_round21_m`, `test_round16_pb`,
`test_receipts`, `test_audit`: 1,516 passed, 0 failed, rc 0.

## Numbers that moved (measured on the worker: real weather `/work/wrf` 2023-03-07 17:00, the sample designs in `/work/designs`, `CAFE_OCEAN=0`, seed 0; same probe on both checkouts: `probes/s_missions.py`)

| mission | quantity | before | after |
|---|---|---|---|
| example (remora, tern, gnat, 8 samples, 15 min) | every verdict and p_success | remora MARGINAL 1.0, tern NO-GO 0.286, gnat MARGINAL 1.0, fleet NO-GO 0.286 | the same |
| | remora: thr rows at full / timeline | 2 of 901 / no depth line | 0 / "Deepest point: 20.0 m below the surface" at t = 0 (it holds at its start depth) |
| | remora: thrust peak | 9.7 N at 349 s | 8.4 N at 351 s (propellers only; the fins' share is now in `surf`) |
| | remora: `saturated_frac` | 0.0014 | 0.0 |
| | tern: thrust peak | 79.7 N | 80.6 N (props only, without the skegs) |
| | tern: `saturated_frac` | 0.8472 | 0.7916 (props only, parked time no longer counted) |
| | tern: full-power stretches | 22 (same rows) | 22; only the texts changed |
| | tern: mean `spd` | 0.675 m/s | 0.607 m/s (horizontal) |
| | gnat (B-7, a quad that flies): thrust peak, g peak | 26.6 N, 1.53 g at 41 s | 21.6 N, 1.23 g at 41 s (another gust realisation; one sample, not a trend) |
| | gnat: drag peak; power peak | 2.4 N at 32 s; 398.2 W | 2.6 N at 31 s; 419.5 W |
| glider (Petrel, 4 samples, 30 min) | thr rows / `saturated_frac` | 1801 of 1801 at full / 1.0 | null on all / 0.0 |
| | timeline | "Motors at full power: it cannot go faster here" at 0 s; "Largest thrust: 5.5 N"; no depth line | no limit line; no thrust line (thrust_n peak 0.0); "Deepest point: 101.6 m below the surface" at 468 s |
| | mean `spd` | 0.393 m/s | 0.327 m/s (the dive and climb no longer count) |
| quad hold 10 min (8 samples) | hold err95 p50 / nominal (B-7) | 0.23 m / 0.25 m | 0.23 m / 0.25 m |
| | mean `spd` | 0.06 m/s | 0.02 m/s |
| short hold (quad, goto then hold 0.5 min, 4 samples) | verdict (B-3) | NO-GO 0 %, "hold error over 3 m" in every run | MARGINAL 100 % (3 runs, too few for GO) |
| follow then hold, quad (B-1) | where it holds | back at its start (0.0 m) | where the follow ended (168.3 m from its start); hold err95 0.25 m both |
| follow then hold, boat (B-1) | hold err95 p50 / nominal | 345.0 m / 359.0 m | 8.7 m / 9.2 m; verdict NO-GO both (the follow leg fails first) |
| every run | `kind`, `battery_wh` in the result | absent | uav 111.0, usv 3000.0, uuv 1000.0 |
| B-8, every cached HYCOM slice on the worker (28 files, `probes/s_floor.py`) | seafloor depth of the 4,339 sea columns whose bottom is inside a slice | the first dry level | 1 level shallower: by 2 m (171 columns), 3 m (111), 5 m (1,180), 10 m (978), 25 m (529), 50 m (1,370); median 10 m |

Not measured: a mission that reaches the seafloor (none of the probes goes near the bottom), a dead boat or sub in a real run (none died), and A-13
in a real run.

## What the change could break, and what I checked

- **The page (`cafe/static/app.js`)** reads `r.spd`, `r.spd_w`, `r.f?.thrust`, `r.thr` and the event `kind`s; no event text is parsed (grep for
  "Motors", "Stopped", "full power": none in `cafe/static/`). The other builder codes against `kind`, `battery_wh`, `f.surf` and a null `thr`:
  those exact names. The "thrust" cell now shows the propellers only.
- **CSV consumers:** three new columns between `drag_*` and `fluid_*` move the later columns by three. Nothing in the repo reads the CSV by position.
- **`dyn.step` callers:** only `mission.World.tick` reads `forces`; `tests/test_dyn.py`'s `Forced` overrides `actuator_forces` and still runs
  because `step` zeroes `_fprop` before the call (test_dyn in the reader run).
- **`_limits` reason text for the seafloor** changed; `_advice` never matches it; `story.REASONS` matches it by its start "hit the seafloor", and
  old runs' text ("about N m deep here") still matches.
- **Hold after follow:** `hold_at` also moves for a follow leg; `_targets` and the error goal read it only on a hold leg and after the last leg
  (a loitering sub's circle). A finished robot that last flew a follow now parks its target where the follow ended, not at an older goto point: it is
  frozen there anyway.
- **B-3:** a sample with an all-NaN error column reaches the judgement only after every leg finished with no other reason, so no earlier failure is
  hidden.
- **B-7:** one `quat_to_R` per quad substep (B samples) more; not timed separately. The probe wall times on the changed code were 0 % to 5.5 %
  longer (quad hold 310 s to 327 s, example 678 s to 700 s), on a shared machine whose load was about 4; not separated from that noise.
- **B-8:** missions near the bottom can now fail "hit the seafloor" that passed (the bottom moves up by one level gap); stated in the message.

## For the lead: DECISIONS rows

1. The throttle (`thr`), its full-power timeline lines and the saturation (`saturated_frac`) are taken over propellers only; a robot with no
   propeller has a null throttle; saturation counts only samples alive and not parked. The lines say "A motor is at full power" / "No motor is at full
   power any more" (no claimed cause). (A-1, B-6)
2. The track's `f.thrust` is the propellers (a quad's rotor drag included) and `f.surf` everything else the actuators make (fins, rudders, wings,
   skegs, buoyancy engine); thrust + surf is the force the dynamics apply, unchanged; the CSV gains `surfaces_{x,y,z}_n`. (A-7)
3. A failure that does not end the run (below rated or collapse depth, hit the seafloor, statically unstable) reads "Fails here: ... It carries on."
   and "Stopped:" is kept for capsized, aground, battery empty, a quad in the water; `story.REASONS` classifies them and a test closes the class
   against `_limits`. The timeline names the first failure only. (A-2)
4. `spd` is the horizontal speed over the ground in the world frame; `spd_w` stays the 3-D speed through the fluid. (A-3)
5. A dead boat or sub drifts and its telemetry shows it (speed, g, forces), with no power and no throttle; a finished robot and a dead quad are held.
   This amends DECISIONS 1115's "held where it stopped". (A-4)
6. "Deepest point" for any sub deeper than 2 m, "Dives below 2 m" only when it starts above it. (A-6)
7. A mission result stores each robot's `kind` and `battery_wh` (the nominal capacity); the app falls back to the design's `spec.json` only for older
   runs. (A-11, E-2)
8. A leg that ends in the first tick gets its lines at the first row. (A-13)
9. A follow leg's end is the hold point of a following hold, as a goto's is. Measured: a boat's hold error 345 m to 8.7 m; a quad's verdict
   unchanged (it flies back inside the settling time). (B-1)
10. A hold or follow sample with no error point (30 s or less) is not judged; its err95 stays null. (B-3)
11. The Dryden gust correlation time uses the quad's airspeed, not the wind speed. A hovering quad's hold error did not move (0.23 m). (B-7)
12. The HYCOM seafloor is the last wet level (conservative), and the message says so. (B-8)
13. `docs/MISSION_DATA.md` states the once-a-second peaks, the nominal run's random waves and gusts, the glider's trimmed weight, the forces
    missing from `f`, and how runs from 2026-11-30 differ. (A-5, A-9, A-12)

## For the lead: CHANGELOG line

Mission telemetry and timeline: throttle and saturation over propellers only (no more "full power" gliders), thrust split into propellers and
surfaces (new `f.surf`, CSV `surfaces_*`), horizontal ground speed, a dead boat or sub shown drifting, "Stopped" only for failures that end the run,
the deepest point of a sub that starts deep, `kind` and `battery_wh` stored in the result, a hold after a follow holds where the follow ended, short
holds not judged, gusts timed by the quad's airspeed, the seafloor at HYCOM's last wet level (final review 2026-12-01, batch S).

## Documents outside my list that are now wrong

- **README.md, "Forces and telemetry" bullet (A-8):** replace "the thrust, drag, water (buoyancy and wave) and wind force vectors in body axes, with
  their peaks" by "the propeller thrust, the force of the fins, wings, rudders and skegs, the drag, water (buoyancy and wave) and wind force vectors in
  body axes, with peaks of thrust, drag, g-load, roll, speed and power". In the "What happens, in order" bullet, "a stop and its reason" becomes "a
  failure and whether the robot stops".
- **DECISIONS 1115** says a finished or dead robot is held where it stopped: only a finished robot and a dead quad are (row 5 above).
- **Sibling outside my files, `cafe/emulator.py:133`** (batch V owns that file): the same B-7 mistake, `Gusts.step(..., np.array([sp]))` with `sp`
  the wind speed. The change: `air = np.linalg.norm(dyn.bmv(dyn.quat_to_R(st.q), st.v) - w, axis=1)` and pass `air` (check `dyn` is imported there).
  Not made, not tested.

## Not verified

- The full suite (the lead runs it). Coverage is not gated for these files (none under `cafe/pm`).
- A real mission where a sub reaches the seafloor, or where a boat or sub dies, so the drift telemetry and the "carries on" line are tested on stubs
  and hand-made tracks only.
- The live session (`cafe/live.py`): it does not call `_telemetry` or `story`; its `external` leg still does not set `hold_at` when it ends (it never
  ends in `_advance_legs`).
- `"Deepest point: 20.0 m"` at t = 0 for a sub that holds its start depth is what the ruling asks for; it reads oddly, and a lead may prefer to show
  it only when the deepest point is below the start depth.
