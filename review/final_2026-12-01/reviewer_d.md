# Reviewer D: the web server and deployment, and the secrets sweep

Read: `cafe/app.py` 1-659 in full (every route), `cafe/worker.py` 1-50, `cafe/atomic.py` 1-113, `cafe/live.py` 1-127, `cafe/_tepex_api.py` 1-62, `cafe/_seed.py` 1-113, `Dockerfile`, `Dockerfile.pm`, `run.sh`, `sync.sh`, `pm.sh`, `bin/pmx.sh`, `bin/pm_checks.sh`, `bin/orca_setup.sh`, `bin/worker_setup.sh`, `bin/proot_run.sh` in full; `.github/workflows/premission.yml`, `requirements.txt`, `.gitignore`. Read around the routes to know what they call: `cafe/geom.py` 1-67 (`_read`, `load`, `normalize`), `cafe/hangar.py` 20-60 and 268-418 (job lifecycle, status writes), `cafe/mission.py` 90-146, 176, 610-650, 674-694, `cafe/env.py` 25-62 and 98-200, `cafe/emulator.py` 1-12, 72-110, 311-352, `cafe/shapes.py` 37-57, `cafe/story.py` 177-193, `cafe/static/app.js` 162-179 and 285-297, `cafe/static/index.html` 38-67; trimesh's `resolvers.FilePathResolver.get` (installed 4.12.2). Secrets sweep: every file of `git ls-files` (738) grepped for known key and token formats, credential assignments, private-key blocks, IP addresses, e-mail addresses, home paths, UUIDs, cloud and host names; each hit's context read. `git log` only scanned for commit messages and deleted file names that suggest a removed secret (none).
Skimmed: `bin/orca_gate.sh`, `bin/orca_suite.sh`. Did not reach: `bin/orca_sync.sh`, `bin/orca_watch.sh`, `bin/orca_ready.sh`, `bin/proot_suite.sh`, `bin/run_premission`, `bin/sync_filters` in depth.

## D-1 An uploaded glTF reads any file the server can read, and the mesh route hands its bytes back
severity: critical.  wrong data to act on: no
where: cafe/app.py:168-176 and 289-305; cafe/geom.py:30
what: `POST /api/designs` accepts `.gltf`/`.glb`, saves it as `designs/<id>/upload.gltf` and calls `trimesh.load(path, force="mesh")`. Given a path, trimesh builds a `FilePathResolver` on the file's folder, and a glTF buffer's `uri` is joined to that folder with `os.path.join`, so `"../../secret"` or an absolute `"/proc/self/environ"` is opened and read. An index accessor of type UNSIGNED_BYTE over that buffer turns each byte of the file into a face index; with a second (inline `data:`) buffer of 256 vertices at x = 0..255, the triangles spell the file. The design is saved (kind `uav` needs no closed surface), `mesh.stl` is written, and `GET /api/designs/<id>/mesh` returns `vertices` and `faces` at once, before any characterization. Only triangles with three distinct bytes survive `nondegenerate_faces`, so most of a text file comes back. The `Dockerfile` has no `USER`, so unless the compose file (not in the repository) sets one, the API runs as root in its container.
evidence: probe (`rev_d/mk.py`, `rev_d/ld.py` in the scratchpad; trimesh 4.12.2 on the laptop, the image pins 5.1.1). The probe builds a glTF whose second buffer is `{"uri": "../../secret.txt"}`, puts it two folders below that file, and loads it the way `geom._read` does:
```
Trimesh 9
b'SECRET_TOKEN=abcdefghijklmn'
```
trimesh `resolvers.py:144-150`: `path = os.path.join(self.parent, name.strip())` ... `with open(path, "rb") as f: data = f.read()`.
fix: load from bytes so no path resolver exists: `trimesh.load(io.BytesIO(raw.read_bytes()), file_type=suffix[1:], force="mesh")` (an external `uri` then fails as unreadable). A single-file upload can never carry a glTF's side files, so no working upload is lost; OBJ `mtllib` stops being followed too (materials are not used). Also give the image a non-root `USER`. Check on the 5.1.1 image that a `uri` is then refused.

## D-2 Private infrastructure details are in tracked files of a public repository (no key, token or password found)
severity: critical (the prompt's rule for a private detail in a tracked file; no credential is exposed).  wrong data to act on: no
where: README.md:11; cafe/_tepex_api.py:10; run.sh:4,7; sync.sh:3; pm.sh:9; bin/pmx.sh:11; bin/worker_setup.sh:12; review/workorder/handbacks/hullrans.md:48; review/orca/PROBLEMS.md:173; HANDOFF.md:264, 288; docs/orca/README.md:3; CLAUDE.md:54
what: the server's tailnet address `100.108.x.x` (44 places), its login `azureuser` and the key file name `homebase_ed25519` in ready-to-run `ssh -i` lines (18 places); the lab machine's tailnet address and sshd port (`100.72.x.x:2222`, hullrans.md:48) and how it was joined to a personal tailnet with a userspace Tailscale and a private sshd (docs/orca/README.md:3, bin/orca_setup.sh); the laptop's reverse-DNS name, which names the home ISP and state (`Mac.hsd1.<state>.<isp>.net`, PROBLEMS.md:173); the Azure resource names and the billing posture (HANDOFF.md:288: a Sponsorship with "spending limit Off" and the credit amount); the owner's local user name in 106 `/Users/<name>` paths. None of these is reachable without the tailnet, but together they are a map of the owner's machines and money for anyone who reads the repository.
evidence: read. Sweep patterns with no hit in any tracked file: AWS `AKIA…`, GitHub `ghp_`/`github_pat_`/`gho_`, `sk-…`, `sk-ant-`, Slack `xox?-`, Google `AIza…`, `-----BEGIN … PRIVATE KEY`, `tskey-`, `hf_…`, JWT `eyJ…`, and `password|secret|api_key|token|bearer|client_secret|private_key` followed by `=` or `:` (two hits, both prose or a test fixture name). `config/certs/incommon_rsa_server_ca2.pem` is a public CA certificate (no PRIVATE block). The two `ssh-ed25519 AAAA…` lines in `bin/orca_setup.sh:69-70` are public keys. The UUIDs found are scratchpad session folders and a GEBCO DOI. No commit message or deleted file name suggests a secret in history.
fix: before the push, replace the addresses, login and key path by placeholders read from the environment (`PM_HOST`, `CAFE_API` already exist; give them no default), and drop or redact the ISP host name, the orca address and the billing lines from the records. Could break: `tests/test_runners.py` pins some default command lines and would need the placeholder.

## D-3 One upload can freeze the whole API and fill the disk: no size limit, parsing on the event loop, gmsh with no timeout
severity: major.  wrong data to act on: no
where: cafe/app.py:159, 174, 176; cafe/geom.py:19-28
what: `create_design` is `async def`, so FastAPI runs it on the event loop itself, and everything in it is blocking: `await mesh.read()` loads the whole file into memory (no size cap; starlette limits only non-file parts), `write_bytes` puts a second copy on the 97 %-full disk, then `geom.load` (trimesh parse, `split`, a manifold boolean union, `fix_normals`, export) runs on the loop. For a STEP/IGES file `subprocess.run([... gmsh ...], check=True, capture_output=True)` has no `timeout`. While any of it runs, every other request (mission polling, the map, live steps) waits; a STEP that makes OpenCASCADE hang holds the API forever. A 3MF is a zip (a zip bomb expands fully). The STEP path's `tempfile.mkdtemp()` folder with its `m.stl` is never removed, one per upload. RAM on the shared box is the stated constraint (CLAUDE.md).
evidence: read: `async def create_design(...)` (159), `raw.write_bytes(await mesh.read())` (174), `m = geom.load(raw, ...)` (176) with no `await`/threadpool; geom.py:19 `out = pathlib.Path(tempfile.mkdtemp()) / "m.stl"`, 20-28 `subprocess.run(..., check=True, capture_output=True)`.
fix: make it a plain `def` (FastAPI runs those in its threadpool), copy `mesh.file` to disk in chunks and stop at a cap (say 200 MB, 413 beyond), `timeout=` on the gmsh run, `TemporaryDirectory` for its output. Could break: nothing that works today, except uploads larger than the cap.

## D-4 Delete and re-run do not coordinate with the worker: a re-run can be lost or a good run marked failed, and a delete can stop the queue
severity: minor.  wrong data to act on: no
where: cafe/app.py:271-286; cafe/worker.py:35-45; cafe/hangar.py:34-35, 275-388
what: (a) `rerun_design` writes `queued` whatever the state. On a running design the hangar's next `job.status("running", ...)` overwrites it and the re-run never happens, though the response said `queued`; if it lands after the hangar's last write (`done`) and before the process exits, the worker finds `queued` for a finished process and writes `failed: job process exited (0)` over a good result. (b) `delete_design` refuses only `running`. A delete of a `queued` design between the worker's `state(d)` and its `atomic.write_json(d / "status.json", running)` makes `os.open` in a missing folder raise `FileNotFoundError`, which nothing in `main()` catches: the worker exits and no job of any kind starts until it is restarted (its restart policy is in the untracked compose file). `p.stat()` in the sort key has the same race. A delete racing the job's own first writes can leave `rmtree` failing (500) with a folder that has no `spec.json`: invisible in the list and undeletable through the API (`_design_dir` needs `spec.json`).
evidence: read: app.py:285 `atomic.write_json(d / "status.json", dict(state="queued", ...))` with no state check; worker.py:38-39 `if state(d) in ("running", "queued"): ... state="failed", error=f"job process exited ({p.returncode})"`; worker.py:40-43 glob, `state`, `stat`, `write_json` with no `try`. The race was not run.
fix: refuse re-run while `queued` or `running` (409, as delete does for running); refuse delete while `queued` too; in the worker wrap the per-directory start in `try/except FileNotFoundError: continue`. Could break: a user can no longer cancel a queued design by deleting it (there is no cancel route).

## D-5 The mission check passes fields that turn a fine plan into NO-GO: a cleared "within m" box, a reserve over 100 %, and more
severity: minor.  wrong data to act on: yes
where: cafe/app.py:414-466 (`check_fleet`); cafe/static/app.js:162, 173, 179, 291; cafe/mission.py:515, 616-637
what: `check_fleet` checks leg types, `minutes`, points, links, `max_hours`, `samples`, but not `tol_m`, `offset`, a drone's `speed`, a link's `until_min`/`from_min`, `reserve`, `seed`, whether `t0` parses, or how many drones there are. The UI's inline number boxes send `+e.target.value`, so clearing a hold's or follow's "within ... m" box sends `tol_m: 0`; the mission is accepted (200) and every run fails `hold error over 0 m` (goto: `dist < 0` never arrives), so the verdict is NO-GO. Typing 150 in "Battery reserve (%)" (the `max="80"` attribute does not stop typing, and `#run` does not validate the form) sends `reserve: 1.5`: every run is `under 150% battery reserve`. A negative reserve switches the reserve rule off. A text `seed`, `tol_m` or `until_min`, or an unparseable `t0`, is accepted and fails later in the worker. Drones per mission are unbounded (a live session caps them at 12), and no route cancels a job, so one mission can hold one of the two mission slots for days.
evidence: read: app.js:162 `onchange: e => on(+e.target.value)`; app.js:291 `reserve: +$("#reserve").value / 100`; mission.py:636-637 `bad = ... per ... > l["tol_m"]` / `f"{l['type']} error over {l['tol_m']:.0f} m"`; mission.py:622-623 `low = (why == "") & (left < reserve)`.
fix: in `check_fleet`: `tol_m` finite and > 0, `reserve` in [0, 0.8] (the UI's own range), `speed` finite and > 0, `until_min`/`from_min` finite and >= 0, `seed` a non-negative int, `t0` parsed with `fromisoformat` and naive (see D-6), drones at most 12 as in live. Could break: stored missions are not re-checked, so none.

## D-6 A start time with a time zone, or a text seed, is a 500
severity: minor.  wrong data to act on: no
where: cafe/app.py:332-336, 365-374, 608-611; cafe/live.py:37, 44; cafe/env.py:26, 138
what: the weather catalogue keys are naive datetimes (`strptime`). `t=2023-03-07T17:00Z` or `+00:00` (Python 3.12's `fromisoformat` accepts both) gives an aware `t0`; `Env` does `t in cat` (False) and then `t - t0` in `min(...)`, a `TypeError`. `/api/env/field` and `/api/reach` catch only `ValueError`, so the answer is a 500; `/api/live` too (`hours_after` returns 0, the World is built, `Env` raises). A mission with such a `t0` is accepted and fails in the worker with "can't subtract offset-naive and offset-aware datetimes". In `/api/live`, `seed: "x"` or `1.5` reaches `np.random.default_rng` (mission.py:176), a `TypeError`, a 500.
evidence: probe:
```
cat={dt.datetime(2023,3,7,17):1}; t0=dt.datetime.fromisoformat('2023-03-07T17:00+00:00').replace(minute=0)
False
TypeError can't subtract offset-naive and offset-aware datetimes
default_rng: 'x' TypeError, 1.5 TypeError, {'a': 1} TypeError
```
fix: one helper for every route: parse `t0`, convert an aware value to UTC and drop the zone (or refuse it, 400); check `seed` is a non-negative int. Could break: nothing.

## D-7 An external-firmware drone is told the wrong UDP port when an instance's ports are busy
severity: minor.  wrong data to act on: yes
where: cafe/emulator.py:329-352 (reached through `POST /api/emulations`, whose `check_fleet` passes a drone's `external: true`)
what: the loop is `for i, x in enumerate(drones)`, the instance is `inst = free_instance(...)`, and `i = inst` is set only in the SITL branch. For an external drone the log line the user reads (it is in `GET /api/emulations/{id}`'s `log`) says `waiting for external firmware on udp {9002 + 10 * i}` with `i` the drone's position in the list, while the `Sim` was built on `inst`. They differ whenever `free_instance` skipped a busy instance, which its own docstring says happens after a killed SITL ("TIME_WAIT for a while"). The firmware is then pointed at a port nobody listens on.
evidence: read: 329 `for i, x in enumerate(drones):`, 334 `inst = free_instance({s.i for s in sims.values()})`, 335 `sim = Sim(inst, ...)`, 340 `i = inst` (inside `if not x.get("external")`), 352 `log(f"... udp {9002 + 10 * i}")`.
fix: use `inst` in the log line. Could break: nothing.

## D-8 More than four live sessions can be opened at once, and reading a session races its step
severity: minor.  wrong data to act on: no
where: cafe/live.py:24-51, 54-59, 62-69; cafe/app.py:629-635
what: `create` checks `len(SESSIONS) >= MAX_SESSIONS` under `LOCK`, releases it, builds the `World` (the weather and HYCOM load, which the file says can take minutes), then inserts. Requests that arrive during a build all pass the check, so the cap of four is not a cap, and each session keeps its whole environment in the API process. `GET /api/live/{sid}` calls `state(w)` without the session's `lock` while a `step` of up to 30,000 ticks may be mutating the same arrays, so a reply can mix positions and batteries from two ticks.
evidence: read: live.py:25-29 then 47-50 (`w = World(mission, B=1)` outside the lock, insert under a second `with LOCK`); app.py:633 `return live.state(live.get(sid)["world"])`; live.py:69 the step holds `s["lock"]`.
fix: reserve the slot under the lock before building (insert a placeholder, remove it on failure); take `s["lock"]` in `live_get`. Could break: a `GET` waits for a running step.

## D-9 Error replies show server paths and drop the reason a CAD file failed
severity: minor.  wrong data to act on: no
where: cafe/app.py:177-179; cafe/geom.py:20-29
what: `couldn't read the model: {e}` returns e.g. `/work/designs/<id>/upload.stl: no triangles found` (the server's layout). For a STEP the exception is `CalledProcessError`, whose text is the whole inline Python program; gmsh's stderr, the only useful part, is captured and thrown away.
evidence: read: geom.py:29 `raise ValueError(f"{path}: no triangles found")`; geom.py:28 `check=True, capture_output=True`; app.py:179 `raise HTTPException(400, f"couldn't read the model: {e}")`.
fix: report `raw.name` instead of the path, and on `CalledProcessError` the last lines of `e.stderr`. Could break: tests that pin the message text.

## D-10 An example design half-made at startup is never rebuilt, and every sample mission then fails
severity: minor.  wrong data to act on: no
where: cafe/app.py:55-71, 193-204
what: `_startup` builds `sample-<key>` only `if not d.exists()`, and writes `mkdir`, then the mesh, then `spec.json`, then `status.json`. A restart or a full disk between `mkdir` and `spec.json` leaves a folder with no `spec.json`: the list skips it, `_design_dir` 404s it, and the next startup sees the folder and does not rebuild it. The README's examples and every sample mission (`_tepex_api.py`) then fail with "design isn't characterized yet (missing)".
evidence: read: 62 `if not d.exists():`, 66-71 `d.mkdir()` ... `atomic.write_json(d / "spec.json", spec)`.
fix: test for `d / "spec.json"` instead of `d`, and build into a temporary sibling renamed into place. Could break: nothing.

## Suspicions, not shown
- `POST /api/live/{sid}/step` with `seconds: 600` runs 30,000 ticks (TICK 0.02) synchronously in the API process; with 12 drones this may hold the GIL long enough to stall every other request for minutes. Not measured.
- `GET /api/env/field` and `GET /api/reach` build an `Env`, which may fetch HYCOM and WW3 (`ocean.currents`, `ocean.waves`) for the whole box in the API process; panning the map might start downloads. Not traced into `cafe/ocean.py`.
- The live compose file (`~/services/cafe`) is not in the repository: whether the API runs as root (D-1), whether port 8740 is bound on all interfaces, and whether the worker restarts after the crash of D-4 cannot be checked from the tree.
- SITL listens for MAVLink on TCP 5760/5762 with no authentication (`free_instance` binds `0.0.0.0`); exposure depends on the compose port mapping.
- trimesh 5.1.1 (the image) was not probed; D-1 was shown on 4.12.2. The resolver code quoted is long-standing, but confirm on the image.
- `LEAD_HANDOFF/` and `review/final_2026-12-01/` are untracked and not in `.gitignore`; a `git add -A` before the push would publish the lead's private notes.

## What I did not review
`bin/orca_sync.sh`, `bin/orca_watch.sh`, `bin/orca_ready.sh`, `bin/proot_suite.sh`, `bin/run_premission`, `bin/sync_filters` in depth (23 rounds have been over them); `cafe/emulator.py` beyond the spawn loop; `cafe/ocean.py`; the front end (scope E). Git history was not read patch by patch: the tree at HEAD is what gets pushed, and I only scanned commit messages and deleted file names for a sign of a removed secret (none).
