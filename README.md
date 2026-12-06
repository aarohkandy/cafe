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
  vary weather error, CFD uncertainty, propulsion and battery spread. Shown as signal flags:
  **C** GO (≥ 90 %), **U** MARGINAL, **N** NO-GO. Every failure comes with its reason (battery empty,
  out of range for 14 min, below rated depth, hit the seafloor, ran aground, capsized, ran out of time) and,
  where it can be computed, the change that would pass: Wh short for the battery, Hs against the design-category
  limit, peak separation and minutes out of range for a range requirement, depth against rated depth, the current
  against top speed. Cards say when the design is an example (`sample`) or a drag/resistance is an estimate.
- **Reach maps**: where a drone can get to from a point in the hours you give it, or get to and back.
  Built on Zermelo navigation over the real current or wind field. A glider sees the current averaged
  over its dive band.
- Replay of every track on the map, with a 3-D view of each design and its FEA stress field.
- **What happens, in order** (Result → *What happens*): for each robot a timeline of the nominal run: where it starts, each leg it
  begins and finishes, dives, battery marks, stretches with a motor at full power, a failure and whether the robot stops, the end.
  Click a line and the map and charts move to that moment.
- **Forces and telemetry** (Result → *At m:ss* and *Over time*): every second of the nominal run has the speed over the ground and
  through the water or air, electrical power, g-load, throttle, and the propeller thrust, the force of the fins, wings, rudders and
  skegs, the drag, water (buoyancy and wave) and wind force vectors in body axes, with the peaks of thrust, drag, g-load, roll,
  speed and power (each the largest of the once-a-second readings).
- **The data** (Result → *Get the data*): one CSV per robot (a row per second), the timeline as CSV, and the whole result as JSON.
  [`docs/MISSION_DATA.md`](docs/MISSION_DATA.md) names every field, its unit and its frame.

## Example: the TEPEX chain (`./run.sh python -m cafe._tepex_api`)

On 2023-03-07 17:00 UTC at 10° N, 95° W, using WRF wind, HYCOM currents and WAVEWATCH III waves, with 16 runs each:

| Deployment | Result |
|---|---|
| Petrel glider surveys 2 km north at 5–100 m; Tern boat stays over it (1 km modem); Gnat quad relays 30 m above the boat for 20 min, then flies home (300 m radio) | Both range requirements **GO** (the pairs peak at 222 m and 55 m apart). Glider GO (79 min); boat GO (within 11 m of the glider). Quad **MARGINAL**: it lands with 22 % battery and runs flat in 1 of 15 runs, so shorten its stint or carry more battery. |
| Same glider deployed 8 km from a boat holding station, 2 km modem | Link **NO-GO**: never in range, 9.4 km apart. The glider also can't cover its 2 km in the 1 h given (0.33 m/s). |

Measured again on 2026-12-05 with the code of the final review and the example robots' setup run again (missions `ce7161d4` and `0e63fecc`): every number above came out the same (DECISIONS 1151).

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
    "links": [{"a": "g1", "b": "boat", "max_m": 2000}]}).json()
st = requests.post(f"{api}/{s['id']}/step", json={"seconds": 60, "targets": {
        "boat": {"lat": 10.0, "lon": -95.0, "speed": 1.0}}}).json()
print(st["drones"]["boat"], st["links"])
```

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
Context rows are shown for orientation and never count as a pass.

Run them: `./run.sh python -m cafe.receipts /work/runs` (the directory must exist, so on a new machine `mkdir -p` it or leave the argument out; any other first word is a usage error, exit 2, before anything runs). The slow CFD cases are produced once with
`python -m cafe.cfd external torpedo /work/runs/t1`, `... surface wigley /work/runs/w1` and
`... incidence suboff /work/runs/s1 3.344` (three grids, about 1 h on 6 cores). The files carry a stamp (date, host, git sha, digest of `cafe/*.py`); the git sha must name a commit (`./run.sh` passes `CAFE_GIT_SHA` as `pm.sh` does, and `python -m cafe.cfd` and `python -m cafe.receipts stamp` refuse to write a stamp with none, review round 13, M-24); one made before the stamp existed, or `runs/crosscheck.json`, is stamped with `python -m cafe.receipts stamp FILE` after you have looked at it, and a result without a stamp of the current code is a context row, not a pass. Adversarial review notes: `REVIEW.md`.

## Files

`geom.py` meshes, samples, hydrostatics · `shapes.py` simple shapes and their structural parts ·
`env.py` WRF + waves + gusts · `ocean.py` HYCOM / WW3 · `cfd.py` OpenFOAM · `fea.py` CalculiX ·
`hangar.py` characterization · `vehicle.py` · `dyn.py` 6-DOF · `ctrl.py` autopilots ·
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
- Deliberate shortcuts are marked `ponytail:` in the code.
