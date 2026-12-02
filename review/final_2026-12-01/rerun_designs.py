#!/usr/bin/env python3
"""Run the setup (characterization) of the live app's stored robots again, ONE AT A TIME, on homebase. The owner's decision of 2026-12-02 (DECISIONS 1148):
since the final review a CFD result with no stored refinement ratio has no grid index, so each stored robot takes the estimate's 30 % drag spread until its
setup is run again on the present code.

Run on homebase, detached, as azureuser (standard library only):
    tmux new-session -d -s cafe-rerun 'python3 ~/work/cafe/rerun-2026-12-02/rerun_designs.py'
It can be started again after a reboot: a robot already finished (state.json) is left alone.

For each robot, in ORDER:
  1. wait until no robot is queued or running (the worker runs one setup at a time, and a queued robot cannot be used in a mission);
  2. copy its folder to BACKUP/designs/<id> (never over an existing copy);
  3. write status.json = queued, exactly as the app's "re-run" does (the app refuses that for an example robot, on purpose: this is the owner's override);
  4. wait for done or failed;
  5. keep the new result only if it is done AND has every CFD study the old result had, each with its refinement ratio; otherwise put the old folder back
     (the robot stays usable with its old numbers) and keep what the failed run wrote under BACKUP/failed/<id>.
Nothing is killed: a setup still running after MAX_H hours is left as it is and the script stops there.
Everything is written to LOG; state.json holds the outcome per robot."""
import json, os, pathlib, shutil, subprocess, sys, time

DATA = pathlib.Path.home() / "work/cafe/data/designs"
HERE = pathlib.Path(__file__).resolve().parent
BACKUP = pathlib.Path.home() / "work/cafe/backup-2026-12-02"
LOG, STATE = HERE / "rerun.log", HERE / "state.json"
ORDER = ["sample-quad", "sample-wigley", "sample-tern", "sample-torpedo", "sample-petrel", "auv-139894"]      # the shortest first
STUDIES = ("cfd", "cfd_aoa", "fs")
POLL_S, MAX_H = 60, 72

REPORT = r'''
import json, sys, pathlib
from cafe import hangar, mission
d = pathlib.Path("/work/designs") / sys.argv[1]
res = json.loads((d / "result.json").read_text())
h = res.get("hangar", {})
out = dict(studies=[k for k in ("cfd", "cfd_aoa", "fs") if k in h], ratios={k: h[k].get("refinement_ratio") for k in ("cfd", "cfd_aoa", "fs") if k in h},
           grids={k: h[k].get("grids") for k in ("cfd", "cfd_aoa") if k in h}, warnings=res.get("warnings"), errors=res.get("errors"),
           gm=(res.get("geometry") or {}).get("gm"))
try:
    out["drag_sigma"] = round(float(mission.drag_sigma(hangar.load_vehicle(d))), 4)
    out["grid_warning"] = hangar.grid_warning(h)
except Exception as e:
    out["drag_sigma"] = f"not computed ({type(e).__name__}: {e})"
print(json.dumps(out))
'''


def say(*a):
    line = time.strftime("%Y-%m-%d %H:%M:%S UTC ", time.gmtime()) + " ".join(str(x) for x in a)
    with open(LOG, "a") as f:
        f.write(line + "\n")
    print(line, flush=True)


def read(p):
    try:
        return json.loads(pathlib.Path(p).read_text())
    except (OSError, ValueError):
        return {}


def state_of(did):
    return read(DATA / did / "status.json").get("state")


def busy():
    return [d.name for d in DATA.glob("*") if read(d / "status.json").get("state") in ("queued", "running")]


def write_json(p, obj):
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj))
    os.replace(tmp, p)


def report(did):
    """What the code reads from the robot's stored result now (asked inside the worker's container, which has the code and its libraries)."""
    try:
        r = subprocess.run(["docker", "exec", "-i", "cafe-worker", "python", "-", did], input=REPORT, capture_output=True, text=True, timeout=600)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception as e:
        return dict(report=f"not made ({type(e).__name__}: {e})")


def has_all(old, new):
    """Every CFD study of the old result is in the new one with its refinement ratio."""
    oh, nh = old.get("hangar", {}), new.get("hangar", {})
    missing = [k for k in STUDIES if k in oh and not (k in nh and isinstance(nh[k].get("refinement_ratio"), (int, float)))]
    return not missing, missing


def main():
    st = read(STATE)
    say("=== start; order:", ", ".join(ORDER), "| already finished:", ", ".join(k for k, v in st.items() if v.get("outcome")) or "none")
    for did in ORDER:
        d = DATA / did
        if st.get(did, {}).get("outcome"):
            continue
        if not (d / "spec.json").exists():
            say(did, "is not on this server: left out")
            st[did] = dict(outcome="absent"); write_json(STATE, st)
            continue
        while (b := busy()) and not (b == [did] and st.get(did, {}).get("queued_at")):      # our own robot in flight after a restart of this script is fine
            say("waiting: in flight on the server:", ", ".join(b))
            time.sleep(600)
        bk = BACKUP / "designs" / did
        if not st.get(did, {}).get("queued_at"):
            if bk.exists():
                say("STOP:", bk, "exists and this robot was not queued by this script; look before going on"); return 3
            before = report(did)
            bk.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(d, bk, symlinks=True)
            say(did, "backed up to", bk, "| before:", json.dumps(before))
            write_json(d / "status.json", dict(state="queued", step="waiting", progress=0.0, updated=time.time()))
            st[did] = dict(queued_at=time.time(), before=before); write_json(STATE, st)
            say(did, "queued")
        t0, last = st[did]["queued_at"], None
        while True:
            s = read(d / "status.json")
            if s.get("state") in ("done", "failed"):
                break
            step = f"{s.get('state')}: {s.get('step')} ({100 * float(s.get('progress') or 0):.0f} %)"
            if step != last:
                say(did, step); last = step
            if time.time() - t0 > MAX_H * 3600:
                say("STOP:", did, f"is still {s.get('state')} after {MAX_H} h; nothing was killed and nothing put back. A person must look at it"); return 4
            time.sleep(POLL_S)
        hours = (time.time() - t0) / 3600
        old, new = read(bk / "result.json"), read(d / "result.json")
        ok, missing = has_all(old, new)
        if s.get("state") == "done" and ok:
            after = report(did)
            say(did, f"DONE in {hours:.1f} h; the new result is kept | after:", json.dumps(after))
            st[did].update(outcome="kept", hours=round(hours, 2), after=after)
        else:
            why = f"state {s.get('state')}" + (f", errors {s.get('errors')}" if s.get("errors") else "") + (f", no refinement ratio in {missing}" if missing else "")
            keep, tmp = BACKUP / "failed" / did, BACKUP / "restore-tmp" / did
            for x in (keep, tmp):
                x.parent.mkdir(parents=True, exist_ok=True)
                if x.exists():
                    shutil.rmtree(x)
            shutil.copytree(bk, tmp, symlinks=True)       # built beside, then two renames on one file system: the robot's folder is never half there
            os.replace(d, keep)
            os.replace(tmp, d)
            say(did, f"NOT KEPT after {hours:.1f} h ({why}): the old folder is back in place, what the run wrote is in", keep)
            st[did].update(outcome="put back", hours=round(hours, 2), why=why)
        write_json(STATE, st)
    say("=== finished:", json.dumps({k: v.get("outcome") for k, v in st.items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
