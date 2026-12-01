# Reviewer A: the new commit, back end (`git diff 330cad1 8d137f7`: story, telemetry, forces, CSV endpoints, `_add_story`, records)

Read: `cafe/story.py` 1-193 (all); the whole diff of `cafe/app.py`, `cafe/dyn.py`, `cafe/mission.py`; `cafe/mission.py` 1-693 (all); `cafe/dyn.py` 1-334 (all); `cafe/ctrl.py` 1-385 (all); `tests/test_story.py` 1-87 (all); `docs/MISSION_DATA.md` (all); the diffs of `README.md`, `DECISIONS.md` (1114-1116), `CHANGELOG.md`, `HANDOFF.md`; `cafe/app.py` 38-44, 58-75, 158-175, 271-286, 392-560; `cafe/live.py` 1-120; `cafe/vehicle.py` 170-235 and 300-360 (actuator layouts, damping, windage); `cafe/env.py` 399-422 (Gusts); `cafe/hangar.py` 30-60. Skimmed: `cafe/static/app.js` lines 377-470 only to see the labels the new fields are shown under. Not reached: the rest of `app.js`, `cafe/env.py` beyond Gusts.

Probes are in `/private/tmp/claude-501/-Users-aaroh--claude-spares-spare-clEzYf/381b19ad-4f0f-4ee3-9a28-c65458b89c3c/scratchpad/rev_a/` (`probe1.py` runs a copy of `cafe/story.py`, `story_copy.py`).

## A-1 `thr` is the largest of all actuator commands, so every glider is "at full power" for its whole run
severity: major.  wrong data to act on: yes
where: cafe/mission.py:611, cafe/story.py:135-151, docs/MISSION_DATA.md (`thr` row, `limit` kind), CSV column `throttle`
what: `thr` takes the maximum of `|cmd|` over every actuator: propellers, but also fin and rudder deflections, a glider's buoyancy pump and its moving battery. The glider autopilot always commands the pump at exactly -1 or +1, so on every glider row where the glider is still driving, `thr` = 1.0. Every glider mission (the Petrel sample included) gets "Motors at full power: it cannot go faster here" at t = 0 and "Motors ease off full power" at the moment it finishes. A glider has no motor, and nothing limited its speed. A fin or rudder held at full deflection for 10 s (a torpedo diving or turning) also reads as "full power", though the propeller may be far from full.
evidence: read. `cafe/ctrl.py:182` `u_buoy = np.where(self.diving, -1.0, 1.0)`, and 190-192 put it into `u` for the `buoy` actuator. `cafe/mission.py:611` `thr=round(float(np.abs(d.last_cmd[0]).max()), 3)`. `cafe/ctrl.py:234-238` fins are allocated in [-1, 1]. Probe (`probe1.py`, glider-like track, thr 1.0 while running, parked at 3000 s):
```
0.0 limit Motors at full power: it cannot go faster here
3000.0 limit Motors ease off full power
```
fix: take `thr` over the propellers only: `np.abs(d.last_cmd[0][d.dyn.a_prop]).max()` if `d.dyn.a_prop.any()` else None. A glider then has no `thr`, so it gets no `limit` events, and the CSV column is empty for it. Could break: nothing in the tests reads `_telemetry`. `mission.sat` / `saturated_frac` (`mission.py:289`) has the same mix of actuators. That is scope B, but the fix should be made in both places at once.

## A-2 "Stopped: ..." for failures that do not stop the robot; the timeline can then say it finished
severity: major.  wrong data to act on: yes
where: cafe/story.py:165-169, cafe/mission.py:545-566
what: `_limits` marks seven failure reasons. Only some of them end the run (`capsized`, `ran aground`, `battery empty`, and a UAV's `hit the water` through `dyn.step`). These do not set `alive` false: `went below rated depth`, `went below predicted collapse depth`, `hit the seafloor`, and `statically unstable` (set on the first tick of a boat with GM <= 0). In those cases the robot keeps driving and its telemetry keeps its forces and speed, yet the timeline says "Stopped: <reason>". If it then finishes its legs, the same timeline also says "Finished its one leg after ...". A boat with GM <= 0 reads "Stopped: statically unstable" at t = 0 and then drives the whole mission on the map.
evidence: read. `mission.py:553` `st.alive &= ~aground` and 557 `st.alive &= ~capsized` exist, but there is no `alive` line after 560 (seafloor), 563 (collapse), 565 (rated) or 549 (GM). `dyn.py:330` covers the battery. Probe (a sub whose `stop` is at t = 100 and that finishes at t = 500):
```
100.0 fail Stopped: went below rated depth (200 m = collapse / 1.5)
500.0 arrive Reaches waypoint 1 after 8 min; battery 100% left
500.0 end Finished its one leg after 8 min; battery 100% left
```
fix: in `story.events`, say "Stopped:" only when the robot really stopped. One way: `_telemetry` writes `stop` with `alive` (for example `dead=True`). Then use "Fails: <reason> (it carries on)" otherwise, and leave out the `end` "Finished" line when `fail` is set (or word it "Finished its legs, but the run fails: ..."). Could break: `test_fail_and_out_of_time` pins the text "Stopped: battery empty", which stays right because that run dies.

## A-3 `spd`, labelled "speed over the ground", is the 3-D speed
severity: major.  wrong data to act on: yes
where: cafe/mission.py:609; docs/MISSION_DATA.md (`spd` row, `peaks.speed_mps`), README.md ("speed over the ground"), `app.js:377` chart title "Speed over the ground (m/s)"
what: `spd = |st.v|`, the norm of the full body velocity, vertical part included. For a glider, which spends its whole run descending or climbing at about 26 degrees or more, the value is at least 1/cos(26°) = 1.11 times its speed over the ground, all mission long. For a quad climbing or descending (up to 3 m/s vertical, `ctrl.py:65`), it is that vertical speed while the ground speed is near 0. The `speed_mps` peak inherits the same error. The live API reports the horizontal speed as `ground_speed` (`live.py:108` `np.hypot(v[0], v[1])`), so the two parts of the app disagree.
evidence: read. `mission.py:609` `spd=round(float(np.linalg.norm(d.st.v[0])), 2)`. `dyn.py:65` `self.v = np.zeros((B, 3))  # body linear velocity (earth-relative)`.
fix: `v = dyn.quat_to_R(d.st.q[:1])[0] @ d.st.v[0]; spd = hypot(v[0], v[1])` (and, if wanted, a separate `vz`). Leave `spd_w` 3-D but say so in the document. Could break: nothing in the tests. Stored runs keep the old value.

## A-4 A dead boat or sub is not "held where it stopped": it drifts, while its telemetry says 0 speed and 0 force
severity: major.  wrong data to act on: yes
where: cafe/mission.py:600-611 (docstring and `run`), docs/MISSION_DATA.md ("Once the robot is finished (parked) or dead it is held where it stopped"), DECISIONS 1115
what: only finished robots are frozen (`mission.py:281-288`, `parked = d.done`), and only a dead UAV is stopped in the physics (`dyn.py:314-318`). A capsized boat, a boat run aground, or a sub with a flat battery keeps being integrated with zero command: it drifts with the current and waves, and a positively buoyant sub rises. Its track `lat`/`lon`/`z`/`roll` keep changing, but `_telemetry` writes `spd` 0, `spd_w` 0 and all forces `[0, 0, 0]`. The CSV then shows speed 0 next to positions that move, and the fluid force (buoyancy, which is still acting) as zero. The record (DECISIONS 1115, MISSION_DATA) states a freeze that the code does not do.
evidence: read. `mission.py:607` `run = bool(d.st.alive[0]) and not bool(d.done[0])`, then `... if run else z3` / `0.0`. `dyn.py:314` `if veh.kind == "uav":  # a crashed quad stops`: there is no equivalent for `uuv`/`usv`.
fix: zero only for parked robots (`run = not d.done[0]`), keep `pw` 0 for dead ones (no energy is drawn, `dyn.py:329`), and correct the sentence in MISSION_DATA and DECISIONS 1115 to "a dead boat or sub drifts". Could break: peaks would then include the drift after death (a capsized boat's roll and fluid force); that is honest, but it should be said.

## A-5 "Peaks" and the "Largest ... / Highest load" events are the largest of once-a-second snapshots, not the run's largest value
severity: minor.  wrong data to act on: yes
where: cafe/mission.py:599-611, cafe/story.py:58-60, 153-159; docs/MISSION_DATA.md ("`peaks` is ... the largest value and its time")
what: `_telemetry` reads `d.last`, the forces and acceleration of the single last physics substep before each 1 Hz record (a quad steps at 400 Hz, a boat at 50 Hz). A wave slam, a gust or a rotor transient shorter than a second shows only if it happens to fall on that substep. "Highest load: x g" and "Largest thrust/drag" are therefore a lower bound on the run's peak, while the document calls them the largest value. The roll peak can also differ from the summary's own `max_roll_deg`, which `_limits` takes on every tick. I did not measure how large the gap is.
evidence: read. `mission.py:284` `d.last, d.last_cmd = d.dyn.step(...)` overwrites on each substep, and `_telemetry` reads it only at `mission.py:293-302` (`if t >= self.next_rec`).
fix: keep a running maximum per second in `tick` (|F|, g) and record it beside the snapshot, or reword the document and the event text to "largest of the once-a-second samples". Could break: nothing tested.

## A-6 A sub that starts below 2 m gets no "Deepest point" line
severity: minor.  wrong data to act on: yes
where: cafe/story.py:120-126
what: both depth events are inside `if first and first is not r0`. A UUV whose start depth is more than 2 m (a legal `start` z) therefore never gets "Deepest point", even though MISSION_DATA lists it ("first below 2 m, the deepest point").
evidence: probe (a sub from 20 m down to 170 m): `depth events: []`.
fix: emit "Deepest point" outside that `if` (for any `uuv` whose deepest `-z` is over 2 m). Could break: `test_depth_is_minus_z_for_uuv_only` still passes.

## A-7 Wing, skeg and rotor drag are counted as "thrust"; the "drag" leaves them out
severity: minor.  wrong data to act on: yes
where: cafe/dyn.py:145-158, 137-142 (`Fa`), 334; docs/MISSION_DATA.md (`f.thrust`, `f.drag`)
what: `Fa` includes every `fin` actuator, passive ones too, with its profile and induced drag (`dyn.py:156-158`): a glider's two wings and a USV's passive skegs (`vehicle.py:322-324`). It also includes a quad's rotor drag (`dyn.py:142`). A glider's "Largest thrust" is therefore its wing lift and wing drag together, and its "Largest drag" leaves out the wing drag (the glider's dominant drag besides the hull). The document gives thrust as "motors and control surfaces (a glider: also its buoyancy engine)". Wings and skegs are neither. Linear radiation damping (`dyn.py:258-259`) is in no reported force.
evidence: read as cited.
fix: return passive-fin forces separately (or add them to `drag` and to a `lift` key), and say in the document where rotor drag sits. Could break: nothing tested.

## A-8 README: "... water and wind force vectors ... with their peaks": there are no water or wind force peaks
severity: minor.  wrong data to act on: no
where: README.md (new "Forces and telemetry" bullet); cafe/story.py:10
evidence: read. `PEAK_KEYS = ("thrust_n", "drag_n", "g", "roll_deg", "speed_mps", "power_w")`.
fix: say "thrust and drag peaks" in the README.

## A-9 MISSION_DATA: the nominal run is called "the run with no random errors", but it has random waves and gusts
severity: minor.  wrong data to act on: no
where: docs/MISSION_DATA.md first paragraph
what: sample 0 gets its own random wave phases (`mission.py:215`, `seed=int(rng.integers(...))` per sample) and a random Dryden gust process (`env.py:404-421`, all B samples, `mission.py:264`). Its forces and g therefore change with `seed`. The list in parentheses is right, but "no random errors" is not.
fix: "no Monte Carlo errors (...); its waves and gusts are one random realisation".

## A-10 The tests do not reach the telemetry, the forces, the CSV or old runs; one assertion cannot fail
severity: minor.  wrong data to act on: no
where: tests/test_story.py
what: nothing tests `mission._telemetry` (the source of A-1 to A-4), the `forces` returned by `Dynamics.step`, `story.rows` against `story.COLUMNS` (31 columns, whose order is not pinned: a swapped pair would pass), `app._add_story`, or the two CSV routes. `assert [e["t"] for e in ev] == sorted(...)` (line 21) cannot fail, because `events` sorts its output at its return (`story.py:173`). In `test_full_power_stretches_and_peaks`, thrust, drag, power and speed are the same on every row, so the peak checks cannot catch a wrong row or a wrong time. DECISIONS 1114 cites `tests/test_story.py` as the check of this work.
fix: one test of `rows` against a hand-made row with a distinct value per column. One test of `_telemetry` on a stub drone: parked, dead, a glider command. Make the peak series vary.

## A-11 An old run whose design was deleted loses its kind and battery; a new run's CSV loses `battery_left_frac` too
severity: minor.  wrong data to act on: yes
where: cafe/app.py:512-514, 544-545
what: both paths read the design's current `spec.json`. Once that design is deleted (`DELETE /api/designs/{did}`), `_add_story` passes kind `""` and battery None. An old sub's timeline then has no start depth and no depth events, shows "Strongest wind met" (meant for boats and UAVs only), and has no battery lines. The per-robot CSV of any run, new ones included, has an empty `battery_left_frac` column, even though the run's own events (made with the run's capacity) still quote the battery.
evidence: read as cited. `_summary` does not store `battery_wh` or `kind` in the result.
fix: store `kind` and `battery_wh` (cap[0]) in `_summary`'s result and read them first in both routes, falling back to `spec.json` for old runs.

## A-12 MISSION_DATA: "weight ... is `mass * 9.81`" is not the weight a glider flies with
severity: minor.  wrong data to act on: no
where: docs/MISSION_DATA.md ("Weight is not in the track"); cafe/dyn.py:249, cafe/mission.py:217-218
what: the weight used is `(mass + trim_kg) * G`, and a glider gets `trim_kg = (rho_launch - 1025) * volume` at launch. Weight also points along world down; in body axes it is spread by the attitude, not "along body z".
fix: give the formula with `trim_kg`, or put the returned `weight` into the track.

## A-13 A leg that finishes before the first record gets no "arrive" line
severity: minor.  wrong data to act on: yes
where: cafe/story.py:106-118; cafe/mission.py:290-302
what: the first track row is written after the first tick's `_advance_legs`. A first leg `{"type": "goto", "to": "start"}` (accepted by `check_fleet`, `app.py:435-436`) has distance 0 < `tol_m` and finishes in that tick, so `r0["leg"][0]` is already 1. `events` starts from `cur = r0["leg"][0]` and never emits "Reaches the start" for leg 0. The legs then count from leg 2 in the "still on leg i of n" text, and that text is still correct.
evidence: read. `story.py:106` `cur, finished_at = r0["leg"][0], None`, with arrivals emitted only from `track[1:]` (line 109).
fix: start from `cur = 0` and emit arrivals for the legs `range(0, r0["leg"][0])` at `r0`.

## Suspicions, not shown
- A torpedo's elevators may sit at full deflection for long stretches (pitch hold at low speed), which would make A-1 frequent for steered subs as well as certain for gliders. I did not run one.
- `_power_cap` (`ctrl.py:265-271`) scales propeller commands below 1 when the summed `pmax` exceeds `power_w`. The vectored ROV layout has six props at `P/4`, so it can be power-limited with `thr` < 0.98 and never get a `limit` line. I did not check a real layout.
- The result file grows by about 20 numbers per robot per second (`spd` ... `f`). A 48 h, several-robot mission could reach tens of MB, which `get_mission` loads and serves whole on every poll. Not measured.
- `reserve` is never validated by `check_fleet`. A negative or >1 value gives battery lines such as "Battery reaches the -10% reserve". This predates the commit, but the new text displays it.

## What I did not review
The front end (`cafe/static/`) beyond the label lines cited, the live deployment claims of DECISIONS 1116 and HANDOFF (no ssh), whether the "builder's check" of DECISIONS 1114 (a quad run agreeing before and after) holds for boats and subs (from the diff, no arithmetic changed for any kind), and anything outside scope A.
