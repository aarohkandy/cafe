# Final adversarial review, 2026-12-01

The owner asked for a last hostile review of everything before the branch goes to GitHub: "check everything including algorithms, website, all of it". The tree under review is branch `mission-story` at `8d137f7` in `/Users/aaroh/Downloads/everything/cafe_main`.

You have not seen this code before. A clean report is only worth something if you looked hard. Most of the code is expected to be right: 23 review rounds went over `cafe/pm`. What has had the least review is named in each scope; look hardest there.

## What the repository is

- **The cafe app** (`cafe/*.py`, `cafe/static/`): a web app at http://100.108.213.121:8740 where lab mates set up a robot (glider, boat, drone), plan a mission on a map, and simulate it. `cafe/app.py` is the server, `cafe/worker.py` runs the jobs, `cafe/mission.py` simulates, `cafe/dyn.py` is the rigid-body physics.
- **The TEPEX-C pre-mission simulator** (`cafe/pm`, `bin/run_premission`): a go/no-go predictor for a three-vehicle ocean mission. Spec `docs/BRIEF.md`; models `docs/PHYSICS.md`; what backs each number `docs/CREDIBILITY.md`; every choice `DECISIONS.md`.
- Read `CLAUDE.md` first, then the top of `STATUS.md` and the first block of `HANDOFF.md`.

## What counts as a finding

A defect you can state as: this input, or this state, gives this wrong output, crash, or false sentence. Hunt for:
- wrong numbers: sign, unit, frame (body or world, z up or z down), off-by-one, wrong index, wrong sample, a quantity labelled as something it is not;
- a printed sentence, label, warning or document line that is false for part of the input domain;
- crashes and unhandled inputs on paths a user can reach;
- security holes on the web surface; anything secret in a tracked file (the GitHub repository is public);
- a test that cannot fail, or that passes for the wrong reason;
- records (`DECISIONS.md`, `README.md`, `docs/`) that say something the code does not do.

Not findings: style, naming, "could be refactored", missing features, and limits the project already records. Before reporting a limitation, check the top of `STATUS.md`, the limitation rows of `docs/CREDIBILITY.md`, `QUESTIONS_FOR_LAB.md` and the "Not done or not proven" line of `HANDOFF.md`. A recorded limit is a finding only when the record itself is wrong.

## Severity

- **critical**: a verdict or number a user acts on is wrong in normal use, data loss, or a hole that lets a visitor read or write outside the app's data.
- **major**: wrong or misleading output on a realistic input, or a crash on a path a user reaches.
- **minor**: wrong only on an unusual input, or cosmetic, or a record that is out of date.

Mark each finding "wrong data to act on: yes / no" (yes when a verdict, printed number, map, warning or a document a user acts on is wrong or misleading).

## Rules

- **Read only.** Edit nothing in the checkout except your own findings file. No commits, no `git stash`, no push, no branch changes.
- **No ssh, no servers, no web requests to the app.** Do not run the repository's tests or pipelines (the laptop's Python is 3.9; the code needs 3.12).
- To check arithmetic you may run small standalone `python3` snippets that copy a function's body. Keep them in your own folder under the scratchpad, `/private/tmp/claude-501/-Users-aaroh--claude-spares-spare-clEzYf/381b19ad-4f0f-4ee3-9a28-c65458b89c3c/scratchpad/rev_<your letter>/`. Never write to `/tmp` itself.
- Say for every finding how you know: "read" (quote the lines) or "probe" (the snippet and its output). Do not report what you only suspect as if you had shown it; put suspicions in a separate short list at the end.
- Do not spawn further agents.

## Output

Write `review/final_2026-12-01/reviewer_<letter>.md`:

```
# Reviewer <LETTER>: <scope>
Read: <files and line ranges you actually read in full; what you skimmed; what you did not reach>

## <LETTER>-1 <one-line title>
severity: critical | major | minor.  wrong data to act on: yes | no
where: path:line
what: the input or state, and the wrong result
evidence: the quoted lines, or the probe and its output
fix: the smallest change that makes it right, and what that change could break
```

End with "Suspicions, not shown" and "What I did not review". Then reply with: the count by severity, the ids that are wrong data, and your five most important findings in one line each.

## Scopes

**A. The new commit, back end.** `git diff 330cad1 8d137f7 -- cafe/app.py cafe/dyn.py cafe/mission.py cafe/story.py tests/test_story.py docs/MISSION_DATA.md README.md DECISIONS.md CHANGELOG.md HANDOFF.md`. This is the newest and least reviewed code: the timeline (`story.events`), the peaks, the per-second telemetry (`mission._telemetry`), the forces returned by `Dynamics.step`, the two CSV endpoints and `_add_story` for old runs. Read as much of `cafe/mission.py`, `cafe/dyn.py` and `cafe/ctrl.py` around the diff as it takes to know what every field really is (which frame, which unit, which sample, what the command vector holds for each kind of robot, which leg types and failure reasons exist). Check every event sentence, every CSV column and every line of `docs/MISSION_DATA.md` against the code over every kind of robot (uuv glider, steered uuv, usv, uav) and every leg type. Check that each test in `tests/test_story.py` would fail if the code were wrong.

**B. The app's physics and control.** `cafe/dyn.py`, `cafe/ctrl.py`, `cafe/vehicle.py`, `cafe/env.py`, `cafe/ocean.py`, `cafe/reach.py`, `cafe/planner.py`, and the simulation loop, Monte Carlo sampling, failure rules and verdict statistics of `cafe/mission.py`. Signs, units, frames, the integrator, energy accounting, wave and wind models, the autopilots, what "failed" means, how percentages and percentiles are formed.

**C. The app's CFD, FEA, geometry and emulator.** `cafe/cfd.py`, `cafe/fea.py`, `cafe/geom.py`, `cafe/shapes.py`, `cafe/hangar.py`, `cafe/emulator.py`, `cafe/receipts.py`. The numerical methods, units, mesh handling, convergence checks, what is reported as a result when a solve fails or does not converge.

**D. The web server and deployment.** All of `cafe/app.py`, `cafe/worker.py`, `cafe/atomic.py`, `cafe/live.py`, `cafe/_tepex_api.py`, `cafe/_seed.py`, `Dockerfile*`, `run.sh`, `sync.sh`, `pm.sh`, `bin/`. Every route: input validation, ids used in file paths, uploads (size, type, a hostile mesh), responses that leak paths, concurrency between the server and the worker, a job that dies half way, files written without the atomic helper. Then a secrets sweep of every tracked file (`git ls-files`): keys, tokens, passwords, private addresses that should not be public.

**E. The website.** `cafe/static/app.js`, `index.html`, `style.css`, `manifest.json`, against the JSON that `cafe/app.py` and `cafe/mission.py` really return. Script injection (any `innerHTML` or attribute built from server or user text), states that break the page (no robots, one-row track, a failed run, an old run without telemetry, a run still going, a network error), numbers shown with the wrong unit, sign or sample, labels that say something the data is not, charts whose scale or peak marker lies, keyboard and screen-reader basics, narrow screens. `tests/test_round22_d.py` pins parts of `app.js`: say if the file still satisfies it.

**F. The pre-mission simulator's code since the last full review round.** `git diff 8ecf0e7 8d137f7 -- cafe/pm config`: `budget.py`, `pipeline.py`, `report.py`, `credibility.py`, `stage3/pipeline_windows.py`, `stage3/rans.py`, `config/assumptions.yaml`. This code makes CFD, FEA and the emulator feed the verdict (DECISIONS 1090 to 1113; `review/workorder/`). It sets numbers: the refit multipliers, the hull's share, the FEA utilisation, the contribution table. Check each against its DECISIONS row and against what the report prints.

**G. The pre-mission simulator's physics and statistics.** `cafe/pm/physics/` and `cafe/pm/stats/` in full, against `docs/PHYSICS.md`. Formulas, units, constants, limits of validity, edge values (zero speed, zero wind, the surface, a dead run), the estimators and their intervals.

**H. The pre-mission simulator's environment and verdict path.** `cafe/pm/env/`, and the path from a mission file to a printed verdict: `cafe/pm/config.py`, `cafe/pm/pipeline.py`, the stage 1 code it calls, `cafe/pm/report.py`. Trace `missions/tepex_c_demo.yaml` end to end. Depth on the verdict path matters more than covering every file: time and unit handling in the environment readers, interpolation at the edges of the data, what happens when data is missing, how members become GO, MARGINAL or NO-GO, and whether each sentence the report prints follows from the numbers.
