# Hand-back: website fixes (branch fin-web, from mission-story 8d137f7)

Files changed: `cafe/static/app.js`, `index.html`, `style.css`, new `tests/test_final_web.py`. No document, no Python source.
All tests are text tests (the suite has no browser); none of the fixes was seen running in a browser.

| Fix | Done | Test (all 18 fail on 8d137f7: rc=1, 18 F; pass after) |
|---|---|---|
| E-1 leg share | yes: `arrives in 58 min in 13% of runs` when 0 < completed < 1; old result keeps today's text | test_e1 |
| E-2 kind and battery from the run | yes: `r.kind`, `r.battery_wh`, design list only as fall-back, fleet lookup removed for kind (colour still from the plan); unknown kind: under water if z < -2 m, else a dash and a neutral tooltip, no "surface" | test_e2 (two tests) |
| E-3 run count | yes: `the nominal run and N more` (N = `fleet.runs`, else samples - 1; `one run` for samples 1) | test_e3 |
| E-4 Enter in the dialog | yes: OK first in the DOM, `menu` is `row-reverse` so Cancel is drawn on the left | test_e4 |
| E-5 emulator | yes: no "made before ..." note (says a firmware flight records position and attitude only), no resistance badge without `sources`, "One flight" instead of a rate | test_e5 |
| E-6 order | yes: `route(); chart.invalidateSize();` before `showResult` | test_e6 |
| E-7 empty track | yes: `scrub` skips the robot, the Now block says "No track was recorded for this robot." | test_e7 |
| E-8 MARGINAL, no reasons | yes: "..., but the runs are too few to be sure" | test_e8 |
| E-9 Run while playing | yes: `playing = false` and button text in the Run handler, `!current` guard in the loop | test_e9 |
| E-10 cheap parts | yes: depth clamped at 0 (two places); `role="img"` + `aria-label` on all 5 chart kinds (speed, power, forces, link, profile); Space on `.design`; `aria-label` on the 9 inline number inputs and 4 selects of the route editor | test_e10 (4 tests) |
| E-11 mag | yes: NaN unless the vector is non-empty and every item finite (also checked in Node: `[null,null,null]` gives NaN, `[3,4,0]` gives 5) | test_e11 |
| L-2 field request | yes: no request when the bounds have no width or height | test_l2 |
| L-3 force hint | yes: thrust = propellers, drag = hull, peaks = largest once-a-second reading | test_l3 |
| L-4 css comment | yes: back on `.empty:has(+ :not(:empty))` | test_l4 |

E-10 not done (as told): keyboard-only planning (map click only), the `aria-live` repetition of `#run-status`. Also not done: the legend swatch "track" colour.

## Pins of tests/test_round22_d.py
None moved. Two new `fmt(` calls with arithmetic: `fmt((l.completed ?? NaN) * 100, 0)` and `fmt(Math.max(0, -(r.z[0] ?? NaN)), 0)`; both carry `?? NaN`, so the test accepts them without an entry. No new `Math.round(`.

## Commands (laptop and the lab worker)
- `node --check cafe/static/app.js`: ok.
- `PM_TAKE=1 PM_HOST=cafe-orca PM_RUNTIME=proot PMX=pm_finweb PM_CPUS=2 bin/pmx.sh python -m pytest tests/test_final_web.py tests/test_round22_d.py -q -q`: rc=0.
- `... bin/pmx.sh python -m ruff check tests`: All checks passed, rc=0.
- Same new test file against a detached worktree of 8d137f7 (`PMX=pm_finweb_b`): 18 F, rc=1.

## Callers re-read after the edits
- `kindOf`: now `kinds[id]` (may be null). Users: `badgesFor` (only compares to "usv"), `glyphFor` (`glyphOf` falls to "sub" for null, as for undefined before), `nowBlock` (label), `fillNow`, `scrub` tooltip, `profileChart` legend (no more "()" when unknown). `current.designFor` is gone from `current`: its only reader, `fillNow`, uses `current.capOf`.
- `designFor`: still the mission's own design id lookup; used for the sample badge, layout and the two fall-backs.
- `fmt`/`withUnit`: unchanged definitions; the depth clamp keeps NaN a dash (`Math.max(0, NaN)` is NaN).
- `mag`: callers (`fillNow` thrust and drag, the two force series) pass undefined for a run with no `f`: NaN, a dash, as before; an empty array is now NaN too.
- `scrub`: robots with no row skipped, so `pos[id]` is missing and the link loop's `if (!a || !b) continue` covers it. `showResult` calls `scrub(current.tmax)` with `tmax` at least 1 when every track is empty.
- `showResult` callers: `openRun`, `pollMission`, the emulator button; only the last changed.

## Seen in the page code, not on the list, not fixed
- Settings label "Runs 16" (`index.html` `#samples`) still counts the nominal run; the status line now explains it.
- `glyphFor` takes the glider layout from the design list only: a run opened after its robot was deleted shows a glider as the plain submarine (the result carries no `layout`).
- After this change the emulator run has no hero block (no `res.fleet`); the per-robot card says "One flight", and "did its job" with no run count.
- `all.push(...pts)` in `showResult` (reviewer E's suspicion) is still there.
- A uav a few cm below the surface reads "-0 m up" in the map tooltip (only a sub's depth was clamped).
- `showDesign` slow-response overwrite and WebGL context use (reviewer E's suspicions) untouched.
