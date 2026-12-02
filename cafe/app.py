"""HTTP API + static UI. Long work runs as subprocesses that write status files, so the API stays
responsive and jobs survive a restart.

    uvicorn cafe.app:app --host 0.0.0.0 --port 8000
"""
import csv, datetime as dt, io, json, math, os, pathlib, re, shutil, subprocess, sys, threading, time, uuid
from typing import Optional
import numpy as np
import trimesh
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from cafe import atomic, geom, shapes, story, env as envm
from cafe.pm.jsonio import finite_real, load_json   # stdlib only: the live image has no pyyaml, which `cafe.pm.config` imports

SHAPE_SAMPLES = {     # TEPEX-style examples built from simplified shapes (validation hulls come from geom.SAMPLES)
    "petrel": ("glider", dict(name="Petrel", kind="uuv", power_w=30, battery_wh=1000, hotel_w=0.6, buoyancy_cc=400,
                              material="al6061", wall_mm=7.0, structure="shell", note="example buoyancy glider (Slocum class)")),
    "tern": ("monohull", dict(name="Tern", kind="usv", mass=150, power_w=600, battery_wh=3000, hotel_w=25, prop_d=0.10,
                              material="gfrp", wall_mm=5.0, structure="shell", design_category="C",
                              note="example 2.5 m electric workboat USV")),
}

WORK = pathlib.Path(os.environ.get("CAFE_WORK", "/work"))
DESIGNS, MISSIONS = WORK / "designs", WORK / "missions"
STATIC = pathlib.Path(__file__).parent / "static"
KINDS = ("uuv", "usv", "uav")
app = FastAPI(title="cafe")
app.add_middleware(GZipMiddleware, minimum_size=1000)    # a mission's result is 0.4 to 1.3 MB of JSON: uncompressed it took 43 s to reach a laptop over the lab network (final review L-1)


@app.exception_handler(ValueError)
def _bad_input(request, e):
    # the simulator raises ValueError for anything it can't honestly do with the input; that is the
    # caller's 400, not our 500
    return JSONResponse(status_code=400, content=dict(detail=str(e)))


def _read(p, default=None):
    """The one place the app reads one of its files. A NaN or Infinity token (which Python's `json` reads and writes, and which the response encoder
    refuses: a hangar result with a direction that has no GCI was an error page, round 21, M-12) is read as null, as `hangar` now writes it."""
    try:
        return load_json(pathlib.Path(p).read_text(), parse_constant=lambda _: None)
    except (FileNotFoundError, ValueError):                       # JSONDecodeError, an oversized integer and nesting too deep (`load_json`) are ValueErrors
        return default


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "drone"


# Jobs (characterizations, missions, emulations) are run by cafe.worker in its own container; the API only
# writes their files with state "queued", so restarting the API never kills a running job.


@app.on_event("startup")
def _startup():
    DESIGNS.mkdir(parents=True, exist_ok=True)
    MISSIONS.mkdir(parents=True, exist_ok=True)
    EMU.mkdir(parents=True, exist_ok=True)
    for key, (shape, spec) in SHAPE_SAMPLES.items():
        _sample(DESIGNS / f"sample-{key}", lambda t, shape=shape, spec=spec: _make_shape_design(t, shape, shapes.defaults(shape), dict(spec, sample=True)))
    for key, s in geom.SAMPLES.items():
        if s.get("hangar", True):
            _sample(DESIGNS / f"sample-{key}", lambda t, s=s: _make_geom_sample(t, s))


def _sample(d, build):
    """An example design that is not there with its spec.json is built (a restart or a full disk between the folder and the spec leaves a half-made one that
    the list skips and that nothing rebuilt, so every sample mission failed: final review D-10). It is built beside the designs folder (the worker looks only inside
    it) and renamed into place, so the worker and the list never see it half-made."""
    if (d / "spec.json").exists():
        return
    shutil.rmtree(d, ignore_errors=True)
    tmp = d.parent.parent / ".building" / d.name
    shutil.rmtree(tmp, ignore_errors=True)
    build(tmp)
    os.replace(tmp, d)


def _make_geom_sample(d, s):
    d.mkdir(parents=True)
    s["make"]().export(d / "mesh.stl")
    atomic.write_json(d / "spec.json", dict(s["spec"], kind=s["kind"], sample=True, units="m"))
    atomic.write_json(d / "status.json", dict(state="queued", step="waiting", progress=0.0, updated=time.time()))


# ------------------------------------------------------------------ designs

def _design_summary(d):
    spec = _read(d / "spec.json", {})
    st = _read(d / "status.json", {})
    res = _read(d / "result.json", {})
    perf = res.get("performance") or res.get("estimates") or {}
    return dict(id=d.name, name=spec.get("name", d.name), kind=spec.get("kind"), sample=spec.get("sample", False), shape=spec.get("shape"), layout=spec.get("layout"),
                status=st.get("state"), step=st.get("step"), progress=st.get("progress", 0),
                mass=spec.get("mass"), power_w=spec.get("power_w"), battery_wh=spec.get("battery_wh"),
                cruise=perf.get("cruise"), vmax=perf.get("vmax"), errors=res.get("errors") or st.get("errors"),
                warnings=_warnings(res))


GRID = "CFD grid study"      # how `hangar.grid_warning`'s sentences start


def _warnings(res):
    """A design's stored warnings, with the grid warning as the code reads the stored CFD NOW: a study stored before its refinement ratio was has no
    grid index since the final review (`vehicle.grid_index`), and the mission already spreads its drag as an estimate's, so the page says it and what to
    do without waiting for the setup to be run again (which is the remedy). A stored grid sentence is replaced by today's only when today's could be
    worked out: with no stored CFD, or one that cannot be read (any error: one damaged record must not take the list of designs down), the stored
    warnings stand as they are."""
    stored = list(res.get("warnings") or [])
    if not isinstance(res.get("hangar"), dict):
        return stored
    from cafe import hangar
    try:
        now = hangar.grid_warning(res["hangar"])
    except Exception:
        return stored
    return [w for w in stored if not (isinstance(w, str) and w.startswith(GRID))] + ([now] if now else [])


@app.get("/api/designs")
def list_designs():
    out = []
    for d in sorted(DESIGNS.glob("*")):
        if not (d / "spec.json").exists():
            continue
        try:   # one damaged record must not take the whole hangar down
            out.append(json.loads(json.dumps(_design_summary(d), allow_nan=False)))
        except Exception:      # any error of one record (a result.json that is a list is an AttributeError, not a ValueError)
            out.append(dict(id=d.name, name=d.name, status="failed", errors=["this design's files are damaged"]))
    return out


SPEC_FIELDS = dict(mass=float, power_w=float, battery_wh=float, hotel_w=float, prop_d=float, wall_mm=float,
                   rotors=int, wheelbase=float, appendage_factor=float, cells=int, buoyancy_cc=float, dive_m=float,
                   top_m=float, wing_span=float, wing_chord=float, hull_d=float, fin_area=float, rudder_area=float, mass_travel=float, pump_s=float, skeg_area=float)
SPEC_CHOICES = dict(structure=("shell", "solid"), design_category=("A", "B", "C", "D"), layout=("torpedo", "glider", "vectored6"),
                    units=("auto", "mm", "cm", "m", "in"), forward=("+x", "-x", "+y", "-y", "+z", "-z"),
                    up=("+x", "-x", "+y", "-y", "+z", "-z"), kind=KINDS)
SPEC_TEXT = ("name", "note")


def clean_spec(s, need):
    """The trust boundary for a design spec: known keys only, numbers finite and positive (hotel load and
    top depth may be 0), choices from their lists. Anything else is a 400, never a crash mid-characterization."""
    if not isinstance(s, dict):
        raise HTTPException(400, "spec must be a JSON object")
    from cafe import fea
    out = {}
    for k, v in s.items():
        if v in (None, ""):
            continue
        if k in SPEC_FIELDS:
            if isinstance(v, bool) or not isinstance(v, (int, float, str)):
                raise HTTPException(400, f"{k} must be a number")
            try:
                v = SPEC_FIELDS[k](float(v))
            except (ValueError, OverflowError):
                raise HTTPException(400, f"{k} must be a number")
            if not math.isfinite(v) or v < 0 or (v == 0 and k not in ("hotel_w", "top_m")):
                raise HTTPException(400, f"{k} must be a finite number above 0" + (" (or 0)" if k in ("hotel_w", "top_m") else ""))
        elif k in SPEC_CHOICES:
            if v not in SPEC_CHOICES[k]:
                raise HTTPException(400, f"{k} must be one of {', '.join(SPEC_CHOICES[k])}")
        elif k == "material":
            if v not in fea.MATERIALS:
                raise HTTPException(400, f"material must be one of {', '.join(fea.MATERIALS)}")
        elif k in SPEC_TEXT:
            v = str(v)[:200]
        elif k == "cog":
            if not (isinstance(v, list) and len(v) == 3 and all(finite_real(x) for x in v)):
                raise HTTPException(400, "cog must be [x, y, z] in metres")
        elif k == "inertia":
            try:
                a = np.asarray(v, float) if isinstance(v, list) else None
            except (ValueError, TypeError, OverflowError):               # a ragged list, a text, an integer too large for a float
                a = None
            if a is None or a.shape != (3, 3) or not np.isfinite(a).all() or (np.diag(a) <= 0).any():
                raise HTTPException(400, "inertia must be a 3x3 matrix (kg m^2) with a positive diagonal")
        else:
            raise HTTPException(400, f"unknown spec field {k!r}")
        out[k] = v
    for k in need:
        if not out.get(k):
            raise HTTPException(400, f"{k} is required and must be positive")
    if out.get("rotors") is not None and not (3 <= out["rotors"] <= 12):
        raise HTTPException(400, "rotors must be 3 to 12")
    return out


MAX_UPLOAD = geom.MAX_MODEL_BYTES     # bytes of an uploaded model (200 MB); a larger file is a 413
PARSING = threading.Semaphore(2)      # at most two models are parsed at once: each is held in memory whole, and the box has 32 GB for everything


def _save_upload(f, dest):
    """Copy an upload to `dest` in 1 MB pieces, stopping at MAX_UPLOAD (a 413), so one upload never holds a second whole copy in memory."""
    n = 0
    with open(dest, "wb") as out:
        while chunk := f.read(1 << 20):
            n += len(chunk)
            if n > MAX_UPLOAD:
                raise HTTPException(413, f"the model file is over {MAX_UPLOAD // (1 << 20)} MB, the most one upload may be; simplify it or export a coarser mesh")
            out.write(chunk)


@app.post("/api/designs")
def create_design(mesh: UploadFile = File(...), spec: str = Form(...)):
    """A plain `def`: FastAPI runs it in its thread pool. Parsing a model (trimesh, a boolean union, gmsh) takes seconds to minutes, and as an `async def` it
    ran on the event loop and every other request waited for it (final review D-3)."""
    try:
        s = load_json(spec, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))   # no NaN/Infinity
    except ValueError as e:
        raise HTTPException(400, f"spec must be plain JSON with finite numbers ({e})")
    if not isinstance(s, dict) or s.get("kind") not in KINDS:
        raise HTTPException(400, "kind must be one of uuv (under water), usv (on water), uav (over water)")
    s = clean_spec(s, ("power_w", "battery_wh") if s["kind"] == "uuv" else ("mass", "power_w", "battery_wh"))
    suffix = pathlib.Path(mesh.filename or "m.stl").suffix.lower()
    if suffix not in (".stl", ".obj", ".ply", ".off", ".glb", ".gltf", ".step", ".stp", ".iges", ".igs", ".3mf"):
        raise HTTPException(400, f"can't read {suffix} files; use STL, OBJ, PLY, glTF, 3MF or STEP")
    did = f"{_slug(s.get('name', 'drone'))}-{uuid.uuid4().hex[:6]}"
    d = DESIGNS / did
    d.mkdir(parents=True)
    raw = d / f"upload{suffix}"
    shown = pathlib.Path(mesh.filename or "model").name[:80]        # what the user called it, never the server's path
    try:
        _save_upload(mesh.file, raw)
        with PARSING:
            m = geom.load(raw, s.get("units", "auto"), s.get("forward", "+x"), s.get("up", "+z"), s["kind"])
    except HTTPException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(400, f"couldn't read {shown}: {str(e).removeprefix(raw.name + ': ').replace(raw.name, shown)}")
    if not s.get("mass"):                               # subs and gliders are trimmed neutral
        if not m.is_watertight:
            shutil.rmtree(d)
            raise HTTPException(400, "mass is required: the model isn't a closed surface, so its displacement can't be worked out")
        s["mass"] = round(geom.RHO_SEA * m.volume, 2)
    m.export(d / "mesh.stl")
    if m.metadata.get("units_assumed"):
        s["units_assumed"] = m.metadata["units_assumed"]
    atomic.write_json(d / "spec.json", s)
    atomic.write_json(d / "status.json", dict(state="queued", step="waiting", progress=0.0, updated=time.time()))
    return _design_summary(d) | dict(extents=m.extents.round(4).tolist(), units_assumed=s.get("units_assumed"))


def _make_shape_design(d, shape, dims, spec):
    """Build a design from a simplified shape: mesh + structural parts + spec (with the shape's hints)."""
    m, parts, hints = shapes.build(shape, dims)
    d.mkdir(parents=True)
    m.export(d / "mesh.stl")
    for name, pm in parts.items():
        pm.export(d / f"part_{name}.stl")
    spec = dict(spec, **hints, shape=shape, dims=dims, kind=shapes.PARAMS[shape]["kind"], units="m")
    if spec.get("mass") in (None, "") and shapes.PARAMS[shape]["kind"] == "uuv":
        spec["mass"] = round(geom.RHO_SEA * m.volume, 2)          # trimmed neutral, as subs and gliders are
    atomic.write_json(d / "spec.json", spec)
    atomic.write_json(d / "status.json", dict(state="queued", step="waiting", progress=0.0, updated=time.time()))
    return d


@app.get("/api/shapes")
def list_shapes():
    return {k: dict(kind=v["kind"], label=v["label"], params={p: dict(label=a[0], default=a[1], min=a[2], max=a[3])
                                                               for p, a in v["params"].items()})
            for k, v in shapes.PARAMS.items()}


@app.post("/api/designs/shape")
def create_shape_design(body: dict):
    shape, dims = body.get("shape"), body.get("dims") or {}
    if shape not in shapes.PARAMS:
        raise HTTPException(400, f"shape must be one of {', '.join(shapes.PARAMS)}")
    if not isinstance(dims, dict) or any(isinstance(v, bool) for v in dims.values()):
        raise HTTPException(400, "dimensions must be numbers (metres)")
    try:
        dims = {k: float(dims.get(k, shapes.PARAMS[shape]["params"][k][1])) for k in shapes.PARAMS[shape]["params"]}
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(400, "dimensions must be numbers (metres)")
    errs = shapes.check(shape, dims)
    if errs:
        raise HTTPException(400, "; ".join(errs))
    spec = dict(body.get("spec") or {}) if isinstance(body.get("spec") or {}, dict) else None
    if spec is None:
        raise HTTPException(400, "spec must be a JSON object")
    for k in ("units", "forward", "up"):                  # meaningless for a shape (it is built in metres, nose +x)
        spec.pop(k, None)
    decided = [k for k in ("kind", "layout", "cog", "inertia") if spec.get(k) not in (None, "")]
    if decided:
        raise HTTPException(400, f"{', '.join(decided)} come from the shape; for your own values, upload a model file")
    need = ("power_w", "battery_wh") if shapes.PARAMS[shape]["kind"] == "uuv" else ("mass", "power_w", "battery_wh")
    spec = clean_spec(spec, need)
    did = f"{_slug(spec.get('name', shape))}-{uuid.uuid4().hex[:6]}"
    try:
        d = _make_shape_design(DESIGNS / did, shape, dims, spec)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _design_summary(d)


def _design_dir(did):
    if not ID_OK.match(did) or did in (".", ".."):
        raise HTTPException(404, "no such design")
    d = DESIGNS / did
    if not (d / "spec.json").exists():
        raise HTTPException(404, "no such design")
    return d


def _not_sample(d, what):
    """Example designs are what the README and every sample mission use, and re-characterizing one is hours of
    CFD that can end in different numbers: refuse here, not just in the UI."""
    if (_read(d / "spec.json") or {}).get("sample"):
        raise HTTPException(400, f"{d.name} is an example design; it can't be {what}. Make your own design instead")


@app.get("/api/designs/{did}")
def get_design(did: str):
    d = _design_dir(did)
    log = (d / "log.txt").read_text().splitlines()[-40:] if (d / "log.txt").exists() else []
    res = _read(d / "result.json", {})
    return _design_summary(d) | dict(spec=_read(d / "spec.json"), result=res, log=log)


@app.delete("/api/designs/{did}")
def delete_design(did: str):
    d = _design_dir(did)
    _not_sample(d, "deleted")
    state = (_read(d / "status.json") or {}).get("state")
    if state in ("running", "queued"):
        raise HTTPException(409, "this design is " + ("being characterized right now" if state == "running" else "waiting to be characterized")
                            + " (there is no cancel); wait for it to finish, then delete it")
    shutil.rmtree(d)
    return {"deleted": did}


@app.post("/api/designs/{did}/rerun")
def rerun_design(did: str):
    d = _design_dir(did)
    _not_sample(d, "re-run")
    if (_read(d / "status.json") or {}).get("state") in ("running", "queued"):
        raise HTTPException(409, "this design is already waiting or being characterized; it can be re-run once that has finished")
    atomic.write_json(d / "status.json", dict(state="queued", step="waiting", progress=0.0, updated=time.time()))
    return _design_summary(d)


@app.get("/api/designs/{did}/mesh")
def design_mesh(did: str, case: str = ""):
    """Display mesh (FLU metres) plus FEA von Mises per vertex for one load case (default: the worst)."""
    d = _design_dir(did)
    res = _read(d / "result.json", {}) or {}
    cases = (res.get("fea") or {}).get("cases") or []
    if not case and cases:
        case = min(cases, key=lambda c: c.get("safety_factor") or 1e9).get("key", "")
    if case and not ID_OK.match(case):
        raise HTTPException(400, "bad case")
    f = d / f"fea_{case}.npz"
    if f.exists():
        z = np.load(f)
        return dict(vertices=np.round(z["nodes"], 5).ravel().tolist(), faces=z["faces"].ravel().tolist(),
                    vm=np.round(z["vm"] / 1e6, 3).tolist())
    m = trimesh.load(d / "mesh.stl", force="mesh")
    return dict(vertices=np.round(m.vertices, 5).ravel().tolist(), faces=m.faces.ravel().tolist(), vm=None)


# ------------------------------------------------------------------ environment

def _utc_naive(t, what="t0"):
    """A date-time string as a NAIVE UTC datetime, the one reading every route takes a time through. The weather catalogue's keys are naive UTC datetimes, so an
    aware one (`...Z`, `+00:00`, which Python 3.12 reads) was a TypeError at the first `t - t0` and a 500 (or a mission that failed in the worker): a value with a
    zone is converted to UTC and loses it; one that does not parse is a 400."""
    try:
        t = dt.datetime.fromisoformat(t)
        return t.astimezone(dt.timezone.utc).replace(tzinfo=None) if t.tzinfo else t
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(400, f"{what} must be a date and time such as 2023-03-07T17:00 (UTC)")


def _with_t0(body):
    """The body with its `t0` (when it has one) written as naive UTC, which is what the worker and the weather catalogue read."""
    return dict(body, t0=_utc_naive(body["t0"]).isoformat()) if "t0" in body else body


@app.get("/api/env/coverage")
def coverage():
    cat = envm.catalog()
    if not cat:
        return dict(hours=0)
    lat, lon, *_ = envm.grid()
    hours = sorted(cat)
    # contiguous spans, so the UI can show gaps honestly
    spans, start = [], hours[0]
    for a, b in zip(hours, hours[1:] + [None]):
        if b is None or (b - a) > dt.timedelta(hours=1):
            spans.append([start.isoformat(), a.isoformat()]); start = b
    return dict(hours=len(hours), first=hours[0].isoformat(), last=hours[-1].isoformat(), spans=spans,
                lat=[float(lat.min()), float(lat.max())], lon=[float(lon.min()), float(lon.max())],
                source=f"WRF output, {len(set(p for p, _ in cat.values()))} file(s)")


@app.get("/api/env/field")
def env_field(t: str, lat0: float, lat1: float, lon0: float, lon1: float, n: int = 14):
    """A coarse grid of wind (10 m) and surface current for drawing barbs/arrows on the chart."""
    if not (2 <= n <= 60) or not all(map(math.isfinite, (lat0, lat1, lon0, lon1))):
        raise HTTPException(400, "n must be 2..60 and the box finite")
    t0 = _utc_naive(t, "t")
    try:
        E = envm.Env(t0, 0, (lat0, lat1), (lon0, lon1), pad_deg=0.1)
    except ValueError as e:
        raise HTTPException(400, str(e))
    la = np.linspace(lat0, lat1, n); lo = np.linspace(lon0, lon1, n)
    LA, LO = np.meshgrid(la, lo, indexing="ij")
    s = E.at(LA.ravel(), LO.ravel(), np.zeros(LA.size), np.full(LA.size, 10.0))
    hs, tp = envm.sea_state(s)
    return dict(sources=E.sources, data_time=E.data_time.isoformat(), frozen=E.frozen,
                lat=LA.ravel().round(4).tolist(), lon=LO.ravel().round(4).tolist(),
                wind=np.round(s["wind10_ne"], 2).tolist(), current=np.round(s["current_ne"], 3).tolist(),
                hs=np.round(hs, 2).tolist(), land=s["land"].tolist())


# ------------------------------------------------------------------ reachability

@app.get("/api/reach")
def reach_map(design: str, lat: float, lon: float, t: str, hours: float = 24, z: Optional[float] = None, round_trip: bool = False):
    """Where this design can get to from (lat, lon) within `hours`, in the weather at time t. `z` is a sub's depth or a quad's altitude; left out, a quad is taken
    at 30 m, and one below `MIN_QUAD_ALT_M` is refused as a mission refuses it."""
    from cafe import hangar, reach as rmod
    d = _design_dir(design)
    if (_read(d / "status.json") or {}).get("state") != "done":
        raise HTTPException(400, "design isn't characterized yet")
    if not (0 < hours <= 240) or not all(map(math.isfinite, (lat, lon, z or 0.0))):
        raise HTTPException(400, "hours must be in (0, 240] and the point finite")
    veh = hangar.load_vehicle(d)
    rated = veh.limits.get("rated_depth_m")
    if veh.kind == "uuv" and rated and abs(z or 0.0) > rated:
        raise HTTPException(400, f"{abs(z):.0f} m is below this design's rated depth ({rated:.0f} m)")
    if veh.kind == "uav" and z is not None:
        _quad_alt(abs(z), "the start")
    zu = {"uuv": -abs(z or 0.0), "usv": 0.0, "uav": 30.0 if z is None else abs(z)}[veh.kind]
    span = 3.8
    try:
        E = envm.Env(_utc_naive(t, "t"), 1, (lat - span, lat + span), (lon - span, lon + span), pad_deg=0.2)
        out = rmod.reach(veh, E, lat, lon, hours, zu, round_trip=round_trip)
        nan2none = lambda g: [[None if (x is None or x != x) else x for x in row] for row in g]
        if not E.has_current and veh.kind != "uav":
            pess = rmod.reach(veh, E, lat, lon, hours, zu, round_trip=round_trip, adverse=0.25)
            out["pessimistic_hours"] = nan2none(pess["hours"])
            out["note"] = ("these weather files have no ocean currents. Solid: reachable in slack water. "
                           "Hatched: still reachable with 0.25 m/s of current against you.")
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["sources"] = E.sources
    out["hours"] = nan2none(out["hours"])
    warn = []
    if E.frozen:
        warn.append(f"the weather files hold one snapshot ({E.data_time:%Y-%m-%d %H:%M} UTC); it is held fixed "
                    f"for all {hours:g} h, so treat long-range answers as rough")
    if out["outside_cells"]:
        b = out["weather_box"]
        warn.append(f"the loaded weather covers {b[0]:.1f} to {b[1]:.1f} N and {b[2]:.1f} to {b[3]:.1f} E; the {out['outside_cells']} grid cells beyond it "
                    f"are shown as out of reach ('outside weather data'), not guessed from the edge")
    if warn:
        out["warning"] = "; ".join(warn)
    return out


# ------------------------------------------------------------------ missions

ID_OK = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}$")      # no leading dot: never ".", "..", or hidden files


def _point(v, what):
    """[lat, lon] or [lat, lon, z]: finite numbers, lat in [-90, 90]."""
    if not (isinstance(v, list) and 2 <= len(v) <= 3 and all(finite_real(x) for x in v) and -90 <= v[0] <= 90):
        raise HTTPException(400, f"{what} must be [lat, lon] or [lat, lon, z] with finite numbers")


MIN_QUAD_ALT_M = 2.0     # `mission._targets` holds a follower at least this high; the simulator has no take-off or landing, and a quad at 0 m is dead in its first step
MAX_DRONES = 12          # as a live session (`live.MAX_DRONES`)


def _quad_alt(alt, what):
    if alt < MIN_QUAD_ALT_M:
        raise HTTPException(400, f"{what} is {alt:g} m up, and a quad must be at least {MIN_QUAD_ALT_M:g} m up: this simulator has no take-off or landing, "
                                 "so a quad at the ground is lost in its first step")


def _body_shape(body, need_t0=False):
    """The shape of a fleet body, before anything reads inside it: `drones` a non-empty list of objects, `links` absent or a list, `t0` a string (absent
    only when `need_t0` is false). A 400 for each, never the AttributeError or TypeError of reading inside the wrong type (round 23, M-8)."""
    drones, t0 = body.get("drones"), body.get("t0")
    if not drones or not isinstance(drones, list) or not all(isinstance(x, dict) for x in drones):
        raise HTTPException(400, "add at least one drone")
    if not (body.get("links") is None or isinstance(body["links"], list)):
        raise HTTPException(400, "links must be a list")
    if not (isinstance(t0, str) or ("t0" not in body and not need_t0)):
        raise HTTPException(400, "t0 must be a date-time string")
    return drones


def check_fleet(body):
    """Shared by missions and emulations: every reference must resolve, and every follow chain must
    end at a drone that is actually going somewhere (no self-follow, no A->B->A loops)."""
    drones = _body_shape(body)
    if len(drones) > MAX_DRONES:
        raise HTTPException(400, f"a mission takes at most {MAX_DRONES} robots (it has {len(drones)})")
    if "t0" in body:
        _utc_naive(body["t0"])
    if "reserve" in body and not (finite_real(body["reserve"]) and 0 <= body["reserve"] <= 0.8):
        raise HTTPException(400, "the battery reserve must be a number from 0 to 0.8 of the battery (0 to 80 %)")
    if "seed" in body and not (isinstance(body["seed"], int) and not isinstance(body["seed"], bool) and body["seed"] >= 0):
        raise HTTPException(400, "seed must be a whole number, 0 or more")
    ids = [x.get("id") for x in drones]
    if any(not isinstance(i, str) or not ID_OK.match(i) for i in ids) or len(set(ids)) != len(ids):
        raise HTTPException(400, "drone names must be unique and use only letters, digits, . _ -")
    follows = {}
    for x in drones:
        if not isinstance(x.get("design"), str) or not ID_OK.match(x["design"]) or x["design"] in (".", ".."):
            raise HTTPException(400, f"{x['id']}: bad design id")
        st = (_read(DESIGNS / x["design"] / "status.json") or {}).get("state")
        if st != "done":
            raise HTTPException(400, f"{x['id']}: design isn't characterized yet ({st or 'missing'})")
        _point(x.get("start"), f"{x['id']}: start")
        if x.get("speed") is not None and not (finite_real(x["speed"]) and x["speed"] > 0):
            raise HTTPException(400, f"{x['id']}: speed must be a number above 0 (m/s)")
        quad = (_read(DESIGNS / x["design"] / "spec.json") or {}).get("kind") == "uav"
        if quad:
            _quad_alt(x["start"][2] if len(x["start"]) > 2 else 0.0, f"{x['id']}: the start")
        legs = x.get("legs")
        if not isinstance(legs, list) or not legs:
            raise HTTPException(400, f"{x['id']}: needs at least one leg")
        for k, l in enumerate(legs, 1):
            if not isinstance(l, dict) or l.get("type") not in ("goto", "hold", "follow"):
                raise HTTPException(400, f"{x['id']}: each leg is goto, hold or follow")
            if "tol_m" in l and not (finite_real(l["tol_m"]) and l["tol_m"] > 0):
                raise HTTPException(400, f"{x['id']}: step {k} ({l['type']}): the 'within ... m' distance must be a number above 0 (it is {l['tol_m']!r}); "
                                         "an empty box counts as 0, which no robot can keep")
            if l["type"] in ("hold", "follow") and not (finite_real(l.get("minutes")) and 0 < l["minutes"] <= 24 * 60):
                raise HTTPException(400, f"{x['id']}: {l['type']} needs minutes between 0 and 1440")
            if l["type"] == "goto" and l.get("to") != "start":
                _point(l.get("to"), f"{x['id']}: goto point")
                if quad:
                    _quad_alt(l["to"][2] if len(l["to"]) > 2 else 0.0, f"{x['id']}: step {k}, the goto point")
            if l["type"] == "follow":
                if l.get("target") not in ids:
                    raise HTTPException(400, f"{x['id']} follows '{l.get('target')}', which isn't in this mission")
                if l["target"] == x["id"]:
                    raise HTTPException(400, f"{x['id']} can't follow itself")
                off = l.get("offset", [0, 0, 0])      # read as three numbers by `mission._targets`; anything else failed there, in the worker
                if not (isinstance(off, list) and len(off) == 3 and all(finite_real(v) for v in off)):
                    raise HTTPException(400, f"{x['id']}: step {k} (follow): offset must be three numbers [north, east, up] in metres")
                follows.setdefault(x["id"], set()).add(l["target"])
    leaders = {x["id"] for x in drones if any(l["type"] != "follow" for l in x["legs"])}
    for start in follows:                       # every chain must reach a drone with a real task
        seen, frontier = set(), {start}
        while frontier:
            seen |= frontier
            frontier = set().union(*(follows.get(f, set()) for f in frontier)) - seen
        if not (seen - {start}) & leaders and start not in leaders:
            raise HTTPException(400, f"{start} only follows drones that only follow each other; someone has to lead")
    for lk in body.get("links") or []:
        if not isinstance(lk, dict) or lk.get("a") not in ids or lk.get("b") not in ids or lk["a"] == lk["b"]:
            raise HTTPException(400, "each link joins two different drones of this mission")
        mx, need = lk.get("max_m"), lk.get("need", 0.95)
        if not (finite_real(mx) and finite_real(need)):
            raise HTTPException(400, f"link {lk['a']}-{lk['b']}: max_m must be a number")
        if not (mx > 0) or not (0 < need <= 1):
            raise HTTPException(400, f"link {lk['a']}-{lk['b']}: max_m > 0 and need in (0, 1]")
        if lk.get("mode", "horizontal") not in ("horizontal", "3d"):
            raise HTTPException(400, "link mode is horizontal or 3d")
        for w in ("from_min", "until_min"):
            if lk.get(w) is not None and not (finite_real(lk[w]) and lk[w] >= 0):
                raise HTTPException(400, f"link {lk['a']}-{lk['b']}: {w} must be a number of minutes, 0 or more")
    mh, ns = body.get("max_hours", 6), body.get("samples", 24)
    if not (finite_real(mh) and isinstance(ns, int) and not isinstance(ns, bool)) or not (0 < mh <= 48) or not (1 <= ns <= 64):
        raise HTTPException(400, "max_hours must be in (0, 48] and samples a whole number in [1, 64]")
    return drones


@app.post("/api/missions")
def create_mission(body: dict):
    drones = check_fleet(body)
    body = _with_t0(body)
    mid = uuid.uuid4().hex[:8]
    d = MISSIONS / mid
    d.mkdir(parents=True)
    atomic.write_json(d / "mission.json", body)
    atomic.write_json(d / "status.json", dict(state="queued", progress=0.0, updated=time.time()))
    return dict(id=mid)


@app.get("/api/missions")
def list_missions():
    out = []
    for d in sorted(MISSIONS.glob("*"), key=lambda p: -p.stat().st_mtime)[:30]:
        m = _read(d / "mission.json", {})
        st = _read(d / "status.json", {})
        out.append(dict(id=d.name, name=m.get("name"), t0=m.get("t0"), state=st.get("state"),
                        drones=[x.get("id") for x in m.get("drones", [])]))
    return out


@app.get("/api/missions/{mid}")
def get_mission(mid: str):
    if not ID_OK.match(mid):
        raise HTTPException(404, "no such mission")
    d = MISSIONS / mid
    if not d.exists():
        raise HTTPException(404, "no such mission")
    mission, result = _read(d / "mission.json"), _read(d / "result.json")
    _add_story(mission, result)
    return dict(id=mid, mission=mission, status=_read(d / "status.json"), result=result)


SOFT = ("ran out of time", "under ", "hold error", "follow error", "seas over")     # nominal_reason texts that are not a mid-run stop


def _robot(r, spec):
    """(kind, usable battery Wh) of a robot in a run: what the result stores (runs from 2026-12-01 on), else the design's spec.json as it is now (an
    older run; empty if the design was deleted)."""
    if "kind" in r and "battery_wh" in r:
        return r["kind"], r["battery_wh"]
    ds = _read(DESIGNS / spec["design"] / "spec.json", {}) if isinstance(spec.get("design"), str) and ID_OK.match(spec["design"]) else {}
    return r.get("kind") or ds.get("kind", ""), r.get("battery_wh") or ds.get("battery_wh")


def _add_story(mission, result):
    """A run made before the story existed gets its timeline from the stored track and legs (the stored file is not rewritten)."""
    for spec in (mission or {}).get("drones", []):
        r = ((result or {}).get("drones") or {}).get(spec.get("id"))
        if not isinstance(r, dict) or "events" in r or not r.get("track"):
            continue
        kind, wh = _robot(r, spec)
        why = r.get("nominal_reason") or ""
        r["events"] = story.events(r["track"], spec["legs"], kind, wh, mission.get("reserve", 0.15),
                                   "" if why.startswith(SOFT) else why, mission.get("max_hours", 6) * 3600)
        r["peaks"] = story.peaks(r["track"])


def _finished(mid):
    """(mission, result) of a finished mission, 404 for any other id; the id is checked before it touches a path."""
    if not ID_OK.match(mid) or not (MISSIONS / mid / "result.json").exists():
        raise HTTPException(404, "no such mission")
    d = MISSIONS / mid
    mission, result = _read(d / "mission.json"), _read(d / "result.json")
    _add_story(mission, result)
    return mission, result


def _csv(name, head, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv", headers={"content-disposition": f'attachment; filename="{name}"'})


@app.get("/api/missions/{mid}/drones/{did}.csv")
def drone_csv(mid: str, did: str):
    mission, result = _finished(mid)
    r = (result.get("drones") or {}).get(did)
    spec = next((x for x in mission.get("drones", []) if x.get("id") == did), None)
    if not ID_OK.match(did) or not isinstance(r, dict) or not spec:
        raise HTTPException(404, "no such drone in this mission")
    return _csv(f"{mid}-{did}.csv", story.COLUMNS, story.rows(r.get("track") or [], _robot(r, spec)[1]))


@app.get("/api/missions/{mid}/events.csv")
def events_csv(mid: str):
    mission, result = _finished(mid)
    rows = [[did, e["t"], e["kind"], e["text"], e["lat"], e["lon"], e["z"]] for did, r in (result.get("drones") or {}).items() for e in r.get("events", [])]
    return _csv(f"{mid}-events.csv", ["robot", "t_s", "kind", "text", "lat", "lon", "z_m"], rows)


# ------------------------------------------------------------------ emulator (ArduPilot SITL in the loop)

EMU = WORK / "emulations"


@app.post("/api/emulations")
def create_emulation(body: dict):
    """Fly a planned mission with the real autopilot firmware. Body: a mission (same shape as
    /api/missions) or {"mission": "<id>"} to re-fly one already simulated."""
    if body.get("mission"):
        if not isinstance(body["mission"], str) or not ID_OK.match(body["mission"]):
            raise HTTPException(404, "no such mission")
        src = _read(MISSIONS / body["mission"] / "mission.json")
        if not src:
            raise HTTPException(404, "no such mission")
        body = src
    check_fleet(body)
    body = _with_t0(body)
    busy = [d for d in EMU.glob("*") if (_read(d / "status.json") or {}).get("state") in ("running", "queued")]
    if busy:
        raise HTTPException(409, "an emulation is already running (they share UDP/TCP ports); wait for it")
    eid = uuid.uuid4().hex[:8]
    d = EMU / eid
    d.mkdir(parents=True)
    atomic.write_json(d / "emulation.json", body)
    atomic.write_json(d / "status.json", dict(state="queued", step="waiting", progress=0.0, updated=time.time()))
    return dict(id=eid)


@app.get("/api/emulations/{eid}")
def get_emulation(eid: str):
    if not ID_OK.match(eid):
        raise HTTPException(404, "no such emulation")
    d = EMU / eid
    if not d.exists():
        raise HTTPException(404, "no such emulation")
    log = (d / "log.txt").read_text().splitlines()[-30:] if (d / "log.txt").exists() else []
    return dict(id=eid, mission=_read(d / "emulation.json"), status=_read(d / "status.json"), result=_read(d / "result.json"), log=log)


# ------------------------------------------------------------------ live sessions: your code drives the drones

@app.post("/api/live")
def live_create(body: dict):
    from cafe import hangar, live
    drones = _body_shape(body, need_t0=True)
    for x in drones:
        if not ID_OK.match(str(x.get("id", ""))) or not ID_OK.match(str(x.get("design", ""))):
            raise HTTPException(400, "each drone needs an id and a design id")
        if (_read(DESIGNS / x["design"] / "status.json") or {}).get("state") != "done":
            raise HTTPException(400, f"{x['id']}: design isn't characterized yet")
        if not (isinstance(x.get("start"), list) and len(x["start"]) >= 2 and all(finite_real(v) for v in x["start"])):
            raise HTTPException(400, f"{x['id']}: start must be [lat, lon, z]")
    check_fleet(dict(body, drones=[dict(x, legs=[{"type": "hold", "minutes": 1}]) for x in drones]))
    try:
        sid, st = live.create(_with_t0(body), lambda did: hangar.load_vehicle(DESIGNS / did))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return dict(id=sid, state=st)


@app.post("/api/live/{sid}/step")
def live_step(sid: str, body: dict):
    from cafe import live
    seconds = body.get("seconds", 10)
    if not finite_real(seconds):                                         # no bool, text, NaN or integer too big for a float (a bad number, not a 500)
        raise HTTPException(400, "seconds must be a number")
    try:
        return live.step(sid, float(seconds), body.get("targets") or {})
    except KeyError:
        raise HTTPException(404, "no such live session (sessions end after an hour idle or an API restart)")
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


@app.get("/api/live/{sid}")
def live_get(sid: str):
    from cafe import live
    try:
        return live.snapshot(sid)
    except KeyError:
        raise HTTPException(404, "no such live session")


@app.delete("/api/live/{sid}")
def live_end(sid: str):
    from cafe import live
    live.end(sid)
    return {"ended": sid}


# ------------------------------------------------------------------ receipts & static

@app.get("/api/receipts")
def receipts():
    return _read(WORK / "runs" / "receipts.json", [])


@app.get("/")
def index():
    from fastapi.responses import HTMLResponse
    v = str(int(max((STATIC / f).stat().st_mtime for f in ("app.js", "style.css"))))
    return HTMLResponse((STATIC / "index.html").read_text().replace("__V__", v), headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
