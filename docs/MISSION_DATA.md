# Mission data: what a finished mission holds and how to download it

`GET /api/missions/{id}` returns `result.drones.<robot>`. Everything below is for that robot's **nominal run**: sample 0, the run with no random
errors (no wind or current error, no thrust, drag or battery scatter, no start-time jitter). The other samples (1 to B-1) are the Monte Carlo
runs behind the verdict; the track keeps only the nominal one in full (`lat`, `lon`, `z`, `roll`, `pitch`, `yaw`, `wh` and `leg` are lists of up
to 8 samples, index 0 is the nominal run). Telemetry keys (`spd`, `pw`, `g`, `thr`, `f`) hold the nominal run only.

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
| `spd` | speed over the ground (nominal) | m/s |
| `spd_w` | speed through the water (boats, subs) or air (UAVs): ground velocity minus flow | m/s |
| `pw` | electrical power drawn, motors plus the robot's hotel load; 0 once the robot is finished or dead | W |
| `g` | accelerometer reading `|specific force| / 9.81`: 1 g at rest, a hovering quad reads 1 g | g |
| `thr` | largest actuator command, 0 to 1 (0.98 or more counts as full power) | |
| `f.thrust` | force from motors and control surfaces (a glider: also its buoyancy engine) | N, body FRD |
| `f.drag` | drag on the hull from its motion through the fluid | N, body FRD |
| `f.fluid` | what the water adds: buoyancy, wave pressure on the hull, wave-induced flow forces (0 for a UAV) | N, body FRD |
| `stop` | only on the one row where the nominal run first failed (for example `capsized`); the `fail` event sits there | |
| `f.wind` | wind force on the part of a boat above water (0 for subs and UAVs) | N, body FRD |

Weight is not in the track: it is `mass * 9.81`, along body z by the attitude. Once the robot is finished (parked) or dead it is held where it stopped:
`f` is `[0, 0, 0]`, `pw`, `spd`, `spd_w` and `thr` are 0 and `g` is null. Runs made before telemetry existed lack `spd`, `spd_w`, `pw`, `g`, `thr` and `f`; everything else is there.

## `events` (the timeline) and `peaks`

`events` is a list of `{t, kind, text, lat, lon, z}` sorted by `t` (seconds; position of the nominal run at that time, `z` as above). `kind`:
`start`, `leg` (a leg begins), `arrive` (a leg ends, with elapsed time and battery left), `depth` (submarines: first below 2 m, the deepest point),
`battery` (75, 50, 25 % left and the reserve), `limit` (motors at 98 % or more for 10 s or longer, and when that eased off; at most three pairs, then
one line counting the rest; needs telemetry), `peak` (largest thrust, drag, load, roll and strongest current or wind; the thrust, drag and load
lines need telemetry), `fail` (the run failed, with the reason, at the row where it happened; an old run has no such row and shows it at the end of the track), `end` (all legs finished, or time ran out and on which leg).

`peaks` is `{key: {v, t}}`, the largest value and its time, only for the keys the track supports: `thrust_n`, `drag_n` (norm of the force vector),
`g`, `roll_deg` (absolute), `speed_mps` (over ground), `power_w`. Peaks and the `peak` events skip the first 10 s of a run: those seconds are the simulation settling from its starting pose (a boat set down on a wave, rotors spinning up), not something the robot meets at sea; the track rows keep them. Old runs get `events` and `peaks` when they are opened (computed from the stored
track and legs; the stored file is not changed), so they have no `limit` lines and only the `roll_deg` peak.

## Downloads

- `GET /api/missions/{id}/drones/{robot}.csv`: the nominal run, one row per second. Columns (empty where an old run lacks the value):
  `t_s, lat, lon, z_m, roll_deg, pitch_deg, yaw_deg, speed_mps, speed_through_fluid_mps, power_w, energy_used_wh, battery_left_frac, g, throttle,`
  `thrust_{x,y,z}_n, drag_{x,y,z}_n, fluid_{x,y,z}_n, windforce_{x,y,z}_n, wind_n_mps, wind_e_mps, current_n_mps, current_e_mps, leg`.
  `battery_left_frac` is `1 - energy_used_wh / battery_wh` of the design (the nominal run has no battery scatter).
- `GET /api/missions/{id}/events.csv`: every robot's events: `robot, t_s, kind, text, lat, lon, z_m`.

Both answer 404 for an unknown mission or robot, or one that has not finished.
