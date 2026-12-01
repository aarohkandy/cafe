# Reviewer E: the website (cafe/static/app.js, index.html, style.css, manifest.json) against the JSON the server returns

Read: app.js 1-828 in full; index.html in full; style.css in full; manifest.json; cafe/story.py in full; cafe/app.py lines 55-160, 263-310, 310-660 (designs summary, env, reach, missions, CSV, emulations, live); cafe/mission.py 270-330, 328-470 (Link, _fleet, _rate, _verdict), 480-693 (legs, limits, _telemetry, _summary); cafe/emulator.py record() and result block; cafe/live.py state/step; cafe/worker.py; cafe/reach.py return dict; cafe/dyn.py accel_body line; docs/MISSION_DATA.md grep only. tests/test_round22_d.py in full.
Skimmed: cafe/vehicle.py sources keys only. Not reached: the whole of dyn.py, ctrl.py, hangar.py, geom.py (only what the page shows was checked against them), vendor JS, how Leaflet behaves at run time (no browser allowed).

## tests/test_round22_d.py against app.js
app.js still satisfies it. Probe (copy of `first_args` and the three assertions, run in my scratch folder):
- unguarded `fmt(` first arguments = `(Math.atan2(-we, -wn) * 180 / Math.PI + 360) % 360`, `+U`, `Math.hypot(cn, ce)`, `gci * 100`, `lk.never_acquired * 100` (exactly the five in UNGUARDED_FMT);
- `Math.round(` first arguments = `(st.progress || 0) * 100`, `d.progress * 100`, `kt / 5`, `l.need * 100` (exactly ROUND);
- the `fmt` definition regex matches: True.
Blind spots of that test (not defects now): it does not look inside `withUnit(`, `hms(`, `mmss(` or `mag(`; the new story code uses those, and `mag` has a null hole (E-11).
No XSS found: every `innerHTML`-like sink is a Leaflet `bindTooltip(string)` or `divIcon html` fed only by numbers, constants, or drone ids that `check_fleet` limits to `[A-Za-z0-9._-]` (ID_OK). `barb` and `currentArrow` take numbers. Everything else goes through `textContent` or text nodes.

## E-1 A leg reads "arrives in N min" when most runs never got there
severity: major.  wrong data to act on: yes
where: cafe/static/app.js:360 (the `legs` text); cafe/mission.py:629-630
what: `eta_min_p50 = nanmedian(d.arrive[i]) / 60` is taken over only the runs that reached the point. If 2 of 15 runs reach waypoint 2 at about 58 min and 13 time out, the card says "arrives in 58 min", exactly as for a leg every run reached. `completed` (share of runs that reached it) is in the result and the page never reads it. The text is "doesn't arrive" only when no run reached.
evidence (read): `info["completed"] = float(reached.mean())` and `info["eta_min_p50"] = float(np.nanmedian(d.arrive[i]) / 60) if reached.any() else None`; app.js: `l.eta_min_p50 != null ? \`arrives in ${fmt(l.eta_min_p50, 0)} min\` : "doesn't arrive"`.
fix: show the share when it is below 1: `arrives in 58 min (13% of runs)`; in app.js use `l.completed`. Breaks nothing, one string.

## E-2 A run opened after its robot was deleted, or beside a planned robot with the same id, shows the wrong kind: a submarine "on the surface"
severity: major.  wrong data to act on: yes
where: cafe/static/app.js:340-344 (`kindOf`, `designFor`, `glyphFor`), 457-472 (`fillNow`), 535 (tooltip), 451; cafe/app.py:271-278 (a design can be deleted at any time; nothing checks that a mission used it)
what: the result never says what kind a robot was; the page looks it up in the live `designs` list (and, first, in the planning `fleet` by id). (a) Delete a robot that an earlier run used, then open that run from "Earlier runs" or `?mission=`: `kindOf` is undefined, so the Now block labels depth "on the water", prints "surface" for a robot that was at 80 m, the map tooltip says "on the surface", the glyph is the generic submarine for every kind, the battery shows "N Wh used" instead of a percentage, the profile legend loses "(under water)". (b) `kindOf` and `color` prefer `fleet.find(id)` over the run's own design: a robot with the same id in the plan (ids are the design name, so "tern" can be re-created with another kind) overrides what the run was. `glyphFor` then mixes the fleet's kind with the run design's layout.
evidence (read): `const kindOf = id => fleet.find(f => f.id === id)?.kind || designs.find(x => x.id === ...)?.kind;` and `c.z.textContent = kind === "uuv" ? ... : kind === "uav" ? ... : "surface";`; `delete_design` only refuses samples and a running characterization.
fix: put `kind`, `layout` and `battery_wh` into each drone's result in `mission._summary` (`v.kind`, `cap[0]`) and have the page use `r.kind`, falling back to the design lookup only for old runs; drop the fleet lookup for kind. For a run without them, derive "under water" from `min(z) < -2` rather than printing "surface". Could break nothing else; old stored results keep the fallback.

## E-3 "N runs" in the status line is one more than the runs the verdict counts
severity: minor.  wrong data to act on: no
where: cafe/static/app.js:303; cafe/mission.py:308 and 648
what: `samples=self.B` includes the unperturbed nominal run, but every percentage is over `B-1` (`mc = success[1:]`, `runs=n`). With the default 16 the status line says "16 runs" next to "100% of 15 runs". The Settings box also says "Runs 16".
evidence (read): `say(\`Simulated ${mmss(m.result.t_sim)} of mission time, ${m.result.samples} runs.\`)`; `mc = success[1:] if B > 1 else success`.
fix: print `samples - 1` (or `res.fleet.runs`), or label the setting "Runs (one is the nominal run)". 

## E-4 Pressing Enter in the "Add a robot" dialog cancels it
severity: minor.  wrong data to act on: no
where: cafe/static/index.html:210-213; app.js:729-731
what: the dialog's first submit button in tree order is Cancel (`value="cancel" formnovalidate`). Implicit submission (Enter in the Name or a number field) clicks the form's default button, which is the first submit button, so `e.submitter.value` is "cancel", the handler returns, and the dialog closes without creating anything.
evidence (read): `<button value="cancel" formnovalidate>Cancel</button>` precedes `<button value="ok" class="go" ...>`; the handler `if (e.submitter?.value !== "ok") return;`. Not run in a browser; this is HTML's default-button rule.
fix: put the OK button first in the DOM and use CSS `order` (or `flex-direction: row-reverse` on `menu`) to keep Cancel on the left.

## E-5 Runs flown by ArduPilot show three false or misleading lines
severity: minor.  wrong data to act on: yes (a warning and a rate that are not true)
where: app.js:374, 333, 336; cafe/emulator.py:380-392
what: the emulator result has no `speed`/`power`/`f` in its track, no `events`, no `peaks`, no `sources`, no `p_interval`/`runs`. So (1) the note "This run was made before speed, power and forces were recorded: run it again to get them." prints for every emulation, and running it again never gets them; (2) every USV emulation gets the badge "resistance: not computed / No free-surface CFD for this hull" because `src` is undefined, even for a hull whose resistance came from CFD; (3) `pct(r)` falls to `100%` for a single deterministic run (p_success 1.0 or 0.0), printed as if a rate over many runs.
evidence (read): `if (kind === "usv" && !src?.resistance) out.push([...])`; emulator `res["drones"][id] = dict(verdict=..., p_success=1.0 ..., track=s.track, ...)` with no `sources`.
fix: in `showResult`, skip those three lines when `res.mode === "emulator"` (say "one flight, not a rate"). Nothing else depends on them.

## E-6 After "Fly it with ArduPilot" the result is drawn while the Mission page is still hidden
severity: minor.  wrong data to act on: no
where: app.js:806-807
what: `location.hash = "plan"` only queues `hashchange`; `showResult(...)` runs immediately, while `#view-plan` still has `hidden` (display none), so the Leaflet map has size 0 when `chart.fitBounds(all, ...)` and the story-list scroll measurements run. `route()` then calls `invalidateSize()` but never refits. Expected effect: the map ends at a wrong zoom and the user has to zoom to the track. Effect inferred from Leaflet's use of the container size, not observed.
evidence (read): the two statements are adjacent; `route` is the `hashchange` listener (line 45).
fix: call `showResult` from inside a `hashchange`-after step, e.g. `route(); showResult(...)` (`route()` unhides synchronously), or `requestAnimationFrame` after `invalidateSize`.

## E-7 A result with an empty track crashes the result view
severity: minor.  wrong data to act on: no
where: app.js:410 (`scrub(current.tmax)`) into 523-535 and 457-460; cafe/emulator.py:164 (rows are added only inside `record()`)
what: `rowAt([], t)` returns `undefined`; `fillNow(id, undefined)` throws `Cannot read properties of undefined (reading 'wh')`. The results pane has already been replaced, the map is not fitted, the scrubber does not work, and the status line shows the TypeError text. A normal mission always has rows (min 0.1 h); an emulation whose firmware never starts stepping the physics reports `done` with `track=[]` (`ok` false, NO-GO), which is how this is reached. Whether the SITL path can really leave the track empty I could not check without running it.
evidence (read): `function rowAt(track, t) { let lo = 0, hi = track.length - 1; ... return track[lo]; }` then `r.lat[0]`.
fix: in `showResult`, treat a robot with no rows as "no track recorded": skip it in `scrub`/`nowBlock`, or return early with a line saying so.

## E-8 The mission card says "every robot did its job" next to a MARGINAL call when there are few runs
severity: minor.  wrong data to act on: no (true sentence, but it contradicts the call)
where: app.js:350
what: with 8 or fewer counted runs and all passing, `_verdict` is MARGINAL (Wilson lower bound below 0.75; for n=8 it is 0.747). `res.fleet.reasons` is empty, so the hero reads "MARGINAL: 100% of 8 runs (...). Every robot did its job and every range requirement held, in every run." with no hint why it is not GO. The per-robot cards get the "only n runs ... too few to be sure" line from `_summary`; the fleet card does not.
evidence (read): mission.py `_fleet` builds `reasons` from failures only; `_summary` appends the "only n runs" reason for `MARGINAL and p >= 0.9`. n=8 lower bound computed by hand from `_rate`.
fix: in `_fleet`, add the same "only n runs" reason, or in app.js say "too few runs to be sure" when verdict is MARGINAL and `reasons` is empty.

## E-9 Pressing Run while the animation plays leaves Play stuck
severity: minor.  wrong data to act on: no
where: app.js:295 (sets `current = null` but not `playing = false`) and 559
what: the rAF loop calls `scrub(t)` (a no-op when `current` is null) and then reads `current.tmax`, a TypeError in the animation callback. `playing` stays true and the button keeps saying "Pause" for the next result; the first click then flips it to "Play" with nothing running.
evidence (read): `(function loop(now) { if (!playing) return; ...; scrub(t); if (t < current.tmax) ...` and the Run handler resets `current` only.
fix: `playing = false; $("#play").textContent = "Play";` in the Run handler (and `if (!current) return` first in `loop`).

## E-10 Accessibility and small display defects
severity: minor.  wrong data to act on: no
where / what (all read):
- The numbers inside route sentences (`num(...)` in legRow, links editor, hold minutes and tolerance, follow offset) and their selects have no accessible name (only the goto altitude has `aria-label`); a screen reader hears unnamed spin buttons.
- Every chart is a bare `<svg class="tchart">` with no `role="img"` or title: the peaks and limits exist only as drawing.
- Planning (start point, waypoints) needs a mouse click on the map; the Leaflet markers are `keyboard:false` and there is no coordinate entry, so keyboard-only users cannot plan a mission.
- `#run-status` is `aria-live="polite"` and `say()` rewrites it every 2 s while a run is going: a screen reader repeats it for the whole run.
- `.design` rows are `role="button"` with only an Enter handler (Space does nothing).
- A surfaced sub or glider prints "-0 m deep" / "-0.0 m" (probe in Node: `(-0.2).toFixed(0)` is "-0", `(-0.04).toFixed(1)` is "-0.0"), from `fmt(-(r.z[0] ?? NaN), 0)` when z is a few cm above the surface.
- The legend swatch "track" is the ink colour while the lines are the robot colours.
fix: give the inline inputs `aria-label`s, `role="img"` + `aria-label` on the charts, an Enter-or-Space handler, `Math.abs` or clamp depth at 0 (`Math.max(0, -z)`), and a colour-neutral legend swatch.

## E-11 `mag()` turns a force vector of nulls into 0.0 N
severity: minor.  wrong data to act on: no
where: app.js:24, used at 378-387, 469-470
what: the comment says "NaN (a dash) when the run did not record it", but a recorded vector whose items were NaN comes back from a JSON encoder that writes null as `[null, null, null]`, and `Math.hypot(null, null, null)` is 0. Probe (Node): `mag([null,null,null])` gives `0`; `mag([NaN,1,1])` gives `NaN`. This is the same class that round 22 M-6 fixed for `fmt(x * 100)`. The Python side writes `NaN` tokens by default (json.dumps) rather than null, so I could not show a path that produces it today.
fix: `v.every(Number.isFinite) ? Math.hypot(...v) : NaN`.

## Not findings, checked and fine (so nobody repeats it)
- Sign and unit of z: track `z = -p[2]` (metres up); the page uses `-(z)` for under-water depth and `z` for height. Profile chart label "height above sea level (m); below 0 is depth" matches.
- yaw: degrees from `quat_to_euler`, glyph rotated with CSS `rotate(yaw deg)` (clockwise from a nose-up drawing); consistent with the comment.
- Wind barb "from" bearing `atan2(-E, -N)` and current arrow `atan2(E, N)` are right.
- `spd` is `|st.v|` (over ground), `spd_w` is through the fluid; chart titles say so.
- The peak marker uses the server's peak (first 10 s excluded, same as `SETTLE_S`), the axis is fitted to the same range, the line is clipped at the axis top, and the hint says a launch spike runs off the scale. The line is decimated to about 400 points (step), so a one-sample peak can sit slightly above the drawn line; the marker is at the true value. Not a lie.
- Battery in the Now block uses the design's `battery_wh` and sample 0 has `battery_scale` 1 (mission.py:95), the same capacity the story and CSV use.
- XSS: see above, none.
- `fillRuns`, `openRun`, a still-running run (`That mission hasn't finished (running)`), a failed run (status error shown), a network error during polling (message shown, polling stops, the job continues and can be opened later) all behave. The worker marks orphaned `running` jobs `queued` or `failed` (worker.py:30-45), so the poll cannot spin on a dead job.

## Suspicions, not shown
- `all.push(...pts)` (app.js:402) spreads one track into function arguments: a run of 36 h or more (UI allows 48 h) has over 129,000 points and may exceed the engine's argument limit (RangeError). Also the result JSON for such a run would be very large. Not tried.
- Opening a run whose designs list has not loaded (the boot `fillRobots()` fails because the server was briefly down) gives the E-2 symptom for every robot.
- `showDesign` has no guard against two quick clicks: the slower response overwrites the faster, so the detail shown may not match the highlighted row. Also each `showModel` makes a new WebGL context and `r.dispose()` is not `forceContextLoss()`; many selections may hit the browser's context limit.
- With no weather data on the server `#t0` stays empty and Run posts `t0 = ":00"`; I did not trace what the server answers (the check_fleet code does not parse t0), so the user may only see the worker's ValueError text.
- manifest.json lists only an SVG icon: Chrome's installability check wants 192 and 512 px PNGs. Not checked.
- The "90% sure the true rate is a-b%" wording reads a Wilson confidence interval as a probability; a wording matter, not a number.

## What I did not review
Anything server-side beyond the shapes the page reads (story.events text and CSV columns are reviewer A's); dyn/ctrl/vehicle physics; the three.js viewer internals; style at real narrow widths (read the CSS, saw no overflow rule that fails, did not render); dark-mode contrast by measurement.
