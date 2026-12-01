"""The job runner, separate from the API so restarting the API never kills a running job.

    python -m cafe.worker

Queue = status.json files with state "queued" under designs/, missions/, emulations/. Each job runs as
its own process (so it always uses the current code). Characterizations run one at a time (CFD takes
the CPUs); up to two missions at once; one emulation at a time (SITL ports are shared).
"""
import os, pathlib, subprocess, sys, time

from cafe import atomic
from cafe.pm.jsonio import load_json

WORK = pathlib.Path(os.environ.get("CAFE_WORK", "/work"))
KINDS = dict(designs=("cafe.hangar", 1), missions=("cafe.mission", 2), emulations=("cafe.emulator", 1))


def state(d):
    try:
        st = load_json((d / "status.json").read_text())
        return st.get("state") if isinstance(st, dict) else None                 # valid JSON that is no object (a bare `true`) is no state either
    except (FileNotFoundError, ValueError):                       # JSONDecodeError, an oversized integer and nesting too deep (`load_json`) are ValueErrors
        return None


def _mtime(d):
    try:
        return d.stat().st_mtime
    except FileNotFoundError:                                     # deleted since the glob
        return 0.0


def main():
    running = {k: {} for k in KINDS}
    # anything marked running when we start was orphaned by a restart: run it again
    for k in KINDS:
        for d in (WORK / k).glob("*"):
            if state(d) == "running":
                try:
                    atomic.write_json(d / "status.json", dict(state="queued", step="restarted", progress=0.0, updated=time.time()))
                except FileNotFoundError:
                    continue
    while True:
        for k, (module, slots) in KINDS.items():
            for d, p in list(running[k].items()):
                if p.poll() is not None:
                    del running[k][d]
                    if state(d) in ("running", "queued"):     # the job died without saying why
                        try:
                            atomic.write_json(d / "status.json", dict(state="failed", error=f"job process exited ({p.returncode})"))
                        except FileNotFoundError:             # its folder was deleted meanwhile
                            pass
            queued = sorted((d for d in (WORK / k).glob("*") if state(d) == "queued" and d not in running[k]), key=_mtime)
            for d in queued[:max(0, slots - len(running[k]))]:
                # a folder deleted between the look and the write is skipped: an uncaught error here ended the worker, and no job started until it was restarted
                try:
                    atomic.write_json(d / "status.json", dict(state="running", step="starting", progress=0.0, updated=time.time()))
                    running[k][d] = subprocess.Popen([sys.executable, "-m", module, str(d)],
                                                     stdout=open(d / "job.out", "a"), stderr=subprocess.STDOUT)
                except FileNotFoundError:
                    continue
        time.sleep(2)


if __name__ == "__main__":
    main()
