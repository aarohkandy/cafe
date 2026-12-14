# Mission data: what a finished mission holds and how to download it

`GET /api/missions/{id}` returns `result.drones.<robot>`. Everything below is for that robot's **nominal run**: sample 0, the run with no Monte Carlo
errors (no wind or current error, no thrust, drag or battery scatter, no start-time jitter). Its waves and gusts are still one random realisation
(its own wave phases and Dryden gust draw, set by the mission's `seed`), so its forces and g-load change with the seed. The other samples (1 to B-1)
are the Monte Carlo runs behind the verdict; the track keeps only the nominal one in full (`lat`, `lon`, `z`, `roll`, `pitch`, `yaw`, `wh` and `leg` are lists of up
to 8 samples, index 0 is the nominal run). Telemetry keys (`spd`, `spd_w`, `pw`, `g`, `thr`, `f`) hold the nominal run only. The result also stores,
per robot, `kind` (`uav`, `usv`, `uuv`) and `battery_wh` (the nominal run's usable capacity); a run made before 2026-12-01 lacks them, and the app
then reads the design's `spec.json` as it is now.

## Frames, signs, units

- Position: `lat`, `lon` in degrees. `z` in metres, **positive up**: altitude for a UAV, about 0 for a boat, **negative under water** (a robot at
  20 m depth has `z = -20`). Depth is `-z`.
- Attitude: `roll`, `pitch`, `yaw` in degrees (aerospace Z-Y-X; yaw 0 = north, positive to the east).
- Forces are in the robot's **body frame, FRD**: x forward, y right, z down, in newtons. A hovering quad's thrust is therefore about
  `[0, 0, -weight]` (it pushes up, which is negative z). A floating boat's `fluid` force is about `[0, 0, -weight]` too.
- Wind and current are `[north, east]` in m/s (NED), at the robot: wind is the wind that moves air, current is the water's velocity.

## The 1 Hz track (`track`, one row per simulated second)

| key | meaning | unit |
|---|---|---|
| `t` | time since the mission started | s |
| `lat`, `lon`, `z` | position, lists per sample (nominal = `[0]`) | deg, deg, m up |
| `roll`, `pitch`, `yaw` | attitude, lists per sample | deg |
| `wh` | energy used so far, lists per sample | Wh |
| `leg` | index (from 0) of the leg being flown; equals the number of legs when finished | |
| `wind`, `current` | `[north, east]` the nominal run meets | m/s |
| `spd` | speed over the ground: the horizontal speed in the world frame (a climb or a dive does not count) | m/s |
| `spd_w` | speed through the water (boats, subs) or air (UAVs): the 3-D speed of the robot relative to the flow, vertical part included | m/s |
| `pw` | electrical power drawn, motors plus the robot's hotel load; 0 once the robot is finished or dead | W |
| `g` | accelerometer reading `|specific force| / 9.81`: 1 g at rest, a hovering quad reads 1 g | g |
| `thr` | largest propeller command, 0 to 1 (0.98 or more counts as full power); null for a robot with no propeller (a glider) | |
| `f.thrust` | force from the propellers (a quad's rotor drag, which grows with airspeed in the rotor plane, is part of it) | N, body FRD |
| `f.surf` | force from everything else the robot carries: fins, rudders, elevators, a glider's wings and buoyancy engine, a boat's skegs (lift and drag) | N, body FRD |
| `f.drag` | drag on the hull from its motion through the fluid | N, body FRD |
| `f.fluid` | what the water adds: buoyancy, wave pressure on the hull, wave-induced flow forces (0 for a UAV) | N, body FRD |
| `stop` | only on the one row where the nominal run first failed (for example `capsized`); the `fail` event sits there | |
| `f.wind` | wind force on the part of a boat above water (0 for subs and UAVs) | N, body FRD |

Weight is not in the track: it is `(mass + trim) * 9.81` along world down (so spread over the body axes by the attitude), where `trim` is 0 except
for a glider, which is ballasted neutral for the water at its launch point (`trim = (launch density - 1025) * volume`). Linear damping (the
vehicle's `linear_damp`, radiation damping from the hull's BEM) and the Coriolis and added-mass terms of the motion are in no reported force, so the
forces in `f` do not add up to mass times acceleration.

Once the robot is finished (parked) it is held where it stopped, and so is a dead quad: `f` is `[0, 0, 0]`, `pw`, `spd` and `spd_w` are 0, `thr`
is 0 and `g` is null. A dead boat or sub (a capsized boat, a robot aground, an empty battery) is still in the water and drifts with zero command: its position,
`spd`, `spd_w`, `g` and `f` are what the physics gives (a sub with positive buoyancy rises), `pw` is 0 (no energy is drawn) and `thr` is 0 (null
with no propeller). Runs made before telemetry existed lack `spd`, `spd_w`, `pw`, `g`, `thr` and `f`; everything else is there.

Runs made on 2026-11-30 (before 2026-12-01) differ: their `f.thrust` is the sum of propellers, fins, wings, skegs and the buoyancy engine and they
have no `f.surf`; their `thr` is the largest command over every actuator (a glider's pump is always at full, so a glider reads full power for its whole
run); their `spd` is the 3-D speed (a climb or a dive counts); and a dead boat or sub shows 0 speed and zero forces while it drifts.

## `events` (the timeline) and `peaks`

`events` is a list of `{t, kind, text, lat, lon, z}` sorted by `t` (seconds; position of the nominal run at that time, `z` as above). `kind`:
`start`, `leg` (a leg begins), `arrive` (a leg ends, with elapsed time and battery left; a leg that ends in the first tick, such as a first goto to
the start, gets its line at the first row), `depth` (submarines: first below 2 m when it starts above that, and the deepest point when it is more than
2 m down), `battery` (75, 50, 25 % left and the reserve), `limit` (a propeller at 98 % or more for 10 s or longer, and when none is any more; at most
three pairs, then one line counting the rest; needs telemetry; never for a robot with no propeller), `peak` (largest thrust, drag, load, roll and
strongest current or wind; the thrust, drag and load lines need telemetry), `fail` (the run failed, with the reason, at the row where it happened; an
old run has no such row and shows it at the end of the track), `end` (all legs finished, or time ran out and on which leg).

A `fail` line reads "Stopped: <reason>" only for a reason that ends the run (capsized, ran aground, battery empty, a quad that hit the water). The
others (below rated depth, below collapse depth, hit the seafloor, statically unstable) read "Fails here: <reason>. It carries on.": the robot keeps
driving and can still finish its legs, so an `end` line may follow. The timeline names the nominal run's **first** failure only: a sub that goes
below its rated depth and later empties its battery shows the depth line, not the battery one.

`peaks` is `{key: {v, t}}`, the largest value and its time, only for the keys the track supports: `thrust_n` (propellers only: 0 for a glider, which then has no "Largest thrust" line), `drag_n` (norm of the
force vector), `g`, `roll_deg` (absolute), `speed_mps` (over ground, horizontal), `power_w`. Peaks and the "Largest ..." and "Highest load" lines are
the largest of the **once-a-second readings** of the track, each the state of the last physics step before that second (a quad steps at 400 Hz, a
boat at 50 Hz): a wave slam, a gust or a rotor transient shorter than a second can fall between two readings and be missed, so a peak is a lower
bound on the run's true peak. The summary's `max_roll_deg_p50`, taken on every step, can therefore be larger than `roll_deg`. Peaks and the `peak` events skip the first 10 s of a run: those seconds are the simulation settling from its starting pose (a boat set down on a wave, rotors spinning up), not something the robot meets at sea; the track rows keep them. Old runs get `events` and `peaks` when they are opened (computed from the stored
track and legs; the stored file is not changed), so they have no `limit` lines and only the `roll_deg` peak.

## Downloads

- `GET /api/missions/{id}/drones/{robot}.csv`: the nominal run, one row per second. Columns (empty where an old run lacks the value):
  `t_s, lat, lon, z_m, roll_deg, pitch_deg, yaw_deg, speed_mps, speed_through_fluid_mps, power_w, energy_used_wh, battery_left_frac, g, throttle,`
  `thrust_{x,y,z}_n, drag_{x,y,z}_n, surfaces_{x,y,z}_n, fluid_{x,y,z}_n, windforce_{x,y,z}_n, wind_n_mps, wind_e_mps, current_n_mps, current_e_mps, leg`.
  `thrust_*` is `f.thrust` (propellers), `surfaces_*` is `f.surf` (fins, rudders, wings, skegs, buoyancy engine; empty for a run made before
  2026-12-01), `throttle` is `thr` (empty for a robot with no propeller).
  `battery_left_frac` is `1 - energy_used_wh / battery_wh`, with the `battery_wh` the result stores (the nominal run has no battery scatter); for an
  older run, the design's as it is now (empty if the design was deleted).
- `GET /api/missions/{id}/events.csv`: every robot's events: `robot, t_s, kind, text, lat, lon, z_m`.

Both answer 404 for an unknown mission or robot, or one that has not finished.
