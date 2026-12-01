"""The report stage (BRIEF 2.9, 5.5): run directory -> run_dir/report/{index.html, report.json, credibility.html, credibility.json}.

    write(run_dir, mission, plan, env=None) -> [Path, ...]      what the pipeline records as the report ledger's outputs
    check_traceability(report) -> [str]                          empty when every number traces to a ledger and a receipt
    check_rendered(report, html_text) -> [str]                   empty when every number in the JSON shows up in the HTML

report.json is the source of truth; index.html is rendered from it and nothing else. Every number in it is a node
{value | values, unit, stage, source, uncertainty, receipt, ledger}: `stage` produced it, `source` is the file and field it was
read from, `uncertainty` is its 1-sigma or interval (None when exact), `receipt` is the id of a row of the report's `receipts`
table (a ledger check by name, else the sha-256 of the stage output the number was read from, else the stage's config hash) and
`ledger` is the run-relative path of that stage's ledger.json (for a model-receipt group: runs/receipts.json). A number outside a node, a
receipt that is missing, or a ledger check that failed, is what check_traceability reports. A link is provenance, not a pass: an `output`
receipt carries the output's own quality bit (windows.json of stage 3 is ok only if some window passed its self-checks) and each verdict
cites the model-receipt group of its vehicle class or link (`physics:<group>`: pass and fail counts from runs/receipts.json, "not run" when
that table is not there, "stale: made by other code" when runs/receipts.meta.json does not hold the code digest of the run's own
ledgers). A receipt with ok False is shown, never hidden, and does not by itself make the traceability check fail. Verdicts
are those of the final ensemble, stage1b (a copy of stage 1 when nothing was refit). res.pkl is unpickled only after its sha-256 matches the
ledger's record of it.

The environment along the tracks is queried only when the caller passes `env` (an Environment, cafe.pm.env.protocol); res.pkl
holds positions and flags, not wind, waves or current, and the report says so when it cannot query them.
"""
from __future__ import annotations

import datetime as dt
import html
import itertools
import json
import math
import pathlib
import pickle
import re
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import numpy as np
from numpy.typing import NDArray

from . import budget, config, credibility
from .jsonio import load_json
from .config import ConfigError, json_object
from .physics import comms, rfband
from .stage1 import NOT_EXERCISED, QUANTITY, _classes, path_speed as _member_speeds, ship_antenna_m
from .env.remote import sha256
from .ledger import STAGES
from .stats import intervals, sampling, sequential

SCHEMA = "cafe.pm.report/1"
RECEIPTS_NAME = "runs/receipts.json"                                          # the model receipts (python -m cafe.pm receipts), relative to the repo
RECEIPTS = credibility.ROOT / RECEIPTS_NAME
META_NAME = "receipts.meta.json"                                              # beside the table: {code_digest, git_sha, made_at} of the code that made it
STALE = "stale: made by other code"
USV_RATIO_NOTE = ("The calibration may already include part of any current effect, a possible double penalty that is not established.")
MODE_TEXT = dict(profile_incomplete="a flown sortie returned (time limit or battery reserve) before its last pattern waypoint, so it did not deliver "
                                    "the full profile",
                 no_current_data="there was no finite wind, current or wave state at the vehicle's position (a land block, a masked cell or a hole in the sea "
                                 "mask), or no finite insolation there, so its motion or its battery could not be computed; this is a hole in the input, "
                                 "not a failure of the vehicle's flight model",
                 capsize_proxy="the roll peak passed the limit, or the wind relative to the water was above the polar's top (30 m/s: outside the model, "
                               "counted as a failure, not a pass)")
UAS_MODE_TEXT = dict(no_current_data="the wind at the aircraft's position in flight was not finite (a masked cell or a hole in the 3-D or 10 m wind field), so "
                                     "its flight or its battery could not be computed from there on and the member is counted as failed; this is a hole in "
                                     "the input, not a failure of the aircraft's flight model")
SENS_SCOPE = ("These indices rank only the sampled columns (the member-wide biases and scales of the forcing and of the vehicle). The larger errors are "
              "per-member random streams that are not columns and are not ranked: the hourly wind error{wind}, half of the current error (the {ell} random "
              "field), the ocean SDE, the UAS turbulence and gusts, and the Iridium draws.")
CHIODI_RATIO = 0.96 / 5.4                                                     # platforms/saildrone_explorer.yaml chiodi_mean_sog_ms / chiodi_mean_wind_ms
PHYSICS = dict(glider="pm.physics.glider", usv="pm.physics.usv", uas="pm.physics.uas", link="pm.physics.comms")     # vehicle class or link -> group
SENSITIVITY = "sensitivity_cases.json"             # stage1b/: {vid: [{case, k_fail, n, verdict, note}]}, written by whoever runs a case
FORCING = {"glider": ("surface current speed", "m/s"), "usv": ("significant wave height", "m"), "uas": ("10 m wind speed", "m/s")}
NOT_PRESENT = "{} is not in the run directory"
NO_WINDOWS = NOT_PRESENT.format("windows/windows.json")      # round 10, M-9: the windows stage always writes it ({} for none)


def _jl(p: pathlib.Path) -> Any:
    return json_object(p) if p.is_file() else None


def _f(x: Any) -> Any:
    """A JSON-safe scalar: numpy scalars unwrapped, NaN and infinity become None."""
    x = x.item() if hasattr(x, "item") else x
    return None if isinstance(x, float) and not math.isfinite(x) else x


def _utc(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")


# ------------------------------------------------------------------------------------------------------ the receipts table

def _rows_problem(rows: Any) -> str | None:
    """Why `rows` (the parsed runs/receipts.json) is not a receipts table, or None: a list of objects, each with a string `module`; a pass or fail row
    also a string `name` and a boolean `ok`. These are the keys `Trace.physics` reads; other rows (context) are not read beyond their module. Round 12, M-8."""
    if not isinstance(rows, list):
        return f"it holds {type(rows).__name__}, not a list of rows"
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or not isinstance(r.get("module"), str):
            return f"row {i} is not an object with a text `module`"
        if r.get("kind") in ("pass", "fail") and not (isinstance(r.get("name"), str) and isinstance(r.get("ok"), bool)):
            return f"row {i} ({r.get('kind')}) has no text `name` or no true/false `ok`"
    return None


class Trace:
    """Ledgers by stage, and the receipts table the numbers point into."""

    def __init__(self, run: pathlib.Path):
        self.run = run
        self.led = {st: _jl(run / "checkpoints" / st / "ledger.json") for st in STAGES}
        self.rows: dict[str, dict[str, Any]] = {}
        self.table = self._table()
        self.stale = self._stale()

    def _table(self) -> tuple[list[dict[str, Any]], str] | str:
        """The model-receipts table (rows, sha-256), or the reason there is none."""
        if not RECEIPTS.is_file():
            return f"{RECEIPTS_NAME} is not there: run `python -m cafe.pm receipts` and rerun the report"
        try:
            rows = load_json(RECEIPTS.read_text())
        except ValueError as e:
            return f"{RECEIPTS_NAME} is not valid JSON ({e})"
        bad = _rows_problem(rows)
        return f"{RECEIPTS_NAME} is not a receipts table ({bad}): rerun `python -m cafe.pm receipts`" if bad else (rows, sha256(RECEIPTS))

    def _stale(self) -> str | None:
        """Why the receipts table is not for this run's code, or None: the table's meta file (receipts.run writes it) must hold the code digest the run's
        own ledgers hold. A missing meta file or digest is as stale as a different one: nothing says the table was made by this code."""
        meta = RECEIPTS.with_name(META_NAME)
        try:
            md = load_json(meta.read_text())
            made, part = md.get("code_digest"), md.get("only")
        except (OSError, ValueError, AttributeError):
            return f"{RECEIPTS_NAME} has no readable {META_NAME} beside it, so nothing says which code made it: rerun `python -m cafe.pm receipts`"
        if part:                                                                   # a table made with `--only` (older meta files have no key or null)
            return (f"{RECEIPTS_NAME} was made with --only {','.join(part)}: it holds a part of the receipts; rerun `python -m cafe.pm receipts` "
                    "(the receipts below are not counted as a pass)")
        mine = next((L["code_digest"] for L in self.led.values() if L and L.get("code_digest")), None)
        if mine is None or made != mine:
            return (f"{RECEIPTS_NAME} was made by code {str(made)[:12]}, this run by {str(mine)[:12]}: rerun `python -m cafe.pm receipts` "
                    "(the receipts below describe other code and are not counted as a pass)")
        return None

    def _row(self, stage: str, rid: str, kind: str, name: str, ok: bool, got: str = "", limit: str = "", sha: str = "", ledger: str | None = None,
             state: str | None = None) -> None:
        """`ok` is the boolean the traceability count uses; `state` says why a row is not ok: fail (a check failed), stale (made by other code), not_run."""
        self.rows.setdefault(rid, dict(id=rid, stage=stage, ledger=ledger or f"checkpoints/{stage}/ledger.json", kind=kind, name=name, ok=ok,
                                       state=state or ("pass" if ok else "fail"), got=got, limit=limit, sha256=sha))

    def quality(self, stage: str, output: str) -> tuple[bool, str, str]:
        """The output's own quality bit and state: stage 3's windows.json is ok only if some window passed its self-checks (the other outputs have none).
        When none passed it is `fail` only if a window ran (has checks, or was cut) and failed; if every window was skipped with a reason (the planner's
        "not run: ..." rows, a becalmed USV, a killed window) it is `not_run`, which is not a failure."""
        if (stage, output) != ("stage3", "windows.json"):
            return True, "", "pass"
        ws = [w for v in (_jl(self.run / "stage3" / "windows.json") or {}).values() for w in v]
        n = sum(bool(w.get("ok")) for w in ws)
        ran = sum(bool(w.get("checks")) or bool(w.get("cut")) for w in ws)
        if n:
            return True, f"{n} of {len(ws)} windows passed their self-checks", "pass"
        if not ran:
            return False, f"0 of {len(ws)} windows ran: each was skipped with a stated reason", "not_run"
        return False, f"0 of {len(ws)} windows passed their self-checks ({ran} ran and failed)", "fail"

    def physics(self, key: str) -> dict[str, Any]:
        """The model receipts of a vehicle class or `link`: the pass and fail counts of its group in runs/receipts.json, as nodes behind the row
        `physics:<group>` (ok only when none failed), or status "not run" with the reason. Context rows are not counted."""
        group = PHYSICS[key]
        if isinstance(self.table, str):
            return dict(group=group, status="not run", reason=self.table, failures=[])
        rows = [r for r in self.table[0] if (r["module"] == group or r["module"].startswith(group + ".")) and r.get("kind") in ("pass", "fail")]
        if not rows:
            return dict(group=group, status="not run", reason=f"no receipt of group {group} in {RECEIPTS_NAME}", failures=[])
        bad = [r["name"] for r in rows if not r["ok"]]
        rid, name = f"physics:{group}", RECEIPTS_NAME
        if self.stale:
            self._row("model receipts", rid, "physics", group, False, STALE, sha=self.table[1], ledger=name, state="stale")
            return dict(group=group, status=STALE, reason=self.stale, failures=[])
        self._row("model receipts", rid, "physics", group, not bad, f"{len(rows) - len(bad)} pass, {len(bad)} fail", sha=self.table[1], ledger=name)
        ref = dict(stage="model receipts", ledger=name, receipt=rid)
        return dict(group=group, status="FAILED" if bad else "ok", reason=None, failures=bad,
                    passed=num(len(rows) - len(bad), "receipts", ref, f"{name} group {group}"), failed=num(len(bad), "receipts", ref, f"{name} group {group}"))

    def ref(self, stage: str, check: str | None = None, output: str | None = None, label: str | None = None) -> dict[str, Any]:
        """The receipt for a number from `stage`: the first ledger check named `check*`, else the hash of its `output` file,
        else the config hash of the stage's ledger; a missing ledger gives a receipt that check_traceability flags."""
        L = self.led.get(stage)
        if not L:
            rid = f"{stage}:missing-ledger"
            self._row(stage, rid, "missing", "no ledger", False, state="not_run")
        else:
            c = next((c for c in L["checks"] if check and c["name"].startswith(check)), None)
            o = next((o for o in L["outputs"] if output and o["path"].endswith("/" + (output or ""))), None)
            if c:
                rid = f"{stage}:check:{c['name']}"
                self._row(stage, rid, "check", c["name"], c["ok"], repr(c["value"]), repr(c["limit"]))
            elif o:
                rid = f"{stage}:output:{output}"
                ok, got, state = self.quality(stage, output or "")
                self._row(stage, rid, "output", output or "", ok, got, sha=o["sha256"], state=state)
            else:
                rid = f"{stage}:config:{L['config_hash'][:12]}"
                self._row(stage, rid, "config", "config_hash", True, sha=L["config_hash"])
        return dict(stage=label or stage, ledger=f"checkpoints/{stage}/ledger.json", receipt=rid)

    def file_ref(self, path: pathlib.Path) -> dict[str, Any]:
        """A file the report stage itself writes: its hash now, its ledger when the stage closes."""
        rid = f"report:output:{path.name}"
        self._row("report", rid, "output", path.name, True, sha=sha256(path))
        return dict(stage="report", ledger="checkpoints/report/ledger.json", receipt=rid)

    def run_file_ref(self, name: str, label: str) -> dict[str, Any]:
        """The receipt for a value read from a file of the run directory (`mission.yaml`, `plan.json`): the hash of that file, which the report stage's ledger
        records as an input. The ingest config hash leaves the seed out and holds no plan (pipeline.config_hash). `label` stays the printed stage."""
        path = self.run / name
        if path.is_file():
            rid = f"report:input:{name}"
            self._row("report", rid, "input", name, True, sha=sha256(path))
        else:
            rid = f"report:missing-input:{name}"
            self._row("report", rid, "missing", name, False, state="not_run")
        return dict(stage=label, ledger="checkpoints/report/ledger.json", receipt=rid)


def num(v: Any, unit: str, ref: dict[str, Any], source: str, unc: Any = None, **extra: Any) -> dict[str, Any]:
    return dict(value=_f(v), unit=unit, stage=ref["stage"], source=source, uncertainty=credibility._clean(unc), receipt=ref["receipt"],
                ledger=ref["ledger"], **extra)


def vals(v: Any, unit: str, ref: dict[str, Any], source: str, unc: Any = None, **extra: Any) -> dict[str, Any]:
    return dict(values=credibility._clean(np.asarray(v, float).tolist()), unit=unit, stage=ref["stage"], source=source, uncertainty=credibility._clean(unc),
                receipt=ref["receipt"], ledger=ref["ledger"], **extra)


def tnum(t: float | None, ref: dict[str, Any], source: str) -> dict[str, Any] | None:
    return None if t is None else num(t, "s since 1970-01-01T00:00:00Z", ref, source, utc=_utc(t))


def _is_number_list(x: Any, has_unit: bool) -> bool:
    """x is what `vals` stores: a list of numbers or None (a non-finite one), or of lists of them. An empty list counts only with `has_unit` (a text
    `unit`, as `vals` makes; a vehicle with no windows is an empty list too, and a vehicle id `unit` holds a card or a list, never text)."""
    return isinstance(x, list) and (bool(x) or has_unit) and all(
        _is_number_list(v, True) if isinstance(v, list) else v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)) for v in x)


def _walk(o: Any, path: str = "") -> Iterator[tuple[str, str, Any]]:
    """Yield ("node", path, d) for every number node and ("bare", path, x) for a number outside one."""
    if isinstance(o, dict):
        # a node is told by its payload, not by a key name (round 12, M-3): `vals` makes a list of numbers (or of lists of them), so a vehicle or link id
        # `values` (a card, which is a dict; a list of window records; an empty list, a node only with its unit) is a container, whose parts are walked
        if _is_number_list(o.get("values"), isinstance(o.get("unit"), str)) or ("value" in o and (o["value"] is None or isinstance(o["value"], (int, float)))):
            yield "node", path, o
            return
        for k, v in o.items():
            yield from _walk(v, f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk(v, f"{path}[{i}]")
    elif isinstance(o, (int, float)) and not isinstance(o, bool):
        yield "bare", path, o


def check_traceability(report: dict[str, Any]) -> list[str]:
    """Every number is a node with stage, source, uncertainty, unit, receipt and ledger, and its receipt is a row of the receipts table whose ledger
    it names. A missing ledger or a failed ledger check is a problem; an output or model-receipt row with ok False is a result, shown as FAILED."""
    rows = {r["id"]: r for r in report.get("receipts", [])}
    bad = []
    for kind, path, o in _walk(report):
        if kind == "bare":
            bad.append(f"{path}: the number {o!r} is outside a traced value node")
            continue
        miss = [k for k in ("unit", "stage", "source", "uncertainty", "receipt", "ledger") if k not in o or (k not in ("unit", "uncertainty") and not o[k])]
        r = rows.get(o.get("receipt"))
        if miss:
            bad.append(f"{path}: missing {miss}")
        elif r is None:
            bad.append(f"{path}: receipt {o['receipt']!r} is not a row of the receipts table")
        elif r["ledger"] != o["ledger"]:
            bad.append(f"{path}: ledger {o['ledger']!r} is not the ledger of receipt {r['id']!r}")
        elif not r["ok"] and r["kind"] in ("missing", "check"):
            bad.append(f"{path}: receipt {r['id']!r} is missing or its check failed")
    return bad


# ------------------------------------------------------------------------------------------------------ builders

def _g(x: float) -> str:
    """A number as the report prints it (the same `.4g` as a node's text)."""
    return f"{x:.4g}"


def _undecided(lo: float, hi: float) -> str:
    """One sentence for a verdict whose interval on P(fail) is not wholly inside GO or NO-GO: the level that interval is at (the stopper's,
    which differs from the verdict's own), which thresholds it spans, and that more members decide it. lo and hi are the `stop_interval` nodes."""
    cut = {"GO": intervals.P_FAIL_GO, "NO-GO": intervals.P_FAIL_NOGO}
    span = [f"{name} threshold of {_g(c)}" for name, c in cut.items() if lo <= c < hi]          # never empty: an interval that spans nothing is decided
    head = (f"At the {sequential.STOP_CONF:.0%} level the stopper uses to decide whether more members are needed, "
            f"the interval on P(fail), {_g(lo)} to {_g(hi)}, ")
    return head + f"spans the {' and the '.join(span)}, so more members (a larger --budget) would decide it."


STORED_TOL = 1e-9               # a stored P(fail) or interval bound against the one its counts give: the same function on the same numbers, to rounding


def _stat(e: dict[str, Any], ref: dict[str, Any], src: str) -> dict[str, Any]:
    """The verdict block shared by a vehicle and a link. `region` is "GO", "MARGINAL" or "NO-GO" when the whole P(fail) interval of the stopper's confidence
    (`sequential.STOP_CONF`) lies inside that verdict's range, else None and the verdict is not `decided`; a link with the verdict NOT EXERCISED has region
    None and is `decided` (more members cannot change it). `p_fail` carries the verdict's own interval
    (its `conf`); `stop_interval` is the stopper's, and `thresholds` the verdict cut-offs, each a traced node the sentences only restate."""
    v = e["verdict"]
    for key in ("n", "k_fail"):                                     # round 10, M-7: a verdict that disagrees with its own counts was edited or is damaged
        if key in v and v[key] != e[key]:
            raise ConfigError(f"{src}: verdict.{key} is {v[key]} but {key} is {e[key]}: the summary was edited or is damaged; run it again (--fresh)")
    nonfinite = [k for k in ("p_fail", "fail_lo", "fail_hi") if not credibility.real_ok(v[k])]
    if nonfinite:
        raise ConfigError(f"{src}: verdict.{', verdict.'.join(nonfinite)} is not a finite number: the summary was edited or is damaged; run it again (--fresh)")
    if not credibility.conf_ok(v.get("conf")):                      # look-ahead L0: a conf of '0.9' was a TypeError in intervals._kappa, not a refusal
        raise ConfigError(f"{src}: verdict.conf is {v.get('conf')!r}, not a number with 0 < conf < 1: "
                          "the summary was edited or is damaged; run it again (--fresh)")
    exercised = v["verdict"] != NOT_EXERCISED                       # a link never required: no member count decides it (region None, nothing more to say)
    if not exercised and (e["k_fail"] != 0 or abs(v["p_fail"]) > STORED_TOL):          # written only when no moment required the link: nothing could fail
        raise ConfigError(f"{src}: the verdict is {NOT_EXERCISED} (no moment required the link, so no member could fail it) but k_fail is {e['k_fail']} and "
                          f"verdict.p_fail is {v['p_fail']!r}: the summary was edited or is damaged; run it again (--fresh)")
    if exercised:                                                   # round 11, M-2: the stored verdict is what these counts give under the cut-offs now loaded
        given = intervals.verdict(e["k_fail"], e["n"], v["conf"])
        again = given["verdict"]
        if again != v["verdict"]:
            raise ConfigError(f"{src}: the verdict is {v['verdict']} but {e['k_fail']} failures of {e['n']} members give {again} under the mission's cut-offs "
                              f"(GO from success {1 - intervals.P_FAIL_GO:.3g}, NO-GO below {1 - intervals.P_FAIL_NOGO:.3g}): mission.yaml or the summary was "
                              "edited or is damaged; run it again (--fresh)")
        for key in ("p_fail", "fail_lo", "fail_hi"):                # printed as stored: a label that agrees with the counts does not vouch for them
            if abs(v[key] - given[key]) > STORED_TOL:
                raise ConfigError(f"{src}: verdict.{key} is {v[key]!r} but {e['k_fail']} failures of {e['n']} members give {given[key]!r} at conf {v['conf']}: "
                                  "the summary was edited or is damaged; run it again (--fresh)")
    fail_lo = intervals.interval(e["k_fail"], e["n"], 0.95)[0]
    open_ = exercised and fail_lo < 0.05                            # round 10, M-4: only an ensemble that leaves P(fail) < 5 % open has a count to ask for
    unc = dict(kind=f"{v['method']} interval", conf=v["conf"], lo=v["fail_lo"], hi=v["fail_hi"])
    d: dict[str, Any] = dict(verdict=v["verdict"], p_fail=num(v["p_fail"], "fraction", ref, src, unc), n=num(e["n"], "members", ref, src),
                             k_fail=num(e["k_fail"], "members", ref, src), note=v["note"], certify_statement=None,
                             n_certify=num(v["n_certify"], "members", ref, src) if open_ else None)    # no target when excluded or NOT EXERCISED (533)
    lo, hi, method = intervals.interval(e["k_fail"], e["n"], sequential.STOP_CONF)
    sunc = dict(kind=f"{method} interval bound", conf=sequential.STOP_CONF)
    where = src + " (stats.intervals.interval at stats.sequential.STOP_CONF)"
    d["stop_interval"] = dict(lo=num(lo, "fraction", ref, where, sunc), hi=num(hi, "fraction", ref, where, sunc))
    d["thresholds"] = dict(go=num(intervals.P_FAIL_GO, "fraction", ref, "stats/intervals.py P_FAIL_GO"),
                           go_bound=num(1 - intervals.LO_SUCCESS_GO, "fraction", ref, "stats/intervals.py LO_SUCCESS_GO (1 - LO_SUCCESS_GO)"),
                           nogo=num(intervals.P_FAIL_NOGO, "fraction", ref, "stats/intervals.py P_FAIL_NOGO"))
    d["region"] = intervals.decided_region(e["k_fail"], e["n"], sequential.STOP_CONF) if exercised else None
    d["decided"] = d["region"] is not None or not exercised
    d["undecided_statement"] = None if d["decided"] else _undecided(d["stop_interval"]["lo"]["value"], d["stop_interval"]["hi"]["value"])
    if exercised and not open_:
        d["certify_statement"] = f"P(fail) < 5 % is excluded by this ensemble (lower 95 % bound {fail_lo:.2f})."
    elif open_ and e["n"] < v["n_certify"]:
        d["certify_statement"] = (f"P(fail) < 5 % cannot be certified at n = {e['n']}: at least {v['n_certify']} members "
                                  f"(two-sided 95 % Wilson bound) are needed (with zero failures n members only show P(fail) < 3/n = {_g(3 / e['n'])}, "
                                  "one-sided 95 %).")
    return d


def _floor(e: dict[str, Any], ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    f = e["sensitivity"].get("noise_floor")
    return None if f is None else num(f, "fraction of variance", ref, f"{src}.sensitivity.noise_floor (stats.sensitivity.noise_floor)")


def _censored(c: dict[str, Any] | None, ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """Stage 1's `sensitivity.censored` (round 21, M-1): more than half the rows of the ranked quantity sit at its minimum or its maximum (`at`: "min" or "max",
    `value` there, `share` of the rows). Absent where none does, and in an older summary."""
    if c is None:
        return None
    return dict(share=num(c["share"], "fraction", ref, src + ".share"), at=c["at"], value=num(c["value"], "-", ref, src + ".value"))


def _sens(e: dict[str, Any], ref: dict[str, Any], src: str) -> dict[str, Any]:
    p = e["sensitivity"]["param"]
    out = dict(param=p, s1=None if p is None else num(e["sensitivity"]["S1"][p], "fraction of variance", ref, src), noise_floor=_floor(e, ref, src),
               computed=bool(e["sensitivity"]["S1"]), text=e["sensitivity"].get("text"), case=e["sensitivity"].get("case"),
               quantity=e["sensitivity"].get("quantity"))
    if (c := _censored(e["sensitivity"].get("censored"), ref, src + ".sensitivity.censored")) is not None:       # a key only where stage 1 wrote the record
        out["censored"] = c
    return out


def _top3(e: dict[str, Any], ref: dict[str, Any], src: str) -> list[Any]:
    """The (up to) three perturbation parameters with the largest Sobol first-order index (EASI estimate, stats.sensitivity) that
    clear the permutation noise floor, largest first."""
    s1, f = e["sensitivity"]["S1"] or {}, e["sensitivity"].get("noise_floor") or 0.0
    return [dict(param=p, s1=num(x, "fraction of variance", ref, f"{src}.sensitivity.S1.{p}"))
            for p, x in sorted(s1.items(), key=lambda kv: -kv[1])[:3] if x > f]


def _ell_text() -> str:
    """The current error's correlation length as the sentence names it: the setting in config/perturbations.yaml (a run's code digest holds that file, so a
    run made under another value is out of date for the audit), 100 km when it cannot be read (round 14, M-17)."""
    from .env.perturb import ell_text
    try:
        ell = float(sampling.load_perturbations()["current_correlation_length"]["mean"])
    except (OSError, ValueError, KeyError, TypeError, ConfigError):
        ell = 100000.0
    return ell_text(ell)


def _sens_scope(tr: Trace) -> dict[str, Any]:
    """What the sensitivity indices cannot see (M-17). With the fitted wind priors (ingest/priors_fitted.json) the sentence carries the hourly wind error's sd
    next to the sd of the wind-speed and direction columns; without them the sentence stands without the numbers."""
    f = _jl(tr.run / "ingest" / "priors_fitted.json") or {}
    keys = ("wind_speed_noise", "wind_direction_noise", "wind_speed_bias", "wind_direction_bias")
    if not all(isinstance(f.get(k), dict) and isinstance(f[k].get("value"), (int, float)) for k in keys):
        return dict(text=SENS_SCOPE.format(wind="", ell=_ell_text()), wind_sd=None, wind_hi95={})
    ref, src = tr.ref("ingest", output="priors_fitted.json"), "ingest/priors_fitted.json"
    nodes = {k: num(f[k]["value"], f[k].get("unit", ""), ref, f"{src} {k}.value") for k in keys}
    hi = {k: num(f[k]["value_hi95"], f[k].get("unit", ""), ref, f"{src} {k}.value_hi95")          # round 5, M-10: the fit's 95 % upper bound, if it has one
          for k in keys if isinstance(f[k].get("value_hi95"), (int, float))}
    g = {k: _txt(n) + (f" (95 % upper bound {_txt(hi[k])})" if k in hi else "") for k, n in nodes.items()}
    wind = (f" (sd {g['wind_speed_noise']} and {g['wind_direction_noise']}, against {g['wind_speed_bias']} and {g['wind_direction_bias']} for the "
            "wind-speed and direction columns)")
    return dict(text=SENS_SCOPE.format(wind=wind, ell=_ell_text()), wind_sd=nodes, wind_hi95=hi)


def _fix(flip: dict[str, Any] | None, vid: str, tr: Trace) -> dict[str, Any]:
    """The "what would fix it" line of one vehicle from emulator/flip.json (BRIEF 2.5): the smallest change that flips the verdict, and what was tried."""
    if flip is None:
        return dict(available=False, reason=NOT_PRESENT.format("emulator/flip.json"))
    f = flip["vehicles"].get(vid)
    if f is None:
        return dict(available=True, needed=False)
    from .whatif import BASE_SAME_FLAGS, BASE_SAME_RUN                # whatif imports report
    ref, src = tr.ref("emulator", output="flip.json"), f"emulator/flip.json vehicles.{vid}"
    same = f.get("base_same")                                        # the unchanged mission on the Stage-1 rows' members (round 17, M-1); None: not measured
    phrase = (same or {}).get("source")                              # where it came from: one of whatif's two phrases, else not known (round 19, M-13)
    phrase = phrase if isinstance(phrase, str) else None

    def one(t: dict[str, Any], path: str) -> dict[str, Any]:
        """A tried change: its P(fail) with the interval of its method, and how it was answered."""
        kind = "conformal 90 % interval (emulator)" if t["method"] == "EMULATED" else "Wilson interval (Stage 1)"
        d = dict(change=t["change"], method=t["method"], reason=t["reason"], verdict=t.get("verdict"), hull_note=t.get("hull_note"),
                 cost=num(t["cost"], "notches", ref, src + path + ".cost"))
        d["p_fail"] = num(t["p_fail"], "fraction", ref, src + path + ".p_fail", dict(kind=kind, lo=t["lo"], hi=t["hi"])) if "p_fail" in t else None
        d["distance"] = num(t["distance"], "z-scored", ref, src + path + ".distance") if "distance" in t else None
        d["threshold"] = num(t["threshold"], "z-scored", ref, src + path + ".threshold") if "threshold" in t else None
        d["n"] = num(t["n"], "members", ref, src + path + ".n") if "n" in t else None
        d["same_as_baseline"] = bool(t["lo"] <= (same["p_fail"] if same and t["method"] == "Stage 1" else f["p_fail"]) <= t["hi"]) if "p_fail" in t else None
        # a flag, not a test (round 6 M-13). A Stage-1 row is tested against the baseline on its own members when there is one (round 17, M-1)
        d["shown"] = t.get("shown")                                  # False: an emulated verdict whose 90 % band is not inside the target (round 15, M-1)
        return d
    n_ev = sum(t["method"] != "not evaluated" for t in f["tried"])
    n_inv = sum(bool(t.get("invalid")) for t in f["tried"])
    counted = src + ".tried (counted by the report)"
    b2d = f.get("base_2d")
    stage1_rows = any(t["method"] == "Stage 1" for t in f["tried"])
    return dict(available=True, needed=True, found=bool(f["found"]), target=f["target"], emulator_trained=bool(f["emulator"]), wind_model=f.get("wind_model"),
                target_same=f.get("target_same"),                  # round 18, M-1: what a Stage-1 row must reach, from its baseline; None: an older flip.json
                base_2d=None if b2d is None else dict(verdict=b2d["verdict"], p_fail=num(b2d["p_fail"], "fraction", ref, src + ".base_2d.p_fail")),
                same_members=None if not stage1_rows or "base_same" not in f else dict(                    # an older flip.json has no such key: nothing is said
                    # `available`: the unchanged mission's verdict and P(fail) on the Stage-1 rows' members exist, whatever they came from (what the text below
                    # needs); `measured`: a batch was RUN for them. A baseline read from the base run's failure flags (`source`) was not measured, and one
                    # from a flip.json that does not record its source (rounds 17 and 18 before DECISIONS 993) has `measured` None: unknown, not false.
                    available=same is not None, source=phrase,
                    measured=False if same is None else {BASE_SAME_FLAGS: False, BASE_SAME_RUN: True}.get(phrase or ""),
                    n=None if f.get("n") is None else num(f["n"], "members", ref, src + ".n"),
                    **({} if same is None else dict(verdict=same["verdict"], n_rows=num(same["n"], "members", ref, src + ".base_same.n"),
                                                    p_fail=num(same["p_fail"], "fraction", ref, src + ".base_same.p_fail",
                                                               dict(kind="Wilson interval (Stage 1)", lo=same["lo"], hi=same["hi"]))))),
                evaluated=num(n_ev, "candidates", ref, counted), invalid=num(n_inv, "candidates", ref, counted),
                candidates=num(len(f["tried"]) - n_inv, "candidates", ref, counted),
                verdict_before=f["verdict"], p_fail_before=num(f["p_fail"], "fraction", ref, src + ".p_fail"),
                best=one(f["best"], ".best") if f["best"] else None, not_shown=one(f["not_shown"], ".not_shown") if f.get("not_shown") else None,
                tried=[one(t, f".tried[{i}]") for i, t in enumerate(f["tried"])])


def _first_mode(r: dict[str, Any]) -> str | None:
    """The failure mode of the earliest failure of any member (the constraint that was active first), or None when nobody failed."""
    best: tuple[str, float] | None = None
    for k, v in r["first"].items():
        a = np.asarray(v, float)
        if np.isfinite(a).any() and (best is None or float(np.nanmin(a)) < best[1]):
            best = (k, float(np.nanmin(a)))
    return None if best is None else best[0]


def _overdepth_note(v: dict[str, Any], r: dict[str, Any] | None) -> str:
    """Round 10, M-16: what the glider failure mode `overdepth` is. The loader accepts an ordered dive depth up to rating_m, and the vehicle sinks on past the
    order while its pump runs (platform `apogee_overshoot`), so an order near the rating can fail (how near depends on the member's descent speed);
    the verdict is right under the model, and this says which kind of failure it is, with the peak depth measured in the members that failed this way."""
    from .physics import glider
    try:
        rating: float | None = glider.load_platform(v["platform"])["rating_m"]
    except (KeyError, TypeError, ValueError):
        rating = None
    ordered = _dive_depth(v)
    text = ("the depth passed the platform's rating_m" + ("" if rating is None else f" ({rating:g} m)") + f": the ordered dive depth ({ordered:g} m) plus the "
            "apogee overshoot (the glider keeps sinking while the buoyancy pump runs, platform apogee_overshoot) exceeded it")
    if r is not None and "overdepth" in r.get("first", {}):
        hit = np.isfinite(np.asarray(r["first"]["overdepth"], float))
        d = np.asarray(r["depth"], float)[:, hit] if hit.any() else np.empty((0, 0))
        if d.size and np.isfinite(d).any():
            peak = float(np.nanmax(d))
            text += f"; the measured peak depth of the members that failed this way was {peak:.1f} m, {peak - ordered:.1f} m past the order"
    return text + "; this is the vehicle's own overshoot at that order, not a fault of the mission of another kind"


def _hull_collapse(platform: str) -> tuple[dict[str, Any], float | None, str]:
    """(the glider platform, the collapse depth of the pressure hull stage 3 assumes [m] or None when it was not checked, the basis in words): the one place
    the stored converged figure is read, for the hull warning and for the depth of a what-if candidate (round 16, M-3). KeyError, TypeError or ValueError
    when the platform or the assumptions cannot be read."""
    from . import budget
    from .physics import glider
    P = glider.load_platform(platform)
    collapse, basis = glider.hull_collapse_depth_m(P, budget.stage3_assumptions())
    return P, collapse, basis


def hull_depth_note(platform: str, depth_m: float) -> str | None:
    """Round 16, M-3. What to say beside a dive depth the what-if offers (a candidate "dive 25 % shallower"): that it is deeper than the collapse depth of
    the assumed hull ("cannot fly it"), or that the check was not made; None when the depth is within the collapse depth or the platform cannot be read.
    The same rule as `_hull_warning`: the depth the model flies is the lesser of the dive depth and the platform's rating."""
    try:
        P, collapse, basis = _hull_collapse(platform)
        depth = min(float(depth_m), float(P["rating_m"]))
    except (KeyError, TypeError, ValueError):
        return None
    if collapse is None:
        return f"the collapse depth of the assumed pressure hull was not checked against {depth:g} m: {basis}"
    if depth <= collapse:
        return None
    return f"deeper than the collapse depth {collapse:g} m of the pressure hull the model assumes: the glider could not fly {depth:g} m (QUESTIONS_FOR_LAB 4a)"


def _hull_warning(v: dict[str, Any]) -> str | None:
    """Round 15 M-11: the glider's verdict assumes it dives to the ordered depth (the order, or the platform's rating when that is shallower: what the
    model flies), and the pressure hull stage 3 assumes (Al 6061, 8 mm, QUESTIONS_FOR_LAB 4a) collapses shallower than that by the model's own rule
    (`glider.hull_collapse_depth_m`, the stored converged figure, computed on a machine with no CalculiX). The verdict is not changed or capped; the
    warning names both depths. None when the order is within the collapse depth; a sentence saying so when the stored figure is for another hull."""
    from cafe import hangar
    try:
        P, collapse, basis = _hull_collapse(v["platform"])
        ordered = min(_dive_depth(v), float(P["rating_m"]))
    except (KeyError, TypeError, ValueError):
        return None
    if collapse is None:
        return f"The collapse depth of the assumed pressure hull was not checked against the ordered dive depth ({ordered:g} m): {basis}."
    if ordered <= collapse:
        return None
    return (f"The ordered dive depth ({ordered:g} m) is deeper than the collapse depth of the pressure hull the model assumes ({collapse:g} m: {basis}, by "
            f"the Hangar's rule: linear buckling factor with the follower-pressure correction x the knock-down {hangar.KNOCKDOWN:g}, on the converged mesh). "
            f"The verdict above assumes the glider dives to {ordered:g} m and is not capped or changed by this; a hull that collapses at {collapse:g} m "
            f"could not fly it. The hull is an assumption (QUESTIONS_FOR_LAB 4a): the rated depth of the real vehicle is {P['rating_m']:g} m.")


def _hull_fea(st3: dict[str, Any] | None, vid: str, tr: Trace) -> dict[str, Any] | None:
    """The glider's pressure-hull FEA from the sea pressure alone (stage 3, `pipeline_windows._sea_pressure_fea`): the first stage-3 row of `vid` that carries
    one, with its utilisation (the larger of the stress and the knocked-down buckling one) and the two it is the larger of, each a node of
    stage3/windows.json. None when no row has one (a window whose LES pressure loaded the FEA is not this: its row has no `load`)."""
    for i, w in enumerate((st3 or {}).get(vid, [])):
        f = w.get("fea") or {}
        if f.get("run") and f.get("load") == "sea pressure only":
            r3, src = tr.ref("stage3", output="windows.json"), f"stage3/windows.json {vid}[{i}].fea"
            return dict(load=f["load"], depth_m=num(f["depth_m"], "m", r3, src + ".depth_m"),
                        **{k: num(f[k], "-", r3, f"{src}.{k}") for k in ("utilization", "stress_utilization", "buckling_utilization")})
    return None


def _uas_levels_note(v: dict[str, Any]) -> str | None:
    """Round 15 M-13: the flux-profile levels of the mission are heights above the deck, so they are flown at the deck height more above the sea."""
    try:
        levels, deck, _ = _uas_flight(v)
    except (KeyError, TypeError, ValueError):
        return None
    def f(xs: Iterable[float]) -> str:
        return ", ".join(f"{x:g}" for x in xs)
    return (f"The flux-profile levels are heights above the deck ({f(levels)} m on a {deck:g} m deck, platform sortie.deck_height_m), so the legs are flown at "
            f"{f(x + deck for x in levels)} m above the sea; the wind and the radio antenna height are taken there, and the turbulence box at the one height "
            f"of the mean leg, {deck + sum(levels) / len(levels):g} m (limitation L20).")


def _drivers(e: dict[str, Any], res: dict[str, Any] | None, vid: str, ref: dict[str, Any], src: str, overdepth: str | None = None) -> dict[str, Any]:
    """What drives a vehicle's failures: the mode of the first failure (from res.pkl, None without it) and each mode's share of the failed members."""
    k = e["k_fail"]
    shares = {m: num(n / k, "fraction of the failed members", ref, f"{src}.modes / k_fail") for m, n in e["modes"].items()} if k else {}
    r = ((res or {}).get("vehicles") or {}).get(vid)
    n_left = e["modes"].get("left_data", 0)
    t_left = None if r is None or not n_left else np.asarray(r["first"].get("left_data", []), float)
    left = None if not n_left else dict(
        members=num(n_left, "members", ref, f"{src}.modes.left_data"),
        first=None if t_left is None or not np.isfinite(t_left).any()
        else tnum(float(np.nanmin(t_left)), ref, f"stage1b/res.pkl vehicles.{vid}.first.left_data"))
    return dict(first_fail_mode=None if r is None else _first_mode(r), res_available=r is not None, mode_shares=shares, left_data=left,
                mode_notes={m: (UAS_MODE_TEXT if e.get("cls") == "uas" else {}).get(m) or MODE_TEXT[m] for m, n in e["modes"].items() if n and m in MODE_TEXT}
                | ({"overdepth": overdepth} if overdepth and e["modes"].get("overdepth") else {}))          # only a mode that fired is explained (M-4)


def _cases(tr: Trace, vid: str, n: int) -> list[dict[str, Any]]:
    """Stored sensitivity cases of a vehicle (stage1b/sensitivity_cases.json): the verdict's members under another setting of one input when the case has
    the verdict's n (paired), else a separate sample of its own size, to be read next to the verdict. Nothing is computed here; an absent file is an
    empty list."""
    stored = (_jl(tr.run / "stage1b" / SENSITIVITY) or {}).get(vid, [])
    ref = tr.ref("stage1b", output=SENSITIVITY) if stored else {}
    out = []
    for i, c in enumerate(stored):
        src = f"stage1b/{SENSITIVITY} {vid}[{i}]"
        credibility.check_counts(c["k_fail"], c["n"], src)
        out.append(dict(case=c["case"], verdict=c["verdict"], note=c.get("note", ""), paired=c["n"] == n, k_fail=num(c["k_fail"], "members", ref, src),
                        n=num(c["n"], "members", ref, src), p_fail=num(c["k_fail"] / c["n"], "fraction", ref, src + " (k_fail / n)")))
    return out


def _vehicles(s1b: dict[str, Any], s1: dict[str, Any] | None, mission: dict[str, Any], cred: dict[str, Any], tr: Trace, cred_ref: dict[str, Any],
              flip: dict[str, Any] | None = None, res: dict[str, Any] | None = None, st3: dict[str, Any] | None = None) -> dict[str, Any]:
    ref = tr.ref("stage1b", check="lhs_stratified", output="summary.json")
    veh = {v["id"]: v for v in mission["vehicles"]}
    plat = {i: v["platform"] for i, v in veh.items()}
    task = {i: v.get("task", {}) for i, v in veh.items()}
    mref = tr.ref("ingest", label="mission")
    out = {}
    for vid, e in s1b["summary"]["vehicles"].items():
        src = f"stage1b/summary.json summary.vehicles.{vid}"
        before = ((s1 or {}).get("summary") or {}).get("vehicles", {}).get(vid)
        p = plat.get(vid)
        pk = credibility.platform_key(p) if p else ""                                          # the key credibility files its counts under
        out[vid] = dict(cls=e["cls"], platform=p, **_stat(e, ref, src + ".verdict (stats.intervals.verdict)"),
                        dominant_mode=e["dominant"], modes={k: num(n, "members", ref, f"{src}.modes") for k, n in e["modes"].items()},
                        first_fail=tnum(e["first_fail_t"], ref, f"{src}.first_fail_t"), median_fail=tnum(e["median_fail_t"], ref, f"{src}.median_fail_t"),
                        sensitivity=_sens(e, ref, f"{src}.sensitivity (stats.sensitivity, EASI first-order)"), top3=_top3(e, ref, src),
                        fix=_fix(flip, vid, tr), physics=tr.physics(e["cls"]), cases=_cases(tr, vid, e["n"]),
                        **_drivers(e, res, vid, ref, src, _overdepth_note(veh[vid], ((res or {}).get("vehicles") or {}).get(vid))
                                   if e["cls"] == "glider" and "overdepth" in e["modes"] else None),
                        hull_warning=_hull_warning(veh[vid]) if e["cls"] == "glider" else None,
                        hull_fea=_hull_fea(st3, vid, tr) if e["cls"] == "glider" else None,
                        uas_levels_note=_uas_levels_note(veh[vid]) if e["cls"] == "uas" else None,
                        speed_ratio=_speed_ratio(e, ref, src),
                        wind3d=_opt(e.get("wind3d_fraction"), "fraction of the sortie records", ref, src + ".wind3d_fraction"),
                        authority=_authority(e.get("authority"), ref, src + ".authority"),
                        profile=_profile(e.get("profile"), ref, src + ".profile"),
                        scrub=_counts(e.get("scrub"), ref, src + ".scrub", "launches",
                                      ("launches", "scrubbed", "members_partly_scrubbed", "members_all_scrubbed")),
                        energy=_energy(e.get("energy"), ref, src + ".energy"),
                        drift=_drift(task.get(vid, {}), e["cls"], mref, f"mission.yaml vehicles.{vid}.task.heading_to"),
                        usv_modes=_usv_modes(p, e["modes"], tr, task[vid], vid) if e["cls"] == "usv" else None,
                        uas_limits=_uas_limits(p, tr) if e["cls"] == "uas" else None,
                        verdict_stage1=before["verdict"]["verdict"] if before else None,
                        changed_by_refit=bool(before and before["verdict"]["verdict"] != e["verdict"]["verdict"]),
                        assumed_platform_inputs=num(cred["platform_assumed_counts"].get(pk, 0), "inputs", cred_ref, "credibility.json platform_assumed_counts"),
                        assumed_anchor=f"credibility.html#{credibility.plat_anchor(pk)}")
    return out


DRIFT_MODES = "battery, seafloor, overdepth, no flight, left data"


def _drift(task: dict[str, Any], cls: str, ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """A drift glider swims one compass heading for the whole window (GliderSim's `drift` mode): its verdict is about that heading, and only the battery,
    the seafloor, the depth limit, a dive that cannot fly and leaving the data can fail it; nothing in the mission is a criterion for it (round 3 M-1)."""
    if cls != "glider" or task.get("mode") != "drift":
        return None
    return dict(heading_to=num(task.get("heading_to", 0.0), "deg", ref, src), modes=DRIFT_MODES)


def _usv_modes(platform: str | None, modes: dict[str, Any], tr: Trace, task: dict[str, Any] | None = None, vid: str = "") -> dict[str, Any] | None:
    """The two clocks behind a USV's calm-weather failures, from the platform file: `wing_stall_calm` after the apparent wind has been below the trim
    minimum for calm_sustain_s, `becalmed` after becalmed_after_h unable to stem the current: the task's own `becalmed_after_h` when the mission gives one
    (`USVSim` merges the task over the platform's defaults), which is the value the verdict used (round 17, a hand-back of batch B). None for a platform
    without them or a run with neither mode."""
    if not {"wing_stall_calm", "becalmed"} & set(modes):
        return None
    try:
        from .config import load_platform
        pl = load_platform(platform or "")
        v = {k: pl[g][k]["value"] for g, k in (("mission_defaults", "calm_sustain_s"), ("mission_defaults", "becalmed_after_h"), ("params", "trim_min_aws_ms"))}
    except (KeyError, TypeError, ValueError):
        return None
    ref, src = tr.ref("ingest", label="platform"), config.platform_display(platform or "")
    own = (task or {}).get("becalmed_after_h")
    becalmed = (num(v["becalmed_after_h"], "h", ref, src + " becalmed_after_h") if own is None
                else num(own, "h", tr.ref("ingest", label="mission"), f"mission.yaml vehicles.{vid}.task.becalmed_after_h"))
    return dict(trim_min_aws=num(v["trim_min_aws_ms"], "m/s", ref, src + " trim_min_aws_ms"),
                calm_sustain=num(v["calm_sustain_s"] / 60.0, "min", ref, src + " calm_sustain_s"), becalmed_after=becalmed)


def _uas_limits(platform: str | None, tr: Trace) -> dict[str, Any] | None:
    """The limits the UAS attitude statement rests on, from the platform file the vehicle flies (limits.max_tilt_deg and tilt_exceedance_deg), as traced
    nodes; None when the file cannot be read."""
    try:
        from .config import load_platform
        li = load_platform(platform or "")["limits"]
        v = {k: li[k]["value"] for k in ("max_tilt_deg", "tilt_exceedance_deg")}
    except (KeyError, TypeError, ValueError):
        return None
    ref, src = tr.ref("ingest", label="platform"), config.platform_display(platform or "")
    return dict(tilt_clamp=num(v["max_tilt_deg"], "deg", ref, src + " limits.max_tilt_deg"),
                tilt_exceedance=num(v["tilt_exceedance_deg"], "deg", ref, src + " limits.tilt_exceedance_deg"))


def _attitude_note(lim: dict[str, Any] | None) -> str:
    """The UAS statement on attitude exceedance, built from the vehicle's own platform limits: the commanded horizontal force is clamped at the lean-angle
    limit (a statement of the code path, not of the tilt the airframe reaches; PHYSICS, limitation L17), and it draws no conclusion on the verdict."""
    if lim is None:
        return "The UAS platform's tilt clamp and attitude exceedance could not be read, so this report does not say whether attitude exceedance can fire."
    clamp, exc = lim["tilt_clamp"], lim["tilt_exceedance"]
    if clamp["value"] >= exc["value"]:
        return (f"Attitude exceedance can fire in this platform (the tilt clamp, {_n(clamp)}, is not below the {_n(exc)} exceedance), so the UAS verdict "
                "also rests on it.")
    return f"The controller clamps the commanded tilt at {_n(clamp)}, below the {_n(exc)} attitude exceedance."


def _opt(x: Any, unit: str, ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """A node for a value a summary may not carry (None: not applicable to this link kind, or an older summary)."""
    return None if x is None else num(x, unit, ref, src)


def _speed_ratio(e: dict[str, Any], ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """A USV's speed over ground (stage1.path_speed) against the mean wind along its track (median of the per-member ratios) at the anemometer height, which is
    the height of Chiodi et al.'s wind, next to their 0.178 that the speed prior is calibrated to, and at 10 m (`ratio`, secondary); `ratio_anem` is None for a
    summary from before round 9, where the 10 m ratio stands in, labelled. None when the summary has no `speed` block (stage 1 writes it for a USV)."""
    sp = e.get("speed")
    if not sp or sp.get("ratio_median") is None:
        return None
    src += ".speed"
    return dict(ratio=num(sp["ratio_median"], "-", ref, src + ".ratio_median"),
                ratio_anem=_opt(sp.get("ratio_anem_median"), "-", ref, src + ".ratio_anem_median"),
                sog=_opt(sp.get("sog_ms_median"), "m/s", ref, src + ".sog_ms_median"),
                u10=_opt(sp.get("u10_ms_median"), "m/s", ref, src + ".u10_ms_median"),
                chiodi=num(sp.get("calibration_ratio", CHIODI_RATIO), "-", ref, src + ".calibration_ratio"))


def _counts(x: dict[str, Any] | None, ref: dict[str, Any], src: str, unit: str, keys: tuple[str, ...]) -> dict[str, Any] | None:
    """The counts of a summary block as nodes (the scrubbed launches of a UAS), or None for a summary from before the block was written."""
    if not x:
        return None
    return {k: num(x[k], unit if k in ("launches", "scrubbed") else "members", ref, f"{src}.{k}") for k in keys}


def _energy(x: dict[str, Any] | None, ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """A USV's battery margin from the summary (`energy`: the lowest state of charge each member reached, as a fraction of its own pack), or None."""
    if not x:
        return None
    return dict(soc_min_median=num(x["soc_min_median"], "fraction", ref, src + ".soc_min_median"),
                soc_min_p10=num(x["soc_min_p10"], "fraction", ref, src + ".soc_min_p10"),
                soc_min_lowest=num(x["soc_min_lowest"], "fraction", ref, src + ".soc_min_lowest"), n_empty=num(x["n_empty"], "members", ref, src + ".n_empty"))


def _profile(p: dict[str, Any] | None, ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """A UAS's flux-profile progress from the summary (`profile`: median waypoints flown per sortie, the pattern length, the share of the flown sorties that
    reached every waypoint), or None for a summary from before the profile was counted (M-1)."""
    if not p:
        return None
    return dict(wp_done_median=num(p["wp_done_median"], "", ref, src + ".wp_done_median"), n_wp=num(p["n_wp"], "", ref, src + ".n_wp"),
                complete_share=num(p["complete_share"], "fraction", ref, src + ".complete_share"))


def _authority(a: dict[str, Any] | None, ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """A UAS's control-authority diagnostics from the summary (`authority`: seconds the horizontal-force demand was beyond the lean-angle clamp per
    sortie, and the demand / clamp ratio), or None when the summary has none."""
    if not a:
        return None
    return dict(clamp_s_median=num(a["clamp_s_median"], "s", ref, src + ".clamp_s_median"), clamp_s_max=num(a["clamp_s_max"], "s", ref, src + ".clamp_s_max"),
                demand_ratio_median=num(a["demand_ratio_median"], "-", ref, src + ".demand_ratio_median"),
                demand_ratio_max=num(a["demand_ratio_max"], "-", ref, src + ".demand_ratio_max"))


RF_LOW_ANTENNA_M = 0.5                              # the mission schema's own floor for the ship's antenna (mission.json); below it the two-ray model is off
RF_UAS_FALLBACK_M = (18.1, 108.1)                   # a UAS end with no readable levels: the demo's lowest and highest leg, ASSUMED
RF_REFERENCE_M = (0.1, 2.2, 15.0, 108.1)            # an unreadable end: the platform minimum, the USV's whip, the demo's mast and top UAS leg, ASSUMED


def _real(x: Any) -> float:
    """A platform or mission number as a float: an int or a float, not a bool or a string (TypeError: `float(True)` is 1.0 and `float("2.2")` is 2.2, and
    neither is what a file that states a height means)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise TypeError(f"{x!r} is not a number")
    return float(x)


def _uas_flight(v: dict[str, Any]) -> tuple[list[float], float, dict[str, Any]]:
    """(the flux-profile levels [m above the deck] the mission flies, the deck height [m above the sea], the platform's radio group) of a UAS vehicle: the
    mission's `sorties.altitudes_m`, else the platform's `sortie.levels_m`. KeyError, TypeError or ValueError where a platform file cannot be read."""
    from .physics import uas
    P = uas.load_platform(v["platform"])
    levels = [_real(a) for a in (v.get("sorties") or {}).get("altitudes_m", P["sortie"]["levels_m"])]
    return levels, _real(P["sortie"]["deck_height_m"]), P["radio"]


def _gs(hs: Iterable[float], sep: str = ", ") -> str:
    """Heights [m] as the card prints them: `sep` between."""
    return sep.join(f"{h:g}" for h in hs)


def _end_heights(end: str, mission: dict[str, Any], cls: dict[str, str], when: str) -> tuple[list[float], bool, str]:
    """(the antenna heights [m] of one end of an RF link that the band is computed for, whether they were read, how the card names them). A glider's or a
    USV's platform value, the ship's height as stage 1 takes it (`ship_antenna_m`: the mission's `antenna_height_m`, else the UAS platform's
    `radio.ship_antenna_height_m`, else 10 m, which is what the link model used), a UAS at every height it flies a leg at (deck + level + the antenna's height
    above the body, as stage 1 puts the link antenna) and, unless the link is `when: uas_airborne`, on the deck (deck + the antenna's height: stage 1 needs
    the link at every record, and a UAS on the ground has the deck height as its `alt` in the records, stage1.py `alt + deck_height_m`; round 22, M-4).
    Where a height cannot be read (a shore or an unknown id, a
    platform file that cannot be read, a height outside `rfband.valid_height`, a UAS with no levels) the end is the reference heights `RF_UAS_FALLBACK_M` or
    `RF_REFERENCE_M` and the card says so: a card is never silent because an end is not one number (round 21, M-2)."""
    from .physics import glider, uas, usv
    ground: list[float] = []
    try:
        v = next((v for v in mission["vehicles"] if v["id"] == end), None)
        if v is None:
            if end != mission["ship"]["id"]:
                raise KeyError(end)
            uas_v = next((x for x in mission["vehicles"] if cls.get(x["id"]) == "uas"), None)    # as stage1.evaluate_link picks the radio of the fallback
            hs = [ship_antenna_m(mission, uas.load_platform(uas_v["platform"])["radio"] if uas_v and "antenna_height_m" not in mission["ship"] else None)]
        elif cls[end] == "glider":
            hs = [_real(glider.load_platform(v["platform"])["antenna_height_m"])]
        elif cls[end] == "usv":
            hs = [_real(usv.load_platform(v["platform"])["rf_antenna_height_m"])]
        else:
            levels, deck, radio = _uas_flight(v)
            hs = [deck + a + _real(radio["uas_antenna_height_above_body_m"]) for a in levels]
            ground = [] if when == "uas_airborne" else [deck + _real(radio["uas_antenna_height_above_body_m"])]
    except (KeyError, TypeError, ValueError, ArithmeticError, OSError):          # a platform file that is gone or damaged, a number too large for a float
        hs = []
    if hs and all(rfband.valid_height(h) for h in hs + ground):
        flown = sorted(set(hs))
        if cls.get(end) != "uas":
            return flown, True, f"{flown[0]:g} m"
        return sorted({*flown, *ground}), True, (f"on the deck at {ground[0]:g} m, " if ground else "") + f"flown at {_gs(flown)} m"
    uas_end = cls.get(end) == "uas"
    fallback = RF_UAS_FALLBACK_M if uas_end else RF_REFERENCE_M      # one sentence for every cause: unreadable, or outside the band's heights (round 22)
    return list(fallback), False, (f"no usable height (unreadable, or outside {rfband.MIN_HEIGHT_M:g} to {rfband.MAX_HEIGHT_M:g} m): "
                                   f"{_gs(fallback, ' and ' if uas_end else ', ')} m assumed")


def _rf_hz(lk: dict[str, Any]) -> float:
    """The centre frequency [Hz] of the radio a link names (`radios.yaml`; the RFD900x of `comms.rf_margin` when the link names none)."""
    try:
        return float(comms._radio(lk.get("radio", "rfd900x"))["center_mhz"]) * 1e6
    except (KeyError, TypeError, ValueError, ArithmeticError) as e:
        raise ConfigError(f"link {lk.get('id')!r}: radio {lk.get('radio')!r} is not in platforms/radios.yaml with a numeric center_mhz: {e!r}") from e


def _pair(p: tuple[float, ...]) -> str:
    """A pair of heights [m] as the card names it."""
    return f"{p[0]:g} m with {p[1]:g} m"


def _low_antenna_note(lk: dict[str, Any], mission: dict[str, Any]) -> str | None:
    """The sentence of an RF link card that says how far the two-ray model's -1 ground reflection is from a Fresnel two-ray for THIS link's antennas (rounds
    17 to 21: DECISIONS 925, 926, 991, 1000, 1001; docs/PHYSICS.md 12.1; CREDIBILITY L23). The model's error is a continuous function of the pair of heights
    with no height at which it starts or stops, and its direction depends on the pair, so the band is computed (`rfband.pair_band`: the model minus a flat-earth
    Fresnel two-ray at Hs 0, 300 m to the pair's radio horizon or 12 km, 400 points, at the link's own radio frequency) for every RF link, for any heights: one
    pair for two ends that are one height each, one per leg (and the deck) for a UAS end (`_end_heights`), reference heights said as such for an end that
    cannot be read.
    Rounds 17 to 20 read a table of ten measured rows and the card went silent at its edge four times (0.5, 0.55, 2.2 m, every UAS link above that). The
    sentence prints each pair's median and how many of the 400 sampled ranges overstate and how many understate the loss by more than 3 dB
    (`credibility.band_figures`), and says that these are figures of the 400 sampled ranges (`credibility.SAMPLING_NOTE`; round 23, M-2: it no longer says
    anything of the worst case or of a finer sampling, which is false for the pairs without a null); no extreme is printed, nor called a limit (round 22,
    M-1). A UAS end is at the heights stage 1 gives it for the link's `when` (round 22, M-4: on the deck as well, unless `uas_airborne`). The start says
    which ends are low ("Both ends ... 0.5 m or lower", "An end ... below 0.5 m", "An end ... of 0.5 m" are pinned by tests) and names every end with its
    heights. None only for a link that is not an RF one."""
    if lk["kind"] != "rf":
        return None
    cls = _classes(mission)
    ends = [(end, *_end_heights(end, mission, cls, lk["when"])) for end in (lk["a"], lk["b"])]
    f_hz = _rf_hz(lk)

    def named(keep: Callable[[list[float], bool], bool]) -> str:
        return ", ".join(f"{end} ({text})" for end, hs, read, text in ends if keep(hs, read))

    def low(hs: list[float], read: bool) -> bool:
        return read and min(hs) < RF_LOW_ANTENNA_M

    def at_floor(hs: list[float], read: bool) -> bool:
        return read and RF_LOW_ANTENNA_M in hs
    if all(read and max(hs) <= RF_LOW_ANTENNA_M for _, hs, read, _ in ends):
        start = f"Both ends of this RF link have an antenna of {RF_LOW_ANTENNA_M:g} m or lower: {named(lambda hs, read: True)}."
    elif any(low(hs, read) for _, hs, read, _ in ends):
        start = f"An end of this RF link has an antenna below {RF_LOW_ANTENNA_M:g} m: {named(low)}."
    elif any(at_floor(hs, read) for _, hs, read, _ in ends):
        start = f"An end of this RF link has an antenna of {RF_LOW_ANTENNA_M:g} m: {named(at_floor)}."
    else:
        start = f"The antennas of this RF link: {named(lambda hs, read: True)}."
    unnamed = [f"{end} ({text})" for end, hs, read, text in ends if f"{end} ({text})" not in start and (not read or cls.get(end) == "uas")]
    if unnamed:                                                       # an end that is no one height, or no height at all, is named whatever the start says
        start += f" The other end: {', '.join(unnamed)}."
    bands = [(p, rfband.pair_band(p[0], p[1], f_hz)) for p in sorted({tuple(sorted(p)) for p in itertools.product(ends[0][1], ends[1][1])})]
    head = (f"{start} The two-ray model takes the ground reflection as -1; against a Fresnel two-ray at Hs 0 (a calm sea) at {f_hz / 1e6:g} MHz, over "
            f"{rfband.N_POINTS} evenly spaced ranges from {rfband.D_MIN_M:g} m to the pair's radio horizon or {rfband.D_MAX_M / 1e3:g} km, the model's loss "
            "minus the Fresnel loss is described by its median and by how many of the sampled ranges are more than "
            f"{rfband.OFF_DB:g} dB off")
    legs = ("a UAS is taken at each height it flies a leg at; the climbs between the legs pass other heights, which are not computed; "
            if any(cls.get(end) == "uas" for end, *_ in ends) else "")
    tail = f"{legs}nearer than 300 m this is not stated (CREDIBILITY, limitation L23)."

    def figures(b: tuple[float, float, float, float, int, int]) -> str:
        return credibility.band_figures(b[1], b[4], b[5])
    if len(bands) == 1:
        p, b = bands[0]
        return f"{head}, for this pair of heights ({_pair(p)}): {figures(b)}. {credibility.SAMPLING_NOTE}; {tail}"
    each = "; ".join(f"{_pair(p)} {figures(b)}" for p, b in bands)
    return f"{head}, by pair of heights: {each}. {credibility.SAMPLING_NOTE}; {tail}"


def _links(s1b: dict[str, Any], tr: Trace, mission: dict[str, Any]) -> dict[str, Any]:
    ref = tr.ref("stage1b", check="lhs_stratified", output="summary.json")
    need = {lk["id"]: lk["required_fraction"] for lk in mission["links"]}
    lk_by_id = {lk["id"]: lk for lk in mission["links"]}
    out = {}
    for lid, e in s1b["summary"]["links"].items():
        src = f"stage1b/summary.json summary.links.{lid}"
        out[lid] = dict(**_stat(e, ref, src + ".verdict (stats.intervals.verdict)"), method=e["method"], sensitivity=_sens(e, ref, src + ".sensitivity"),
                        top3=_top3(e, ref, src), physics=tr.physics("link"),
                        frac_median=num(e["frac_median"], "fraction", ref, src), frac_p10=num(e["frac_p10"], "fraction", ref, src),
                        margin_db_median=None if e["margin_db_median"] is None else num(e["margin_db_median"], "dB", ref, src),
                        margin_kind=e.get("margin_kind"), low_antenna=_low_antenna_note(lk_by_id[lid], mission),
                        frac_beyond_horizon=_opt(e.get("frac_beyond_horizon"), "fraction of the needed samples", ref, src),
                        frac_out_of_range=_opt(e.get("frac_out_of_range"), "fraction of the needed samples", ref, src),
                        granularity=_granularity(e, need.get(lid), ref, src))
        if (spread := _opt(e.get("bellhop_spread_db_median"), "dB", ref, src + ".bellhop_spread_db_median")) is not None:     # a key only where Bellhop ran
            out[lid]["bellhop_spread_db_median"] = spread
    return out


def _contribution(rep: dict[str, Any], mission: dict[str, Any], st3: dict[str, Any] | None) -> dict[str, Any]:
    """Which of CFD, FEA and the emulator contributed, per vehicle and per link. CFD: the refit used the vehicle (a link: one of its ends). FEA: a
    stage-3 row of the vehicle ran it (`fea.run`). Emulator: it answered one of the vehicle's fix candidates (a trained emulator that answered none is no)."""
    refit = rep["stage3"]["refit"]
    rows: dict[str, Any] = {}
    for vid, v in rep["vehicles"].items():
        rows[vid] = dict(kind="vehicle", cfd=bool(refit.get(vid, {}).get("used")),
                         fea=any((w.get("fea") or {}).get("run") is True for w in (st3 or {}).get(vid, [])),
                         emulator=any(t.get("method") == "EMULATED" for t in (v["fix"].get("tried") or [])))
    for lk in mission["links"]:
        rows[lk["id"]] = dict(kind="link", cfd=any(rows.get(x, {}).get("cfd") is True for x in (lk["a"], lk["b"])), fea=False, emulator=False)
    bare = any(v["cls"] == "usv" and rows[vid]["cfd"] and refit.get(vid, {}).get("part") == "hull_rans" for vid, v in rep["vehicles"].items())
    statements = ([CONTRIB_ELLIPSOID] if any(r["cfd"] for r in rows.values()) else []) + (
        [CONTRIB_USV] if bare else []) + (
        [CONTRIB_UAS] if any(v["cls"] == "uas" and not rows[vid]["cfd"] for vid, v in rep["vehicles"].items()) else [])
    return dict(rows=rows, statements=statements)


CONTRIB_ELLIPSOID = "The CFD geometry is a set of ellipsoids from a few yaml dimensions, not CAD."
CONTRIB_USV = ("The USV's CFD is its bare hull as an ellipsoid with no keel, no waves, no leeway and no heel: it scales the hull's viscous term at one "
               "window's speed, and the rest of its drag stays the model's.")
CONTRIB_UAS = "The UAS is out: its window is the frame without rotors."
CONTRIB_CAPTION = ("What a yes means. CFD: the refit in stage 1b used the vehicle's CFD (a link: that of one of its ends). FEA: a hull FEA ran; it does "
                   "not change the verdict. Emulator: it answered a fix candidate.")         # final review F-1: the table had no caption


def _contribution_html(c: dict[str, Any]) -> str:
    rows = "".join(f"<tr><td>{html.escape(i)}" + "".join(f"<td>{'yes' if r[k] else 'no'}" for k in ("cfd", "fea", "emulator")) + "</tr>"
                   for i, r in c["rows"].items())
    return (f"<p>{html.escape(CONTRIB_CAPTION)}</p><div class=scroll><table><tr><th>Vehicle or link<th>CFD<th>FEA<th>Emulator</tr>{rows}</table></div>"
            + "".join(f"<p class=muted>{html.escape(x)}</p>" for x in c["statements"]))


def _granularity(e: dict[str, Any], required: float | None, ref: dict[str, Any], src: str) -> dict[str, Any] | None:
    """How many required samples decide a member's link (stage 1's `need_count_median`), and whether one missed sample is within what the mission allows
    (`granularity_ok`: 1 / need_count <= 1 - required_fraction). None for a summary without them (older runs). A link that is not ok is "undecided:
    granularity": its pass fraction cannot tell 0.95 from 1 (round 3 M-5)."""
    if e.get("need_count_median") is None:
        return None
    n = e["need_count_median"]
    never, n_members, n_needed = e.get("n_never_required"), e.get("n"), e.get("n_needed")        # round 19, M-1: members in which no moment needed the link
    needed = None
    if never is not None and n_members is not None:
        needed = (num(n_needed, "members", ref, src + ".n_needed") if n_needed is not None
                  else num(n_members - never, "members", ref, src + ".n (less n_never_required)"))
    # round 21, M-1: stage 1 writes `n_needed` (the members its link statistics are taken over: the pass fraction, the sensitivity); an older summary has none
    # and the count is derived as before. `on_needed` is a key only for a link that stage 1 ranked over some of its members (0 < n_needed < n): the card says
    # which members its statistics are of there, and nowhere else (the report.json of a link that every member needed has no new leaf)
    return dict(need_count=num(n, "samples", ref, src + ".need_count_median"), ok=bool(e.get("granularity_ok", True)),
                one_sample=num(1.0 / n, "fraction", ref, src + ".need_count_median (1 / need_count)") if n else None,
                allowed_miss=None if required is None else num(1.0 - required, "fraction", ref, "mission.yaml links.required_fraction (1 - required_fraction)"),
                never_required=num(never, "members", ref, src + ".n_never_required") if needed is not None else None,
                members=num(n_members, "members", ref, src + ".n") if needed is not None else None,
                needed=needed, **({"on_needed": True} if needed is not None and n_needed is not None and 0 < needed["value"] < n_members else {}))


def _load_res(run: pathlib.Path, tr: Trace) -> tuple[dict[str, Any] | None, str]:
    """res.pkl of stage 1b, unpickled only if its hash matches the ledger's record of it."""
    p = run / "stage1b" / "res.pkl"
    L = tr.led["stage1b"]
    rec = next((o["sha256"] for o in (L or {}).get("outputs", []) if o["path"].endswith("/res.pkl")), None)
    if not p.is_file():
        return None, NOT_PRESENT.format("stage1b/res.pkl")
    if rec is None or sha256(p) != rec:
        return None, "stage1b/res.pkl does not match the sha-256 in the stage1b ledger, so it was not loaded"
    # hash-verified against the ledger just above: the file is this pipeline's own checkpoint, never foreign data
    return pickle.loads(p.read_bytes()), ""


def _failed(r: dict[str, Any]) -> np.ndarray:
    return np.logical_or.reduce([np.asarray(v, bool) for v in r["fail"].values()]) if r["fail"] else np.zeros(r["lon"].shape[1], bool)


def _unwrap(lon: np.ndarray, c: float) -> np.ndarray:
    return np.mod(np.asarray(lon, float) - c + 180.0, 360.0) - 180.0 + c


def _pts(lon: np.ndarray, lat: np.ndarray, n: int = 120) -> list[Any]:
    """[lon, lat] pairs without NaN, at most n of them, longitudes in [-180, 180)."""
    ok = np.isfinite(lon) & np.isfinite(lat)
    lon, lat = lon[ok], lat[ok]
    i: Any = np.unique(np.linspace(0, max(len(lon) - 1, 0), min(len(lon), n)).astype(int)) if len(lon) else []
    return [[float(np.mod(lon[j] + 180.0, 360.0) - 180.0), float(lat[j])] for j in i]


def _median_track(r: dict[str, Any], c: float) -> tuple[np.ndarray, np.ndarray]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.nanmedian(_unwrap(r["lon"], c), 1), np.nanmedian(np.asarray(r["lat"], float), 1)


def _map(mission: dict[str, Any], res: dict[str, Any] | None, why: str, wins: dict[str, Any] | None, tr: Trace, cfg: dict[str, Any]) -> dict[str, Any]:
    if res is None:
        return dict(available=False, reason=why)
    b = mission["box"]
    lo, hi = b["lon_min"], b["lon_max"]
    c = lo + ((hi - lo) % 360.0) / 2
    ref = tr.ref("stage1b", output="res.pkl")
    box = vals([lo, hi, b["lat_min"], b["lat_max"]], "deg", cfg, "mission.yaml box (lon_min, lon_max, lat_min, lat_max)")
    out: dict[str, Any] = dict(available=True, box=box, ship=None, vehicles={}, windows={}, windows_missing=NO_WINDOWS if wins is None else None)
    if "ship" in mission:
        out["ship"] = vals([mission["ship"]["lon"], mission["ship"]["lat"]], "deg", cfg, "mission.yaml ship (lon, lat)")
    deploy = {v["id"]: v["deploy"] for v in mission["vehicles"] if "deploy" in v}
    for vid, r in res["vehicles"].items():
        src = f"stage1b/res.pkl vehicles.{vid}.lon/lat"
        lon, lat = _median_track(r, c)
        f = _failed(r)
        pick = list(np.flatnonzero(f)[:2]) + list(np.flatnonzero(~f)[:2])
        unc = dict(kind="ensemble spread", members=int(f.size))
        out["vehicles"][vid] = dict(
            cls=r["class"], deploy=vals([deploy[vid]["lon"], deploy[vid]["lat"]], "deg", cfg, "mission.yaml deploy (lon, lat)") if vid in deploy else None,
            median=vals(_pts(lon, lat), "deg", ref, src + " (median over members, [lon, lat])", unc),
            members=[dict(label=f"member {m}" + (" (failed)" if f[m] else ""), failed=bool(f[m]),
                          track=vals(_pts(_unwrap(r["lon"][:, m], c), np.asarray(r["lat"][:, m], float)), "deg", ref, src + f"[:, {m}]", None)) for m in pick])
    wref = tr.ref("windows", output="windows.json")
    for vid, ws in (wins or {}).items():
        out["windows"][vid] = [dict(label=f"W{i + 1}", t=tnum(w["t"], wref, f"windows/windows.json {vid}[{i}].t"),
                                    position=vals([w["lon"], w["lat"]], "deg", wref, f"windows/windows.json {vid}[{i}].lon/lat")) for i, w in enumerate(ws)]
    return out


def path_speed(r: dict[str, Any]) -> float | None:
    """The median over members of a vehicle's speed over ground in the Stage-1 result, by `stage1.path_speed` (the one definition: the sum of the
    displacements between the stored records over the time they span, which the summary's speed block and the calibration also use); None when no
    member moved."""
    v = _member_speeds(r["lon"], r["lat"], r["t"])
    v = v[np.isfinite(v) & (v > 0)]
    return float(np.median(v)) if v.size else None


def _dive_depth(v: dict[str, Any]) -> float:
    """The depth a glider's task dives to (m): the task's dive_depth_m, else the platform's default, else 500 (as stage 1 reads it)."""
    d = (v.get("task") or {}).get("dive_depth_m")
    if d is None:
        try:
            from .config import load_platform
            d = load_platform(v["platform"])["mission_defaults"]["dive_depth_m"]["value"]
        except (KeyError, TypeError, ValueError):
            d = 500.0
    return max(float(d), 5.0)


def _reach(mission: dict[str, Any], env: Any, tr: Trace, res: dict[str, Any] | None = None, s1b: dict[str, Any] | None = None) -> dict[str, Any]:
    """Where each drifting vehicle can get to within reach.horizon_h of its deploy, in the environment's currents at the deploy time: the fastest
    route over a 41 x 41 grid (cafe.reach: Zermelo speed made good, Dijkstra over 16 neighbours; land and water outside the ingested data blocked), drawn as the
    farthest reachable cell in each of 24 bearings. A UAS is not drawn: it flies sorties from the ship. The router adds the current to a speed through the
    water: a USV is swum at the Stage-1 median speed through the water (`speed.stw_ms_median` of the summary; a summary without it falls back to the speed over
    ground of the tracks, labelled so), a glider at the assumed speed, in the mean current from 5 m to the depth its task dives to."""
    from cafe import reach as legacy
    from .config import assumptions
    if env is None:
        return dict(available=False, reason="The report was not given an Environment, so there are no currents to route through.", vehicles={})
    a = assumptions()
    ref = tr.ref("ingest", check="ocean_source", label="report (reach map routed through the environment's currents at the deploy time)")
    hours, allow, cls = a["reach.horizon_h"]["value"], a["reach.fluid_allowance_ms"]["value"], _classes(mission)
    out: dict[str, Any] = {}
    for v in mission["vehicles"]:
        vid = v["id"]
        if cls[vid] == "uas":
            out[vid] = dict(available=False, reason="A UAS flies its sorties from the ship; how far it gets is a battery and wind question "
                                                    "(physics.uas), not a drift route.")
            continue
        speed, how, kind = a[f"reach.speed_ms.{cls[vid]}"]["value"], f"assumed, config/assumptions.yaml reach.speed_ms.{cls[vid]}", "through the water"
        sref, stw = ref, ((((s1b or {}).get("summary") or {}).get("vehicles") or {}).get(vid) or {}).get("speed", {}).get("stw_ms_median")
        run_speed = path_speed(res["vehicles"][vid]) if cls[vid] == "usv" and stw is None and res is not None and vid in res["vehicles"] else None
        if cls[vid] == "usv" and stw is not None:
            speed, how = stw, ("median over members of the mean speed through the water of the Stage-1 tracks; the current is added by the router")
            sref = tr.ref("stage1b", check="lhs_stratified", output="summary.json", label="report (reach map speed from the stage1b summary)")
        elif run_speed is not None:
            speed, how, kind = run_speed, ("median mean path speed over ground of the Stage-1 ensemble, which already includes the drift in the currents "
                                           "(this run's summary has no speed through the water, so the router adds the current a second time)"), "over ground"
            sref = tr.ref("stage1b", output="res.pkl", label="report (reach map speed from the stage1b tracks)")
        src = f"cafe.reach._dijkstra over env.current at the deploy time; speed: {how}"
        try:
            out[vid] = _reach_one(legacy, env, v, cls[vid], speed, hours, allow, ref, src, how, sref, kind, _dive_depth(v))
        except Exception as ex:                                           # noqa: BLE001  any failure of the environment is reported, not hidden
            out[vid] = dict(available=False, reason=f"{type(ex).__name__}: {ex}")
    return dict(available=True, vehicles=out, horizon=num(hours, "h", ref, "config/assumptions.yaml reach.horizon_h"))


def _reach_one(legacy: Any, env: Any, v: dict[str, Any], cls: str, speed: float, hours: float, allow: float, ref: dict[str, Any], src: str, how: str,
               sref: dict[str, Any], kind: str = "through the water", dive_m: float = 100.0, n: int = 41, nb: int = 24) -> dict[str, Any]:
    d = v["deploy"]
    R = (speed + allow) * hours * 3600.0
    xs = np.linspace(-R, R, n)
    NN, EE = np.meshgrid(xs, xs, indexing="ij")
    lat = d["lat"] + np.degrees(NN.ravel() / 6.371e6)
    lon = ((d["lon"] + np.degrees(EE.ravel() / (6.371e6 * math.cos(math.radians(d["lat"])))) + 180.0) % 360.0) - 180.0
    t = np.full(lat.size, utc_s(d["time"]))
    ins = np.asarray(env.inside(lon, lat, t), bool) if hasattr(env, "inside") else np.ones(lat.size, bool)    # outside the ingested data: unknown water
    zs = np.linspace(-5.0, -dive_m, 6) if cls == "glider" else [0.0]                # a glider feels the current over the band it dives through
    band = f"mean current from 5 m to {dive_m:g} m" if cls == "glider" else "current at the surface"
    cur = np.full((lat.size, 2), np.nan)
    cur[ins] = np.mean([np.asarray(env.current(lon[ins], lat[ins], z, t[ins]).value, float) for z in zs], 0)
    flow = cur[:, ::-1].reshape(n, n, 2)                                              # (east, north) -> (north, east)
    land = np.zeros(lat.size, bool)
    land[ins] = np.asarray(env.depth(lon[ins], lat[ins]).value, float) <= 0.0
    land = land.reshape(n, n)
    h, c0 = xs[1] - xs[0], n // 2
    if land[c0, c0] or not np.isfinite(flow[c0, c0]).all():
        raise ValueError("the deploy point is on land or has no current data")
    tt = legacy._dijkstra(np.nan_to_num(flow, nan=1e3), land | ~np.isfinite(flow).all(2), speed, h, hours * 3600.0)
    ok = tt <= hours * 3600.0
    ang = np.degrees(np.arctan2(EE, NN)) % 360.0
    rad = np.hypot(NN, EE)
    # The sector comes from the bearing rounded to 1e-9 degree BEFORE the % 360 (rounded after, 359.99999999999 gives 360.0 and sector 24, which is no
    # sector at all): a cell on a diagonal has a bearing that is a multiple of 15 degrees, and `ang // 15` flipped on the last bit of arctan2 (P-3).
    # `th`, the bearing a vertex is drawn at, keeps ang.
    sec = (np.round(np.degrees(np.arctan2(EE, NN)), 9) % 360.0) // (360.0 / nb)
    far, th = np.zeros(nb), np.zeros(nb)
    for k in range(nb):                                                              # the farthest reachable cell of each 15-degree sector, at its own bearing
        m = ok & (sec == k)
        if m.any():
            i = np.argmax(np.where(m, rad, -1.0))
            far[k], th[k] = rad.ravel()[i], np.radians(ang.ravel()[i])
    pl = [[float(((d["lon"] + math.degrees(r * math.sin(a) / (6.371e6 * math.cos(math.radians(d["lat"])))) + 180.0) % 360.0) - 180.0),
           float(d["lat"] + math.degrees(r * math.cos(a) / 6.371e6))] for r, a in zip(far, th, strict=True)]
    return dict(available=True, polygon=vals(pl, "deg", ref, src + " (farthest reachable cell per bearing, [lon, lat])"),
                max_range_km=num(far.max() / 1e3, "km", ref, src), speed=num(speed, "m/s", sref, how), speed_from=how, speed_kind=kind, current_band=band,
                flow_max=num(float(np.nanmax(np.hypot(flow[..., 0], flow[..., 1]))), "m/s", ref, src + " (largest current on the grid)"),
                deploy=vals([d["lon"], d["lat"]], "deg", ref, "mission.yaml deploy (lon, lat)"))


def utc_s(s: str) -> float:
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()


def _env(mission: dict[str, Any], env: Any, res: dict[str, Any] | None, wins: dict[str, Any] | None, summ: dict[str, Any], tr: Trace) -> dict[str, Any]:
    cls = {v: e["cls"] for v, e in summ["summary"]["vehicles"].items()}
    wref = tr.ref("windows", output="windows.json")
    forcing = {}
    for vid, ws in (wins or {}).items():
        name, unit = FORCING[cls[vid]]
        src = f"windows/windows.json {vid}"
        rs = ((res or {}).get("vehicles") or {}).get(vid, {}).get("surfaced") if cls[vid] == "glider" else None       # round 16, M-8: share of time seen
        fa = sorted(ws[0].get("failed_at", [])) if ws else []          # `s_windows` writes one list per vehicle into each of its windows
        forcing[vid] = dict(quantity=name, windows=[
            dict(t=tnum(w["t"], wref, f"{src}[{i}].t"),
                 forcing=num(w["stress"], unit, wref, f"{src}[{i}].stress (queried by the windows stage)", basis=w["basis"]))
            for i, w in enumerate(ws)],
            failed=None if not fa else dict(n=num(len(fa), "members", wref, f"{src}[0].failed_at (count)"),         # final review H-4: the count and the
                                            first=tnum(fa[0], wref, f"{src}[0].failed_at (first)"),                # ends, once per vehicle, not each instant per window
                                            last=tnum(fa[-1], wref, f"{src}[0].failed_at (last)")),
            surfaced=None if rs is None else num(float(np.mean(np.asarray(rs, float))), "fraction", tr.ref("stage1b", output="res.pkl"),
                                                 f"stage1b/res.pkl vehicles.{vid}.surfaced (mean over records and members)"))
    out: dict[str, Any] = dict(forcing_at_windows=forcing if wins else {}, forcing_missing=NO_WINDOWS if wins is None else None, vehicles={})
    if env is None or res is None:
        no_env = ("The report was not given an Environment and res.pkl holds positions and flags only, so wind, Hs and current along the tracks "
                  "cannot be queried here; this section shows only the forcing the windows stage recorded at the worst moments.")
        out.update(available=False, how=no_env if env is None else "res.pkl is not available, so there is no track to query the environment along.")
        return out
    b = mission["box"]
    c = b["lon_min"] + ((b["lon_max"] - b["lon_min"]) % 360.0) / 2
    ref = tr.ref("stage1b", output="res.pkl", label="report (environment queried along stage1b track)")
    for vid, r in res["vehicles"].items():
        lon, lat = _median_track(r, c)
        ok = np.isfinite(lon) & np.isfinite(lat)
        n_ok = int(ok.sum())
        i = np.flatnonzero(ok)[np.unique(np.linspace(0, max(n_ok - 1, 0), min(n_ok, 24)).astype(int))]
        t, lo, la = np.asarray(r["t"], float)[i], lon[i], lat[i]
        m_all = lo.size
        try:
            ins = np.asarray(env.inside(lo, la, t), bool) if hasattr(env, "inside") else np.ones(m_all, bool)       # round 7, M-11
            t, lo, la = t[ins], lo[ins], la[ins]
            dropped = (f"{m_all - lo.size} of {m_all} track points are outside the downloaded data (more than half of the members left it): not shown"
                       if lo.size < m_all else None)
            if m_all and not lo.size:
                out["vehicles"][vid] = dict(available=False, reason=dropped)
                continue
            w, h, cur = env.wind(lo, la, 10.0, t), env.waves(lo, la, t)["Hs"], env.current(lo, la, 0.0, t)
        except Exception as ex:                                           # noqa: BLE001  a failure of the environment never fails the report (as in _reach)
            out["vehicles"][vid] = dict(available=False, reason=f"{type(ex).__name__}: {ex}")
            continue

        def speed(a: Any) -> NDArray[np.float64]:
            return np.asarray(np.hypot(*np.moveaxis(np.asarray(a.value, np.float64), -1, 0)), np.float64)

        def q(a: Any, v: np.ndarray, unit: str, what: str) -> dict[str, Any]:
            return vals(v, unit, ref, f"{a.source} ({what} at the stage1b median track)", None if a.uncertainty is None else float(np.mean(a.uncertainty)))
        out["vehicles"][vid] = dict(available=True, dropped=dropped, t=vals(t, "s since 1970-01-01T00:00:00Z", ref, "stage1b/res.pkl vehicles.t"),
                                    wind10=q(w, speed(w), "m/s", "10 m wind speed"), hs=q(h, np.asarray(h.value, float), "m", "Hs"),
                                    current=q(cur, speed(cur), "m/s", "surface current speed"))
    out.update(available=True, how=f"Queried from the Environment passed to report.write ({type(env).__name__}) at up to 24 points of each "
                                   "vehicle's stage1b median track: wind at 10 m, Hs from waves(), current at z = 0.")
    return out


def _stage3(plan: dict[str, Any], wins: dict[str, Any] | None, st3: dict[str, Any] | None, refit: dict[str, Any] | None, tr: Trace,
            pref: dict[str, Any]) -> dict[str, Any]:
    les = plan["les"]
    out: dict[str, Any] = dict(label=les["label"], cpu_fallback=bool(les["cpu_fallback"]), backend=les["backend"], rate_source=les["rate_source"],
                               rate=num(les["rate"], "cell-updates/s", pref, "plan.json les.rate"), reach=_les_reach(plan), vehicles={}, refit={})
    if st3 is None:
        return dict(out, available=False, reason=NOT_PRESENT.format("stage3/windows.json"))
    r3, rr, wref = tr.ref("stage3", output="windows.json"), tr.ref("refit", output="refit.json"), tr.ref("windows", output="windows.json")
    for vid, ws in st3.items():
        rv = (refit or {}).get(vid)
        rows = []
        for i, w in enumerate(ws):
            src = f"stage3/windows.json {vid}[{i}]"
            cut = bool(w.get("cut"))                                      # a window cut at the time limit: its numbers depend on the clock, so none is read
            div = cut and bool((w.get("resolution") or {}).get("diverged"))      # ... or one that diverged in its last chunk (the same withholding)
            failed = [c["name"] for c in w.get("checks", []) if not c["ok"]]
            reasons = [str(x) for x in w.get("reasons", [])]
            # only a row of the part that set the multiplier
            used = bool(rv and rv.get("used") and w.get("ok") and w.get("part", rv.get("part")) == rv.get("part"))
            if used:
                why = None
            elif not w.get("ok"):
                parts = ["failed self-checks: " + ", ".join(failed)] if failed else []
                why = "; ".join(parts + reasons + ([w["error"]] if w.get("error") and w["error"] not in reasons else [])
                                or ([DIVERGED_REASON if div else "cut at the time limit"] if cut else [])) or "no check or error recorded"
            elif rv is not None:
                why = ((rv.get(f"{w.get('part')}_not_used") or {}).get("reason") or rv.get("reason") or "the refit did not use this vehicle")
            else:
                why = NOT_PRESENT.format("refit/refit.json") if refit is None else "no refit entry for this vehicle"
            at = (wins or {}).get(vid, [])
            wi = next((j for j, a in enumerate(at) if all(a.get(x) == w.get(x) for x in ("t", "lon", "lat"))), None)   # the row's window, not its index
            label = f"row {i + 1}" if wi is None else f"W{wi + 1}" + (f" {w['part']}" if w.get("part") else "")        # a window has several rows (parts)
            t_why = (NO_WINDOWS if wins is None else None if wi is not None
                     else f"windows/windows.json has {len(at)} window(s) for {vid}, none at the time and place of this row")
            rows.append(dict(
                label=label, ok=bool(w.get("ok")), error=w.get("error"), used_in_refit=used, not_used_because=why, cut=cut, reasons=reasons,
                cut_statement=(DIVERGED_STATEMENT if div else CUT_STATEMENT) if cut else None, diverged=div,
                cells_per_delta=None if cut or not (w.get("resolution") or {}).get("cells_per_delta") else
                num(w["resolution"]["cells_per_delta"], "cells per boundary-layer thickness", r3, src + ".resolution.cells_per_delta"),
                nu_raised=(w.get("resolution") or {}).get("nu_floored"),
                t=None if wi is None else tnum(at[wi]["t"], wref, f"windows/windows.json {vid}[{wi}].t"), t_missing=t_why,
                checks=[] if cut else [dict(name=c["name"], ok=bool(c["ok"]), value=num(c["value"], "", r3, src + ".checks"),
                                            limit=num(c["limit"], "", r3, src + ".checks"), note=c.get("note", "")) for c in w.get("checks", [])],
                coefficients={} if cut else {k: num(w[k], "-", r3, f"{src}.{k}") for k in ("cd", "cd_spread", "cd_hangar", "cl") if w.get(k) is not None}))
        out["vehicles"][vid] = rows
        if rv is not None:
            drag = rv.get("drag", {})
            keys = ("mean", "sigma", "change_vs_hangar")
            out["refit"][vid] = dict(used=bool(rv["used"]), part=rv.get("part"), reason=rv.get("reason"), failed_checks=list(rv.get("failed_checks", [])),
                                     drag={k: num(drag[k], "-", rr, f"refit/refit.json {vid}.drag.{k}") for k in keys if k in drag})
    return dict(out, available=True)


CUT_STATEMENT = "window cut at the time limit: its coefficients are withheld"
DIVERGED_REASON = "diverged (the flow went non-finite or past Mach 1)"
DIVERGED_STATEMENT = f"window {DIVERGED_REASON} before its planned steps were done: its coefficients are withheld"


def _les_reach(plan: dict[str, Any]) -> dict[str, Any]:
    """What the planner says about each LES window (plan.json stage3.les: `reachable` = its physical lattice viscosity is within the cell-updates
    its slice affords, `runs`, `skip_reason`) and its note ("no LES coefficients exist on this machine ..."). Only booleans and strings are read,
    so no number escapes the traced nodes."""
    les = (plan.get("stage3") or {}).get("les") or {}
    return dict(note=les.get("note"), windows=[dict(window=k, reachable=bool(w["reachable"]), runs=bool(w["runs"]), reason=w.get("skip_reason"))
                                               for k, w in sorted((les.get("windows") or {}).items())])


def _fresh(e: dict[str, Any], ref: dict[str, Any], s: str) -> dict[str, Any] | None:
    """The hold-out's fresh-draw check (whatif.fit_class): held-out points of this run re-estimated on members no training row used, and the emulator's
    RMSE against them, as observed and less their own noise. None when the hold-out had none (or an older holdout.json)."""
    if not e.get("fresh_points"):
        return None
    return dict(points=num(e["fresh_points"], "held-out points", ref, s + ".fresh_points"),
                n_members=num(e["fresh_n_members"], "members", ref, s + ".fresh_n_members"),
                rmse=num(e["rmse_fresh"], "fraction", ref, s + ".rmse_fresh"),
                noise_floor=num(e["noise_floor_fresh"], "fraction", ref, s + ".noise_floor_fresh"),
                rmse_debiased=num(e["rmse_fresh_debiased"], "fraction", ref, s + ".rmse_fresh_debiased"))


def _run_note(design: dict[str, Any] | None, plan: dict[str, Any] | None, emu: dict[str, Any] | None = None) -> str | None:
    """What the variant runs did, from emulator/design.json (never a measured second: that file is hashed), as against `plan_note`, which is what the plan
    said before the run: the variants that ran of those planned, the points of the smallest emulator scope against what an emulator needs, and why the stage
    was cut short when it was. The points are those `emu` (emulator/holdout.json) holds, the distinct feature points `whatif.fit_class` counted in the
    whole training table for the scope, whether or not it trained (P-29); without them (no file, or an older one) this run's own: the base mission plus the
    variants, less the vehicle-variant pairs that were skipped, per scope (per class in a plan made before scopes). None without a design file."""
    if design is None:
        return None
    ran, planned, skipped = len(design["variants"]), design.get("planned_variants"), design.get("skipped") or []
    cls = (plan or {}).get("vehicle_scopes") or (plan or {}).get("vehicle_classes") or {}
    per_class = Counter(cls.values())
    lost = Counter(cls.get(k["vehicle"]) for k in skipped)
    points = {c: (ran + 1) * n - lost[c] for c, n in sorted(per_class.items())}
    held = [e.get("points") for e in (emu or {}).values()]
    smallest = min(held) if held and all(type(n) is int for n in held) else min(points.values(), default=None)
    out = (f"{ran} variant run{'s' * (ran != 1)}{'' if planned is None else f' of the {planned} planned'} and the base mission" +
           (f", {smallest} points in the smallest emulator scope ({budget.EMULATOR_MIN_POINTS} are needed)" if smallest is not None else ""))
    killed = design.get("killed")
    return out + (f"; {killed['reason']}" if killed else "") + "."


def _emulator(emu: dict[str, Any] | None, design: dict[str, Any] | None, tr: Trace, plan: dict[str, Any] | None = None) -> dict[str, Any]:
    ep = budget.emulator_plan(plan) if plan else {}
    note = None if ep.get("trains", True) else str(ep["note"])                # the planner's "this budget gives N points per class, 100 are needed"
    if emu is None:
        return dict(available=False, reason=NOT_PRESENT.format("emulator/holdout.json"), vehicles={}, plan_note=note, run_note=None)
    ref = tr.ref("emulator", output="holdout.json")
    out = {}
    for vid, e in emu.items():
        s = f"emulator/holdout.json {vid}"
        if not e.get("trained"):
            out[vid] = dict(trained=False, reason=e.get("reason", "no reason recorded"), **({"scope": e["scope"]} if e.get("scope") else {}),
                            **({"rows": num(e["rows"], "rows", ref, s)} if "rows" in e else {}))
            continue

        def unit(k: str) -> str:
            return "h" if k == "t_fail_h" else "fraction"

        d = dict(trained=True, n_train=num(e["n_train"], "members", ref, s), n_test=num(e["n_test"], "members", ref, s),
                 nominal=num(e["nominal"], "fraction", ref, s), rmse={k: num(x, unit(k), ref, s + ".rmse") for k, x in e["rmse"].items()},
                 coverage={k: num(x, "fraction", ref, s + ".coverage") for k, x in e["coverage"].items()}, cls=e.get("cls"), scope=e.get("scope"),
                 acceptance=None,
                 coverage_raw_p={k: num(x, "fraction", ref, s + ".coverage_raw_p") for k, x in (e.get("coverage_raw_p") or {}).items()} or None)
        if "acceptance" in e:
            from .whatif import LIMITS                                          # round 10, M-21: what the gate judged against (whatif imports report)

            def lim(v: Any, u: str) -> dict[str, Any]:
                return num(v, u, ref, "cafe/pm/whatif.py LIMITS (BRIEF 2.7 acceptance)")

            ac = e["acceptance"]
            d["acceptance"] = dict(rmse_ok=bool(ac["rmse_ok"]), coverage_ok=bool(ac["coverage_ok"]), query_ok=bool(ac["query_ok"]),
                                   query_ms=num(e["query_ms"], "ms", ref, s + ".query_ms"),
                                   noise_floor_rmse=num(e["noise_floor_rmse"], "fraction", ref, s + ".noise_floor_rmse"),
                                   rmse_debiased=num(e["rmse_debiased"], "fraction", ref, s + ".rmse_debiased"),
                                   fresh=_fresh(e, ref, s), draws=e.get("draws"),
                                   rows=num(e["rows"], "rows", ref, s + ".rows"),
                                   coverage_chance_fail=_opt(e.get("coverage_chance_fail"), "fraction", ref, s + ".coverage_chance_fail"),
                                   limits=dict(rmse=lim(LIMITS["rmse"], "fraction"), coverage=lim(LIMITS["coverage"], "fraction"),
                                               query_ms=lim(LIMITS["query_ms"], "ms")))
        d["used"], d["unused_reason"] = e.get("used"), e.get("unused_reason")
        out[vid] = d
    dd = None
    if design is not None:
        dref, s = tr.ref("emulator", output="design.json"), "emulator/design.json"
        dd = dict(train_budget=num(design["share_s"] * design["train_fraction"], "s", dref, s + " share_s x train_fraction"),
                  share=num(design["share_s"], "s", dref, s), variant=num(design["variant_s"], "s", dref, s), variant_source=design["variant_s_source"],
                  variants=num(len(design["variants"]), "runs", dref, s), spent=num(design["spent_s"], "s", dref, s),
                  flip_spent=num(design["flip_spent_s"], "s", dref, s), rows_added=num(design["rows_added"], "rows", dref, s),
                  table_rows=num(design["table_rows"], "rows", dref, s), table=design["table"], stage1b_free=bool(design["stage1b_free"]),
                  stage1_unpriced=bool(design.get("stage1_unpriced")))
    return dict(available=True, vehicles=out, design=dd, plan_note=note, run_note=_run_note(design, plan, emu))


def _timing(plan: dict[str, Any], tr: Trace, pref: dict[str, Any]) -> dict[str, Any]:
    """What the planner charged against what the stages took (round 5, M-13): stage 1's `plan.json` stage1_s (an estimate, `stage1_s_basis`) against its
    ledger's wall_s, and the emulator's variant runs (its ledger's `variant_planned_s` each and `variant_wall_s` measured, kept out of the hashed design.json
    by DECISIONS 139; neither is in an older run) as planned and as measured. A part whose two sides are not both there is left out."""
    out: dict[str, Any] = {}
    L = tr.led.get("stage1")
    if L and plan.get("stage1_s") is not None:
        out["stage1"] = dict(planned=num(plan["stage1_s"], "s", pref, "plan.json stage1_s"), basis=plan.get("stage1_s_basis"),
                             measured=num(L["wall_s"], "s", tr.ref("stage1"), "checkpoints/stage1/ledger.json wall_s"))
    sw = (tr.led.get("stage1b") or {}).get("sensitivity_wall_s")               # the USV rerun under the brief's VPP bias: in no share of the plan (M-17)
    if sw is not None:
        out["stage1b_sensitivity"] = dict(measured=num(sw, "s", tr.ref("stage1b"), "checkpoints/stage1b/ledger.json sensitivity_wall_s"))
    counted = [st for st, L in tr.led.items() if L and st not in ("ingest", "report")]     # the ingest is not counted (DECISIONS 196); no report ledger yet
    if counted and plan["budget_s"] > 0:
        took = sum(tr.led[st]["wall_s"] for st in counted)
        out["total"] = dict(took=num(took, "s", tr.ref(counted[0]), "sum of checkpoints/<stage>/ledger.json wall_s over " + ", ".join(counted)),
                            budget=num(plan["budget_s"], "s", pref, "plan.json budget_s"),
                            times=num(took / plan["budget_s"], "times the budget", pref, "sum of the stage wall_s / plan.json budget_s"))
    d = tr.led.get("emulator") or {}
    w = d.get("variant_wall_s")
    if w and d.get("variant_planned_s") is not None:
        ref, src = tr.ref("emulator"), "checkpoints/emulator/ledger.json"
        out["variants"] = dict(runs=num(len(w), "runs", ref, src + " variant_wall_s"),
                               planned=num(d["variant_planned_s"] * len(w), "s", ref, src + " variant_planned_s x runs"),
                               measured=num(sum(w), "s", ref, src + " variant_wall_s (sum)"))
    return out


def _machine(plan: dict[str, Any], tr: Trace, pref: dict[str, Any]) -> dict[str, Any]:
    # the report's own ledger is not written until the report is: any on disk is an earlier attempt's
    live = {st: L for st, L in tr.led.items() if L and st != "report"}
    first = next(iter(live.values()), None)
    costs = {}
    for vid, c in plan["member_cost"].items():
        costs[vid] = dict(s_per_batch_day=num(c["s_per_batch_day"], "s/batch/day", pref, "plan.json member_cost"),
                          s_per_member_day=num(c["s_per_member_day"], "s/member/day", pref, "plan.json member_cost"), source=c["source"],
                          measured=not c["source"].startswith("NOT MEASURED"))
    units = dict(budget_s="s", gpus="GPU", n_min="members", n_max="members", batch="members", sitl_members="members", days="days",
                 refit_iterations="iterations")
    cpus = None if first is None else num(first["machine"]["cpus"], "cores", tr.ref("ingest"), "checkpoints/ingest/ledger.json machine.cpus")
    return dict(describe=budget.describe(plan), notes=list(plan["notes"]), member_costs=costs,
                plan={k: num(plan[k], u, pref, f"plan.json {k}") for k, u in units.items()},
                wall_s={st: num(L["wall_s"], "s", tr.ref(st), f"checkpoints/{st}/ledger.json wall_s") for st, L in live.items()},
                timing=_timing(plan, tr, pref), git_sha=sorted({L["git_sha"] for L in live.values()}), versions=(first or {}).get("versions", {}),
                report_stage="report stage: written after this table, so its wall time and code are not in it",
                machine=None if first is None else dict(host=first["machine"]["host"], bench_id=first["machine"]["bench_id"], cpus=cpus,
                                                        warning=first["machine"].get("warning")))   # the run's, from its ledger (older: none); VOLATILE


def _assumed(cred: dict[str, Any], cred_ref: dict[str, Any]) -> dict[str, Any]:
    """The assumed inputs and priors this mission's verdicts depend on (a platform or vehicle class it does not use does not count),
    and the catalogue they are part of."""
    used, rest = credibility.used_counts(cred["assumed_inputs"])           # the credibility page's own count (a fitted value is listed, not counted)
    src = "credibility.json assumed_inputs"
    return dict(page="credibility.html",
                total=num(sum(used.values()), "inputs", cred_ref, f"{src} (kind other than fitted, of a platform or vehicle class this mission uses)"),
                catalogue=num(sum(used.values()) + sum(rest.values()), "catalogued inputs", cred_ref, f"{src} (kind other than fitted)"),
                by_file={f: num(n, "inputs", cred_ref, src) for f, n in sorted(used.items())},
                not_used_by_file={f: num(n, "inputs", cred_ref, f"{src} (not used by this mission)") for f, n in sorted(rest.items())},
                items=[dict(id=i["id"], kind=i["kind"], used=i["used"], value=i["value"], unit=i["unit"], why=i["why"], href=f"credibility.html#{i['anchor']}",
                            **({"not_used": i["not_used"]} if "not_used" in i else {}))
                       for i in cred["assumed_inputs"]],
                factors=[dict(name=f["name"], level=f"{f['level']} of 4") for f in cred["factors"]])


def _sanity(cred: dict[str, Any], vehicles: dict[str, Any], links: dict[str, Any], name: str = "") -> dict[str, Any]:
    """BRIEF section 6's expected outcome for the demo mission against this run's verdicts (the table is credibility.EXPECTED)."""
    sn = cred.get("sanity")
    if sn is None and name in credibility.EXPECTED:
        return dict(applies=False, reason="This mission has the demo's name but is not the shipped demo mission (something in it other than the seed and "
                                          "the description differs), so BRIEF section 6's expected outcome for the demo mission does not apply to it.")
    if sn is None:
        return dict(applies=False, reason="BRIEF section 6 states an expected outcome for the demo mission only; this mission has none.")
    both = {**vehicles, **links}
    return dict(applies=True, mission=sn["mission"], note=sn["note"],
                rows=[dict(id=r["id"], expected=r["expected"], observed=r["observed"], agrees=r["agrees"], detail=r.get("detail", ""),
                           p_fail=both[r["id"]]["p_fail"]) for r in sn["rows"]])


def build(run: pathlib.Path, mission: dict[str, Any], plan: dict[str, Any], env: Any = None) -> dict[str, Any]:
    tr = Trace(run)
    cred = json_object(run / "report" / "credibility.json")
    s1b = _jl(run / "stage1b" / "summary.json")
    if s1b is None:
        raise ConfigError(f"{run / 'stage1b' / 'summary.json'}: {NOT_PRESENT.format('stage1b/summary.json')}; this is not a finished run: rerun it (--fresh)")
    credibility.check_summary(s1b)
    res, why = _load_res(run, tr)
    files = (("windows", "windows.json"), ("stage3", "windows.json"), ("refit", "refit.json"), ("emulator", "holdout.json"), ("emulator", "flip.json"),
             ("emulator", "design.json"))
    wins, st3, refit, emu, flip, design = (_jl(run / d / f) for d, f in files)
    cfg, pref, seed_ref = tr.ref("ingest", label="mission"), tr.run_file_ref("plan.json", "plan"), tr.run_file_ref("mission.yaml", "mission")
    cred_ref = tr.file_ref(run / "report" / "credibility.json")
    ing = tr.led["ingest"] or {"inputs": []}
    b = mission["box"]
    rep: dict[str, Any] = dict(
        schema=SCHEMA, run=run.name,
        mission=dict(name=mission["name"], description=str(mission.get("description", "")).strip(), window=dict(mission["window"]),
                     seed=num(mission["seed"], "", seed_ref, "mission.yaml seed"),
                     box=vals([b["lon_min"], b["lon_max"], b["lat_min"], b["lat_max"]], "deg", cfg, "mission.yaml box (lon_min, lon_max, lat_min, lat_max)"),
                     data_consumed=dict(inputs=[dict(ref=i["ref"], sha256=i.get("sha256"), note=i.get("note", "")) for i in ing["inputs"]],
                                        variables="cafe/schemas/wrfout.json and cafe/schemas/umwmout.json (read per hour over the mission window)")),
        verdict_source="stage1b (stage 1 rerun with the stage-3 refit multipliers; a copy of stage 1 when nothing was refit)",
        vehicles=_vehicles(s1b, _jl(run / "stage1" / "summary.json"), mission, cred, tr, cred_ref, flip, res, st3), links=_links(s1b, tr, mission),
        map=_map(mission, res, why, wins, tr, cfg), reach=_reach(mission, env, tr, res, s1b), environment=_env(mission, env, res, wins, s1b, tr),
        stage3=_stage3(plan, wins, st3, refit, tr, pref), emulator=_emulator(emu, design, tr, plan), machine=_machine(plan, tr, pref),
        assumed_inputs=_assumed(cred, cred_ref), sensitivity_scope=_sens_scope(tr))
    rep["contribution"] = _contribution(rep, mission, st3)
    rep["sanity"] = _sanity(cred, rep["vehicles"], rep["links"], mission["name"])
    own = _jl(run / "stage3" / "subgrid_calibration.json")
    rep["subgrid"] = dict(source=("this run's stage3/subgrid_calibration.json" if own
                                  else "the shipped config/subgrid.json (no passed LES window in this run)"),
                          calibrated=not any(x["id"] == credibility.SUBGRID_LIMITATION["id"] for x in cred["limitations"]),
                          statement=next((x["text"] for x in cred["limitations"] if x["id"] == credibility.SUBGRID_LIMITATION["id"]), None),
                          switches=s1b["summary"].get("subgrid_switches"))          # {name: {on, defaulted}}; None for a summary from before round 5, M-7
    rep["receipts"] = sorted(tr.rows.values(), key=lambda r: r["id"])
    rep["traceability_problems"] = check_traceability(rep)
    rep["ledger_problems"] = list(cred.get("ledger_problems", []))               # round 10, M-7: what `audit --ledgers-only` would say of the files read above
    return rep


# ------------------------------------------------------------------------------------------------------ HTML (from the JSON only)

def _singular(unit: str) -> str:
    """`unit` for a count of one: its last word, when that is a plural noun (candidates, notches, members, rows, cores, runs, inputs, receipts,
    samples, 'held-out points'), loses its s; m/s, s, ms, min, dB and the like are no plurals. A fraction (of anything) is no count. Round 8, M-47 and L0."""
    head, _, last = unit.rpartition(" ")
    if unit.startswith("fraction") or not re.fullmatch(r"[a-z]{4,}", last) or not last.endswith("s") or last.endswith("ss"):
        return unit
    return (head + " " if head else "") + (last[:-2] if last.endswith(("ches", "shes", "xes")) else last[:-1])


def _txt(n: dict[str, Any]) -> str:
    if n.get("utc"):
        return str(n["utc"])
    unit = f" {n['unit']}" if n["unit"] not in ("", "-", "fraction") else ""
    if "values" in n:
        return f"{len(n['values'])} value{'s' * (len(n['values']) != 1)}{unit}"
    v = n["value"]
    if unit and v == 1 and not isinstance(v, bool):                                  # only a unit that is shown is made singular
        unit = f" {_singular(n['unit'])}"
    return ("n/a" if v is None else f"{v:.4g}" if isinstance(v, float) else str(v)) + unit


def _rid(receipt: str) -> str:
    return "r-" + re.sub(r"[^A-Za-z0-9]+", "-", receipt)


_PATHS: dict[int, list[str]] = {}               # id of a node of the report being rendered -> its path(s) in report.json; filled by `render` while it runs


def _n(n: dict[str, Any] | None) -> str:
    """A number as text plus links to its ledger (L) and to its row of the receipts table (R)."""
    if n is None:
        return "n/a"
    tip = f"{n['stage']}: {n['source']}" + ("" if n["uncertainty"] is None else f"; uncertainty {json.dumps(n['uncertainty'])}")
    href = f' href="../{html.escape(n["ledger"])}"' if n["ledger"].startswith("checkpoints/") else ""          # a model-receipt table is not in the run
    where = _PATHS.get(id(n))                                                    # round 10, M-27: the report.json path(s) of this node, for `check_rendered`
    at = f' data-path="{html.escape(json.dumps(where))}"' if where else ""          # a JSON list: a link id may hold any character, a space included
    return (f'<span class=n>{html.escape(_txt(n))}<a class=lk{href} title="{html.escape(tip)}"{at}>L</a>'
            f'<a class=lk href="#{_rid(n["receipt"])}" title="{html.escape(n["receipt"])}">R</a></span>')


def _badge(v: str) -> str:
    return f'<span class="badge {re.sub("[^a-z]", "", v.lower())}">{html.escape(v)}</span>'


def _undecided_badge(d: dict[str, Any]) -> str:
    """The badges of a verdict that is not decided: the stopping interval spans a threshold, and (a link only) the required fraction cannot be resolved on the
    samples it is judged on (granularity). A link never required at all has the verdict NOT EXERCISED, which says so itself (no second badge); a summary
    from before round 9 has GO there and still gets the granularity badge. The Verdicts table and the card both use this."""
    g = d.get("granularity")
    return ("" if d["decided"] else f' <span class="badge undecided">undecided at n = {d["n"]["value"]}</span>') \
        + ("" if g is None or g["ok"] or d["verdict"] == NOT_EXERCISED else ' <span class="badge undecided">undecided: granularity</span>')


INTERVAL_SCOPE = ("This interval is the sampling error of {n} at fixed inputs: the fitted priors enter as their point values and the other assumed inputs "
                  "are not varied beyond their stated priors (see the sensitivity scope and the credibility report).")          # round 7, M-21


def _usv_bias_html(v: dict[str, Any]) -> str:
    """Under a USV's interval: the speed factor's sampled range (computed from the prior) and the stored brief-bias case (round 7, M-15); else nothing."""
    c = next((c for c in v["cases"] if "usv_vpp_bias_brief" in c["case"]), None) if v["cls"] == "usv" else None
    return "" if c is None else (f"<p class=muted>The {credibility.usv_speed_sampling()} (the published spread of VPP over-prediction, "
                                 f"not an uncertainty of this model); the brief's bias case gives {_n(c['k_fail'])} of {_n(c['n'])} "
                                 f"({_badge(c['verdict'])}).</p>")


def _stat_html(d: dict[str, Any]) -> str:
    u = d["p_fail"]["uncertainty"]
    si, th = d["stop_interval"], d["thresholds"]
    nc = d["n_certify"]                                               # None for a NOT EXERCISED link: no member count certifies it (DECISIONS 533)
    cert = "" if nc is None else f" (certifying P(fail) &lt; 5 % needs at least {_n(nc)}, two-sided 95 % Wilson bound)"
    h = (f"<p>P(fail) = {_n(d['p_fail'])}, {u['conf']:.0%} {html.escape(u['kind'])} {u['lo']:.3g} to {u['hi']:.3g} (the verdict's own level); "
         f"{_n(d['k_fail'])} failed of {_n(d['n'])}{cert}.</p>"
         f"<p class=muted>{INTERVAL_SCOPE.format(n=_n(d['n']))}</p>"
         f"<p class=muted>Stopping rule: the {si['lo']['uncertainty']['conf']:.0%} {html.escape(si['lo']['uncertainty']['kind'].replace(' bound', ''))} "
         f"on P(fail) is {_n(si['lo'])} to {_n(si['hi'])}; verdict rule: GO when P(fail) is at most {_n(th['go'])} and the "
         f"{u['conf'] * 100:.0f} % Wilson upper bound on P(fail) is at most {_n(th['go_bound'])}"
         f"{' (looser than 1 - go)' if th['go_bound']['value'] > th['go']['value'] + 1e-12 else ''}; "
         f"NO-GO when P(fail) is above {_n(th['nogo'])}; MARGINAL between.</p>")
    if d["undecided_statement"]:
        h += f"<p class=warn>{html.escape(d['undecided_statement'])}</p>"
    if d["certify_statement"]:
        h += f"<p class=warn>{html.escape(d['certify_statement'])}</p>"
    return h + (f"<p class=muted>{html.escape(d['note'])}</p>" if d["note"] else "")


def _sens_html(s: dict[str, Any]) -> str:
    """The sentence stage 1 wrote for the case that applies (what was ranked, or which of "too few failures", "nothing above the floor", "all pass or all
    fail" it is); a summary without one (older runs) gets the old wording."""
    if s.get("text"):
        return html.escape(s["text"].rstrip(".")) + (f" (exact S1 {_n(s['s1'])})" if s["param"] is not None else "")
    if s["param"] is None:
        if s.get("computed") and s.get("noise_floor"):
            return f"no parameter clears the noise floor (S1 {_n(s['noise_floor'])}, the 95 % level of unrelated outcomes at this member count)"
        return "none (all-pass, all-fail, or fewer than 16 members)"
    return f"<code>{html.escape(s['param'])}</code> (S1 {_n(s['s1'])})"


def _top3_html(top: list[Any], floor: Any = None, quantity: str | None = None, case: str | None = None) -> str:
    """`quantity` is what the indices were taken on (the sensitivity entry's own: a margin, a fraction, or the failure indicator; round 5, M-2). `case` is the
    entry's: `no_acting_input` (no sampled input acts on the outcome, round 18, M-4) has no noise floor either, so it is not "none above the noise floor"."""
    if case == "no_acting_input":
        return ("<p class=muted>Top sensitivities: none, because no sampled input acts on this outcome (it is decided by a draw of its own), "
                "so no noise floor was computed.</p>")
    if case == "constant":
        return ("<p class=muted>Top sensitivities: none, because the ranked outcome does not vary between the members (it is the same number in every one), "
                "so there is nothing to rank and no noise floor was computed.</p>")
    fl = f"; the noise floor at this member count is S1 {_n(floor)}" if floor else ""
    what = "the 0/1 failure indicator" if quantity == "failure indicator" else f"the {html.escape(quantity)}" if quantity else "the ranked outcome"
    if not top:
        return f"<p class=muted>Top sensitivities: none above the noise floor (or all-pass, all-fail, or fewer than 16 members){fl}.</p>"
    items = "; ".join(f"<code>{html.escape(t['param'])}</code> {_n(t['s1'])}" for t in top)
    return f"<p>Top sensitivities (Sobol first-order, share of the variance of {what}, above the permutation noise floor): {items}{fl}.</p>"


NOT_SHOWN = "not shown as a fix: the emulator's 90 % interval reaches outside the target verdict"
SAME_AS_BASELINE = "not distinguishable from the baseline (its interval contains the baseline's P(fail))"


def _tried_html(t: dict[str, Any]) -> str:
    e = html.escape
    how = e("n/a" if t["method"] == "not evaluated" else t["method"]) + (f", n = {_n(t['n'])}" if t["n"] else "") \
        + (f", distance {_n(t['distance'])} of {_n(t['threshold'])}" if t["distance"] else "")
    u = (t["p_fail"] or {}).get("uncertainty")
    pf = _n(t["p_fail"]) + (f" ({u['lo']:.3g} to {u['hi']:.3g})" if u else "")
    note = e(t["reason"]) + (f"{'; ' if t['reason'] else ''}{SAME_AS_BASELINE}" if t.get("same_as_baseline") else "")
    if t.get("shown") is False:
        note += ("; " if note else "") + NOT_SHOWN
    if t.get("hull_note"):
        note += ("; " if note else "") + f"<b>{e(t['hull_note'])}</b>"
    return f"<tr><td>{e(t['change'])}<td>{_n(t['cost'])}<td>{how}<td>{pf}<td>{e(str(t['verdict'] or ''))}<td>{note}</tr>"


def _fix_html(f: dict[str, Any]) -> str:
    """The "what would fix it" line (BRIEF 2.5) and the candidates behind it."""
    e = html.escape
    if not f["available"]:
        return f"<p class=warn>What would fix it: not available. {e(f['reason'])}</p>"
    if not f["needed"]:
        return "<p class=muted>What would fix it: nothing needed, the verdict is GO.</p>"
    b = f["best"]
    if b:
        u = b["p_fail"]["uncertainty"]
        how = (f"EMULATED, training-set distance {_n(b['distance'])} of {_n(b['threshold'])}" if b["method"] == "EMULATED" else f"Stage 1, n = {_n(b['n'])}")
        sm = f.get("same_members") if b["method"] == "Stage 1" else None
        before = (_n(f["p_fail_before"]) if sm is None else f"{_n(sm['p_fail'])} on the same {_n(sm['n_rows'])}" if sm["available"]
                  else f"{_n(f['p_fail_before'])} on the whole run{'' if sm['n'] is None else ' of ' + _n(sm['n'])}")      # round 17, M-1
        was = _badge(f["verdict_before"])                          # round 18, M-1: the verdict on the left is of the baseline the P(fail) on the left is of
        if sm is not None and sm["available"]:                     # round 19, M-4: of an older flip.json too (one with `base_same` and no `target_same`)
            was = _badge(sm["verdict"]) + ("" if sm["verdict"] == f["verdict_before"] else f" (whole run: {_badge(f['verdict_before'])})")
        line = (f"<b>{e(b['change'])}</b>: P(fail) {before} becomes {_n(b['p_fail'])} ({u['lo']:.3g} to {u['hi']:.3g}, {e(u['kind'])}), "
                f"{was} to {_badge(b['verdict'])} ({how}){'; ' + SAME_AS_BASELINE if b.get('same_as_baseline') else ''}."
                + (f" <b>Note: {e(b['hull_note'])}.</b>" if b.get("hull_note") else ""))
    elif f["evaluated"]["value"] == 0:
        line = (f"<b>not searched</b>: none of the {_n(f['candidates'])} could be evaluated (no emulator answer in range, and this vehicle's share "
                f"of the Stage-1 budget did not cover a run), so this is not a finding that nothing helps (P(fail) now {_n(f['p_fail_before'])}).")
    else:
        line = (f"{_n(f['evaluated'])} evaluated, of {_n(f['candidates'])} that could be: none reaches {e(f['target'])} "
                f"(P(fail) now {_n(f['p_fail_before'])}); "
                + ("the emulator answered those in its range." if f["emulator_trained"]
                   else "no emulator is trained yet, so only the nearest few were run in Stage 1."))
        ns = f.get("not_shown")
        if ns:
            u = ns["p_fail"]["uncertainty"]
            line += (f" The emulator's cheapest candidate that would change the verdict, <b>{e(ns['change'])}</b>, has P(fail) {_n(ns['p_fail'])} but its 90 % "
                     f"interval ({u['lo']:.3g} to {u['hi']:.3g}) reaches outside {e(f['target'])}, so it is not shown as a fix.")
    rows = "".join(_tried_html(t) for t in f["tried"])
    b2d = f["base_2d"]
    wm = (f"<p class=muted>{e(f['wind_model'])}" + (f" The baseline under the same model: {_badge(b2d['verdict'])} P(fail) {_n(b2d['p_fail'])}." if b2d else "")
          + "</p>") if f["wind_model"] else ""
    sm = f.get("same_members")                                                    # round 17, M-1: what a Stage-1 row is compared with
    if sm is not None:
        whole = f"the whole run's P(fail) {_n(f['p_fail_before'])}" + ("" if sm["n"] is None else f", of {_n(sm['n'])}")
        if sm["available"]:
            ts = f.get("target_same")
            reach = (f" A Stage-1 row is judged against the whole run's target, {e(f['target'])}: this file, made by an older round, does not record the "
                     "target of the rows' own members." if ts is None else
                     f" A Stage-1 row is a fix when it reaches {e(ts)}" if ts else
                     " The unchanged mission is already GO on those members, so no Stage-1 row can be a fix")
            reach += "" if ts is None else f" (the whole run's target is {e(f['target'])})." if ts != f["target"] else "."
            wm += ("<p class=muted>The Stage-1 rows are compared with the unchanged mission on their own members: "
                   f"{_badge(sm['verdict'])} P(fail) {_n(sm['p_fail'])} on {_n(sm['n_rows'])}. {whole[0].upper() + whole[1:]}.{reach}</p>")
        else:
            wm += ("<p class=muted>The unchanged mission was not run on the Stage-1 rows' members (this vehicle's share of the Stage-1 budget did "
                   "not cover a run, or the unchanged mission leaves the environment data), so a "
                   f"Stage-1 row is compared below with {whole}, which is not of the row's members.</p>")
    k = len(f["tried"])
    s = "" if k == 1 else "s"
    tgt = f["target_same"] if b and b["method"] == "Stage 1" and f.get("target_same") else f["target"]       # the target the best row was judged against
    wm += ("<p class=muted>A change is tried on this vehicle alone: the links that end at it are not rerun for it, so a link's verdict above is of the mission "
           "as it stands.</p>")                                                  # round 18, M-6
    return (f"<p>What would fix it ({e(tgt)}): {line}</p>{wm}<details><summary>All {k} candidate{s}: {_n(f['evaluated'])} evaluated of "
            f"{_n(f['candidates'])} that can be evaluated, {_n(f['invalid'])} that cannot (off the window, the box or the data)</summary>"
            "<div class=scroll><table>"
            f"<tr><th>Change<th>Cost (notches)<th>Answered by<th>P(fail)<th>Verdict<th>Note</tr>{rows}</table></div></details>")


def _physics_html(p: dict[str, Any]) -> str:
    """The model receipts behind a verdict: pass and fail counts of its group, the failing ones named; "not run" is never shown as a pass."""
    e = html.escape
    if "passed" not in p:                                                  # not run, or stale: made by other code
        return f"<p class=warn>Model receipts (<code>{e(p['group'])}</code>): {e(p['status'])}. {e(p['reason'])}</p>"
    bad = f" Failing: {e('; '.join(p['failures']))}." if p["failures"] else ""
    return (f"<p class={'warn' if p['failures'] else 'muted'}>Model receipts (<code>{e(p['group'])}</code>): "
            f"{_n(p['passed'])} passed, {_n(p['failed'])} failed."
            f"{bad} They check the model that produced this verdict against references; they are not a check of the verdict.</p>")


def _drivers_html(v: dict[str, Any]) -> str:
    e = html.escape
    shares = ", ".join(f"{e(m)} {_n(x)}" for m, x in v["mode_shares"].items())
    first = (f"the first failure was by <b>{e(v['first_fail_mode'])}</b>" if v["first_fail_mode"]
             else ("no member failed" if not shares else "res.pkl records no first-failure time for the failed members") if v.get("res_available", False)
             else "which mode failed first is not known (res.pkl is not available)")
    more = f"; share of the failed members by mode (a member can fail in several): {shares}" if shares else ""
    ld = v["left_data"]
    left = (f"<p class=warn>{_n(ld['members'])} left the downloaded data" + (f" at about {_n(ld['first'])}" if ld["first"] else "")
            + " (counted as failed): widen <code>box</code> or <code>pad_deg</code> and rerun.</p>") if ld else ""
    notes = "".join(f"<p class=muted><code>{e(m)}</code>: {e(t)}.</p>" for m, t in v.get("mode_notes", {}).items())
    return f"<p>What drives the failures: {first}{more}.</p>{left}{notes}"


def _cases_html(cases: list[dict[str, Any]]) -> str:
    e = html.escape
    rows = "".join(f"<tr><td>{e(c['case'])}<td>{_badge(c['verdict'])}<td>{_n(c['p_fail'])}<td>{_n(c['k_fail'])} of {_n(c['n'])}<td>{e(c['note'])}</tr>"
                   for c in cases)
    if not cases:
        return ""
    same = all(c["paired"] for c in cases)
    return (("<p>Sensitivity cases (same members and same other inputs; only the named input replaced):</p>" if same else
             "<p>Sensitivity cases (a separate sample whose member count differs from the verdict's, so a difference mixes the changed input with the "
             "changed sample):</p>") + "<div class=scroll><table>"
            f"<tr><th>Case<th>Verdict<th>P(fail)<th>Failed<th>Note</tr>{rows}</table></div>")


def _speed_html(v: dict[str, Any]) -> str:
    """USV speed against the calibration target (and why the mission ratio is lower), the UAS attitude statement (M-28) with the control-authority
    numbers, and the share of UAS sortie records flown in the 3-D wind field."""
    sr, w3, au = v["speed_ratio"], v["wind3d"], v["authority"]
    out = ""
    if sr:
        anem = sr.get("ratio_anem")
        head = (f"Speed over ground / mean wind at the anemometer height along the track (the height of Chiodi et al.'s wind): median of the per-member ratios "
                f"{_n(anem)}; on the 10 m wind {_n(sr['ratio'])}" if anem else
                f"Speed over ground / mean 10 m wind along the track: median of the per-member ratios {_n(sr['ratio'])}")
        out += (f"<p class=muted>{head}"
                + (f"; median speed over ground {_n(sr['sog'])} over median {'10 m ' if anem else ''}wind {_n(sr['u10'])} "
                   "(the quotient of two medians is not the median ratio)"
                   if sr["sog"] and sr["u10"] else "") + f"; the speed prior is calibrated to Chiodi et al.'s "
                f"{_n(sr['chiodi'])}, a scenario that differs from the mission (no current, uniform wind, sailing to a station). {USV_RATIO_NOTE}"
                + ("" if anem else " This summary has no ratio at the anemometer height, so the 10 m ratio is shown against Chiodi's, which is taken at the "
                   "anemometer height: part of the gap is the difference of the two wind heights.") + "</p>")
    if v["cls"] == "uas":
        pr = v.get("profile")
        if pr:
            out += (f"<p>Median waypoints flown per sortie: {_n(pr['wp_done_median'])} of {_n(pr['n_wp'])}; share of the flown sorties that "
                    f"reached every waypoint: {_n(pr['complete_share'])} (a sortie that returns earlier did not deliver the full profile and fails as "
                    "<code>profile_incomplete</code>).</p>")
        out += f"<p class=muted>{_attitude_note(v['uas_limits'])}"
        if (v["modes"].get("no_current_data") or {}).get("value"):
            out += (f" In this run {_n(v['modes']['no_current_data'])} also met a wind that was not finite in flight (<code>no_current_data</code>): "
                    "their verdict rests on a hole in the input, which the battery and the profile say nothing about.")
        if au:
            out += (f" Horizontal-force demand beyond the lean-angle clamp: {_n(au['clamp_s_median'])} per sortie (median; largest {_n(au['clamp_s_max'])}), "
                    f"demand / clamp {_n(au['demand_ratio_median'])} (median), {_n(au['demand_ratio_max'])} (largest).")
        out += "</p>"
    sc, en = v.get("scrub"), v.get("energy")
    if sc:
        out += (f"<p class=muted>Launches the weather gate scrubbed: {_n(sc['scrubbed'])}, of {_n(sc['launches'])} in all "
                f"(members with some scrubbed: {_n(sc['members_partly_scrubbed'])}; "
                f"with every launch scrubbed: {_n(sc['members_all_scrubbed'])}). "
                "A scrubbed launch is not a failed sortie: a member fails for it only when none of its launches "
                "flew (<code>no_sortie_flown</code>), and the shares above are over the sorties that flew.</p>")
    if en:
        out += (f"<p>Battery margin: the lowest state of charge each member reached, as a fraction of the pack: median {_n(en['soc_min_median'])}, "
                f"10th percentile {_n(en['soc_min_p10'])}, lowest {_n(en['soc_min_lowest'])}; {_n(en['n_empty'])} emptied it (<code>battery</code>). "
                "The insolation each member harvests is "
                "scaled by an assumed prior (solar_yield_scale), so the members differ in energy as well as in weather.</p>")
    if w3:
        out += f"<p class=muted>Sortie records flown in the WRF 3-D wind field: {_n(w3)}; the rest used the 10 m wind scaled by the log profile.</p>"
    return out


def _task_html(v: dict[str, Any]) -> str:
    """The drift glider's task and what can fail it, and the clocks behind a USV's calm-weather modes."""
    out, d, u = "", v["drift"], v["usv_modes"]
    if d:
        out += (f"<p>Task: drift on a fixed heading of {_n(d['heading_to'])}; failure modes that can occur: {html.escape(d['modes'])}. The mission has no "
                "criterion for a drift glider (no station, no waypoint): GO means only that the battery and depth limits held on that heading.</p>")
    if u:
        out += (f"<p class=muted>Calm-weather modes: <code>wing_stall_calm</code> fires when the apparent wind stays below {_n(u['trim_min_aws'])} for "
                f"{_n(u['calm_sustain'])} (a calm leaves the wing untrimmed and the vehicle without drive); <code>becalmed</code> only after "
                f"{_n(u['becalmed_after'])} of being unable to stem the current. The two clocks differ on purpose. "
                "<code>wing_stall_angle</code> is the apparent wind inside the bow cone while the apparent wind speed is at or above "
                f"{_n(u['trim_min_aws'])} (below it only <code>wing_stall_calm</code> counts).</p>")
    return out


def _notes_html(v: dict[str, Any]) -> str:
    """A glider's hull warning (beside its verdict) and a UAS's level heights; each absent for a vehicle that has none."""
    out = f"<p class=warn>{html.escape(v['hull_warning'])}</p>" if v.get("hull_warning") else ""
    if f := v.get("hull_fea"):
        out += (f"<p class=muted>Hull FEA (sea pressure only) at {_n(f['depth_m'])}: utilisation {_n(f['utilization'])} (stress {_n(f['stress_utilization'])}, "
                f"buckling {_n(f['buckling_utilization'])}); above 1 the hull yields or buckles.</p>")
    return out + (f"<p class=muted>{html.escape(v['uas_levels_note'])}</p>" if v.get("uas_levels_note") else "")


def _censored_soc_html(v: dict[str, Any]) -> str:
    """Round 20, M-12: the ranked quantity is the lowest state of charge (a USV whose dominant mode is the battery), which the simulator clips at 0, so when
    more than half the members ended with an empty pack most of them share one value and the first-order index rests on the others and on a tie. Only for a
    summary with no `sensitivity.censored` (written for every vehicle and link since round 21; `_censored_html`)."""
    en = v.get("energy")
    if not en or v["sensitivity"].get("quantity") != QUANTITY["energy_margin"] or 2 * en["n_empty"]["value"] <= v["n"]["value"]:
        return ""
    return (f" ({_n(en['n_empty'])} of the {_n(v['n'])} ended with an empty pack: their lowest state of charge is the same 0, the clip, so this index rests "
            "on the other members and on a tie among these)")


def _censored_html(v: dict[str, Any]) -> str:
    """Round 21, M-1: the clause for any ranked quantity that more than half the members share one extreme value of (a clip at 0, a link's fraction at 1.0, a
    profile share at 1.0), from the record stage 1 made while ranking it, so that no quantity needs a clause of its own. A summary without the record gets
    round 20's clause for the USV's state of charge and none for any other quantity."""
    c = v["sensitivity"].get("censored")
    if c is None:                                                  # a constant quantity says it does not vary: no second clause about a tie among some rows
        return "" if v["sensitivity"].get("case") == "constant" else _censored_soc_html(v)
    what = html.escape(v["sensitivity"].get("quantity") or "ranked outcome")
    return (f" ({_n(c['share'])} of the ranked members share the same {'lowest' if c['at'] == 'min' else 'highest'} value of the {what}, {_n(c['value'])}: "
            "a clip or a ceiling, so this index rests on the other members and on a tie among these)")


def _vehicle_html(vid: str, v: dict[str, Any]) -> str:
    e = html.escape
    modes = ", ".join(f"{e(k)}: {_n(n)}" for k, n in v["modes"].items()) or "none"
    ch = ""
    if v["changed_by_refit"]:
        ch = f"<p class=warn>The verdict changed from {_badge(v['verdict_stage1'])} to {_badge(v['verdict'])} after the stage-3 refit.</p>"
    return (f"<div class=card><h3>{e(vid)} {_badge(v['verdict'])}{_undecided_badge(v)} <span class=muted>{e(v['cls'])}, {e(str(v['platform']))}</span></h3>"
            f"{_stat_html(v)}{_usv_bias_html(v)}{_physics_html(v['physics'])}{ch}"
            f"<p>Dominant failure mode: <b>{e('none (no member failed)' if v['dominant_mode'] is None else str(v['dominant_mode']))}</b> "
            f"(all modes: {modes}).<br>"
            f"First failure: {_n(v['first_fail'])}; median failure: {_n(v['median_fail'])}.<br>Most sensitive to: {_sens_html(v['sensitivity'])}"
            f"{_censored_html(v)}.</p>"
            f"{_task_html(v)}{_notes_html(v)}{_drivers_html(v)}{_speed_html(v)}{_cases_html(v['cases'])}"
            f"{_top3_html(v['top3'], v['sensitivity']['noise_floor'], v['sensitivity'].get('quantity'), v['sensitivity'].get('case'))}{_fix_html(v['fix'])}"
            f"<p class=muted>Depends on {_n(v['assumed_platform_inputs'])} (assumed platform values), listed in the "
            f"<a href='{e(v['assumed_anchor'])}'>credibility report</a>.</p></div>")


def _margin_html(k: dict[str, Any]) -> str:
    """What the margin is, and the share of the needed moments the geometry alone decided (beyond the radio horizon, out of acoustic range)."""
    e = html.escape
    out = f" ({e(k['margin_kind'])})" if k["margin_kind"] else ""
    if k["frac_beyond_horizon"]:
        out += f"; beyond the radio horizon at {_n(k['frac_beyond_horizon'])}, where no margin is computed"
    if k["frac_out_of_range"]:
        out += f"; out of the acoustic model's range at {_n(k['frac_out_of_range'])}, where no margin is computed"
    if k.get("bellhop_spread_db_median") is not None:                      # round 21, M-4: how far apart the Bellhop runs of one sample are
        out += f"; the Bellhop runs of one sample differ by {_n(k['bellhop_spread_db_median'])} (median over the refined samples)"
    return out


_OMITTED: list[str] = []                        # the report.json paths of the number nodes a conditional print left out; filled by `_omit`, read by `_omitted`


def _omit(*nodes: dict[str, Any] | None) -> None:
    """A conditional print says which number nodes it did not print (round 21, M-6): the paths go in `_OMITTED`, and `check_rendered` takes what it does not ask
    the page for from that list, so the check cannot disagree with the printer about a condition (it did, in rounds 19 and 20 and again for a NOT EXERCISED
    link beside a partly needed one). A node that is not in the report being rendered, or None, has no path to leave out."""
    for n in nodes:
        if n is not None:
            _OMITTED.extend(_PATHS.get(id(n), []))


def _never_required_html(g: dict[str, Any], k_fail: dict[str, Any] | None = None) -> str:
    """Round 19, M-1: how many members the link was required in at no moment. Stage 1 gives such a member a pass fraction of 1.0 and counts it a pass, so
    without this sentence 'never required' reads as 'worked' whenever the median member did need the link; an older summary has no count and says nothing.
    Round 20, M-3: those members dilute the P(fail) (3 failures of 64 is a GO, of the 24 members that needed the link a MARGINAL), so the sentence also says
    how many of the members that needed the link failed, and where none did (the verdict is NOT EXERCISED) it does not say they count in a P(fail).
    Round 21, M-6: where none did, it prints the count of the members that needed it too ("0 members out of 48 members"), and where it prints nothing it says
    which nodes it left out (`_omit`)."""
    k, n, need = g.get("never_required"), g.get("members"), g.get("needed")
    if k is None or n is None or need is None or not k["value"]:
        _omit(k, n, need)
        return ""
    head = f"The link was required at no moment in {_n(k)}, out of {_n(n)}: in each of those it passes by default (a pass fraction of 1.0)"
    if not need["value"]:
        return f"<p class=warn>{head}; no member needed it ({_n(need)} out of {_n(n)}).</p>"
    if k_fail is None:
        return f"<p class=warn>{head}; {_n(need)} needed it.</p>"
    return f"<p class=warn>{head} and counts as a pass in the P(fail) above; {_n(k_fail)} failed of the {_n(need)} that needed the link.</p>"


def _granularity_html(g: dict[str, Any] | None, verdict: str = "", k_fail: dict[str, Any] | None = None) -> str:
    if g is None:
        return ""
    return _never_required_html(g, k_fail) + _granularity_samples_html(g, verdict)


def _granularity_samples_html(g: dict[str, Any], verdict: str) -> str:
    if g["need_count"]["value"] == 0:
        tail = (f"the P(fail) above counts nothing; the verdict is {NOT_EXERCISED}, not GO." if verdict == NOT_EXERCISED else
                "the verdict is graded on the outcomes of all members, whichever of them needed the link.")        # a median of 0 is not "no member needed it"
        return (f"<p class=warn>Required at no moment in the median member ({_n(g['need_count'])}): the link was not exercised in it, "
                f"so its pass fraction says nothing (the mission allows {_n(g['allowed_miss'])} to be missed); {tail}</p>")
    miss = f"; one missed sample is {_n(g['one_sample'])} of them and the mission allows {_n(g['allowed_miss'])} to be missed"
    # round 21 merge: where stage 1 took the median over the members that needed the link, the sentence says so
    who = ("the median number of required samples per member" if not g.get("on_needed") else
           f"the median number of required samples among the {_n(g['needed'])} that needed the link")
    return (f"<p class={'muted' if g['ok'] else 'warn'}>Each member's pass fraction is decided on {_n(g['need_count'])} "
            f"({who}){miss}"
            + ("." if g["ok"] else ", so this verdict is undecided: granularity (too few samples to tell the required fraction from every sample).") + "</p>")


IRIDIUM_NOTE = ("This Iridium verdict restates assumed numbers, not modelled physics: a session succeeds with the assumed probability radios.yaml iridium.sbd "
                "p_success and is retried up to the assumed max_attempts, the same in any sea state, weather or position (no antenna height, heel or "
                "geometry enters it). It is no evidence about the real service; replace the "
                "numbers with the lab's own SBDIX session counts (QUESTIONS_FOR_LAB).")


def _iridium_html(k: dict[str, Any]) -> str:
    """The sentence beside an Iridium link's verdict (round 16, M-9): its P(fail) restates assumed numbers; it is no evidence about the real service."""
    return f"<p class=warn>{IRIDIUM_NOTE}</p>" if str(k.get("method", "")).startswith("Iridium") else ""


def _needed_scope(k: dict[str, Any], phrase: str) -> str:
    """`phrase` with the count of the members that needed the link in it, for a link whose statistics stage 1 took over those members only and some members
    never needed it (`granularity.on_needed`, round 21, M-1); "" for any other link, whose statistics are over all its members: an older summary's pass
    fraction and sensitivity were taken over all of them and must not be described as taken over the needed ones."""
    g = k.get("granularity") or {}
    return phrase.format(_n(g["needed"])) if g.get("on_needed") else ""


def _link_html(lid: str, k: dict[str, Any]) -> str:
    e = html.escape
    return (f"<div class=card><h3>{e(lid)} {_badge(k['verdict'])}{_undecided_badge(k)}</h3>{_stat_html(k)}{_physics_html(k['physics'])}"
            f"{_granularity_html(k['granularity'], k['verdict'], k['k_fail'])}"
            f"{_iridium_html(k)}"
            + (f"<p class=warn>{e(k['low_antenna'])}</p>" if k.get("low_antenna") else "") +
            f"<p>Method: {e(k['method'])}.<br>"
            f"Fraction of required moments met{_needed_scope(k, ' (in the {} that needed the link)')}: median {_n(k['frac_median'])}, "
            f"10th percentile {_n(k['frac_p10'])}; median margin {_n(k['margin_db_median'])}{_margin_html(k)}.<br>"
            f"Most sensitive to: {_sens_html(k['sensitivity'])}{_censored_html(k)}"
            f"{_needed_scope(k, ', ranked over the {} that needed the link') if k['sensitivity']['param'] is not None else ''}.</p>"
            f"{_top3_html(k['top3'], k['sensitivity']['noise_floor'], k['sensitivity'].get('quantity'), k['sensitivity'].get('case'))}</div>")


def _svg(m: dict[str, Any], reach: dict[str, Any]) -> str:
    if not m["available"]:
        return f"<p class=warn>Map not drawn: {html.escape(m['reason'])}</p>"
    e = html.escape
    box = m["box"]["values"]
    c = box[0] + ((box[1] - box[0]) % 360.0) / 2

    def rel(x: float) -> float:
        return float((x - c + 180.0) % 360.0 - 180.0)

    pts = [[box[0], box[2]], [box[1], box[3]]] + ([m["ship"]["values"]] if m["ship"] else [])
    for v in m["vehicles"].values():
        pts += v["median"]["values"] + [p for mem in v["members"] for p in mem["track"]["values"]] + ([v["deploy"]["values"]] if v["deploy"] else [])
    for ws in m["windows"].values():
        pts += [w["position"]["values"] for w in ws]
    rch = {vid: r for vid, r in reach["vehicles"].items() if r["available"]}
    for r in rch.values():
        pts += r["polygon"]["values"]
    xs, ys = [rel(p[0]) for p in pts], [p[1] for p in pts]
    x0, y0, y1 = min(xs), min(ys), max(ys)
    k = math.cos(math.radians((y0 + y1) / 2))
    s = min(720.0 / max((max(xs) - x0) * k, 1e-6), 520.0 / max(y1 - y0, 1e-6))

    def P(lon: float, lat: float) -> tuple[float, float]:
        return (30 + (rel(lon) - x0) * k * s, 30 + (y1 - lat) * s)

    def line(tr_: Any) -> str:
        return " ".join("%.1f,%.1f" % P(*p) for p in tr_)

    ax, ay = P(box[0], box[3])
    bx, by = P(box[1], box[2])
    g = [f'<rect class=box x="{ax:.1f}" y="{ay:.1f}" width="{bx - ax:.1f}" height="{by - ay:.1f}"><title>mission box</title></rect>']
    for i, (vid, v) in enumerate(m["vehicles"].items()):
        cl = f"s{i % 6}"
        if vid in rch:
            g.append(f'<polygon class="{cl}" style="fill-opacity:.1;stroke-width:1;stroke-dasharray:6 3" points="{line(rch[vid]["polygon"]["values"])}">'
                     f'<title>{e(vid)} reach within {reach["horizon"]["value"]:g} h of the deploy</title></polygon>')
        for mem in v["members"]:
            kind = " memfail" if mem["failed"] else ""
            g.append(f'<polyline class="mem {cl}{kind}" points="{line(mem["track"]["values"])}"><title>{e(vid)} {e(mem["label"])}</title></polyline>')
        g.append(f'<polyline class="trk {cl}" points="{line(v["median"]["values"])}"><title>{e(vid)} median track</title></polyline>')
        if v["deploy"]:
            x, y = P(*v["deploy"]["values"])
            g.append(f'<circle class={cl} cx="{x:.1f}" cy="{y:.1f}" r="4"><title>{e(vid)} deploy</title></circle>'
                     f'<text x="{x + 6:.1f}" y="{y - 6:.1f}">{e(vid)}</text>')
    for vid, ws in m["windows"].items():
        for w in ws:
            x, y = P(*w["position"]["values"])
            g.append(f'<circle class="win trk" cx="{x:.1f}" cy="{y:.1f}" r="8"><title>{e(vid)} stage-3 window {w["label"]}</title></circle>'
                     f'<text x="{x + 10:.1f}" y="{y + 4:.1f}">{w["label"]}</text>')
    if m["ship"]:
        x, y = P(*m["ship"]["values"])
        g.append(f'<rect class=ship x="{x - 5:.1f}" y="{y - 5:.1f}" width="10" height="10" transform="rotate(45 {x:.1f} {y:.1f})">'
                 f'<title>ship</title></rect><text x="{x + 8:.1f}" y="{y + 14:.1f}">ship</text>')
    return (f'<svg viewBox="0 0 780 {(y1 - y0) * s + 60:.0f}" role=img aria-label="Mission map: ship, deploy points, tracks and stage-3 windows">'
            f'{"".join(g)}</svg><p class=muted>Thick line: median track over members. Thin lines: a few members (dashed: failed). '
            "Square: ship. Dot: deploy point. Ring: stage-3 window."
            + (f" Shaded dashed outline: reach map (where the vehicle can get to within {reach['horizon']['value']:g} h of the deploy, in the currents at "
               "the deploy time)." if rch else "") + "</p>")


def _reach_html(r: dict[str, Any]) -> str:
    e = html.escape
    if not r["available"]:
        return f"<p class=warn>Reach map not drawn: {e(r['reason'])}</p>"
    h = f"<p>Reach map: fastest routes within {_n(r['horizon'])} of the deploy, through the environment's currents at the deploy time.</p><ul>"
    for vid, d in r["vehicles"].items():
        h += (f"<li>{e(vid)}: " + (f"farthest reachable cell {_n(d['max_range_km'])} from {_n(d['deploy'])} at {_n(d['speed'])} {e(d['speed_kind'])} "
                                    f"({e(d['speed_from'])}; {e(d['current_band'])}), largest current on the grid {_n(d['flow_max'])}, "
                                    f"outline {_n(d['polygon'])}"
                                    if d["available"] else f"not drawn. {e(d['reason'])}"))
    return h + "</ul>"


def _map_html(m: dict[str, Any], reach: dict[str, Any]) -> str:
    if not m["available"]:
        return _svg(m, reach)
    e = html.escape
    tracks = "".join(f"<li>{e(v)}: median track {_n(d['median'])}" + "".join(f"; {e(x['label'])} {_n(x['track'])}" for x in d["members"])
                     for v, d in m["vehicles"].items())
    wins = "".join(f"<li>{e(v)} {w['label']}: {_n(w['t'])} at {_n(w['position'])}" for v, ws in m["windows"].items() for w in ws)
    gone = f"<p class=warn>Stage-3 window positions are not shown: {e(m['windows_missing'])}.</p>" if m.get("windows_missing") else ""
    return f"{_svg(m, reach)}<ul>{tracks}</ul><p>Mission box {_n(m['box'])}; ship {_n(m['ship'])}.</p>{gone}<ul>{wins}</ul>{_reach_html(reach)}"


def _env_html(env: dict[str, Any]) -> str:
    e = html.escape
    h = f"<p>{e(env['how'])}</p>" if "how" in env else ""
    h += f"<p class=warn>Forcing at the worst windows is not shown: {e(env['forcing_missing'])}.</p>" if env.get("forcing_missing") else ""
    for vid, d in env["vehicles"].items():
        if not d.get("available", True):                                  # older reports have no flag; round 7, M-11
            h += f"<p class=warn><b>{e(vid)}</b>: {e(d['reason'])}.</p>"
            continue
        h += (f"<p><b>{e(vid)}</b>: 10 m wind {_n(d['wind10'])}; Hs {_n(d['hs'])}; surface current {_n(d['current'])}; at times {_n(d['t'])}."
              + (f" {e(d['dropped'][0].upper() + d['dropped'][1:])}." if d.get("dropped") else "") + "</p>")
    for vid, d in env["forcing_at_windows"].items():
        rows = "; ".join(f"{_n(w['t'])}: {_n(w['forcing'])} ({e(w['forcing']['basis'])})" for w in d["windows"])
        fl = d.get("failed")
        h += (f"<p><b>{e(vid)}</b>, {e(d['quantity'])} at the worst windows (each window is the record of the strongest analysis-field forcing; "
              f"it is not the instant a member failed): {rows}."
              + (f" {_n(fl['n'])} failed in all, the first at {_n(fl['first'])} and the last at {_n(fl['last'])}." if fl else "")
              + "</p>")
        if d.get("surfaced"):
            h += (f"<p class=muted>A glider sees this surface current only while it is at the surface: it surfaced {_n(d['surfaced'])} of the run (the mean "
                  "over all records and members, not the share of this window); "
                  "its station loss follows the flow over the depth it dives through, not this value, so the window ranked by surface current is a guide "
                  "to the "
                  "forcing, not the worst case for the glider.</p>")
    return h


def _window_html(w: dict[str, Any]) -> str:
    e = html.escape
    ck = "".join(f"<tr><td>{e(c['name'])}<td>{'pass' if c['ok'] else '<b>FAIL</b>'}<td>{_n(c['value'])}<td>{_n(c['limit'])}<td>{e(c['note'])}</tr>"
                 for c in w["checks"])
    co = ", ".join(f"{e(k)} {_n(x)}" for k, x in w["coefficients"].items())
    use = "used in the refit" if w["used_in_refit"] else f"not used in the refit: {e(str(w['not_used_because']))}"
    state = ("passed its self-checks" if w["ok"] else ("diverged and was cut" if w["diverged"] else "was cut at the time limit") if w["cut"]
             else "failed its self-checks" if w["checks"] else "did not run" if w["error"] else "failed with no check recorded")
    raised = "n/a" if w["nu_raised"] is None else "yes" if w["nu_raised"] else "no"
    why = "".join(f"<li>{e(x)}" for x in w["reasons"])
    return (f"<div class=card><b>{w['label']}</b> {state}; {use}"
            + (f". Reason: {e(str(w['error']))}" if w["error"] else "")
            + (f". At {_n(w['t'])}" if w["t"] else f". Time not shown: {e(w['t_missing'])}" if w.get("t_missing") else "")
            + (f". Coefficients: {co}" if co else "")
            + (f"<p class=warn>{e(w['cut_statement'])}</p>" if w["cut"] else "")
            + f"<p class=muted>Cells per boundary-layer thickness: {_n(w['cells_per_delta'])} (BRIEF 2.6: 5 to 10); lattice viscosity raised: {raised}.</p>"
            + (f"<ul>{why}</ul>" if why else "")
            + f"<div class=scroll><table><tr><th>Check<th>Result<th>Value<th>Limit<th>Note</tr>{ck}</table></div></div>")


def _stage3_html(s: dict[str, Any]) -> str:
    e = html.escape
    h = f"<div class=warn><p class=big>{e(s['label'])}</p></div>" if s["cpu_fallback"] else f"<p class=big>{e(s['label'])}</p>"
    h += f"<p>Backend {e(s['backend'])} at {_n(s['rate'])} ({e(s['rate_source'])}).</p>"
    h += f"<p class=warn>{e(s['reach']['note'])}</p>" if s["reach"]["note"] else ""
    for r in s["reach"]["windows"]:
        if r["reason"] or not r["reachable"]:
            h += (f"<p class=muted>LES window {e(r['window'])}: " + ("reaches" if r["reachable"] else "does not reach") + " the physical lattice viscosity in "
                  f"its slice of the budget; {'run' if r['runs'] else 'not run'}. {e(r['reason'] or '')}</p>")
    if not s["available"]:
        return h + f"<p class=warn>{e(s['reason'])}</p>"
    for vid, rows in s["vehicles"].items():
        rf = s["refit"].get(vid)
        h += f"<h3>{e(vid)}</h3>"
        if rf:
            d = rf["drag"]
            h += f"<p>Refit: {'used' if rf['used'] else 'not used'}" + (f" ({e(rf['reason'])})" if rf["reason"] else "")
            chg = f", change vs baseline model {_n(d['change_vs_hangar'])}" if "change_vs_hangar" in d else ""       # a node of report.json: printed
            h += (f"; drag multiplier mean {_n(d['mean'])}, sigma {_n(d['sigma'])}{chg}" if "mean" in d and "sigma" in d else "") + ".</p>"
        h += "".join(_window_html(w) for w in rows)
    return h


def _chance(c: Any) -> str:
    """How often a calibrated emulator misses the coverage gate by chance on this many held-out points; empty for older runs."""
    return "" if c is None else f" (a calibrated emulator misses it by chance with probability {_n(c)} on this many held-out points)"


def _emulator_html(m: dict[str, Any]) -> str:
    e = html.escape
    note = f"<p class=warn>Plan: {e(m['plan_note'])}</p>" if m["plan_note"] else ""
    if m.get("run_note"):
        note += f"<p class=warn>This run: {e(m['run_note'])}</p>" if m["plan_note"] else f"<p class=muted>This run: {e(m['run_note'])}</p>"
    if not m["available"]:
        return f"<p class=warn>{e(m['reason'])}</p>{note}"
    h = note
    for vid, v in m["vehicles"].items():
        if not v["trained"]:
            of = f" ({_n(v['rows'])} of this {'scope' if v.get('scope') else 'class'}.)" if "rows" in v else ""
            h += f"<p><b>{e(vid)}</b>: not trained. {e(v['reason'])}{of}</p>"
            continue
        raw = v["coverage_raw_p"] or {}
        sc = "; ".join(f"{e(k)} RMSE {_n(x)}, "
                       + (f"coverage on the calibration scale (clipped logit) {_n(v['coverage'][k])}; on the raw P scale {_n(raw[k])}, where a target of "
                          "exactly 0 or 1 cannot be inside the interval" if k in raw else f"coverage {_n(v['coverage'][k])}")
                       + f" (nominal {_n(v['nominal'])})" for k, x in v["rmse"].items())
        kind = f" ({e(v['scope'] or v['cls'])} emulator)" if v["scope"] or v["cls"] else ""
        h += f"<p><b>{e(vid)}</b>{kind}: trained on {_n(v['n_train'])}, scored on {_n(v['n_test'])} held-out; {sc}.</p>"
        a = v["acceptance"]
        if a:

            def ok(b: Any) -> str:
                return "met" if b else "<b>MISSED</b>"

            fr = a["fresh"]
            h += (f"<p class=muted>BRIEF 2.7 acceptance: P(fail) RMSE against the true P(fail) {_n(a['rmse_debiased'])} in sample &le; "
                  f"{_n(a['limits']['rmse'])} {ok(a['rmse_ok'])}{' (on the larger of this and the fresh-draw figure below)' if fr else ''} "
                  f"(the held-out RMSE against the member-count targets, less their own "
                  f"Monte-Carlo noise {_n(a['noise_floor_rmse'])} in quadrature); coverage within {_n(a['limits']['coverage'])} of nominal "
                  f"{ok(a['coverage_ok'])}{_chance(a.get('coverage_chance_fail'))}; query {_n(a['query_ms'])} "
                  f"&le; {_n(a['limits']['query_ms'])} {ok(a['query_ok'])}; {_n(a['rows'])} of this {'scope' if v.get('scope') else 'class'}.</p>")
            if v["used"] is False:
                h += f"<p class=warn><b>Not used for answers: Stage 1 answered instead.</b> {e(v['unused_reason'] or '')}</p>"
            h += ("<p class=muted>Fresh-draw check: " + (
                f"{_n(fr['points'])} re-run on {_n(fr['n_members'])} that no training row used; the emulator's RMSE against them "
                f"{_n(fr['rmse'])}, {_n(fr['rmse_debiased'])} less their own noise {_n(fr['noise_floor'])}; the RMSE limit is judged on the larger of this "
                "and the in-sample figure." if fr else "no held-out point of this run's variants could be re-run, so the RMSE limit is judged on the in-sample "
                "figure alone.") + (f" {e(a['draws'])}" if a["draws"] else "") + "</p>")
    d = m["design"]
    if d:
        own = (" (its own share and the seconds of stages 1 and 1b the plan does not price)" if d["stage1_unpriced"]
               else " (the share of stage 1b included, since no vehicle was refit)" if d["stage1b_free"] else "")
        h += (f"<p>Training table {e(d['table'])}: {_n(d['table_rows'])}, {_n(d['rows_added'])} added by this run. "
              f"Variant runs of the mission: {_n(d['variants'])} "
              f"({_n(d['variant'])} each, from {e(d['variant_source'])}) were charged {_n(d['spent'])} of planned cost against the emulator share "
              f"{_n(d['share'])}, of which {_n(d['train_budget'])} is for them{own}; "
              f"the flip search was charged {_n(d['flip_spent'])} of planned "
              "Stage-1 cost (a planned charge, not a measurement: each stage's measured time is under Machine and budget).</p>")
        if d["variants"]["value"] == 0:
            h += (f"<p class=warn>No variant run fitted: one costs {_n(d['variant'])}, more than the {_n(d['train_budget'])} they may use, so this run "
                  "added only its own rows to the table and no emulator can be trained from it at this budget; a class is trained only from rows the "
                  "table already holds. Every EMULATED answer comes from a trained emulator, so none is shown unless one was trained.</p>")
    return h


def _machine_html(m: dict[str, Any]) -> str:
    e = html.escape
    cost = "".join(f"<tr><td>{e(v)}<td>{_n(c['s_per_batch_day'])} + {_n(c['s_per_member_day'])}"
                   f"<td>{'measured' if c['measured'] else '<b>NOT MEASURED</b>'}: {e(c['source'])}</tr>" for v, c in m["member_costs"].items())
    wall = "".join(f"<tr><td>{e(s)}<td>{_n(n)}</tr>" for s, n in m["wall_s"].items())
    ver = ", ".join(f"{e(k)} {e(str(v))}" for k, v in m["versions"].items())
    mc = m["machine"]
    where = f"{e(str(mc['host']))}, {_n(mc['cpus'])}, bench id {e(str(mc['bench_id']))}" if mc else "unknown"
    warn = f"<p><b>Note:</b> {e(mc['warning'])}.</p>" if mc and mc.get("warning") else ""
    plan = "; ".join(f"{e(k)} {_n(n)}" for k, n in m["plan"].items())
    tm = m.get("timing") or {}
    s1, vr = tm.get("stage1"), tm.get("variants")
    took = ""
    if s1:
        basis = f" ({e(s1['basis'])})" if s1["basis"] else ""
        took += f"<p>Stage 1: planned {_n(s1['planned'])}, measured {_n(s1['measured'])}{basis}.</p>"
    if sv := tm.get("stage1b_sensitivity"):
        took += ("<p>Stage 1b sensitivity case (the USV again under the brief's VPP bias): planned none, it is charged to no share; "
                 f"measured {_n(sv['measured'])}.</p>")
    if vr:
        took += f"<p>Emulator variant runs: {_n(vr['runs'])}, planned {_n(vr['planned'])}, measured {_n(vr['measured'])}.</p>"
    if tot := tm.get("total"):
        over = tot["times"]["value"] > 1
        causes: list[str] = []
        if s1 and s1["measured"]["value"] > s1["planned"]["value"]:
            causes.append(f"stage 1 took {_n(s1['measured'])} against {_n(s1['planned'])} planned")
        if sv:
            causes.append(f"the stage 1b sensitivity case took {_n(sv['measured'])}, which no share of the plan pays for")
        took += (f"<p>{'<b>Over the budget.</b> ' if over else ''}The stages took {_n(tot['took'])} in all (the ingest and the report stage are not counted) "
                 f"against the budget of {_n(tot['budget'])}: {_n(tot['times'])}."
                 + (f" Known causes in this run: {'; '.join(causes)}." if over and causes else "") + "</p>")
    ing = (f"<p class=muted>Ingest took {_n(m['wall_s']['ingest'])}: it is not counted against --budget (a download over the network is a separate step, "
           "RUNBOOK 4, whose duration depends on the link).</p>") if "ingest" in m["wall_s"] else ""
    return (f"<pre>{e(m['describe'])}</pre><div class=scroll><table><tr><th>Vehicle<th>Cost per mission day (s per batch + s per member)"
            f"<th>Source</tr>{cost}</table></div>"
            f"<div class=scroll><table><tr><th>Stage<th>Wall time</tr>{wall}</table></div><p class=muted>{e(m['report_stage'])}.</p>{ing}"
            f"<p>Plan: {plan}. ArduCopter SITL is not part of the pipeline; it runs only as the slow receipts (<code>UAS SITL vs our controller</code>, "
            f"<code>UAS sortie</code>).</p>{took}"
            f"<p>Code: git {e(', '.join(m['git_sha']))}. Machine: {where}.</p>{warn}<p class=muted>{ver}</p>")


def _assumed_html(a: dict[str, Any]) -> str:
    e = html.escape
    rows = "".join(f"<tr><td>{e(f)}<td>{_n(n)}</tr>" for f, n in a["by_file"].items())
    off = ", ".join(f"{e(f)} {_n(n)}" for f, n in a["not_used_by_file"].items())
    off = (f"<p class=muted>Listed in the credibility report, but not used by this mission (a platform or vehicle class it does not fly), "
           f"and not counted above: {off}.</p>") if off else ""
    fac = "".join(f"<tr><td>{e(f['name'])}<td>{e(f['level'])}</tr>" for f in a["factors"])
    lst = "".join(f"<li><a href='{e(i['href'])}'><code>{e(i['id'])}</code></a> ({e(i['kind'])}{'' if i['used'] else ', ' + credibility.not_used_note(i)}) "
                  f"{e(i['value'])} {e(i['unit'])}" for i in a["items"])
    return (f"<p>{_n(a['total'])} of the {_n(a['catalogue'])} in the catalogue are used by this mission, are assumed or are priors, not measurements, "
            f"and verdicts depend on them. Full detail: <a href='credibility.html'>credibility report</a> (levels, V&amp;V 20 table, limitations).</p>"
            f"<div class=scroll><table><tr><th>File<th>Inputs</tr>{rows}</table></div>{off}"
            f"<div class=scroll><table><tr><th>NASA-STD-7009B factor<th>Level</tr>{fac}</table></div>"
            f"<details><summary>All assumed inputs</summary><ul>{lst}</ul></details>")


def _receipts_html(rows: list[Any]) -> str:
    e = html.escape
    body = "".join(f"<tr id='{_rid(r['id'])}'><td><code>{e(r['id'])}</code><td>{e(r['kind'])}"
                   f"<td>{'ok' if r['ok'] else {'stale': 'stale', 'not_run': 'not run'}.get(r['state'], '<b>FAILED</b>')}<td>{e(r['got'])}<td>{e(r['limit'])}"
                   f"<td><code>{e(r['sha256'][:16])}</code><td><a href='../{e(r['ledger'])}'>ledger</a></tr>" for r in rows)
    return f"<div class=scroll><table><tr><th>Receipt<th>Kind<th>Status<th>Value<th>Limit<th>sha-256<th>Ledger</tr>{body}</table></div>"


def _sanity_html(sn: dict[str, Any]) -> str:
    e = html.escape
    if not sn["applies"]:
        return f"<h2>Sanity check against the brief</h2><p class=muted>{e(sn['reason'])}</p>"
    rows = "".join(f"<tr><td>{e(r['id'])}<td>{e(r['expected'])}<td>{_badge(r['observed'])} {_n(r['p_fail'])}"
                   f"<td>{'cannot be checked from the verdict' if r['agrees'] is None else 'yes' if r['agrees'] else '<b>NO</b>'}"
                   f"{'<br><span class=muted>' + e(r['detail']) + '</span>' if r['detail'] else ''}</tr>" for r in sn["rows"])
    return (f"<h2>Sanity check against the brief</h2><p class=muted>{e(sn['note'])}</p><div class=scroll><table>"
            f"<tr><th>Vehicle or link<th>Brief expects<th>This run<th>Agrees</tr>{rows}</table></div>")


def render(rep: dict[str, Any]) -> str:
    """The page of `rep`. Every number node is printed through `_n`, which tags its span with the node's path in `rep` (what `check_rendered` reads back)."""
    _register(rep)
    try:
        return _render(rep)
    finally:
        _PATHS.clear()
        _OMITTED.clear()


def _render(rep: dict[str, Any]) -> str:
    e = html.escape
    m = rep["mission"]
    rows = "".join(f"<tr><td><a href='#v-{e(i)}'>{e(i)}</a><td>{_badge(d['verdict'])}{_undecided_badge(d)}<td>{_n(d['p_fail'])}<td>{_n(d['n'])}"
                   f"<td>{_n(d.get('frac_beyond_horizon') or d.get('frac_out_of_range'))}</tr>" for i, d in {**rep["vehicles"], **rep["links"]}.items())
    bad = rep["traceability_problems"]
    by = {st: [r["id"] for r in rep["receipts"] if r["state"] == st] for st in ("fail", "stale", "not_run")}
    tr = (f"<p class=warn>Traceability problems: {e('; '.join(bad))}</p>" if bad
          else "<p class=muted>Traceability check: every number links to a receipt, which is a hashed ledger output, a ledger check, "
               "or a group of model receipts. A link is provenance, not a pass.</p>")
    tr += (f"<p class=warn>The ledgers of this run do not match its files, so the numbers below may not be what the stages produced (<code>python -m cafe.pm "
           f"audit --ledgers-only</code> lists them): {e('; '.join(rep['ledger_problems'][:5]))}"
           f"{' and ' + str(len(rep['ledger_problems']) - 5) + ' more' if len(rep['ledger_problems']) > 5 else ''}.</p>" if rep["ledger_problems"] else "")
    tr += f"<p class=warn>{e(rep['subgrid']['statement'])}</p>" if rep["subgrid"]["statement"] else ""
    tr += f"<p class=muted>Sub-grid calibration used by the stages after stage 3: {e(rep['subgrid']['source'])}.</p>"
    sw = rep["subgrid"].get("switches")
    left = " (left out of the mission: on by default)"
    names = {k: k.replace("_", " ").replace("sde", "SDE") for k in (sw or {})}
    tr += (("<p class=muted>Sub-grid switches: " + ", ".join(f"{names[k]} {'on' if x['on'] else 'off'}{left if x['defaulted'] else ''}" for k, x in sw.items())
            + ".</p>") if sw else "")
    n = len(rep["receipts"])
    tr += (f"<p class=warn>{len(by['fail'])} of {n} receipts below failed a check and are marked FAILED: {e('; '.join(by['fail']))}.</p>" if by["fail"] else "")
    tr += (f"<p class=warn>{len(by['stale'])} of {n} are stale (made by other code; rerun <code>python -m cafe.pm receipts</code>): "
           f"{e('; '.join(by['stale']))}.</p>" if by["stale"] else "")
    tr += (f"<p class=warn>{len(by['not_run'])} of {n} were not run: {e('; '.join(by['not_run']))}.</p>" if by["not_run"] else "")
    inputs = e("; ".join(i["ref"] for i in m["data_consumed"]["inputs"]) or "none recorded")
    body = (f"<h1>{e(m['name'])}: pre-mission report</h1><p>{e(m['description'])}</p>"
            f"<p class=muted>Window {e(m['window']['start'])} to {e(m['window']['end'])}; seed {_n(m['seed'])}; verdicts from {e(rep['verdict_source'])}. "
            "In the text, <b>L</b> opens the ledger of the stage that produced a number and <b>R</b> its row in the receipts table. "
            f"Inputs read: {inputs} ({e(m['data_consumed']['variables'])}).</p>{tr}"
            "<p><a href='credibility.html'>Credibility report</a> | <a href='report.json'>report.json</a></p>"
            "<h2>Verdicts</h2><div class=scroll><table><tr><th>Vehicle or link<th>Verdict<th>P(fail)<th>Members"
            f"<th>Beyond radio horizon or out of acoustic range</tr>{rows}</table></div>"
            f"{_contribution_html(rep['contribution'])}"
            f"<p class=muted>{e(rep['sensitivity_scope']['text'])}</p>"
            + "".join(f"<div id='v-{e(i)}'>{_vehicle_html(i, d)}</div>" for i, d in rep["vehicles"].items())
            + "".join(f"<div id='v-{e(i)}'>{_link_html(i, d)}</div>" for i, d in rep["links"].items())
            + _sanity_html(rep["sanity"])
            + f"<h2>Map</h2>{_map_html(rep['map'], rep['reach'])}<h2>Environment along the tracks</h2>{_env_html(rep['environment'])}"
            f"<h2>Stage 3 and refit</h2>{_stage3_html(rep['stage3'])}<h2>Emulator</h2>{_emulator_html(rep['emulator'])}"
            f"<h2>Machine and budget</h2>{_machine_html(rep['machine'])}<h2>Assumed inputs</h2>{_assumed_html(rep['assumed_inputs'])}"
            f"<h2 id=receipts>Receipts</h2>{_receipts_html(rep['receipts'])}")
    return credibility.page(f"{m['name']} report", body)


def _token(text: str) -> re.Pattern[str]:
    """`text` as a whole token: not the tail of a longer number or word before it ("0 members" is not in "10 members"), nor the head of one after."""
    return re.compile(r"(?<![\w.\-])" + re.escape(html.escape(text)) + r"(?!\w|\.\d)")


PRINTED = re.compile(r'<span class=n>([^<]*)<a class=lk[^>]* data-path="([^"]*)"')
INSTANCE = re.compile(r"(?:(?<=vehicles\.)|(?<=links\.)|(?<=windows\.)|(?<=forcing_at_windows\.)|(?<=refit\.))[^.\[]+|\[\d+\]")     # an id or index


def _register(rep: dict[str, Any]) -> None:
    """Fill `_PATHS` with the path of every number node of `rep`."""
    _PATHS.clear()
    for kind, path, node in _walk(rep):
        if kind == "node":
            _PATHS.setdefault(id(node), []).append(path)


def _omitted(rep: dict[str, Any]) -> set[str]:
    """The report.json paths the page leaves out of `rep`, as its conditional printers say (`_omit`): the printers are run over `rep`'s own nodes and what they
    registered is returned. A rep without links, or a link without a `granularity`, leaves nothing out. A new conditional print is called here."""
    _register(rep)
    _OMITTED.clear()
    try:
        for k in (rep.get("links") or {}).values():
            if isinstance(k, dict) and isinstance(k.get("granularity"), dict):
                _never_required_html(k["granularity"], k.get("k_fail"))
        return set(_OMITTED)
    finally:
        _PATHS.clear()
        _OMITTED.clear()


def check_rendered(rep: dict[str, Any], html_text: str) -> list[str]:
    """The HTML is rendered from the JSON; this catches a section that drops a number. Every number node's text is in the page as a whole token. And `_n`
    tags each span with the node's path in report.json (round 10, M-27: presence alone let a card that stopped printing "0 members" pass because 28
    others print it), so a node must also be printed under its own path when the page prints that shape of path for another vehicle, link or window
    (`vehicles.*.modes.battery`). A shape the page prints nowhere is not asked for: a few nodes are in report.json only (the drawn map's deploy points).
    The three counts of a link's `granularity` (never required, members, needed) are the one conditional print: the card says them only where some member never
    needed the link, so for a link whose count is 0 they are not asked for, and a run with one partly-needed link and one fully-needed one does not fail its own
    check (round 20: it did, on the second link's `0 members`, since round 19). Round 21, M-6: what is not asked for is what the printer itself says it left
    out (`_omitted`), not a second statement of its condition."""
    printed: dict[str, set[str]] = {}
    for text, paths in PRINTED.findall(html_text):
        for p in json.loads(html.unescape(paths)):
            printed.setdefault(p, set()).add(html.unescape(text))
    shapes = {INSTANCE.sub("*", p) for p in printed}
    quiet = _omitted(rep)
    bad = []
    for kind, path, node in _walk(rep):
        if kind != "node" or path in quiet:
            continue
        t = _txt(node)
        if not _token(t).search(html_text) or (INSTANCE.sub("*", path) in shapes and t not in printed.get(path, ())):
            bad.append(f"{path}: {t!r} is not in the HTML")
    return bad


def write(run_dir: str | pathlib.Path, mission: dict[str, Any], plan: dict[str, Any], env: Any = None) -> list[pathlib.Path]:
    """Write credibility.{html,json}, then report.json and index.html. Returns every path written, for the report ledger."""
    run = pathlib.Path(run_dir)
    cred = credibility.write(run)
    rep = build(run, mission, plan, env)
    j, h = run / "report" / "report.json", run / "report" / "index.html"
    config.write_json(j, rep, indent=1, allow_nan=False)
    config.write_text(h, render(rep))
    return [h, j, *cred]


def self_checks(run_dir: str | pathlib.Path) -> dict[str, list[str]]:
    """The two checks the report stage records, run on the files `write` left in `run_dir/report`: each name -> its problems (empty when it holds).
    `s_report` ledgers them; `report --run` runs them before it re-records the report outputs."""
    run = pathlib.Path(run_dir)
    rep = load_json((run / "report" / "report.json").read_text())
    return dict(report_traceable=check_traceability(rep), report_html_matches_json=check_rendered(rep, (run / "report" / "index.html").read_text()))
