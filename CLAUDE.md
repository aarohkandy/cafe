# cafe: notes for agents

Two things live in this repo:
- **The cafe app** (`cafe/` minus `cafe/pm`, `run.sh`, `sync.sh`): the deployed mission predictor at http://100.108.213.121:8740. Its notes are in `PLAN.md` and `REVIEW.md`.
- **The TEPEX-C pre-mission simulator** (`cafe/pm`, `bin/run_premission`): what branch `premission-step4` is finishing. The spec is `docs/BRIEF.md`, and the brief's section 0 is the definition of done.

**Picking up the work? Read `HANDOFF.md` first:** the exact state of the review loop, what is verified and what is not, and the next steps in order.

Read these before changing anything, in this order:

| File | What it holds |
|---|---|
| `STATUS.md` | where the project stands; the missing physical inputs are at the top |
| `docs/BRIEF.md` | the spec; §5.6 is the review loop, §0 the exit conditions |
| `DECISIONS.md` | every choice, numbered; a change that reverses one amends that row |
| `docs/RUNBOOK.md` | how a lab user installs and runs it, and troubleshooting |
| `docs/PHYSICS.md`, `docs/CREDIBILITY.md` | the models and what backs each number |
| `review/round_<n>/` | each review round: the prompt, two reviewers' raw findings, `merged.md` |

## Running things

**Never run tests or pipelines on the laptop.** It has Python 3.9; the package needs 3.12 in the `cafe-pm` image. **Run them on orca:** `PM_HOST=cafe-orca PM_RUNTIME=proot` in front of `bin/pmx.sh` (below). The runners' default host is still homebase (`100.108.213.121`), which since 2026-12-05 is the small `homebase-base` (2 vCPU, 8 GB) and holds no `cafe-pm` image: a `./pm.sh` or a `bin/pmx.sh` with no `PM_HOST` syncs there and then fails to start.

- `./pm.sh <cmd>` syncs to the shared `~/work/cafe/pm` with `--delete`, for the one checkout that owns it (`~/work/cafe/pm.owner` names it; a sync from another checkout is refused, `PM_TAKE=1` takes it over) and runs `<cmd>` in the image. Data is `~/work/cafe/pmdata`, mounted at `/data`.
- `PMX=pm_<you> PM_CPUS=2 bin/pmx.sh <cmd>` syncs with `--delete` to your own `~/work/cafe/pm_<you>`. Use this whenever another agent may be working. `bin/pmx.sh` records the checkout that owns `pm_<you>` in `.pmx.owner` and refuses a sync from another checkout (exit 1, nothing sent), or while a `TM=` job of that directory runs; `PM_TAKE=1` takes it over (needed once from a fresh worktree). The defaults on this path are `PM_CPUS=2` and `PM_MEM=12g` (12g is the least that plans the demo mission); `./pm.sh` keeps the whole box, 8 and 28g. `PM_CPUS` must be a whole number (`1.5` is refused), and `PM_MEM`, `PM_SHM`, `PM_THREADS`, `CAFE_MIN_FREE_GB` and `TM` are checked the same way by `bin/pm_checks.sh`: anything not plain exits 2 with nothing sent. `PMX` must start with `pm_` (anything else is refused with exit 2); `pm.sh` and `bin/pmx.sh` share one exclude list for what the server writes, `bin/sync_filters`.
- Under `PM_RUNTIME=proot` `PM_CPUS` also pins the job to that many cores (the least busy, each claimed in `~/cafe-worker/cafe/tmp/cpu.<n>`) and sets the BLAS, OpenMP and XLA pools to it (`PM_THREADS` overrides the pools): a job's first log line says which cores. Do not add your own `taskset`. A refusal by `bin/pmx.sh` (`belongs to`, `still running`, `PMX ... required`) names its remedy: another `PMX`, or `PM_TAKE=1` for a directory you mean to take over (`docs/ORCA_RUNNER.md`).
- The orca worker (no docker; shared with another person, so write only inside `~/cafe-worker`): `PM_HOST=cafe-orca PM_RUNTIME=proot` in front of `bin/pmx.sh`. The whole suite is `PM_TAKE=1 PM_HOST=cafe-orca PMX=pm_<you> bin/orca_gate.sh <K> <tag> [--cov]` (`PMX` is required; `PM_TAKE=1` for the first sync from a fresh worktree): K jobs of 2 CPUs, about 55 min with coverage (reuse one tag; `docs/ORCA_RUNNER.md`).
  - `TM=<name>` runs it detached in tmux. The log goes to `~/logs/<name>.log` and ends with `rc=N`. A gate tag, and under proot a `TM`, may not end in `_s<digits>`, `_serial`, `_shares` or `_audit` (they are the suite's job-log names).
- Both runners split their arguments on spaces. For anything with quotes or pipes, write a script, copy it over and run it:
  `scp -i ~/.ssh/homebase_ed25519 x.sh azureuser@100.108.213.121:work/cafe/pmdata/` then `bin/pmx.sh sh /data/x.sh`.
- pytest's summary line is suppressed (`-q -q`). Read the result from the exit code, or count the result characters on the progress lines only: `grep -aE "^[.sxFE]+ *(\[ *[0-9]+%\])?$" log | sed "s/ *\[.*//" | tr -d "\n" | fold -w1 | sort | uniq -c`. A looser `^[.sxFE]` also counts traceback lines that start with `E` (round 4 read 2,250 passed for a real 2,196).
- Timings:
  - **The full suite** takes about 75 min on 6 CPUs. Run single files with `-k` while you work.
  - **`python -m cafe.pm audit [<run>]`** runs ruff, mypy and the whole suite with coverage (two passes since round 6: xdist by file, then the real-time tests), plus the banned scan, the mutation record and the ledgers of any run given. `--code-only` *skips* ruff, mypy and pytest (only the scans and ledgers); `--ledgers-only` checks only the ledgers.
  - **A quick demo run:** `bin/pmx.sh python -m cafe.pm run --mission missions/tepex_c_demo.yaml --budget quick --gpus 0 --out /data/runs/<name> --fresh`, about 5 min.
    That time is for 6 CPUs; the default through `bin/pmx.sh` is 2 CPUs and 12g, so ask for 6 CPUs and 24g of memory (`PM_CPUS` and `PM_MEM`) when the box is free.
- The test session runs with a private `CAFE_DATA` (a temporary directory made by `tests/conftest.py`): no test reads or writes the shared `/data` (the receipts store, the cache, the emulator table; DECISIONS 881). A test that wants a data tree sets `CAFE_DATA` or patches the module constant itself.
- The SITL ArduCopter test in `tests/test_uas.py` depends on real time and fails now and then. Rerun it before believing a failure.

## The bar for a change

- **One regression test per fix**, which must fail before the change and pass after. Check that yourself: never weaken an assertion to get green.
- **Gates:**
  - `ruff check cafe/pm tests` (lines up to 160) and `mypy cafe/pm` (strict) clean;
  - coverage 100 % on `cafe/pm/physics`, `cafe/pm/stats`, `cafe/pm/env`, and at least 90 % on `cafe/pm` (it is about 99.9 % now);
  - mutation testing at least 85 % on physics and stats (`make mutation`, hours).
- **No banned tokens:** the audit fails on any match of `audit.BANNED` (`cafe/pm/audit.py`) outside `tests/fixtures/broken/`: to-do and fix-me markers, unimplemented stubs, stand-in values, and test skips, test helper names included. Read the pattern before you name a helper.
- **Record every decision:** a new `DECISIONS.md` row (numbered after the last) and a `CHANGELOG.md` line. A lab question goes into `QUESTIONS_FOR_LAB.md` as a sub-item with its default.
- **Honest numbers only:** a measured value or a stated assumption, never a plausible-looking one. If a check fails, the report says so.

## homebase and money

- homebase is the user's shared server; other people's services run in Docker there. Read `~/az_serv/CLAUDE.md` and `~/az_serv/docs/AI.md` before doing anything beyond running cafe jobs.
- **Since 2026-12-05 the tailnet address `100.108.213.121` is a different, much smaller VM, `homebase-base`: 2 burstable vCPU, 8 GB, for every service of the box** (the server session moved them; the old 8 vCPU / 64 GB `homebase` VM runs nothing). The app runs there as before (`~/services/cafe`, `~/work/cafe`), with the worker capped at 2 CPUs and 4 GB (`CAFE_NPROC=2`, was 6 and 16 GB). A mission runs there as before (one process, about one core; DECISIONS 1152). A robot's setup (hours of CFD) has not been tried there: it may run out of its 4 GB, and sustained load past the B-series baseline drains the box's CPU credits and slows every service on it. Ask the owner before starting one there.
- **Read `~/az_serv/docs/MONEY.md` before creating, resizing or deallocating any Azure resource.** The credits are an Azure Sponsorship with the spending limit off, so over-spend charges the owner's card. Name the resource and the cost, and get the owner's yes first.
- Never run `box down` or `box resize`: both restart or stop everything on the box.
- Docker containers for cafe use `--ulimit core=0` (both runners do). A crashing mutmut once filled the disk with core dumps.
- Disk is about 97 % full. Check `df -h /` before writing anything large.

## Working beside the lead session

One session at a time leads: it runs the review rounds, the builder batches per round, the full gate and the commits (`HANDOFF.md` says who and where it stopped). Any other agent, while a lead is active:
- **Do not edit its working tree.** Work in your own worktree and branch, then hand the branch back for merging:
  `git worktree add ../cafe-<task> -b <task> premission-step4`
- **Never use `git stash`.** The stash list is shared by every worktree of the repo, so two agents' stashes cross (it happened in round 6). To run a test on the unfixed code, use a throwaway `git worktree add --detach` or a scratch copy on homebase.
- **Use only your own homebase directory**, `pm_<you>`. Do not touch `pm_int*`, `pm_q*`, `pm_r*`, `pm_rev*`, `pm_merge*`, `pm_mut`, `pmdata/runs/*`, `pmdata/dtmb5415` or `pmdata/cache`.
- **CPU share:** jobs run on orca, which is shared with another person: keep to 2 CPUs unless the lead says it is free. homebase (`homebase-base`, 2 vCPU, 8 GB) runs no cafe job but the app itself.
