# Final adversarial review, 2026-12-01: merged findings

Tree reviewed: branch `mission-story` at `8d137f7`. Prompt: `PROMPT.md`. Raw findings, unedited: `reviewer_a.md` to `reviewer_h.md` (eight readers, one scope each). The fix builders' common brief with the lead's ruling on every finding: `BUILDERS.md`. Their hand-backs: `handback_*.md`.

## Before the review: the whole suite on the unchanged commit

`bin/orca_gate.sh 12 wog1 --cov` on orca, from a clean worktree of `8d137f7` (directory `pm_final`), 2026-12-01 17:48 to 18:55 UTC: 9,445 tests, 0 failed, 0 errors, 0 skipped; coverage 99.994 % of 17,141 statements (one statement missing, the known `stage3/pipeline_windows.py` line); the audit's one problem is the absent `docs/mutation.json`. This is the first whole suite on this branch (HANDOFF had said it was not run).

## Count

67 findings: 63 from the reviewers (A 13, B 8, C 8, D 10, E 11, F 5, G 4, H 4) and 4 the lead saw in the browser or the diff (L-1 to L-4). A-1 and B-6 are one defect; A-11 and E-2 are one. By the reviewers' ratings: 2 critical, 17 major, 44 minor. The lead's ratings differ in two places, both stated below (D-1, D-2).

No key, token or password is in any tracked file (D's sweep of all 738 tracked files).

## How each was verified

"read" means the lead read the cited lines and they say what the finding says. "data" means the lead saw it in a real run downloaded from the app (`:8740` mission `00d5c652`, made by the code under review, and five staging runs). "probe" means the reviewer ran a copy of the function and the lead read the probe and its output. "reviewer" means the claim rests on the reviewer alone.

### The new commit (story, telemetry, CSV): reviewer A

| Id | Sev. | Wrong data | What | Verified | Ruling |
|---|---|---|---|---|---|
| A-1, B-6 | major | yes | `thr` is the largest command over every actuator: a glider (pump always at +-1) reads "Motors at full power: it cannot go faster here" for its whole run; a rudder hard over reads the same | read, data (the live boat: 230 of 820 rows "full" with thrust mostly sideways) | propellers only, none for a robot without one; the sentence loses its claim of a cause. Batch S |
| A-2 | major | yes | "Stopped: <reason>" for four failures that do not stop the robot (rated depth, collapse depth, seafloor, statically unstable) | read (`_limits` sets `alive` only for aground and capsized) | "Stopped" only for a reason that ends the run; the class closed by a test. Batch S |
| A-3 | major | yes | `spd`, labelled speed over the ground, is the 3-D speed (a glider reads 11 % high all run) | read | horizontal speed. Batch S |
| A-4 | major | yes | a dead boat or sub drifts (only a dead quad is frozen) while its telemetry reads 0 speed and 0 force | read | real values while it drifts; power and throttle 0. Batch S |
| A-5 | minor | yes | peaks are the largest of once-a-second snapshots of one physics step | read | say so in the document and under the chart (no code). Batches S and web |
| A-6 | minor | yes | a sub that starts below 2 m gets no "Deepest point" | read, data (the live torpedo starts 20 m down and has no depth line) | Batch S |
| A-7 | minor | yes | "thrust" holds wing, skeg and fin forces and the buoyancy engine; "drag" leaves the wings out | read (`actuator_forces`) | thrust is the propellers; a new `surf` holds the rest. Batch S |
| A-8 | minor | no | README says water and wind force peaks exist | read | README, the lead |
| A-9 | minor | no | "no random errors" for a run with random waves and gusts | reviewer | document. Batch S |
| A-10 | minor | no | tests do not reach the telemetry, the forces, the CSV; one assertion cannot fail | read (`events` sorts before it returns) | Batch S |
| A-11, E-2 | minor / major | yes | the result does not say what kind the robot was: a deleted design loses kind and battery; the page takes the kind from the plan | read | `kind` and `battery_wh` in the result. Batches S and web |
| A-12 | minor | no | the document's weight leaves out a glider's launch trim | reviewer | document. Batch S |
| A-13 | minor | yes | a leg finished before the first record gets no "arrive" | read | Batch S |

### The app's physics and control: reviewer B

| Id | Sev. | Wrong data | What | Verified | Ruling |
|---|---|---|---|---|---|
| B-1 | major | yes | a hold after a follow holds at the last goto point or the start: every run fails | read (`hold_at` is set only when a goto finishes) | Batch S |
| B-2 | major | yes | a quad at 0 m altitude is dead in its first step: every run "hit the water" | read; reviewer's probe | refuse a quad altitude under 2 m (the floor a follow leg already uses); there is no take-off or landing. Batch V |
| B-3 | minor | yes | a hold or follow of 30 s or less fails every run | read | a sample with no error point is not judged. Batch S |
| B-4 | minor | yes | the no-CFD drag estimate adds half the skin friction | read; **the lead disagrees with the fix** | see "Refuted or changed" below. Batch H pins it |
| B-5 | minor | yes | a boat's propellers and skegs are 0.4 H below the keel | read (the boat's mesh has its keel at z = 0; the expression is right for the centred meshes) | 0.1 H above the keel. Batch H |
| B-7 | minor | yes | gust correlation time uses the wind speed, not the quad's airspeed | reviewer | Batch S |
| B-8 | minor | yes | the seafloor is the first dry HYCOM level | reviewer's probe | the last wet level. Batch S |

### The app's CFD, FEA and geometry: reviewer C

| Id | Sev. | Wrong data | What | Verified | Ruling |
|---|---|---|---|---|---|
| C-1 | major | yes | the lift study's grid index assumes a refinement ratio of 2; the same grids' drag index uses the real one (1.16 to 1.3), so the lift index is 4 to 9 times too small | read | Batch H |
| C-2 | major | yes | the "grid study not converged" warning counts indices that `drag_sigma` never reads, so its sentence can be false | read | one list for both. Batch H (the two lines in `mission.py` by the lead) |
| C-3 | major | yes | the page's stability (GM) uses the hull as a uniform solid, not the design's centre of gravity: the example Skiff shows about -0.045 m where the simulator uses about +0.038 m | read; reviewer's probe | Batch H |
| C-4 | major | no | "Solid part" for a sub or boat drops every pressure load | read | refuse it with a sentence. Batch F |
| C-5 | major | yes | the app's CFD records its iteration count, force scatter and failed mesh checks, and nothing reads them | reviewer (grep) | not fixed tonight: a convergence rule needs a measured threshold. Recorded as a limitation; batch H reports the stored values |
| C-6 | major | yes (safe side) | the quad arm is clamped at the body's centre: its stress reads about 1.5 times too high | reviewer | clamp at the body's edge, with the real solve both ways. Batch F |
| C-7 | minor | no | a comment says 6.5 kn in fresh water; the default is 1.5 m/s in sea water | reviewer | comment. Batch H |
| C-8 | minor | no | `projected_area` counts grid points, not cells (0.5 to 3 % high) | reviewer's probe | Batch H |

### The web server: reviewer D

| Id | Sev. | Wrong data | What | Verified | Ruling |
|---|---|---|---|---|---|
| D-1 | critical (lead: major) | no | an uploaded glTF's buffer `uri` is followed to any file the server can read, and the mesh route returns the bytes | read (`geom._read` loads by path); reviewer's probe on trimesh 4.12.2 | load from bytes; proved on the worker's image. Batch V. The lead's rating: the app listens on the tailnet address only and its containers run as uid 1000 (seen on the server), so the reach is a lab mate on the tailnet reading the container's files |
| D-2 | critical by the prompt's rule (lead: the owner's decision) | no | the public repository's tracked files hold the server's tailnet address and login, the lab machine's tailnet address, the laptop's provider host name, the Azure billing posture, and the owner's home path | read (`gh` says the repository is public) | none is a credential and all of it was already on GitHub before this review. Reported to the owner; not changed |
| D-3 | major | no | an upload is read into memory with no cap, on the server's only request loop; gmsh has no timeout | read | Batch V |
| D-4 | minor | no | re-run and delete do not coordinate with the worker | reviewer | Batch V |
| D-5 | minor | yes | `check_fleet` accepts a tolerance of 0, a reserve over 100 %, any number of robots | reviewer | Batch V |
| D-6 | minor | no | a start time with a time zone, or a text seed, is a 500 | reviewer's probe | Batch V |
| D-7 | minor | yes | the external-firmware log can name the wrong UDP port | reviewer | Batch V |
| D-8 | minor | no | the cap of four live sessions is not a cap; a read races a step | reviewer | Batch V |
| D-9 | minor | no | error replies show server paths and drop gmsh's reason | reviewer | Batch V |
| D-10 | minor | no | a sample design half-made by a restart is never rebuilt | reviewer | Batch V |

### The website: reviewer E

| Id | Sev. | Wrong data | What | Verified | Ruling |
|---|---|---|---|---|---|
| E-1 | major | yes | "arrives in N min" is the median over only the runs that arrived | read | say the share. Batch web |
| E-3 | minor | no | "16 runs" beside a verdict over 15 | reviewer | Batch web |
| E-4 | minor | no | Enter in the "Add a robot" dialog cancels it | reviewer | Batch web |
| E-5 | minor | yes | a firmware flight shows a false note, a false badge and "100%" | reviewer | Batch web |
| E-6 | minor | no | a firmware result is drawn while its view is hidden | reviewer | Batch web |
| E-7 | minor | no | an empty track crashes the result view | reviewer | Batch web |
| E-8 | minor | no | MARGINAL beside "every robot did its job" with no reason | reviewer | Batch web |
| E-9 | minor | no | Run pressed while the animation plays | reviewer | Batch web |
| E-10 | minor | no | accessibility and "-0 m deep" | reviewer | the cheap parts. Batch web |
| E-11 | minor | no | `mag()` turns a vector of nulls into 0 | reviewer's probe | Batch web |

`tests/test_round22_d.py`'s pins on `app.js` hold on the reviewed tree (E checked each). No script injection found: the page's only HTML sinks take numbers, constants and ids limited to `[A-Za-z0-9._-]`.

### The pre-mission simulator: reviewers F, G, H

| Id | Sev. | Wrong data | What | Verified | Ruling |
|---|---|---|---|---|---|
| H-1 | major | yes | `tao.py` gives `coare.qair` pressure in Pa where it takes mb: the mooring air is about 75 times too dry, its 4 m to 10 m lift 0.7 to 1.3 % too small, and the fitted wind bias every member flies about 0.05 m/s too negative | read (`coare.py:51-65`, `:148`; `tao.py:363`, `:476`, `:484`); reviewer's probe | Batch P, with the demo both ways |
| H-2 | minor | yes | the TAO receipt's comment and a documented figure were measured with the bad humidity | read | measured again. Batch P |
| H-3 | minor | no | a member's turbulence axes and gust-front direction follow the unperturbed wind | reviewer | recorded; batch P says what it would take |
| H-4 | minor | no | the report prints 468 failure times three times | reviewer | Batch P |
| G-1 | major | no | the SITL bridge sends the accelerometer in the world frame, labelled body frame; the symptoms limitation L10 blames on the firmware match it | read (`uas.py:245`, `:788`); reviewer's probe | Batch P, with the SITL receipt before and after |
| G-2 | minor | no | both tests of that message use the identity attitude | read | Batch P |
| G-3 | minor | yes | a Slocum pitch above 60 degrees loads and then never flies | reviewer | refuse at load. Batch P |
| G-4 | minor | no | a docstring's "73" is not true for the ci budget | reviewer | Batch P |
| F-1 | minor | yes | the contribution table has no caption: "FEA yes" beside a verdict the FEA does not touch | reviewer | Batch P |
| F-2 | minor | yes | the UAS base row is rebuilt from one batch whether or not a 3-D wind exists | read (`environment.py:102`, `:150`) | Batch P |
| F-3 | minor | no | `docs/PHYSICS.md:1014` contradicts DECISIONS 1110 | reviewer | Batch P |
| F-4 | minor | no | DECISIONS 1097's claim about an old relative path | reviewer's probe | the row amended, the lead |
| F-5 | minor | no | `hr1.md`'s "to four figures" | reviewer | Batch P |

F recomputed every number the work-order code sets (the USV refit 0.96846, its sigma, the drag share, the glider multipliers, the FEA utilisation 2.873, the plan's seconds) and they agree with the code, the report and the records. G derived the statistics again (Wilson, Newcombe, the certifying size 73, the sequential bounds, subset simulation, EASI) and the comms and vehicle balances and found them right.

### Seen by the lead

| Id | What | Ruling |
|---|---|---|
| L-1 | a mission result is 0.4 to 1.3 MB of JSON, sent uncompressed: a three-robot run took 43 s to reach the laptop | gzip. Batch V |
| L-2 | on first load the page asks for the weather field with a box of no size and gets a 400 | Batch web |
| L-3 | the force chart's hint does not say what thrust and drag hold | Batch web |
| L-4 | a CSS comment sits after the wrong rule | Batch web |

## Refuted or changed by the lead

- **B-4, the fix is refused.** The reviewer reads the `* 0.5` on the estimate's skin-friction term as a mistake. On the reviewer's own spheroid (L 1.6 m, D 0.19 m, 1.5 m/s) the estimate as coded gives Cd 0.111 on the frontal area; Hoerner's streamlined-body formula on the wetted area gives about 0.115; without the 0.5 it gives 0.165. The Newtonian pressure term overstates a streamlined body's pressure drag and the half friction offsets it. Batch H reproduces the three numbers and pins the estimate to Hoerner's within its own 30 % spread.
- **D-1, rated major, not critical** (above).
- **D-2, not a code finding** (above).

## Outcome (written by the lead after the merges)

Six fix builders, one branch each (`fin-web`, `fin-s`, `fin-v`, `fin-h`, `fin-f`, `fin-p`), each merged into `mission-story` after the lead read its whole diff; a seventh (`fin-l`) for the launch pose found last. The hand-backs (`handback_*.md`) hold, per finding, the test and the message it failed with on `8d137f7`, and every number that moved. DECISIONS 1117 to 1146 are the record.

| Finding | Outcome |
|---|---|
| A-1 to A-7, A-9 to A-13, B-1, B-3, B-6, B-7, B-8 | fixed (batch S; DECISIONS 1118 to 1126) |
| A-8 | fixed in README (the lead) |
| E-1 to E-11, L-2 to L-4 | fixed (batch web; 1127). Not done: planning by keyboard alone, the status line repeated to a screen reader, the track swatch's colour |
| D-1, D-3 to D-10, B-2, L-1 | fixed (batch V; 1128 to 1130). Not done: a delete in the middle of the hangar's own writes; a `USER` line in the Dockerfile (the compose file already runs as 1000:1000); a live step target below 2 m |
| D-2 | not a code change: the owner's decision (1143) |
| C-1, C-2, C-3, C-7, C-8, B-5 | fixed (batch H; 1132 to 1136) |
| B-4 | the reviewer's fix refused, the number pinned, its range of validity measured and recorded (1136) |
| C-4, C-6 | fixed (batch F; 1131) |
| C-5 | not fixed: recorded with measured values (1137) |
| H-1, H-2, H-4, G-1 to G-4, F-1, F-2, F-3, F-5 | fixed (batch P; 1138 to 1141) |
| F-4 | row 1097 amended (1141) |
| H-3 | not fixed: recorded (1142) |

### What the measuring found that no reviewer had

- **Every stored design's grid index was made at the nominal ratio 2** (batch H, while fixing C-1): all six designs' drag spreads were 1.6 to 2.8 times too narrow. Ruled: a result with no stored ratio has no index (1132). The page computes that warning from the stored CFD now, so a stored design says it without its setup being run again (the lead).
- **Limitation L10's "firmware drift" was the bridge's frame error** (batch P, measuring G-1): touchdown 3.6 to 275 m from the ship before, 0.07 to 0.08 m after, six still-air trials a side. L10 is narrowed to what was measured (1140).
- **D-1 does not reproduce as reported on the deployed trimesh** (batch V): 5.1.1 already refuses a buffer outside the upload's folder; a file beside the upload was still read. Loading from bytes closes both (1128).
- **B-1 fails every run only for a slow robot** (batch S): a quad flies back inside the settling time; a boat's hold error went from 345 m to 8.7 m (1124).
- **One of the two SITL reply tests was pinning the bug** (batch P): it faced north, where the world and body frames differ.
- **The half friction of the drag estimate is right only near L/D 8** (batch H, pinning B-4): 3.2 times Hoerner's value at L/D 3, 0.55 at L/D 21 (1136).
- **A cross-batch failure**: batch V's folder rename against round 15's scan of raw writes (`tests/test_config.py`); named in its list by the lead.

### Seen on the staging copy (`:8741`, the merged code; the lead, in a browser and with `curl`)

- A stored three-robot result: 1,256,865 bytes plain, 185,396 gzipped.
- A fresh four-robot mission (`bcf01978`: glider, boat following it then holding, quad, Skiff; real weather 2023-03-07T17:00Z, the zone accepted and stored as naive UTC): the glider has a null throttle on 901 of 901 rows, no "motor" line and "Deepest point: 101.2 m"; the boat's lines read "A motor is at full power" / "No motor is at full power any more" and its hold after the follow stays within 8.6 m; the Skiff's line is "Stopped: capsized" at 1 s and its rows after that show it drifting (speed 0.28 m/s, g 0.80, power 0); the page shows "arrives in 3 min in 50% of runs", the kinds from the result, and the CSV has the `surfaces_*` columns with an empty throttle for the glider.
- A quad started at 0 m with a tolerance of 0 is refused with the new sentence (400).
- No new console error. The first weather request for a map of no size is gone.
- Runs made on 2026-11-30 keep the timeline stored with them (the old "Motors at full power" sentence): stored results are not rewritten.

### The Skiff's capsize (found by the lead in that fresh run)

HANDOFF had "the sample Skiff capsizes in its first second ... seen, not looked into". In `bcf01978` the Skiff reads roll 20.7 degrees at 1 s with a fluid force of 2.4 times its weight at 0 s, is marked capsized, and then never rolls past 1.2 degrees in the remaining 15 minutes of the same sea. A boat is placed at its calm-water depth before its wave field exists. Batch L measures and fixes the launch pose; its result is in `handback_l.md` and DECISIONS.

### Deployed (2026-12-02, the owner's "Yes, deploy")

The live app at :8740 runs `e7a464f` (DECISIONS 1147); the code it replaced is in `~/work/cafe/backup-2026-12-02/` on homebase. A fresh mission on it (`d088a543`, Hs 1.76 m) shows the launch fix in the sea it was found in: the Skiff's roll at 1 s is 2.4 degrees (20.7 before), its median maximum roll 3.1 degrees (58.9 before), no sample capsizes. It is still NO-GO: it misses its hold by 36.7 m against 25 m.
