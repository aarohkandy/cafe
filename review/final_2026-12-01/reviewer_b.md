# Reviewer B: the app's physics and control

Read in full: `cafe/dyn.py` 1-334, `cafe/ctrl.py` 1-385, `cafe/vehicle.py` 1-461, `cafe/env.py` 1-459, `cafe/ocean.py` 1-237, `cafe/reach.py` 1-147,
`cafe/mission.py` 1-693 (simulation loop, Monte Carlo draws, `_limits`, `_summary`, `_fleet`, `Link`, `_rate`, `_verdict`).
Read in part, to know what a field is: `cafe/planner.py` (all, but only checked the cost model and level chain, not the spec table), `cafe/app.py` 350-470
(`reach_map`, `_point`, `check_fleet`), `cafe/hangar.py` 86-132 and 290-375 (BEM damping, when CFD runs), `cafe/geom.py` 55-66 and 236-262 (mesh origin,
samples), `cafe/static/app.js` 126-224 and 288-292 (what the UI sends), `cafe/story.py` 1-10 and 120-160, `README.md` 80-115, `docs/MISSION_DATA.md` 1-12.
Probes in `/private/tmp/claude-501/-Users-aaroh--claude-spares-spare-clEzYf/381b19ad-4f0f-4ee3-9a28-c65458b89c3c/scratchpad/rev_b/` (`mk.py`,
`p_uav0.py`, `p_fric.py`, `p_floor.py`); they import `cafe.vehicle`, `cafe.dyn`, `cafe.ctrl` with a stub `trimesh` and no bytecode written.

Derived and found right (no finding): quaternion/rotation conventions (body->NED, ZYX Euler), weight and Archimedes in body axes, panel pressure
(hydrostatic + linear dynamic, stretching, continuity at z = 0), Froude-Krylov + added-mass wave force, Fossen C_RB and C_A terms and the
`w x u_c` relative-acceleration term, the implicit-midpoint Coriolis split, IMU specific force, quad X geometry, spin and yaw reaction sign
(dyn and mixer agree), geometric attitude controller (Lee) in FRD, fin lift/drag signs, buoyancy engine and moving-mass moments and signs,
pump energy, propeller model and n_max from p_max, WRF grid-to-earth rotation, log wind profile, PM and JONSWAP sea, wave amplitudes (m0 = Hs^2/16),
orbital velocity/acceleration and the Up->NED flip, Dryden sigmas and scales, WW3 direction-from -> travel-to, HYCOM (north, east) order,
Zermelo made-good, reverse-graph Dijkstra for the way back, Wilson 90 % interval, the GO/MARGINAL/NO-GO rule, mean-1 lognormal drag draw,
reasons' shares, fleet AND of drones and links.

## B-1 A "hold" after a "follow" leg holds at the last goto point (or the start), not where the robot is
severity: major.  wrong data to act on: yes
where: cafe/mission.py:467, 475-476, 518-519, 527-528
what: `hold_at` is set only when a goto leg finishes. Route [follow boat 20 min, hold 10 min] (the UI's "Follow a robot" then "Hold there",
app.js:201-202, accepted by `check_fleet`): on the hold leg the target is `hold_at`, which is the start point (no goto before) or the last goto
arrival, possibly kilometres away. The robot flies back there and the hold error is measured to that point from 30 s in, so the travel counts
as hold error: every run fails "hold error over N m" and the drone (and fleet) is NO-GO for a mission that would pass. Same after an
`external` leg, and a hold after hold after follow.
evidence: read. `tgt = d.hold_at.copy()` (467); the hold branch only sets `v_cap` (475-476); `if l["type"] == "goto": d.hold_at[fin] = d.st.p[fin]` (518-519);
error goal `if l["type"] == "hold": goal = d.hold_at` (527-528). `hold_at` is otherwise only the initial `self.st.p.copy()` (124).
fix: set `d.hold_at[fin] = d.st.p[fin]` for every finishing leg type (or at the start of each hold leg). Could change a hold after a hold (now
re-anchored where the first ended, a few metres off), which is what "Hold there" says.

## B-2 A quad that starts (or is sent) at 0 m altitude is dead on the first step: every run "hit the water"
severity: major.  wrong data to act on: yes
where: cafe/dyn.py:331-332, cafe/mission.py:546-547, 57-58, 88
what: a UAV start of [lat, lon] (two numbers, which `_point` accepts) or [lat, lon, 0] (launch from a deck or the beach; the UI's number box
takes 0) puts the CoG at NED z = 0. In the first 2.5 ms the motors are still spinning up through their 40 ms lag, gravity wins, z > 0,
`alive` goes false and `_limits` records "hit the water" for every sample: NO-GO 0 %. A "Come back" leg to such a start, or any goto at
altitude <= 0, is also counted as a crash rather than a landing. `reach_map` treats the same z = 0 as 30 m (app.py:362), so the map and the
mission disagree.
evidence: probe `p_uav0.py` (quad 1.8 kg, 800 W, hover target 30 m):
`0.0 0 p_z 6e-05 alive False fail-rule p_z>=0: True` ... `0.0 399 p_z 6e-05 alive False`; started at -0.5 m it climbs (`-0.5 399 p_z -1.66721 alive True`).
Read: `st.alive &= st.p[:, 2] < 0.0` (dyn 332), `first(st.p[:, 2] >= 0, "hit the water")` (mission 547).
fix: start a UAV on the ground/deck: do not apply the water rule until the quad has first been above some height (or until its leg count
advanced), and refuse or clamp a UAV start/goto z <= 0 in `check_fleet`. A landing leg would need its own "landed" state; until then say
"z must be above 0 for a UAV".

## B-3 A hold or follow of 30 s or less fails every run with "hold error over N m"
severity: minor.  wrong data to act on: yes
where: cafe/mission.py:515, 535, 633-637; cafe/app.py:435
what: errors are recorded only while `t - leg_t0 > 30`, and the leg ends at `t - leg_t0 >= minutes*60`; with `minutes <= 0.5` (accepted:
`0 < minutes <= 1440`) no error is ever recorded, `per` is NaN for every sample, `np.nan_to_num(per, nan=np.inf) > tol` is true for all, and
the drone is NO-GO "hold error over 25 m" with `err95_m_p50: None`.
evidence: read, lines quoted above (535: `np.where((d.leg == i) & (t - d.leg_t0 > 30), ...)`; 636: `bad = np.nan_to_num(per, nan=np.inf) > l["tol_m"]`).
fix: judge only samples that had error points (treat all-NaN for a completed leg as "not measured", not a fail), or refuse minutes <= 0.5 in `check_fleet`.

## B-4 The no-CFD drag estimate adds half the skin friction
severity: minor.  wrong data to act on: yes
where: cafe/vehicle.py:302
what: per unit 0.5 rho U^2 the friction drag is C_f S_wet; the code adds `0.075 / (log10(Re) - 2) ** 2 * area[wet].sum() * 0.5`. For a
streamlined hull, where friction is most of the drag, the estimate is about a third low. This drag sets the speed CFD is run at
(hangar.py:318, `min(1.5, vmax)`), the estimate cruise/max speed in the hangar log, and the whole drag table of any UUV/UAV whose CFD failed or
was skipped ("drag from estimates" warning); its MC spread (30 %) is centred on the biased value.
evidence: probe `p_fric.py`, prolate spheroid L 1.6 m, D 0.19 m at 1.5 m/s, using `vehicle.newtonian_drag` itself:
`friction CdA as coded (x0.5) 0.00153  textbook Cf*S 0.00305`; `Cd on frontal area: coded 0.111  with Cf*S 0.165  ratio 1.486`.
fix: drop the `* 0.5` (or name what it stands for). Raises every estimated drag and lowers estimated cruise/max speeds; the CFD speed choice moves.

## B-5 A boat's propellers and skegs are placed 0.4 H below the keel
severity: minor.  wrong data to act on: yes
where: cafe/vehicle.py:190-191, 326
what: a USV mesh has its keel at z = 0 (geom.py:63-65, "keel at z=0"), so in FRD the hull spans z from -H to 0. The props are put at
`z = 0.4 * H` and the skegs at `0.4 * Hz`, i.e. 0.4 H under the bottom of the hull (the comment says "below CoG, near the keel"); then
`a.pos - cog` adds the draft. Thrust then pitches the bow up with an exaggerated lever and the skeg side force heels the boat in turns with a
lever of (0.4 H + draft) instead of about half the draft; `max_roll_deg_p50` and the capsize test (`max_roll > 70`) read it.
evidence: read: geom.py:63 `c[2] = lo[2]   # keel at z=0`; vehicle.py:190 `z = 0.4 * H   # below CoG, near the keel (FRD z down)`;
vehicle.py:264 `wet = m.triangles_center[:, 2] > -hsw["draft"]  # FRD, keel origin`.
fix: place them at about `-0.5 * draft` (between keel and waterline) in the keel-origin frame. Changes USV trim, heel and turning; sample-tern numbers move.

## B-6 A glider's command is always +-1, so it is "at full power" for its whole mission
severity: minor.  wrong data to act on: yes
where: cafe/ctrl.py:182, 190-194; cafe/mission.py:289, 611; cafe/story.py:7, 135-146
what: the glider's buoyancy-engine command is `np.where(self.diving, -1.0, 1.0)` every step. `thr = abs(cmd).max()` is therefore 1.0 on every
telemetry row and `d.sat` grows every step: the timeline says "Motors at full power: it cannot go faster here" from the first rows for every
glider (it has no motor), the throttle chart reads 100 %, and `saturated_frac` is about 1. A finned torpedo's full fin deflection (+-1) is also
counted as motor saturation.
evidence: read (lines above); `FULL = 0.98` in story.py.
fix: compute `thr` and `sat` over propeller actuators only (`a.kind == "prop"`), none for a glider.

## B-7 Gust correlation time uses the wind speed instead of the airspeed
severity: minor.  wrong data to act on: yes (hold error spread of quads)
where: cafe/mission.py:262-264; cafe/env.py:417-419
what: `Gusts.step(dt, alt, w20, airspeed)` takes `tau = L / airspeed` (Dryden frozen turbulence); the caller passes `sp`, the norm of the wind.
A quad flying 15 m/s through calm-to-light air gets correlation times L/1 s instead of L/15 s, i.e. gusts 15x too slow in time; a quad
hovering in wind is right.
evidence: read: `sp = np.linalg.norm(w, axis=1)` with `w` the wind; `g = self.gusts[d.id].step(d.dt, -d.st.p[:, 2], ..., sp)`.
fix: pass `|v_ned - wind|` of the quad (its airspeed). Changes gust spectra only.

## B-8 The HYCOM seafloor is the first dry level, so a sub can go up to one level gap into the bottom without failing
severity: minor.  wrong data to act on: yes
where: cafe/ocean.py:41-42; cafe/mission.py:558-560
what: the true bottom lies between the last wet and the first dry HYCOM level; the code takes the first dry level. With levels ... 100, 125, 150,
200, 250 m a 110 m bottom becomes 125 m and "hit the seafloor" fires only below 123 m. The gap is 5 m at 30-50 m depth and 25-50 m below 100 m;
the message "about N m deep here" quotes the deeper number.
evidence: probe `p_floor.py` (copy of the rule): `floor used 125.0 -> 'hit the seafloor' only below 123.0 m; last wet level 100 m`.
fix: use the last wet level (conservative) or the midpoint, and say which. Could fail missions that pass now near the bottom.

## Suspicions, not shown
- A steered UUV's hold tolerance is raised to cover its loiter circle only when `tol_m` is absent (mission.py:143-144); the UI always sends 25 m,
  so a sub whose `loiter_r` (max(3 L, v_loiter^2 / 0.15)) exceeds ~25 m (v_loiter > ~1.9 m/s) would fail every hold by construction. Not probed
  on a real design.
- For a loitering sub a goto's `dist` is to the aim point on the circle, not the waypoint (`_targets` overwrites `tgt`), so "arrived" can fire at
  about 1.35 x tol from the waypoint in the spiral-to-depth case (hand arithmetic, not simulated).
- `glide_speed` (the fallback cruise and the glider's `v_max`) leaves out induced drag (`0.01 + 0.0`, ctrl.py:329), so it is fast; used only before
  `glide_speed_sim` exists and in the "time" advice's "top speed".
- Inertia is not moved to the CoG when the CoG is estimated away from the mesh centroid (USV waterline, UUV +2 % H): parallel-axis term missing.
- Sea state (and the USV design-category test) is drawn once at launch and held for the whole mission (mission.py:207-216); a building sea over
  6 h is not seen. Stated in a code comment only; I did not find it in README.
- Summary numbers (`battery_left_p50/p10`, `completed`, `max_roll_deg_p50`, `energy_wh_p50`) include the nominal sample 0, which the verdict excludes.

## What I did not review
`cafe/planner.py` `check()` spec-table arithmetic; Capytaine/BEM itself and `hull_lift`'s CFD inputs (scope C); `story.py`/telemetry CSVs beyond
the throttle rule (scope A); `cafe/live.py` and the `external` leg path; the emulator. No run of the full simulation loop was made (a World needs
weather files); findings B-1 and B-3 are from reading.
