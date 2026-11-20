# cafe

**Can these drones do the job out there?** Say where you'll deploy each drone (under the water,
on it, or over it), what it has to do, and which pairs must stay within range of each other. cafe
flies the whole fleet together through the real wind, currents and waves for that time and place.
It gives a GO / MARGINAL / NO-GO verdict for each drone and each range requirement, with the reasons.
Then it can fly the same plan with real ArduPilot firmware, or let your own fleet code drive.

Built for TEPEX-style deployments (gliders, a support boat, a quad overhead), but any drone works.

**Open it:** http://100.108.213.121:8740 (Tailscale only).

## The pre-mission check for TEPEX-C (`cafe.pm`)

A separate tool in `cafe/pm/` that runs a whole mission file (`missions/tepex_c_demo.yaml`) through the lab's own WRF/UMWM run and an ocean model, flies an ensemble of
every vehicle (glider, Saildrone-class boat, quadcopter, and the radio, acoustic and Iridium links between them), and writes a GO / MARGINAL / NO-GO report with the stage,
data, uncertainty and receipt behind every number. It is its own pipeline, not the app above; the app's web UI and the static demo do not read its `report.json`.

```bash
make install                                    # once: builds the cafe and cafe-pm docker images (the only step that runs on the host as it is)
export CAFE_HOST_DATA=$HOME/cafe-data && mkdir -p $CAFE_HOST_DATA
pm() { docker run --rm --ulimit core=0 --shm-size 16g -u $(id -u):$(id -g) -e HOME=/tmp -e PYTHONPATH=/app -e CAFE_DATA=/data -e CAFE_GIT_SHA=$(git rev-parse HEAD) \
       -e CAFE_GIT_DIRTY=$(if [ -n "$(git status --porcelain)" ]; then echo 1; else echo 0; fi) \
       -e CAFE_WORK=/data/work \
       -v $PWD:/app -v $CAFE_HOST_DATA:/data -w /app cafe-pm "$@"; }                                  # every other command runs inside the cafe-pm image
pm python -m cafe.pm fetch --mission missions/tepex_c_demo.yaml                                        # once: downloads the mission's data (resumable, ~2.5 h)
pm bin/run_premission --mission missions/tepex_c_demo.yaml --budget quick --gpus 0 --out runs/quick   # then open runs/quick/report/index.html
```

Run from the repository root, in a git checkout (the image has no `git`; the wrapper passes the commit and the clean-tree flag, which the ledgers and the acceptance golden need; outside a checkout the commit is empty and a stored CFD or SITL result stamped through the wrapper names no commit, which `make receipts` does not count). On homebase use `./pm.sh <command>` instead of `pm <command>`. The numpy, jax, xlb and gsw the pipeline needs are in the image, not on the host. Add `--cpus N --memory M` to the wrapper's `docker run` so the plan sees the limits (it needs the environment, 0.0031 GB per square degree of the padded box per window day, so 9 GB for the demo, plus 0.9 GB per stage-1 worker, and refuses a mission that does not fit); RUNBOOK step 1 has the details and the optional Bellhop build for acoustic links.

[`docs/RUNBOOK.md`](docs/RUNBOOK.md) takes it from a clean machine to a report and says which verdicts to trust; [`STATUS.md`](STATUS.md) says what is missing and why (no GPU,
the lab's HYCOM run, the lab server, platform datasheets); [`QUESTIONS_FOR_LAB.md`](QUESTIONS_FOR_LAB.md) lists what the lab can answer to close the gaps; `docs/CREDIBILITY.md`
explains the credibility report.

## Try it: the fleet demo (runs in your browser)

```bash
git clone https://github.com/aarohkandy/cafe && cd cafe/site && python3 -m http.server 8000
```

Then open http://localhost:8000. Press **Run**, drag the vehicles or the goal, pick another spot on the chart.
Everything in `site/` is static: the quick check runs on the viewer's own machine, so any static host
(GitHub Pages, Vercel, Netlify) only serves files. `site/js/sim.check.mjs` checks it against the full simulator:
`node --experimental-default-type=module site/js/sim.check.mjs`. The data in `site/data/` comes from
`./run.sh python -m cafe._site_data`.

## What you put in

| | How |
|---|---|
| **A drone** | Robots → *Add a robot*. Either a **simple shape** (torpedo AUV, buoyancy glider, cylinder pod, monohull, catamaran, quadcopter frame: a few dimensions in metres) or a **3-D model file** (STL/OBJ/PLY/glTF/3MF/STEP; for a sub, also how it moves: propeller + fins, buoyancy glider, or six-thruster ROV). Plus mass (blank for a sub = neutrally buoyant), propulsion or pump power, battery, electronics load, material and wall thickness. |
| **Where & when** | Mission → pick the time, add robots with a start point and legs (`goto`, `hold`, `follow` another drone). |
| **Keep in range** | Mission → *Add a range requirement*: drones A and B within N metres (3-D or horizontal), for at least X % of the time, optionally only during a time window. |
| **Sensors** | Robots → *Add a robot* → *Sensors*: the accuracy of its GPS and compass (and a sub's speed estimate), and a tick each for GPS, DVL, acoustic modem and radio; a blank number is a typical part, and the robot's page says what it navigates with. Every other number is set through the API. A mission and a live session take `"sensors": "on"` (the default through the API) or `"perfect"` (the robots fly on the true state). A design's spec takes a `sensors` object, for example `"sensors": {"gps": {"cep_m": 1.5}, "dvl": {}, "acoustic": {"loss": 0.2}}`: a sensor you leave out has the default of its kind, `false` removes it (only `gps`, `dvl`, `acoustic` and `radio` can go), an object overrides its numbers, and a DVL is fitted only when you ask for one. A glider's drone takes `surface_min` (1 to 1440 minutes, default 180): how often it comes up for a GPS fix. A bad value is a 400 that names the field. See *What the robots know*. |

**Or all from one file:** put your CAD files in `lab/cad/`, fill in the numbers and the deployment in
[`lab/fleet.json`](lab/fleet.json), then

```bash
python3 lab/check.py lab/fleet.json
```

It uploads each design, waits for it to be characterized, flies the deployment and prints every verdict
with what would make it pass, plus a link to the replay on the map. Designs whose file and numbers haven't
changed are re-used, so after the first run it goes straight to the deployment. As shipped, it runs a
STEP-file AUV with the example boat overhead.

CAD notes: a STEP made of several solids (hull, nose cone, tail as separate bodies) is fused into one on
import, and so is a mesh export of overlapping closed parts. Leave fins and wings out of a sub's model
(they're modelled as actuators); for a glider, give `wing_span`, `wing_chord` and `hull_d` instead.

Each design is characterized once, and every plan reuses the result:

| Step | What runs |
|---|---|
| Added mass | Capytaine BEM |
| Drag | OpenFOAM: RANS k-ω SST in 6 directions for subs and quads, interFoam free surface at Fn 0.2/0.3/0.4 for boats |
| Hull lift | Subs: the same RANS at 5° and 10° incidence in pitch and yaw, on the bare hull (wings and fins are lifting actuators already). Gives the lift and moment the 6-direction table can't, as a cross term exact on-axis and at each computed angle |
| Grid study | Every CFD case runs on two grids; when they disagree by more than a GCI of 30 % a third, finer grid runs and the uncertainty is taken from the finest pair |
| Structure | CalculiX FEA on the named parts. Hull collapse depth (linear buckling with follower-pressure and 0.5 knockdown, rated depth = collapse / 1.5); glider wing at stall lift and when handled; boat bottom slamming (ISO 12215-5); quad arm at full thrust; frame vibration modes |
| Glider speed | One full dive/climb in the 6-DOF model |

## What comes out

- A verdict for each drone and each range requirement, as a Wilson interval over Monte Carlo runs that
  vary weather error, CFD uncertainty, propulsion and battery spread and, with sensors on, each sensor's error. Shown as signal flags:
  **C** GO (≥ 90 %), **U** MARGINAL, **N** NO-GO. Every failure comes with its reason (battery empty,
  out of range for 14 min, below rated depth, hit the seafloor, ran aground, capsized, ran out of time, and,
  with sensors on, *goto ended over N m from where it took itself to be (navigation error)*) and,
  where it can be computed, the change that would pass: Wh short for the battery, Hs against the design-category
  limit, peak separation and minutes out of range for a range requirement, depth against rated depth, the current
  against top speed, and for a navigation failure the tolerance or the better position source that would pass (a more accurate GPS, a DVL within reach of the seafloor, a surfacing for a fix). Cards say when the design is an example (`sample`) or a drag/resistance is an estimate.
- **Reach maps**: where a drone can get to from a point in the hours you give it, or get to and back.
  Built on Zermelo navigation over the real current or wind field. A glider sees the current averaged
  over its dive band.
- Replay of every track on the map, with a 3-D view of each design and its FEA stress field.

## What the robots know (sensors)

With `"sensors": "on"` each robot flies on what its sensors would give it, and is still scored on the truth. Through the API this is the default; `"perfect"` gives the robots the true state, as cafe did before sensor models.

- **The error model.** A reading is the truth of a moment ago (lag), times a scale error and plus a bias (both drawn once per run), plus a slow wander, plus noise per sample, sampled at the sensor's rate and only while the sensor can work. A sub's GPS works only with its antenna out of the water.
- **The estimate has no filter.** It is the last position fix carried forward by the measured velocity. A sub under water dead-reckons from its compass and its speed through the water, corrected by the current it measured at its last surfacing (the Slocum's "set and drift"); with a DVL locked on the seafloor (0.05 to 50 m above it) it integrates the DVL's velocity instead. Roll, pitch, body rates and vertical speed are read true. A glider comes up for a GPS fix every `surface_min` minutes (default 180: an assumption).
- **Scored on the truth.** Failures (battery, seafloor, depth, grounding), hold and follow errors and every range requirement use the true state. A hold is held where the robot takes itself to be. A goto ends when the robot believes it is within the tolerance, and fails when it was then further than the tolerance from where it took itself to be; the leg reports the true distance from the point (`miss_m_p50`, `miss_m_p90`) and the navigation error (`nav_err_m_p50`, `nav_err_m_p90`) beside it.
- **Between robots.** Above water each end sends its own position by radio once a second and the range is the distance between the two estimates. With either antenna under water it is an acoustic exchange if both carry a modem (a quad has none): a slant range with the pair's sound-speed error and the modem's noise, available after the two-way travel time, at least a second apart. Nothing passes beyond the range requirement's `max_m`. A follower aims at its leader's last reported position, carried forward by the reported velocity for at most 5 s.
- **Random draws.** Each drone's sensors have their own generator, seeded from the mission seed, so switching sensors on changes no other draw. The nominal run (sample 0 of a batch) has the sensors' limits (rate, lag, no GPS under water, the unknown current) but none of their random error; a single run, such as a live session, has the error.

What each robot carries by default (`sensors.DEFAULTS`; quad: GPS, compass, barometer, radio; boat: GPS, compass, acoustic modem, radio; sub or glider: GPS, compass, depth sensor, dead reckoning, acoustic modem, radio, and a DVL only if the design asks). A number is published only where a source is named; every other one is an assumption:

| Sensor | The model uses | Source |
|---|---|---|
| GPS | 2.5 m CEP (2.12 m per axis, derived), 0.05 m/s per axis, 5 Hz, 0.12 s lag | u-blox NEO-M8N data sheet (UBX-15031086); the lag is ArduPilot's u-blox driver. **Assumed:** the error wanders over 600 s, and a fix takes 60 s once the antenna is out (the Slocum manual says 5 to 10 minutes) |
| Compass | 2.0 deg RMS, one bias per run | VectorNav VN-100 product brief. The magnetometers on autopilot GPS modules publish no figure, so this is a stand-in; the one bias per run is **assumed** |
| Depth sensor (sub, glider) | +-0.5 m down to 50 m, +-1.0 m to 190 m, +-2.0 m beyond, plus 2 mm noise | TE MS5837-30BA data sheet: +-50, +-100 and +-200 mbar by pressure range (converted to metres of depth by us) |
| Barometer (quad) | 0.10 m noise per sample | TE MS5611-01BA03 data sheet ("altitude resolution of 10 cm", used as noise); **assumed:** sampled at 50 Hz |
| DVL (only if asked) | 1.01 % of speed, bottom lock 0.05 to 50 m above the seafloor, 4 Hz | Water Linked DVL A50 data sheet; read as one sigma |
| Dead reckoning (sub, glider) | 0.03 m/s speed error | Merckelbach, Smeed and Griffiths 2010, for the Slocum. **Assumed** for propeller subs |
| Acoustic modem | 0.1 m noise, a sound speed good to 0.5 m/s, no packet lost | Blueprint SeaTrac X150 data sheet; Sea-Bird Application Note 06. **Assumed:** a nominal 1500 m/s, and no loss (no measured open-ocean figure was found; set `loss`) |
| Radio | each end's position once a second, no error added | **Assumed** |

The quotes, links and what each number is read as are in `DECISIONS.md` rows 1089 to 1108. The numbers are checked against their sheets in Receipts, group *Sensors*.

**With real firmware (the Emulator page).** The IMU, attitude and velocity sent to ArduPilot SITL stay true (SITL adds its own IMU noise, which matches a Pixhawk-class IMU's data sheet to about 20 %). The position sent is the truth plus the robot's navigation error, because SITL's simulated GPS has no horizontal error of its own. SITL is told the GPS rate, lag and velocity error and the barometer or depth noise. A sub under water with no DVL lock gets SITL's GPS switched off, and ArduSub's position modes need a position, so such a run fails with that reason. The mission script acts on the position the firmware reports and is scored on the truth; a follower reads its leader's reported position directly (the radio or acoustic link is not in the emulator); the compass error is not in the emulator. Checked by hand on 2026-11-20, one run each, not an automated test: a quad through ArduCopter and a thruster sub with a DVL through ArduSub were GO; the same sub without a DVL failed, as said.

## Example: the TEPEX chain (`./run.sh python -m cafe._tepex_api`)

On 2023-03-07 17:00 UTC at 10° N, 95° W, using WRF wind, HYCOM currents and WAVEWATCH III waves, with 16 runs each:

| Deployment | With perfect sensors | With sensors on (the default through the API) |
|---|---|---|
| Petrel glider surveys 2 km north at 5–100 m; Tern boat stays over it (1 km modem); Gnat quad relays 30 m above the boat for 20 min, then flies home (300 m radio) | Both range requirements **GO** (the pairs peak at 222 m and 55 m apart). Glider GO (79 min); boat GO (within 11 m of the glider). Quad **MARGINAL**: it lands with 22 % battery and runs flat in 1 of 15 runs, so shorten its stint or carry more battery. | **NO-GO.** The glider dead-reckons the whole leg (it does not come up for a fix in these two hours) and cannot feel the current: it takes itself to have arrived after 96 min while 629 m from the point (9 runs in 10 within 787 m). The boat follows where the glider says it is, so it is up to 683 m from where the glider really is, against the 300 m asked. The glider–boat requirement is **MARGINAL** (13 of 15 runs; up to 658 m apart, gaps up to 8 min); boat–quad is GO (55 m). The quad passes 7 runs of 15: flying home, in 5 runs it ends more than 3 m from where it takes itself to be (a 2.5 m GPS against a 3 m tolerance), besides the battery runs. |
| Same glider deployed 8 km from a boat holding station, 2 km modem | Link **NO-GO**: never in range, 9.4 km apart. The glider also can't cover its 2 km in the 1 h given (0.33 m/s). | The same verdicts: link **NO-GO**, never in range (9.6 km apart at the widest); the glider runs out of time; the boat holds within 9 m of its station. |

What would pass the first deployment with sensors on is in its advice: a goto tolerance for the glider of at least 836 m, or a fix before the point (a
smaller `surface_min` on the glider; a DVL helps only within 50 m of the seafloor). The perfect-sensor column is what `cafe._tepex_api`
gave through the deployed app; flying the first deployment directly through `cafe.mission` on orca on 2026-11-20 gave the same numbers. The sensors-on
column is from the same direct runs at this code (the deployed app does not run it yet). Sensors on took 4 % longer to compute (6,578 s against 6,304 s).

These are the example platforms. Swap in the real designs when their numbers arrive. Their design ids (what
`design` takes in a mission or live session):

| Id | Name | What |
|---|---|---|
| `sample-petrel` | Petrel | buoyancy glider (Slocum class) |
| `sample-tern` | Tern | 2.5 m electric workboat |
| `sample-quad` | Gnat | quadcopter |
| `sample-torpedo` | Remora | torpedo AUV |
| `sample-wigley` | Skiff | Wigley hull boat |

Example designs can't be deleted or re-run (the API answers 400); make your own to change anything.

## Ocean and weather data

- **Wind**: the WRF `wrfout_*` or hourly surface `wrfsfc_*` files under `WRF_DIR` (default `/work/wrf`,
  searched recursively). Any WRF Lambert/Mercator grid works; all files must share one grid. Hourly
  data is interpolated linearly in time. A snapshot with no other hour within 3 h of it is held
  constant and labelled as such; it's refused if it is more than 6 h from the mission.
- **On disk now**: UWIN-CM `run_nosal_2018020300b` (Kerns, UW), 25 hourly files, 2018-02-03 12 UTC to
  2018-02-04 12 UTC, plus the 2023-03-07 17 UTC snapshot used for the TEPEX example. More days of the
  2018 archive (2018-01-22 to 2018-07-20) drop in the same way: download `wrfsfc_d01_*` into a folder
  under `WRF_DIR`.
- **Currents (3-D)**: HYCOM GOFS 3.1 analysis (expt_93.0, 1/12°, 3-hourly, Jan 2018 to Sep 2024: the
  GLBv grid until Feb 2020, GLBy after), fetched for the mission box and cached. This includes the
  seafloor depth. tds.hycom.org sometimes accepts a connection and never answers, so every HYCOM read runs in a
  child process under a hard deadline (`CAFE_HYCOM_AXES_S`, default 90 s, for the small time/lat/lon/depth axes,
  cached on disk after the first read; `CAFE_HYCOM_SLICE_S`, default 300 s, for the data). On a timeout the run
  continues without currents (see below) and says so in its warnings; HYCOM is not retried for 10 minutes.
  `./run.sh python -m cafe.ocean deadline` proves the deadline fires against a server that never answers.
- **Waves**: NOAA WAVEWATCH III (Hs, peak period, direction), fetched and cached the same way, from NOAA's
  ERDDAP or, when that copy is down (it broke on 2026-10-10), from PacIOOS directly.
- The UWIN-CM wrfout and wrfrst files checked so far have their coupled-ocean fields
  (`UOCE/VOCE`, `UE/VE_ESMF`, `HS_UMWM`) all zero, so cafe uses HYCOM and WW3 for the ocean. If those
  servers are down, the run says so and widens the current uncertainty instead of inventing a field.

## Drive it with your own code

```python
import requests
api = "http://100.108.213.121:8740/api/live"
s = requests.post(api, json={"t0": "2023-03-07T17:00", "hours": 2, "drones": [
        {"id": "g1", "design": "sample-petrel", "start": [10.0, -95.0, 5]},
        {"id": "boat", "design": "sample-tern", "start": [10.0, -95.01, 0]}],
    "links": [{"a": "g1", "b": "boat", "max_m": 2000}]}).json()      # add "sensors": "perfect" for the true state
st = requests.post(f"{api}/{s['id']}/step", json={"seconds": 60, "targets": {
        "boat": {"lat": 10.0, "lon": -95.0, "speed": 1.0}}}).json()
boat = st["drones"]["boat"]
print(boat["lat"], boat["lon"], boat["position_source"], boat["fix_age_s"])   # what the boat knows
print(boat["truth"]["lat"], boat["truth"]["lon"])                              # where it really is
print(st["links"])                                                             # the measured range, and under "truth" the real one
```

Sensors are on unless you say `"sensors": "perfect"`, so what your code reads is what the robots would know.
The top level of each drone is its navigation estimate: `lat`, `lon`, `z`, `heading_deg`, `ground_speed`,
`vertical_speed`, `position_source` (`"gps"`, `"dvl"` or `"dead reckoning"`), `fix_age_s`, and `sensors` (each
sensor's latest reading and the time `t` it was valid at; a reading keeps its `t` until the sensor samples again),
then `battery_left`, `alive`, `failure`, `z_meaning` and `truth` (the real `lat`, `lon`, `z`, `heading_deg`,
`ground_speed`, `vertical_speed`, `flow_ne` and `flow_kind`: use it to score your code). A link has the measured
`distance_m` (null until there is one), `age_s`, `via` (`"radio"` or `"acoustic"`) and `truth` (`distance_m`,
`in_range`). With `"sensors": "perfect"` the top level equals `truth`, `sensors` is null, and `position_source`
and `via` are `"truth"`. **This changed what an existing script reads:** the same top-level keys now hold the
estimate, and `in_range` and `flow_ne` moved under `truth`. The built-in autopilot flies on the same estimate.
Your code reads every robot's estimate directly, with no radio or acoustic link between it and the robots.

`hours` (0.5–48, default 6) is how long the session can run; its weather and ocean are loaded when it is
created, so the first session in a new area takes a few minutes while HYCOM currents download (cached
after that). The built-in autopilots fly each drone to its target, so your code is tested at the level it really
works: deciding where each drone should be. The Autopilot page does the same with ArduCopter, ArduRover
or ArduSub SITL in the loop.

## Proof

The **Receipts** page checks each claim against a formula or a published measurement, for example:
Wigley hull resistance against the Kajitani towing tank, REMUS drag against Prestero, hull side force
and yaw moment at 4–12° drift against the DARPA SUBOFF captive-model tests (Roddy 1990), and long-tube
collapse against Bresse. It also checks a free-free tube's bending stress under inertia relief against
beam theory, and quad hover RPM against bench data. Reach is checked against exact Zermelo times, link
statistics against exact geometry, and fast mode against ArduCopter firmware on the same mission.
Context rows are shown for orientation and never count as a pass. The Sensors group reads each sensor model back against the figure of the data sheet it comes from (12 rows: a statistic of 40,000 draws against the sheet, or an exact case); `python -m cafe.pm receipts` does not list it yet, `./run.sh python -m cafe.receipts` does.

Run them: `./run.sh python -m cafe.receipts /work/runs` (the directory must exist, so on a new machine `mkdir -p` it or leave the argument out; any other first word is a usage error, exit 2, before anything runs). The slow CFD cases are produced once with
`python -m cafe.cfd external torpedo /work/runs/t1`, `... surface wigley /work/runs/w1` and
`... incidence suboff /work/runs/s1 3.344` (three grids, about 1 h on 6 cores). The files carry a stamp (date, host, git sha, digest of `cafe/*.py`); the git sha must name a commit (`./run.sh` passes `CAFE_GIT_SHA` as `pm.sh` does, and `python -m cafe.cfd` and `python -m cafe.receipts stamp` refuse to write a stamp with none, review round 13, M-24); one made before the stamp existed, or `runs/crosscheck.json`, is stamped with `python -m cafe.receipts stamp FILE` after you have looked at it, and a result without a stamp of the current code is a context row, not a pass. Adversarial review notes: `REVIEW.md`.

## Files

`geom.py` meshes, samples, hydrostatics · `shapes.py` simple shapes and their structural parts ·
`env.py` WRF + waves + gusts · `ocean.py` HYCOM / WW3 · `cfd.py` OpenFOAM · `fea.py` CalculiX ·
`hangar.py` characterization · `vehicle.py` · `dyn.py` 6-DOF · `ctrl.py` autopilots · `sensors.py` sensor models, the navigation estimate, what two robots learn of each other ·
`mission.py` fleet missions, links, verdicts · `reach.py` · `live.py` your-code sessions ·
`emulator.py` ArduPilot SITL bridge · `worker.py` job queue · `receipts.py` · `app.py` + `static/`.

Server: `~/services/cafe/compose.yml` on homebase (`cafe` = API, `cafe-worker` = jobs); code at
`~/work/cafe/src` (mounted live at `/app`, so `config/` is under it too: `cafe/fea.py` reads `/app/config/assumptions.yaml`), data at `~/work/cafe/data`. After a change, run `./sync.sh` (it sends the whole tree, `config/` included; `./run.sh` sends `cafe/` and `config/`), then
`docker restart cafe` (jobs run as fresh processes, so the worker picks up new code by itself: all of `cafe/`
except `worker.py`, whose loop is long-lived). After changing `worker.py`, `docker restart cafe-worker`; it re-queues
anything marked running, so a CFD characterization in progress starts over: check `/api/designs` first.

Pinned packages: `requirements.txt` holds the direct dependencies at the versions in the running image (the
Dockerfile pins `capytaine` too); transitive packages float. The ArduPilot SITL binaries and `.parm` files in
`~/work/cafe/data/sitl/` (`arducopter`, `ardurover`, `ardusub`) are ArduPilot 4.7.1 (git `dbe79216`), static x86-64
builds dated 2026-10-10. `arducopter` is byte for byte ArduPilot's own published build
(`firmware.ardupilot.org/Copter/stable-4.7.1/SITL_x86_64_linux_gnu/arducopter`, checked 2026-11-03), and `copter.parm`
and `copter-X.parm` are `Tools/autotest/default_params` at that commit: `sh bench/install_sitl.sh [DIR]` fetches all
three and checks their sha-256, which is how CI and a lab install get them. `ardurover` and `ardusub` are used only by
the app, not by the pre-mission pipeline; if they are lost, rebuild `Rover-4.7.1`/`Sub-4.7.1` for SITL
(`waf configure --board sitl`). sha256: arducopter `011627d4…`, ardurover `ef27042b…`, ardusub `e659c26c…`.

## Known limits: read before trusting a GO or a NO-GO

- The example designs (Petrel glider, Tern boat, Gnat quad) are stand-ins until the real platform
  numbers arrive. Results for them describe those examples, not your drones.
- The TEPEX date (2023-03-07) has one weather snapshot, so its wind is frozen in time (flagged in the
  results), and the wind error is widened with time from the snapshot (0.6 m/s per hour per component, capped at
  4 m/s, added in quadrature to the 1.5 m/s model error; a guess, see `SIG` in `mission.py`). The 2018 UWIN-CM
  day has hourly wind.
- Hull lift is tabulated at 5° and 10° incidence and held beyond: reliable to roughly ±15°, symmetric
  about each plane, forward motion only. Against the SUBOFF captive-model drift tests (Receipts → Hull
  lift) the grid-converged side force is 5 % high at 4° and 11–21 % low at 8–12°, as RANS usually is
  past crossflow separation. A reversing hull falls back to the on-axis table. Uploaded meshes should leave fins out:
  fins are actuators, so fins in the mesh would be counted twice.
- Boat resistance is computed at Fn 0.2–0.4 and extrapolated ∝V² above that.
- Boats get a passive skeg sized for a typical directional-stability margin (1.5× the hull's Munk moment),
  because the on-axis CFD carries no hull lift. Enter `skeg_area` once the real one is known.
- Structure: boat hulls are unstiffened shells (conservative); quad frames modelled as solid overstate
  hollow tubes. Uploaded meshes with needle tips or knife edges can't carry a shell wall there; use
  the simple shapes or round them off.
- ArduSub has no fin control, so finned torpedoes and gliders run in fast mode only, not in the emulator.
- A boat did not fly in the emulator when it was tried on 2026-11-20 (the example boat, one mission): ArduRover raised an EKF failsafe right after arming,
  with perfect sensors too and on the code from before the sensor models (DECISIONS 1109). Quads and thruster subs flew.
- **Sensors: what is not simulated.** IMU noise and any sensor-fusion filter in fast mode (the estimate is the last fix carried forward by the measured velocity); the compass error in the firmware emulator; USBL bearing; acoustic multipath, shadow zones and ray bending; acoustic packet loss, unless you set `loss` (no measured open-ocean figure was found); GPS wash-over at the sea surface; weather drift of the barometer; sensor failures; a robot's battery reading (read true). The GPS errors of two nearby robots are drawn independently, though real receivers near each other share part of their error, so the relative error between two robots is overstated. Through the live API your code reads every robot's estimate directly, with no link between it and the robots. A GO with sensors on is a GO against the listed errors only.
- **Sensors: the assumptions.** The GPS error wanders over 600 s; a fix takes 60 s once a sub's antenna is out of the water (the Slocum manual says 5 to 10 minutes); the antenna is out when the sub's centre is within 0.5 m of the surface; a glider comes up every 180 min; the dead-reckoning speed error is 0.03 m/s for propeller subs (published for the Slocum only); the speed of sound is a nominal 1500 m/s; the radio sends once a second; the barometer is sampled at 50 Hz; the compass figure is a VectorNav VN-100's (the magnetometers on autopilot GPS modules publish none) and is one constant bias per run; the DVL's 1.01 % and the GPS velocity's 0.05 m/s are read as one sigma. Each is a field you can override (`sensors` in the design, `surface_min` on the drone). The lab's own sensors and surfacing interval are in `QUESTIONS_FOR_LAB.md` item 21.
- Sensors in the firmware emulator were checked by hand, one run each, on 2026-11-20, and not by an automated test (DECISIONS 1104). A sub with no position source (under water, no DVL lock) cannot hold a position in ArduSub: the run fails and says so.
- The web UI sets the main sensor numbers and which sensors are fitted; the rest (rates, lag, the wander time, a DVL's reach, packet loss) and `"sensors": "perfect"` for a mission are API only. The page asks the server what it has (`/api/sensors`): against a server without sensor models it hides the Sensors group and says that sensor noise is not simulated, which is then true.
- Deliberate shortcuts are marked `ponytail:` in the code.
