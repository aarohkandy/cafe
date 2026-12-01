# Reviewer G: the pre-mission simulator's physics and statistics (`cafe/pm/physics/`, `cafe/pm/stats/`, against `docs/PHYSICS.md`)

Read: in full, `cafe/pm/physics/__init__.py` (1-106), `rigid.py` (1-54), `rfband.py` (1-68), `comms.py` (1-612), `glider.py` (1-791), `usv.py` (1-847),
`uas.py` (1-1147); `cafe/pm/stats/intervals.py` (1-296), `sequential.py` (1-65), `rare.py` (1-88), `sampling.py` (1-252), `sensitivity.py` (1-92).
`docs/PHYSICS.md` sections 9, 10, 11, 12.2, 12.3, 13.1 to 13.5 in full; 5.4 and 12.1 read, the long low-antenna paragraphs of 12.1 skimmed (cut at 700
characters per line). Tests read only where a finding needed them: `tests/test_uas.py` 640-680, `tests/test_uas_exact.py` 198-236; `cafe/emulator.py`
120-180 for comparison; `cafe/pm/budget.py` 34-35.

Derived and checked by hand or probe (no finding): Wilson, Agresti-Coull, Newcombe method 10 (reproduces Newcombe 1998 Table II examples (a) 0.0524 /
0.3339 and (c) -0.0381 / 0.1926 to 4 digits), `n_certify` 73, one-sided 59, the rule of three; `verdict` / `verdict_band` / `interval_region` /
`decided_region` consistency including custom go/nogo below and above 0.75; Wald SPRT boundaries; Au & Beck subset simulation (gamma, eq. 29-30, level
probability; probe: d = 10, P = 2.33e-4, 200 runs, mean 2.35e-4, empirical c.o.v. 0.30 against a reported 0.27); EASI and its bias correction (probe:
S1 = 0.50 / 0.02 / 0.03 at n = 64 for a true 0.5 / 0 / 0); LHS and the antithetic stratum pairing (still an exact LHS); the KS bound 1/n.
Physics: the Seaglider balance and BS3 iteration (re-derived from D = B sin th, L = -B cos th), volume and buoyancy, the Slocum Merckelbach form and its
Newton derivative; DAC steering geometry; NGA metres-per-degree series; pump work. USV: the mirrored-frame signs of wing lift, keel lift, leeway and the
un-mirroring in `through_water`, `through_water_table` and `USVSim._eval` (all three agree on side and on the dead-run tie); Viterna-Corrigan
coefficients; Helmbold; ITTC-57; the heave/pitch 2x2 solve of `_strip` (re-derived the moment equation with pitch bow-down positive); Gerritsma-Beukelman
relative velocity with the forward-speed term; encounter frequency; Bretschneider; R = 2 int S R_aw; Longuet-Higgins peak; hull-speed 3.30 m/s. UAS:
QuadX torque and mixer signs (motor order and spins of ArduPilot QuadX), geometric attitude error, momentum-theory kQ, Peukert with I from P = V I,
leg_speed's interval, airspeed envelope 12.6 m/s, moist-air density. Comms: Kerr cubic and trig root (probe: residual of the cubic below 1e-13 and
h1/R1 = h2/R2 to 1e-15 at four geometries), divergence factor (focal lengths of an oblique spherical mirror), Ament, P.526 F(X), G(Y), K, beta, X, Y
constants, P.452 interpolation (b, d1, h_se, h_req = 17.456 = 0.552 sqrt(1000), a_em), Thorp (1.187 dB/km at 10 kHz), the four Stojanovic noise
terms, -3.9 dB at 10 m/s, the Fresnel |G| and phase list of `two_ray_curved_db` (probe reproduces all nine magnitudes and the three phases) and its
grazing angles (1.16 / 0.23 / 6.29 / 1.26 deg), Iridium segment and retry logic. Edge values tried by reading: zero speed, B = 0, flat pitch, all
members failing, one member, a constant y, Hs 0, a NaN position.

## G-1 The SITL accelerometer is sent in the world frame, labelled body frame
severity: major.  wrong data to act on: no (no stage flies a SITL member; the receipts and a recorded limitation are what is wrong)
where: cafe/pm/physics/uas.py:245 and :788
what: `_dyn` returns the specific force in the WORLD frame (ENU):
`sf = jnp.sum(T, 0) / prm["m"] * zb - drag  # specific force = what an accelerometer reads` (line 245; the function's docstring says "specific force
(world)"). `_Sim1.reply` sends it to ArduCopter as the body-frame IMU reading after only the FLU -> FRD sign flip:
`imu=dict(gyro=[w[0], -w[1], -w[2]], accel_body=[sf[0], -sf[1], -sf[2]])` (line 788). It is never rotated into the body (R^T sf). The gyro is body-frame
and correct; the accelerometer is not. Whenever the airframe is not level-and-facing-east the firmware gets an accelerometer that contradicts the
quaternion and GPS it is given in the same packet:
evidence (probe, `scratchpad/rev_g/sitl_accel.py`, `_axes` and the reply line copied):
```
level, nose north, accelerating east at 2 m/s^2         sent [ 2.   -0.   -9.81]  body FRD [-0.    2.   -9.81]
pitched 20 deg, thrust holding altitude, no drag        sent [ 0.   -3.57 -9.81]  body FRD [  0.     0.   -10.44]
steady 8 m/s forward flight (sf world = g up)           sent [ 0.   -0.   -9.81]  body FRD [-3.35 -0.   -9.22]
```
`_Sim1` starts facing north (line 746) and the receipt's leg is 60 m EAST (`wp = [[0,0,10],[60,0,10]]`, line 1115): at the first acceleration the
firmware's accelerometer says "forward" (north) while GPS says east. That is exactly the symptom the code and the records blame on the firmware:
the receipt context row "its EKF flags a GPS/compass glitch at the first acceleration" (line 1144), the `sitl_params` docstring ("with the firmware
turning toward each leg its EKF flags 'GPS Glitch or Compass error' and the return diverged in 3 of 4 trials", lines 712-713, the reason
WP_YAW_BEHAVIOR is 0), and docs/PHYSICS.md section 11: "**The SITL return and landing are unreliable.** The firmware's EKF drifts on the return
(touchdown 4 m to 160 m from the ship in 4 trials ...)", limitation L10. The SITL-vs-controller receipts (hold error, power, tilt estimate,
touchdown) therefore compare our controller with a firmware fed an inconsistent IMU, and L10 states a firmware limitation that is very likely ours.
cafe/emulator.py (the app's SITL bridge) sends `st.accel_body`, a body-frame quantity, so the app is not affected.
fix: in `reply`, rotate before the flip: `xb, yb, zb = _axes(self.q)`; `a = [sf.xb, sf.yb, sf.zb]`; `accel_body=[a0, -a1, -a2]` (on the deck
`sf` is set to (0, 0, g) world, which is also body when level, so the deck branch is unchanged). Could break: the two reply tests (G-2) only if they are
changed to a tilted attitude, which is the point; the stored SITL receipt figures and the wording of L10 / the module notes, which must be re-measured
(WP_YAW_BEHAVIOR=0 may then be unnecessary).

## G-2 The SITL reply tests cannot catch a frame error in accel_body
severity: minor.  wrong data to act on: no
where: tests/test_uas.py:670-677, tests/test_uas_exact.py:225-232
what: both tests set the quaternion to identity (body axes = world axes: `sim_with(q=(1.0, 0.0, 0.0, 0.0), ...)`, and `air()` in test_uas_exact) and
then assert `accel_body == [0.5, -0.6, -G]` from `sf = (0.5, 0.6, G)`. At identity attitude world and body coincide, so the test passes with or
without the missing rotation of G-1; it pins the sign flip only.
evidence: read (lines quoted above; `test_reply_is_ned_frd_with_the_field_order_the_parser_needs` and `test_reply_is_the_state_in_ned_frd_with_the_clock_and_the_battery`).
fix: add a case with a non-identity attitude (e.g. `axis_angle([0, 0, 1], 90)`, facing north, sf = (2, 0, g)) and assert the body-frame value
[0, 2, -g] (FRD). Breaks nothing but the current code (G-1).

## G-3 A Slocum pitch above 60 degrees is accepted at load and then never flies: every member fails `no_flight`
severity: minor.  wrong data to act on: yes (for that input: a NO-GO for a glider the model could fly)
where: cafe/pm/physics/glider.py:247 against :70 (`_COMMON`)
what: the platform table allows any pitch in (0, 90): `pitch_deg="angle90"` (line 70, "above 0 and below 90 degrees"). `slocum_steady` then refuses
every state above 60 degrees: `ok = (np.abs(pitch) >= 0.05) & (np.abs(pitch) <= 60.0) & (dF * pitch > 0)  # gliderflight's tabulated pitch range`
(line 247). A Slocum file with, say, `pitch_deg: 65` loads, trims, and then `GliderSim.step` flags `no_flight` for every member at the first
step of the first dive (`self._flag("no_flight", fly & ~st.ok & ~gap)`, line 462), so the vehicle is NO-GO with the dominant mode "no_flight" rather
than a load-time refusal. The Merckelbach balance and `_alpha_gf` (bracket (0, pi/2 - phi)) have a root above 60 degrees; the 60 is the oracle's
table, not a limit of the model. The Seaglider path has no such cap. Not listed in docs/PHYSICS.md 9.1.
evidence: read (lines quoted).
fix: either give the Slocum `pitch_deg` the kind `range:0.05:60` in `REQUIRED["slocum"]` (a load-time ValueError naming the field, the module's rule),
or drop the 60 from `ok`. The first changes nothing for the shipped 26 degrees; the second changes the oracle comparison only outside its table.

## G-4 `ensemble_stop`'s docstring says n_min is 73 outside the quick budget; the ci budget is 8
severity: minor.  wrong data to act on: no
where: cafe/pm/stats/sequential.py:53
what: "`n_min` (73 outside --budget quick) stops it ending before the certifying size". `budget.N_MIN = {"ci": 8, "quick": 32, "4h": 73,
"overnight": 73}` (budget.py:35), and the planner lowers it further (`n_min = min(N_MIN[budget], n_max)`, budget.py:492), as docs/PHYSICS.md 13.3
states correctly ("ci 8 / 16, quick 32 / 64, 4h 73 / 256, overnight 73 / 512 ... a quick run ... plans fewer, for example 16 / 16").
evidence: read (lines quoted).
fix: "(`budget.N_MIN`: 73 for 4h and overnight, lower for ci and quick, and lowered with `n_max` by the planner)". Breaks nothing.

## Suspicions, not shown

- Citation of the EASI bias correction: the module (sensitivity.py:6) and PHYSICS.md 13.4 cite 'Plischke (2012, "Sensitivity analysis from given
  data", Plischke, Borgonovo & Smith)'. From memory the paper is Plischke, Borgonovo & Smith (2013), "Global sensitivity measures from given data",
  EJOR 226(3), 536-550. Not re-read; the formula itself checks out by probe.
- Subset simulation's reported c.o.v. is about 10 % below the empirical one in my probe (0.27 against 0.30); Au & Beck's estimate ignores the
  correlation between levels, so this is the method's known lower-bound character, not a code error. `rare.py` is not called by the pipeline.
- `simulate`'s lost-link clock counts each 1 s sample as a full second and stamps the run at the first lost sample, so a run of 5 lost samples (4 s
  between first and last) trips a 5 s hold; whether a sample stands for the second before it or after it is not stated. Not shown to matter.
- The glider DAC (`gd - dr`) uses the unscaled dead-reckoned displacement `dr_nom` while the true move uses `dr_nom * scale`, so a member's speed
  error appears in its DAC (as on a real Seaglider, whose DAC carries its flight-model error). Looks intended; not stated in PHYSICS.md 9.2.

## What I did not review

- The receipt generators beyond what a finding needed (`receipts()` bodies of comms, glider, usv, uas, intervals): read, not re-run.
- `LOW_ANTENNA_PAIR_BAND` rows and `rfband.pair_band` figures: not recomputed (needs the package on 3.12); the Fresnel formula was checked.
- Bellhop (`_run_bellhop`, `bellhop_tl`, `acoustic_link`'s refinement): read only; no binary here.
- The SITL commander thread (`fly_sitl` lines 873-948): skimmed for flow, not for MAVLink correctness.
- `cafe/pm/emulator.py` (PHYSICS 13.6) and everything under `cafe/pm/env/` (scope H), including the sources of `env.sst` (taken as kelvin, as
  `glider._temp_c` assumes) and of `env.depth` (taken as positive depth).
- No repository test was run (laptop Python 3.9).
