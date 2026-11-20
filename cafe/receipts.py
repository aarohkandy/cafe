"""Receipts: every claim the simulator makes, checked against an analytic or published reference.

`python -m cafe.receipts [results_dir]` runs them all and exits non-zero if any fail. The app shows
the same list, so what the user sees is exactly what was tested.
"""
from __future__ import annotations

import argparse, contextlib, datetime as dt, hashlib, os, pathlib, platform, shlex, sys, time
from collections.abc import Iterator
from typing import Any

import numpy as np

from cafe import geom, vehicle, dyn, env as envm
from cafe.pm.jsonio import load_json

OUT: list[dict[str, Any]] = []


def bracket(group: str, claim: str, value: float, lo: float, hi: float, unit: str = "", source: str = "") -> None:
    """Value must fall between two independent bounds."""
    ok = lo <= value <= hi
    OUT.append(dict(group=group, claim=claim, value=float(value), lo=float(lo), hi=float(hi), unit=unit, ok=bool(ok),
                    source=source, kind="bracket"))
    print(f"[{'PASS' if ok else 'FAIL'}] {group}: {claim}: {value:.4g} in [{lo:.4g}, {hi:.4g}] {unit}")


def context(group: str, claim: str, value: float, reference: float, unit: str = "", source: str = "") -> None:
    """Shown for orientation only; never counted as a pass."""
    OUT.append(dict(group=group, claim=claim, value=float(value), reference=float(reference), unit=unit,
                    source=source, kind="context", ok=None))
    print(f"[ -- ] {group}: {claim}: {value:.4g} (published {reference:.4g} {unit}) — {source}")


def receipt(group: str, claim: str, value: float, reference: float, tol: float, unit: str = "", source: str = "", rel: bool = True) -> dict[str, Any]:
    err = abs(value / reference - 1) if rel else abs(value - reference)
    r = dict(group=group, claim=claim, value=float(value), reference=float(reference), unit=unit,
             tol=tol, rel=rel, error=float(err), ok=bool(err <= tol), source=source)
    OUT.append(r)
    print(f"[{'PASS' if r['ok'] else 'FAIL'}] {group}: {claim}: {value:.4g} vs {reference:.4g} {unit} "
          f"({'%.1f%%' % (100 * err) if rel else '%.3g' % err}, tol {tol})")
    return r


# Stored results (the hangar CFD runs, the SITL cross-check) are read back as receipts, so they carry what the table can check: when, where, which commit and
# which code made them. An unstamped one, or one made by other code, is a context row, never a pass (round 12, M-35). The digest is the one
# cafe.pm.receipts.code_digest("app") gives (the hash of cafe/*.py); a test holds the two together. It covers every cafe/*.py on purpose: a narrower
# list would have to be right about what a result depends on, and a list that is too short counts a stale result. The price is that an edit to any of them
# makes a stored result stale; `python -m cafe.receipts stamp FILE` re-stamps one you have checked, and says so in its row (`stamped_later`).
# The writers: `python -m cafe.cfd` stamps what it writes (torpedo.external.json, wigley.surface.json, suboff.incidence.json). No program in this repo
# writes crosscheck.json (the SITL pair came from a one-off run), so for that file `stamp` is the only way.
STAMP = ("date", "host", "git_sha", "code_digest")


def app_digest() -> str:
    h = hashlib.sha256()
    for p in sorted(pathlib.Path(__file__).parent.glob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def stamp(rec: dict[str, Any], later: bool = False) -> dict[str, Any]:
    """`rec` with the stamp a stored result must carry: what a program that writes one of these files adds before it writes it. `later`: the stamp is put
    on a result that was made before, after somebody checked it (`stamp_file`), and the record says so. A stamp that names no commit is a ValueError
    (`ledger.need_commit`): `stored` would not count it, so no writer may make one (`cfd.main` asks first, before its hours of work; round 13, M-24)."""
    from cafe.pm.ledger import need_commit
    out = dict(rec, date=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), host=platform.node(), git_sha=need_commit("stamped"),
               code_digest=app_digest())
    return dict(out, stamped_later=True) if later else out


def stamp_file(path: str | pathlib.Path) -> pathlib.Path:
    """Stamp the JSON object in `path` as a result that somebody has checked (`stamp(..., later=True)`), through a temporary and os.replace. This says the
    code that is here stands behind the numbers, not that it made them: use it on a result you have looked at, never to make a stale one pass. A stamp
    that names no commit is refused by `stamp` (round 13, M-24)."""
    from cafe.pm.config import json_object, write_json
    p = pathlib.Path(path)
    rec = json_object(p, "nothing was stamped")
    write_json(p, stamp(rec, later=True), indent=1)
    return p


# The files `python -m cafe.cfd` writes, stamped; no other stored result has a writer here.
CFD_FILES = ("torpedo.external.json", "wigley.surface.json", "suboff.incidence.json")


def stored(path: pathlib.Path, group: str) -> tuple[dict[str, Any], str] | None:
    """(the stored result, ' [stored <date>, <host>, git <sha>]') or None. None also when there is no file (the caller says so once for all of them) and
    after a context row has said why the file is not used: unreadable, not an object, unstamped (a field missing or empty, or no commit named), or made by
    other code. The advice names the program that writes this file, or says that none does."""
    from cafe.pm.ledger import has_commit
    if not path.is_file():
        return None
    try:
        rec = load_json(path.read_text())
        if not isinstance(rec, dict):
            raise ValueError(f"it holds {type(rec).__name__}, not an object")
    except (OSError, ValueError) as e:
        why = f"cannot be read as a JSON object ({str(e)[:80]})"
    else:
        missing = [k for k in STAMP if not isinstance(rec.get(k), str) or not rec[k]]
        if missing:
            why = f"carries no {', '.join(missing)}, so nothing says which code made it or when (unstamped)"
        elif not has_commit(rec["git_sha"]):
            why = (f"names no commit (git_sha {rec['git_sha']!r}), so nothing says which code made it (unstamped); run through pm.sh or the README's pm(), "
                   "which pass CAFE_GIT_SHA, or set CAFE_GIT_SHA=<commit>")
        elif rec["code_digest"] != app_digest():
            why = f"(stored {rec['date']}, {rec['host']}, git {rec['git_sha'][:10]}) was made by different code (stale)"
        else:
            later = ", stamped afterwards, not by the run" if rec.get("stamped_later") is True else ""
            return rec, f" [stored {rec['date']}, {rec['host']}, git {rec['git_sha'][:10]}{later}]"
    redo = ("rerun the run that writes it (python -m cafe.cfd stamps its file)" if path.name in CFD_FILES
            else "redo the SITL cross-check by hand (no program in this repo writes this file)")
    context(group, f"stored result {path.name} {why}: not counted", 0.0, 0.0, "",
            f"{redo}, or if you have checked this one, `python -m cafe.receipts stamp {shlex.quote(str(path))}`")
    return None


def _tag(n0: int, tag: str) -> None:
    """Name the stored result in the source of every row recorded since OUT[n0]."""
    for d in OUT[n0:]:
        d["source"] = d["source"] + tag


@contextlib.contextmanager
def _env_kept(*keys: str, phys_dt: bool = False) -> Iterator[None]:
    """The environment variables `keys` (and `mission.PHYS_DT` if asked) as they were, whatever happens inside: a receipt that sets CAFE_OCEAN=0 must not
    leave it so after an error, nor switch on what the caller had off."""
    old = {k: os.environ.get(k) for k in keys}
    if phys_dt:
        from cafe import mission
        steps = dict(mission.PHYS_DT)
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if phys_dt:
            mission.PHYS_DT.clear()
            mission.PHYS_DT.update(steps)


CALM = envm.Waves(0.0, 1.0, 0.0)


def _still(B, flow=(0, 0, 0)):
    return dict(flow_ned=np.broadcast_to(flow, (B, 3)).astype(float))


def dynamics_receipts() -> None:
    # 1. Archimedes from panel pressure integration: REMUS 10 m deep, level, still water
    s = geom.SAMPLES["torpedo"]
    m = s["make"]()
    v = vehicle.build("uuv", m, s["spec"])
    d = dyn.Dynamics(v, 1)
    st = dyn.State(1, len(v.actuators), p=[0, 0, 10.0])
    F, M, _ = d.panel_forces(st, dyn.quat_to_R(st.q), CALM, 0.0)
    # panels are area-scaled to the true volume (so this alone can't fail); test the RAW panel set too
    receipt("6-DOF", "Hull panels before volume correction: enclosed volume vs true hull", 1 / v.limits["panel_volume_correction"],
            1.0, 0.03, "", "discretization error the area correction removes; must be small for moments to be right")
    receipt("6-DOF", "Panel pressure integrates to buoyancy rho*g*V (direction and magnitude)", -F[0, 2],
            vehicle.RHO["water"] * 9.81 * m.volume, 0.01, "N", "Archimedes")

    # 2. Pure drift: unpowered, neutrally buoyant sub in a 0.5 m/s current ends up moving with it
    spec = dict(s["spec"]); spec["mass"] = vehicle.RHO["water"] * m.volume
    v = vehicle.build("uuv", m, spec)
    d = dyn.Dynamics(v, 1)
    st = dyn.State(1, len(v.actuators), p=[0, 0, 20.0])
    for _ in range(int(400 / 0.05)):
        d.step(st, np.zeros((1, len(v.actuators))), _still(1, (0.5, 0, 0)), 0.05, CALM)
    vn = dyn.bmv(dyn.quat_to_R(st.q), st.v)[0]
    receipt("6-DOF", "Unpowered sub drifts at current speed", vn[0], 0.5, 0.02, "m/s", "kinematics")


    # 4. Quad hover: thrust balances weight at the throttle momentum theory predicts; power vs bench data
    q = geom.SAMPLES["quad"]
    vq = vehicle.build("uav", q["make"](), q["spec"])
    dq = dyn.Dynamics(vq, 1)
    tmax = vq.actuators[0].tmax
    u_h = np.sqrt(vq.mass * 9.81 / 4 / tmax)
    st = dyn.State(1, 4, p=[0, 0, -20.0]); st.u[:] = u_h
    out = dq.step(st, np.full((1, 4), u_h), _still(1), 0.002)
    receipt("6-DOF", "Hover: vertical specific force reads -g", st.accel_body[0, 2], -9.81, 0.002, "m/s2", "IMU convention")
    # hover RPM depends only on the UIUC thrust coefficient (not on the motor efficiency fitted to bench power)
    rpm = vq.actuators[0].wmax / (2 * np.pi) * u_h * 60
    receipt("Propulsion", "1.8 kg quad, 10\" props: hover RPM", rpm, 5500, 0.08, "rpm",
            "T-Motor MN3110 bench data, 450 g/motor at ~5500 rpm; model uses UIUC APC 10x4.7 C_T only")
    context("Propulsion", "1.8 kg quad hover electrical power", out["power"][0] - vq.hotel_w, 220.0, "W",
            "motor efficiency 0.79 was fitted to this bench figure, so it is not an independent check")

    # 5. Rotational energy conserved with no damping (checks the Coriolis terms)
    vq2 = vehicle.build("uav", q["make"](), q["spec"])
    vq2.rot_damp = np.zeros(3)
    dq2 = dyn.Dynamics(vq2, 1, scale=dict(drag=np.zeros(1)))
    st = dyn.State(1, 4, p=[0, 0, -1000.0])
    st.w[:] = [3.0, 1.0, -2.0]
    e0 = 0.5 * st.w[0] @ vq2.inertia @ st.w[0]
    for _ in range(2000):
        dq2.step(st, np.zeros((1, 4)), _still(1), 0.0005)
    st.alive[:] = True
    e1 = 0.5 * st.w[0] @ vq2.inertia @ st.w[0]
    receipt("6-DOF", "Torque-free tumbling conserves rotational energy", e1, e0, 0.01, "J", "Euler's equations")

    # 6. Boat roll period from panel hydrostatics vs 2*pi*sqrt((Ixx+A44)/(rho g V GM))
    w = geom.SAMPLES["wigley"]
    mw = w["make"]()
    spec = dict(w["spec"])
    hs = geom.hydrostatics(mw, spec["mass"])
    kg = 0.6 * hs["draft"]
    spec["cog"] = [0.0, 0.0, -kg]          # boat mesh origin is the keel; FRD z is down
    hs = geom.hydrostatics(mw, spec["mass"], kg=kg)
    vw = vehicle.build("usv", mw, spec)
    vw.drag = {k: (c[0] * 0, c[1] * 0, c[2], c[3]) for k, c in vw.drag.items()}
    vw.rot_damp = np.zeros(3)
    vw.added_mass = np.zeros((6, 6))
    dw = dyn.Dynamics(vw, 1)
    st = dyn.State(1, len(vw.actuators), p=[0, 0, hs["draft"] - kg], q=dyn.euler_to_quat(np.radians(4), 0, 0))
    roll, t = [], []
    for _ in range(int(12 / 0.002)):
        dw.step(st, np.zeros((1, len(vw.actuators))), _still(1), 0.002, CALM)
        roll.append(dyn.quat_to_euler(st.q)[0, 0]); t.append(st.t)
    roll = np.array(roll); t = np.array(t)
    zc = t[1:][(roll[:-1] > 0) & (roll[1:] <= 0)]
    period = np.mean(np.diff(zc)) if len(zc) > 1 else np.nan
    T_ref = 2 * np.pi * np.sqrt(vw.inertia[0, 0] / (vehicle.RHO["water"] * 9.81 * hs["displacement_m3"] * hs["gm"]))
    receipt("6-DOF", "Wigley free roll period (small angle)", period, T_ref, 0.05, "s", "linear hydrostatics, GM from geometry")


def ocean_receipts() -> None:
    """The environment's 4-D current interpolation vs the raw HYCOM grid at a grid node (independent read)."""
    import datetime as dt, gsw
    from cafe import ocean
    # seawater density through Env's own path (practical S, in-situ t -> TEOS-10) vs the EOS-80 check values
    z = -gsw.z_from_p(10000.0, 0.0)
    ts = dict(t_s=np.array([0.0]), depth=np.array([0.0, z]), lat=np.array([0.0, 0.1]), lon=np.array([0.0, 0.1]),
              temp=np.full((1, 2, 2, 2), 25.0), salt=np.full((1, 2, 2, 2), 35.0))
    ts["temp"][0, 1, 1, 1] = ts["salt"][0, 1, 1, 1] = np.nan                        # under the seafloor
    f, _ = envm.Env._density(ts)
    receipt("Ocean", "Seawater density, S 35, 25 C, surface", f([[0, 0, 0, 0]])[0], 1023.343, 0.01, "kg/m3",
            "UNESCO 1981 (EOS-80) check value; TEOS-10 agrees to ~0.01", rel=False)
    receipt("Ocean", "Seawater density, S 35, 25 C, 10000 dbar", f([[0, z, 0, 0]])[0], 1062.538, 0.05, "kg/m3",
            "UNESCO 1981 (EOS-80) check value; TEOS-10 differs by a few 0.01 at this pressure", rel=False)
    receipt("Ocean", "Density under the seafloor takes the wet cell above", f([[0, z, 0.1, 0.1]])[0], f([[0, 0, 0.1, 0.1]])[0], 1e-9,
            "kg/m3", "fill rule", rel=False)
    t0 = dt.datetime(2023, 3, 7, 18)
    try:
        c = ocean.currents(t0, 3, (9.5, 10.5), (-95.5, -94.5))
        E = envm.Env(t0, 3, (9.5, 10.5), (-95.5, -94.5))
    except Exception as e:
        context("Ocean", "HYCOM unreachable, ocean checks skipped", 0, 0, "", str(e)[:80]); return
    j, i, k = len(c["lat"]) // 2, len(c["lon"]) // 2, 8
    s = E.at(np.array([c["lat"][j]]), np.array([c["lon"][i] - 360]), np.array([c["t_s"][1]]), np.array([-c["depth"][k]]))
    receipt("Ocean", f"Current at a HYCOM grid node ({c['depth'][k]:.0f} m), east", s["current_ne"][0, 1], c["u"][1, k, j, i], 1e-3, "m/s",
            "raw HYCOM GOFS 3.1 value", rel=False)
    receipt("Ocean", f"Current at a HYCOM grid node ({c['depth'][k]:.0f} m), north", s["current_ne"][0, 0], c["v"][1, k, j, i], 1e-3, "m/s",
            "raw HYCOM GOFS 3.1 value", rel=False)
    try:
        q = ocean.temp_salt(t0, (9.5, 10.5), (-95.5, -94.5))
    except Exception as e:
        context("Ocean", "HYCOM T/S unreachable, density checks skipped", 0, 0, "", str(e)[:80]); return
    lat, lon = q["lat"][j], q["lon"][i] - 360
    rho = lambda kk: float(np.atleast_1d(E.at(np.array([lat]), np.array([lon]), np.array([q["t_s"][0]]), np.array([-q["depth"][kk]]))["rho_water"])[0])
    p = gsw.p_from_z(-q["depth"][k], lat)
    sa = gsw.SA_from_SP(q["salt"][0, k, j, i], p, lon, lat)
    receipt("Ocean", f"Density at a HYCOM grid node ({q['depth'][k]:.0f} m)", rho(k), gsw.rho(sa, gsw.CT_from_t(sa, q["temp"][0, k, j, i], p), p),
            1e-3, "kg/m3", "gsw on the raw HYCOM T/S at that node", rel=False)
    bracket("Ocean", f"Water at {q['depth'][k]:.0f} m is denser than at the surface (stable column)", rho(k) - rho(0), 0.0, 10.0, "kg/m3")


def env_receipts() -> None:
    hs, tp = envm.pm_sea(10.0)
    receipt("Environment", "PM sea: Hs at U10=10 m/s", hs, 0.22 * 100 / 9.81, 0.01, "m", "Stewart eq. 16.30")
    wv = envm.Waves(hs, tp, 0.0, n=60, seed=1)
    eta = wv.eta(0.0, 0.0, np.arange(0, 3 * 3600, 0.5))
    receipt("Environment", "Realized wave record reproduces Hs", 4 * eta.std(), hs, 0.10, "m", "4*sqrt(m0)")
    sig, _ = envm.Gusts.params(30.0, 10.0)
    receipt("Environment", "Dryden sigma_u/sigma_w at 30 m", sig[0] / sig[2], 1 / (0.177 + 0.000823 * 30 / 0.3048) ** 0.4,
            1e-9, "", "MIL-F-8785C")


def weather_receipts() -> None:
    """Hourly weather is interpolated in time (not frozen), against the raw file values; a lone snapshot is held."""
    import datetime as dt, netCDF4
    cat = envm.catalog()
    t0 = dt.datetime(2018, 2, 3, 14)
    if t0 not in cat or t0 + dt.timedelta(hours=3) not in cat:
        return
    with _env_kept("CAFE_OCEAN"):
        os.environ["CAFE_OCEAN"] = "0"
        E = envm.Env(t0, 2.0, (21.1, 21.3), (-158.5, -158.3))
        raw = []
        for h in (0, 1):
            path, k = cat[t0 + dt.timedelta(hours=h)]
            with netCDF4.Dataset(path) as ds:
                lat, lon = ds["XLAT"][0][:, 0], envm.lon360(ds["XLONG"][0][0, :])
                j, i = np.argmin(abs(lat - E.lat[3])), np.argmin(abs(lon - E.lon[3]))
                raw.append(float(ds["U10"][k][j, i]))
        got = float(E.surface(E.lat[3], E.lon[3], 1800.0)["U10"][0])
        bracket("Weather", "Hourly WRF wind is time-varying (not a frozen snapshot)", float(not E.frozen), 1, 1, "",
                "UWIN-CM run_nosal_2018020300b, hourly wrfsfc")
        receipt("Weather", "U10 half way between two hours = mean of the two raw hours", got, np.mean(raw), 1e-4, "m/s",
                "linear interpolation in time, raw netCDF values", rel=False)
        lone = dt.datetime(2023, 3, 7, 17)
        if lone in cat:
            E2 = envm.Env(lone, 1.0, (9.9, 10.1), (-95.1, -94.9))
            bracket("Weather", "A lone snapshot is held constant and labelled as such", float(E2.frozen and "held constant" in E2.sources["wind"]),
                    1, 1, "", "wrfout 2023-03-07 17 UTC (no neighbouring hours on disk)")


def geometry_receipts() -> None:
    t = geom.sample_torpedo()
    receipt("Geometry", "REMUS hull wetted area", t.area, 0.709, 0.05, "m2", "Prestero 2001 Table 2.7")
    receipt("Geometry", "REMUS frontal area", geom.projected_area(t, 0), 0.0285, 0.03, "m2", "Prestero 2001 Table 2.7")
    w = geom.sample_wigley()
    L, B, T = 2.5, 0.25, 0.156
    hs = geom.hydrostatics(w, geom.RHO_SEA * 4 / 9 * L * B * T)
    receipt("Geometry", "Wigley draft at design displacement", hs["draft"], T, 0.03, "m", "Cb = 4/9 (analytic)")
    receipt("Geometry", "Wigley wetted surface", hs["wetted_area"], 0.661 * L * (2 * T + B), 0.03, "m2", "Kajitani 1983")
    # floating box (barge): exact KB = T/2, BM = B^2 / (12 T); a randomly triangulated box tests the integration
    import trimesh
    Lb, Bb, Db, Tb = 3.0, 1.2, 0.8, 0.3
    box = trimesh.creation.box([Lb, Bb, Db]).subdivide().subdivide()
    box = geom.normalize(box, "usv")
    hb = geom.hydrostatics(box, geom.RHO_SEA * Lb * Bb * Tb, kg=0.0)
    receipt("Geometry", "Floating box: metacentric radius BM", hb["gm"] - hb["kb"], Bb ** 2 / (12 * Tb), 0.01, "m", "BM = B^2/12T (exact)")
    receipt("Geometry", "Floating box: waterplane area", hb["waterplane_area"], Lb * Bb, 0.005, "m2", "L x B (exact)")


def bem_receipts() -> None:
    """Capytaine on the bare REMUS hull vs slender-body strip theory on the SAME hull.
    (Prestero's published values include the fins/tail cruciform, so they are context, not a target.)"""
    from cafe import hangar
    s = geom.SAMPLES["torpedo"]
    m = s["make"]()
    v = vehicle.build("uuv", m, s["spec"])
    A = np.diag(np.array(hangar.bem(m, "uuv", v.cog)["added_mass"]))
    rho = geom.RHO_SEA
    I = m.moment_inertia                       # density 1: integrals over the volume about the centroid
    x2 = (I[1, 1] + I[2, 2] - I[0, 0]) / 2     # integral of x^2 dV
    receipt("BEM", "REMUS sway added mass vs strip theory (rho*V)", A[1], rho * m.volume, 0.08, "kg",
            "slender-body strip theory, 2-D circle sections")
    bracket("BEM", "REMUS pitch added inertia between spheroid (slimmer ends) and strip theory (overshoots ends)",
            A[4], vehicle.spheroid_added_mass(1.33, 0.191, rho)[4, 4], rho * x2, "kg m2",
            "Lamb prolate spheroid of equal L, D (lower bound); strip theory (upper bound)")
    context("BEM", "REMUS surge added mass (bare hull)", A[0], 0.93, "kg",
            "Prestero 2001 used an empirical ellipsoid formula; a fuller midbody should read higher")
    context("BEM", "REMUS sway added mass (bare hull)", A[1], 35.5, "kg",
            "Prestero 2001 strip theory includes fins and tail cruciform")
    context("BEM", "REMUS pitch added inertia (bare hull)", A[4], 4.88, "kg m2",
            "Prestero 2001 strip theory includes fins, whose lever arm dominates pitch")


def cfd_receipts(results: Any) -> None:
    """Reads hangar CFD outputs if they exist (they take minutes-hours to produce). A result counts only with its stamp, from the code that is here
    (`stored`); otherwise it is a context row saying why."""
    if t := stored(results / "t1" / "torpedo.external.json", "CFD"):
        r, tag = t
        n0 = len(OUT)
        d = r["dirs"]["+x"]
        cd = -d["force"][0] / (0.5 * r["rho"] * r["speed"] ** 2 * 0.0285)
        receipt("CFD", "REMUS bare hull Cd (frontal)", cd, 0.12, 0.25, "", "Prestero 2001: Hoerner estimate 0.11-0.13")
        re_ = r["speed"] * r["L"] / r["nu"]
        wet = 0.709
        receipt("CFD", "REMUS friction drag vs ITTC-57 flat plate", -d["viscous"][0],
                0.5 * r["rho"] * r["speed"] ** 2 * wet * 0.075 / (np.log10(re_) - 2) ** 2, 0.15, "N", "ITTC-57 line")
        _tag(n0, tag)
    if w := stored(results / "w1" / "wigley.surface.json", "CFD"):
        r, tag = w
        n0 = len(OUT)
        ref = {0.2: 4.21, 0.3: 4.96, 0.4: 5.49}   # UT 2.5 m fixed model, Kajitani 1983 Fig 1 (digitized)
        S = 0.661 * 2.5 * (2 * 0.156 + 0.25)
        for U, res in r["speeds"].items():
            fn = float(U) / np.sqrt(9.81 * 2.5)
            k = min(ref, key=lambda f: abs(f - fn))
            ct = res["resistance"] / (0.5 * 1025 * float(U) ** 2 * S) * 1e3
            receipt("CFD", f"Wigley Ct x1e3 at Fn {fn:.2f}", ct, ref[k], 0.15, "", "Kajitani et al. 1983, UT 2.5 m fixed")
        _tag(n0, tag)
    if sb := stored(results / "s1" / "suboff.incidence.json", "CFD"):
        n0 = len(OUT)
        suboff_receipts(sb[0])
        _tag(n0, sb[1])


# Roddy 1990 (DTRC/SHD-1298-08) captive-model drift tests, DARPA SUBOFF bare hull, 6.5 kn, fresh water;
# as tabulated in Budak 2023 (Gemi ve Deniz Teknolojisi 223, Table 6): beta deg -> (sway force N, yaw moment N.m)
RODDY_DRIFT = {4.07: (45.43, 429.81), 8.00: (155.58, 737.14), 12.03: (350.65, 977.97)}


def hull_lift_algebra_receipts() -> None:
    """Plant a known cross term at 5 and 10 deg (with the Munk moment RANS would contain) in synthetic incidence
    CFD, build the vehicle the normal way, and check the dynamics reproduce the planted force/moment at 7.5 deg,
    half way between the table points. Catches frame flips, the CoG transfer and Munk double counting."""
    s = geom.SAMPLES["torpedo"]
    m = s["make"]()
    v0 = vehicle.build("uuv", m, s["spec"])
    U, rho = 1.5, vehicle.RHO["water"]
    q = 0.5 * rho * U ** 2
    K = {5: (np.array([0.002, -0.02, 0.0]), np.array([0.0, 0.0, 0.010])),     # FRD, per unit d_x d_y
         10: (np.array([0.004, -0.03, 0.0]), np.array([0.0, 0.0, 0.012]))}
    A3 = v0.added_mass[:3, :3]
    flu = lambda Ffrd, Mfrd: (vehicle.FLU2FRD @ (Ffrd * q), vehicle.FLU2FRD @ ((Mfrd + np.cross(v0.cog, Ffrd)) * q))
    dirs = {}
    for lab, frd in (("+x", "+x"), ("+y", "-y")):
        f, mo = flu(*v0.drag[frd][:2])
        dirs[lab] = dict(force=f.tolist(), moment=mo.tolist())
    for deg, (KF, KM) in K.items():
        a = np.radians(deg)
        v = np.array([np.cos(a), -np.sin(a), 0.0])                             # "x+y<deg>" in FRD
        cs = v[0] * v[1]
        Fa = v[0] ** 2 * v0.drag["+x"][0] + v[1] ** 2 * v0.drag["-y"][0] + cs * KF
        Ma = v[0] ** 2 * v0.drag["+x"][1] + v[1] ** 2 * v0.drag["-y"][1] + cs * KM + 2 / rho * np.cross(A3 @ v, v)
        f, mo = flu(Fa, Ma)
        dirs[f"x+y{deg}"] = dict(force=f.tolist(), moment=mo.tolist())
    hang = dict(cfd_aoa=dict(rho=rho, speed=U, L=float(m.extents.max()), alphas=[5.0, 10.0], planes=["+y"], dirs=dirs, mesh="full"))
    veh = vehicle.build("uuv", m, s["spec"], hang)
    d = dyn.Dynamics(veh)
    b = np.radians(7.5)
    vb = U * np.array([np.cos(b), -np.sin(b), 0.0])
    F, M = d.drag(vb[None])
    F0, M0 = dyn.Dynamics(vehicle.build("uuv", m, s["spec"])).drag(vb[None])
    k = q * d.drag_scale[0] * np.cos(b) * -np.sin(b)
    want_F, want_M = (K[5][0] + K[10][0]) / 2 * k, (K[5][1] + K[10][1]) / 2 * k
    receipt("Hull lift", "Planted cross-term side force recovered at 7.5 deg (table interpolation)", (F - F0)[0, 1], want_F[1], 1e-6, "N")
    receipt("Hull lift", "Planted cross-term yaw moment recovered, Munk not double counted", (M - M0)[0, 2], want_M[2], 1e-6, "N.m")


def suboff_receipts(c):
    """Hull lift end to end: K tabulated from CFD at the computed angles (5, 10 deg), then the simulator's force
    model predicts the measured force and moment at Roddy's drift angles: 4.07 below the table, 8 between its
    points, 12.03 beyond it. Moments about Roddy's reference, 2.013 m from the nose."""
    L, U, rho_tank = 4.356, 6.5 * 0.514444, 998.2
    cog = np.array(geom.SAMPLES["suboff"]["spec"]["cog"], float)
    cross, g = vehicle.hull_lift(c, cog, np.zeros((3, 3)))     # A cancels in steady drift (see vehicle.hull_lift)
    q = 0.5 * c["rho"] * c["speed"] ** 2
    side = vehicle._flip(c["planes"][0])
    F = {d: vehicle.FLU2FRD @ np.asarray(c["dirs"][k]["force"]) / q for d, k in (("+x", "+x"), (side, c["planes"][0]))}
    M = {d: vehicle.FLU2FRD @ np.asarray(c["dirs"][k]["moment"]) / q - np.cross(cog, F[d])
         for d, k in (("+x", "+x"), (side, c["planes"][0]))}
    qe = 0.5 * rho_tank * U ** 2
    angles = ", ".join(f"{a:g}" for a in cross[1][0])
    for beta, (Y, N) in RODDY_DRIFT.items():
        cb, sb = np.cos(np.radians(beta)), -np.sin(np.radians(beta))         # FLU +y drift is FRD -y
        KF, KM = vehicle.cross_k(cross[1], beta)
        Fp = cb ** 2 * F["+x"] + sb ** 2 * F[side] + cb * sb * KF
        Mp = cb ** 2 * M["+x"] + sb ** 2 * M[side] + cb * sb * KM
        receipt("Hull lift", f"SUBOFF sway force Y' at {beta:g} deg drift (CFD table at {angles} deg)", abs(Fp[1]) / L ** 2,
                Y / (qe * L ** 2), 0.25, "", "Roddy 1990 captive model; published RANS is ~10-20 % low past 8 deg")
        receipt("Hull lift", f"SUBOFF yaw moment N' at {beta:g} deg drift", abs(Mp[2]) / L ** 3, N / (qe * L ** 3), 0.15, "",
                "Roddy 1990 captive model, moment about 2.013 m from the nose")
        F0 = cb ** 2 * F["+x"] + sb ** 2 * F[side]
        context("Hull lift", f"SUBOFF Y' at {beta:g} deg WITHOUT hull lift (on-axis table only)", abs(F0[1]) / L ** 2,
                Y / (qe * L ** 2), "", "what the simulator predicted before the incidence runs")
        if beta == min(RODDY_DRIFT):       # the model's small-angle slope, comparable to Roddy's fitted linear term
            vp = np.sin(np.radians(beta))
            context("Hull lift", f"SUBOFF Y'v = Y'/v' at {beta:g} deg (magnitude)", abs(Fp[1]) / L ** 2 / vp, 0.0059, "",
                    "Roddy 1990 linear derivative (fit of Y' = Y'v v' + Y'vvv v'^3)")
            context("Hull lift", f"SUBOFF N'v = N'/v' at {beta:g} deg (magnitude)", abs(Mp[2]) / L ** 3 / vp, 0.0127, "", "Roddy 1990")
    d = c["dirs"]["+x"]
    receipt("Hull lift", "SUBOFF resistance at 6.5 kn (C_T x1e3, finest grid)", -d["force"][0] / (q * 5.988) * 1e3, 3.15, 0.10, "",
            "Roddy 1990 bare-hull towing, C_T ~3.1-3.2e-3 near 6 kn (Budak 2023 Table 5)")


def fea_receipts() -> None:
    """CalculiX on a closed thin aluminium cylinder (R 0.1 m, t 3 mm, L 0.6 m) under 1 MPa external pressure."""
    import trimesh
    from cafe import fea
    R, t, Lc, p = 0.1, 0.003, 0.6, 1.0e6
    cyl = trimesh.creation.cylinder(radius=R, height=Lc, sections=96)
    cyl.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
    r = fea.solve(cyl, "shell", "al6061", thickness=t, pressure=lambda c, n: np.full(len(c), p), steps=("static", "buckle"), h=0.012)
    f = r["field"]
    mid = (np.abs(f["nodes"][:, 0]) < 0.05) & (np.hypot(f["nodes"][:, 1], f["nodes"][:, 2]) > 0.98 * R)
    receipt("FEA", "Thin cylinder, mid-length von Mises vs membrane theory", np.median(f["vm"][mid]) / 1e6,
            np.sqrt(3) / 2 * p * R / t / 1e6, 0.06, "MPa", "hoop pR/t, axial pR/2t")
    E, nu, D = fea.MATERIALS["al6061"]["E"], fea.MATERIALS["al6061"]["nu"], 2 * R
    p_wt = 2.42 * E / (1 - nu ** 2) ** 0.75 * (t / D) ** 2.5 / (Lc / D - 0.45 * (t / D) ** 0.5)
    context("FEA", "Short capped cylinder collapse (flat 3 mm end caps)", r["buckling_factor"] * p / 1e6, p_wt / 1e6, "MPa",
            "Windenburg-Trilling assumes simply supported ends; real caps restrain more, and the follower correction is that of the mode's own "
            "lobe count ((n^2 - 1) / n^2, round 15 M-15), so no clean reference")
    # long tube: the 2-lobe collapse is end-condition free -> Bresse 2E/(1-nu^2)(t/D)^3 (hydrostatic, follower)
    tube = trimesh.creation.cylinder(radius=R, height=3.0, sections=64)
    tube.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
    runs = [fea.solve(tube, "shell", "al6061", thickness=t, pressure=lambda c, n: np.full(len(c), p),
                      steps=("static", "buckle"), h=0.015)["buckling_factor"] for _ in range(2)]
    Dm = D - t
    receipt("FEA", "Long tube collapse pressure (with follower-pressure correction)", runs[0] * p / 1e6,
            2 * E / (1 - nu ** 2) * (t / Dm) ** 3 / 1e6, 0.10, "MPa", "Bresse long-cylinder formula, mid-surface diameter")
    receipt("FEA", "Buckling repeats exactly on identical input", runs[1], runs[0], 1e-9, "", "determinism (single-threaded eigensolver)")
    # a real free-floating hull: the glider shape (nose, tail cone, hub). Its collapse must sit between the long-tube
    # (Bresse) and finite-length (Windenburg-Trilling, parallel section) values, and the lowest mode must be a lobar
    # PAIR (cylinders buckle in degenerate pairs; a lone lowest mode is a support or mesh artifact)
    from cafe import shapes
    Lg, Dg, tg = 1.5, 0.22, 0.007
    hull = shapes.build("glider", dict(shapes.defaults("glider"), length=Lg, diameter=Dg))[1]["hull"]
    pg = geom.RHO_SEA * 9.81 * 100
    rg = fea.solve(hull, "shell", "al6061", thickness=tg, pressure=lambda c, n: np.full(len(c), pg), steps=("static", "buckle"), h=Lg / 70)
    Lpar = Lg * (1 - 0.12 - 0.25)
    wt = 2.42 * E / (1 - nu ** 2) ** 0.75 * (tg / Dg) ** 2.5 / (Lpar / Dg - 0.45 * (tg / Dg) ** 0.5)
    bracket("FEA", "Glider hull collapse pressure (free-floating, 7 mm Al)", rg["buckling_factor"] * pg / 1e6,
            2 * E / (1 - nu ** 2) * (tg / (Dg - tg)) ** 3 / 1e6, wt / 1e6, "MPa", "Bresse long tube .. Windenburg-Trilling on the parallel section")
    f1, f2 = rg["buckling_factors_dead_load"][:2]
    receipt("FEA", "Glider hull: two lowest buckling modes are a degenerate pair", f2, f1, 0.02, "", "axisymmetric shell: lobar modes come in pairs")
    # free body with an UNBALANCED, off-centre load: 1 kN sideways at one end of the 3 m tube (net force AND
    # net moment), balanced by inertia relief (translation + rotation)
    fb = fea.solve(tube, "shell", "al6061", thickness=t, pressure=None, point_loads=[((1.5, 0.0, R), (0.0, 0.0, 1000.0), 0.02)],
                   steps=("static",), h=0.03)
    # (no supports at all: the mean rigid motion is held by equations, so the stress must be
    # the free-free beam's): peak moment 4PL/27 at L/6 past the centre, toward the load
    ff = fb["field"]
    band = np.abs(ff["nodes"][:, 0] - 0.5) < 0.04
    receipt("FEA", "Free-free tube, end load: peak bending stress at L/6", ff["vm"][band].max() / 1e6,
            4 * 1000.0 * 3.0 / 27 * R / (np.pi * R ** 3 * t) / 1e6, 0.08, "MPa", "beam theory with inertia relief, M = 4PL/27")

    # clamped cantilevers (the quad-arm and glider-wing load cases) vs Euler-Bernoulli beam theory
    E = fea.MATERIALS["cfrp"]["E"]
    Lt, R, tw, P = 0.25, 0.008, 0.001, 10.0
    tube = trimesh.creation.cylinder(radius=R, height=Lt, sections=48)
    tube.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))     # along x
    x0, x1 = tube.bounds[0][0], tube.bounds[1][0]
    r = fea.solve(tube, "shell", "cfrp", thickness=tw, fixed=lambda nd: nd[:, 0] <= x0 + 0.003,
                  point_loads=[(np.array([x1, 0, 0]), [0, 0, P], 0.004)], h=0.004)
    I = np.pi / 4 * (R ** 4 - (R - tw) ** 4)
    tipz = r["field"]["u"][np.argmax(r["field"]["nodes"][:, 0]), 2]
    receipt("FEA", "Clamped tube (quad arm) tip deflection", tipz * 1e3, P * Lt ** 3 / (3 * E * I) * 1e3, 0.10, "mm",
            "Euler-Bernoulli cantilever PL^3/3EI, thin-wall tube")
    receipt("FEA", "Clamped tube support reaction equals the applied load", abs(r["reaction"][2]), P, 0.01, "N", "statics")
    b, tk, Ls = 0.10, 0.010, 0.30
    slab = trimesh.creation.box([b, Ls, tk]); slab.apply_translation([0, Ls / 2, 0])
    r = fea.solve(slab, "solid", "al6061", fixed=lambda nd: nd[:, 1] <= 1e-4,
                  point_loads=[(np.array([0, Ls, tk / 2]), [0, 0, -50.0], 0.006)], h=0.004)
    tipz = np.min(r["field"]["u"][r["field"]["nodes"][:, 1] > Ls - 1e-4, 2])
    Is = b * tk ** 3 / 12
    receipt("FEA", "Clamped slab (glider wing) tip deflection", -tipz * 1e3, 50 * Ls ** 3 / (3 * fea.MATERIALS["al6061"]["E"] * Is) * 1e3,
            0.08, "mm", "Euler-Bernoulli cantilever, solid rectangular section")


def fleet_receipts() -> None:
    """Reachability (grid Zermelo) vs exact uniform-current times; link statistics vs exact geometry;
    glider speed and pump energy. CAFE_OCEAN and the quad time step are put back as they were, also when a receipt raises (round 12, M-35)."""
    with _env_kept("CAFE_OCEAN", phys_dt=True):
        _fleet_receipts()


def _fleet_receipts() -> None:
    from types import SimpleNamespace as NS
    from cafe import reach, mission, shapes, ctrl
    V, c, D = 1.0, 0.4, 20000.0

    class FlatEnv:      # uniform current toward +north
        def at(self, lat, lon, t, z):
            n = len(lat)
            return dict(current_ne=np.tile([c, 0.0], (n, 1)), wind_ne=np.tile([c, 0.0], (n, 1)), land=np.zeros(n, bool))
    veh = NS(kind="usv", battery_wh=1e9, hotel_w=1.0, actuators=[])
    real_cruise, real_end = ctrl.cruise_speed, reach.endurance_h
    ctrl.cruise_speed = lambda v: V; reach.endurance_h = lambda *a, **k: 1e9
    try:
        r = reach.reach(veh, FlatEnv(), 10.0, -95.0, hours=12, n=121)
        rt = reach.reach(veh, FlatEnv(), 10.0, -95.0, hours=12, n=241, round_trip=True)
    finally:
        ctrl.cruise_speed, reach.endurance_h = real_cruise, real_end
    H = np.array(r["hours"], float); lat = np.array(r["lat"]); lon = np.array(r["lon"])
    c0 = len(lat) // 2
    k = int(round(D / ((lat[1] - lat[0]) * np.pi / 180 * 6371000)))
    receipt("Reach", "Time to a point 20 km downstream (uniform current)", H[c0 + k, c0], D / (V + c) / 3600, 0.02, "h", "D/(V+c), exact")
    receipt("Reach", "Time to a point 20 km upstream", H[c0 - k, c0], D / (V - c) / 3600, 0.02, "h", "D/(V-c), exact")
    # round trip: out with the current, back against it, within 12 h -> D_max = T (V^2 - c^2) / (2V)
    Hr = np.array(rt["hours"], float); latr = np.array(rt["lat"]); cr = len(latr) // 2
    north = np.where(np.isfinite(Hr[cr:, cr]))[0]
    dmax = north.max() * (latr[1] - latr[0]) * np.pi / 180 * 6371000
    receipt("Reach", "Farthest round trip downstream and back in 12 h", dmax / 1e3, 12 * 3600 * (V ** 2 - c ** 2) / (2 * V) / 1e3,
            0.08, "km", "T(V^2-c^2)/2V, exact; grid step 1.3 km")
    kx = int(round(D / ((lon[1] - lon[0]) * np.pi / 180 * 6371000 * np.cos(np.radians(10)))))
    receipt("Reach", "Time to a point 20 km across the current", H[c0, c0 + kx], D / np.sqrt(V ** 2 - c ** 2) / 3600, 0.03, "h",
            "D/sqrt(V^2-c^2) (crabbing), exact; grid directions add a little")

    # link statistics: B separates from A at 1 m/s starting 0 m apart; limit 300 m over 600 s
    A = NS(id="a", st=NS(p=np.zeros((1, 3))), done=np.zeros(1, bool), leg=np.zeros(1, int), legs=[dict(type="hold")])
    Bd = NS(id="b", st=NS(p=np.zeros((1, 3))), done=np.zeros(1, bool), leg=np.zeros(1, int), legs=[dict(type="hold")])
    lk = mission.Link(dict(a="a", b="b", max_m=300.0), {"a": A, "b": Bd}, 1)
    for t in range(1, 601):
        Bd.st.p[0, 0] = float(t)
        lk.record(float(t))
    sm = lk.summary()                          # the same summary a mission result carries
    receipt("Links", "Share of time in range, drones separating at 1 m/s past a 300 m limit", sm["in_range_p50"], 300 / 600, 0.005, "", "geometry, exact")
    receipt("Links", "Longest out-of-range gap", lk.longest[0], 300, 0.005, "s", "geometry, exact")

    # glider: a through-water performance check, so no real currents here
    import os
    os.environ["CAFE_OCEAN"] = "0"

    # quad time step: the same goto + hold at PHYS_DT and at half of it must agree (gusts differ per run, so
    # compare aggregates, not tracks). 2026-10-28 on the example quad: 10/5/2.5/1.25 ms all within this.
    s = geom.SAMPLES["quad"]
    vq, out = vehicle.build("uav", s["make"](), s["spec"]), {}
    dt0 = mission.PHYS_DT["uav"]
    for dt_ in (dt0, dt0 / 2):
        mission.PHYS_DT["uav"] = dt_
        out[dt_] = mission.run(dict(t0=_t0(), max_hours=0.12, samples=4, drones=[dict(id="q", vehicle=vq, start=[10.0, -95.0, 2],
                               legs=[dict(type="goto", to=[10.0018, -95.0, 30]), dict(type="hold", minutes=3)])]))["drones"]["q"]
    mission.PHYS_DT["uav"] = dt0
    a, b = out[dt0], out[dt0 / 2]
    receipt("Time step", f"Quad energy, goto 200 m + 3 min hold, {dt0 * 1e3:g} ms vs {dt0 * 500:g} ms step", a["energy_wh_p50"],
            b["energy_wh_p50"], 0.02, "Wh", "same mission at half the step")
    receipt("Time step", f"Quad hold error p95, {dt0 * 1e3:g} ms vs {dt0 * 500:g} ms step", a["legs"][1]["err95_m_p50"],
            b["legs"][1]["err95_m_p50"], 0.1, "m", "same mission at half the step; absolute difference", rel=False)
    m, parts, hints = shapes.build("glider", shapes.defaults("glider"))
    spec = dict(name="g", mass=geom.RHO_SEA * m.volume, power_w=30, battery_wh=500, hotel_w=0.6, buoyancy_cc=400, **hints)
    vg = vehicle.build("uuv", m, spec)
    w = mission.World(dict(t0=_t0(), max_hours=1.2, samples=1, drones=[dict(id="g", vehicle=vg, start=[10.0, -95.0, 5],
                                                                            legs=[dict(type="goto", to=[10.2, -95.0, 100])])]), B=1)
    d = w.by_id["g"]
    bottoms, was = 0, True
    while w.t < 3600:
        w.tick()
        dv = bool(getattr(d.ap, "diving", [True])[0])
        bottoms += was and not dv                      # a bottom turn = one full buoyancy swing at depth
        was = dv
    n0 = d.start[0]
    receipt("Glider", "Horizontal speed made good (1 h, 5-100 m saw-tooth)", (d.st.p[0, 0] - n0) / w.t, 0.25, 0.25, "m/s",
            "Slocum-class gliders make 0.2-0.35 m/s horizontally (manufacturer-typical, not a specific vehicle)")
    pump_wh = (d.st.energy_wh[0] - vg.hotel_w * w.t / 3600)
    receipt("Glider", "Pump energy per full buoyancy swing at 100 m", pump_wh / max(bottoms, 1),
            geom.RHO_SEA * 9.81 * 100 * 2 * 400e-6 / 0.5 / 3600, 0.35, "Wh", "rho g depth x 2 dV / 0.5 pump efficiency")
    vs, t_yo = ctrl.glide_sim(vg, 5, 100)
    receipt("Glider", "Steady-glide formula vs 6-DOF yo (speed made good, 5-100 m)", ctrl.glide_speed(vg) * np.cos(np.radians(26)), vs,
            0.25, "m/s", "our 6-DOF sim incl. top/bottom turns (consistency of two models, not a measurement)")


def _t0():
    from cafe import env as envm
    cat = envm.catalog()
    tepex = "2023-03-07T17:00:00"            # the TEPEX case every fleet receipt was written for
    return tepex if not cat or any(t.isoformat() == tepex for t in cat) else next(iter(cat)).isoformat()


def sensor_receipts() -> None:
    """The sensor models (`cafe.sensors`) against the figures of the sheets they come from, run as Monte Carlo samples on states made by hand, with fixed seeds,
    and two exact cases. It needs no weather data, no CFD result and no mission. Sample 0 of a batch is the nominal run, which carries no random error, so each
    statistic is over the other `N`; every tolerance is at least 5 standard errors of its statistic at that `N` (the source of each row says how many)."""
    import copy
    from types import SimpleNamespace as NS
    from cafe import sensors, shapes
    G, N, tol = "Sensors", 40000, 0.02
    q = geom.SAMPLES["quad"]
    quad = vehicle.build("uav", q["make"](), q["spec"])
    m, _, hints = shapes.build("glider", shapes.defaults("glider"))
    sub = vehicle.build("uuv", m, dict(name="g", mass=geom.RHO_SEA * m.volume, power_w=30, battery_wh=500, hotel_w=0.6, buoyancy_cc=400, **hints))

    def fit(v: Any, **over: Any) -> Any:
        """`v` carrying the sensors a design's `sensors=over` gives it (every other sensor at its default)."""
        w = copy.copy(v)
        w.sensors = sensors.resolve(v.kind, sensors.clean(over, v.kind))
        return w

    def suite(v: Any, B: int, seed: int, p: tuple[float, float, float] = (0.0, 0.0, 0.0), yaw: float = 0.0,
              vel: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> tuple[Any, Any]:
        """(the true state of B samples of `v`, at `p` (N, E, D) with heading `yaw` and body velocity `vel`; its `sensors.Suite` with its own generator)."""
        st = dyn.State(B, len(v.actuators), p=p, q=dyn.euler_to_quat(0.0, 0.0, yaw))
        st.v[:] = vel
        return st, sensors.Suite(v, st, np.random.default_rng(seed))

    # 1-3. GPS and compass of a quad at rest with heading 1 rad: the first reading is the stationary error
    st, su = suite(fit(quad), N + 1, 1, yaw=1.0)
    e = su.bel.p[1:, :2] - st.p[1:, :2]
    receipt(G, f"GPS horizontal error: median of {N} fixes", np.median(np.hypot(e[:, 0], e[:, 1])), 2.5, tol, "m",
            "u-blox NEO-M8N data sheet (UBX-15031086), Table 1: horizontal position 2.5 m, footnote 'CEP, 50%, 24 hours static'; the model draws a circular "
            "normal error with sigma = CEP / 1.1774 = 2.12 m per axis (derived). Standard error of a median at N=40000: 0.36 %; tolerance 2 % is 5.5 of them")
    receipt(G, f"GPS velocity error per axis: RMS of {2 * N} draws (north and east)", np.sqrt(np.mean(su.vh[1:] ** 2)), 0.05, tol, "m/s",
            "u-blox NEO-M8N data sheet, Table 1: velocity 0.05 m/s, footnote '50% at 30 m/s'. The sheet states it as a 50 % figure at 30 m/s and the "
            "model uses it as one sigma per axis: that reading is ours. Standard error at 80000 draws: 0.25 %; tolerance 2 % is 8 of them")
    h = np.degrees((su.yaw[1:] - 1.0 + np.pi) % (2 * np.pi) - np.pi)
    receipt(G, f"Compass heading error: RMS of {N} draws", np.sqrt(np.mean(h ** 2)), 2.0, tol, "deg",
            "VectorNav VN-100 product brief (12-0024-R3), p.2: heading (magnetic) 2.0 deg RMS, with a valid hard/soft-iron calibration. "
            "Standard error of an RMS at N=40000: 0.35 %; tolerance 2 % is 5.7 of them")

    # 4. depth: the sheet's bound by pressure range, taken at 30, 100 and 250 m
    for z, band in ((30.0, 0.5), (100.0, 1.0), (250.0, 2.0)):
        st, su = suite(fit(sub), N + 1, 4, p=(0.0, 0.0, z))
        bracket(G, f"Depth error at {z:g} m: largest of {N} draws, inside the sheet's +-{band:g} m", np.abs(su.bel.p[1:, 2] - z).max(), 0.99 * band,
                band + 5 * 0.002, "m",
                "TE MS5837-30BA data sheet, p.3: accuracy +-50 mbar (0 to 6 bar), +-100 mbar (0 to 20 bar), +-200 mbar (0 to 30 bar), 0 to 45 C; 50 mbar of "
                "sea water is about 0.5 m (derived). The band is the sheet's bound and the model draws the error uniformly over it, plus the sheet's 0.2 mbar "
                "RMS resolution (2 mm): the upper bound allows 5 of them. 40000 draws of a uniform reach 99.99 % of the band, so the lower bound is 99 % of it")

    # 5. barometer of a quad at 20 m
    st, su = suite(fit(quad), N + 1, 5, p=(0.0, 0.0, -20.0))
    receipt(G, f"Barometer altitude noise: RMS of {N} draws", np.sqrt(np.mean((su.bel.p[1:, 2] + 20.0) ** 2)), 0.10, tol, "m",
            "TE MS5611-01BA03 data sheet (06/2017): RMS resolution 0.012 mbar at OSR 4096, which the sheet gives as an 'altitude resolution of 10 cm'. "
            "Standard error of an RMS at N=40000: 0.35 %; tolerance 2 % is 5.7 of them")

    # 6. DVL: a sub 20 m over a seafloor 40 m down (bottom lock, no fix) moves 1 km due north at 1 m/s; the compass is exact, so the error is the scale
    B = N + 1
    st, su = suite(fit(sub, dvl={}, compass=dict(deg=0)), B, 6, p=(0.0, 0.0, 20.0))
    p0 = su.bel.p[:, 0].copy()
    for _ in range(100):
        st.t += 10.0
        st.p[:, 0] += 10.0
        su.update(st, np.zeros((B, 3)), 10.0, floor=40.0)
    along = (su.bel.p[1:, 0] - p0[1:]) - st.p[1:, 0]
    receipt(G, f"DVL bottom track: spread of the along-track error after 1 km, over {N} runs", 100.0 * np.std(along) / st.p[1, 0], 1.01, tol, "% of distance",
            "Water Linked DVL A50 data sheet (WL-21035-4 v5), p.2: 'Long term accuracy +-1.01 % (Standard version)'. Read here as one sigma of a scale error "
            "drawn once per run: that reading is ours. Standard error of a spread at N=40000: 0.35 %; tolerance 2 % is 5.7 of them")

    # 7. dead-reckoned speed of a sub at 0.5 m/s, heading north, compass exact, no current
    st, su = suite(fit(sub, compass=dict(deg=0)), N + 1, 7, p=(0.0, 0.0, 20.0), vel=(0.5, 0.0, 0.0))
    receipt(G, f"Dead-reckoned speed: spread of the horizontal speed error over {N} runs", np.std(np.hypot(su.vh[1:, 0], su.vh[1:, 1]) - 0.5), 0.03, tol,
            "m/s", "Merckelbach, Smeed and Griffiths 2010 (JTECH 27, p.555): in the Slocum's dead-reckoning algorithm 'the bias in horizontal "
            "velocity is about 0.03 m/s'. The model draws each run's bias from a normal with that sigma (our reading) and assumes it for propeller subs too. "
            "Standard error of a spread at N=40000: 0.35 %; tolerance 2 % is 5.7 of them")

    # 8. acoustic range between two subs at rest 1 km apart and 30 m down: the ping sent at t=0 lands after the two-way travel time (1.33 s)
    ends = []
    for i, x in enumerate((0.0, 1000.0)):
        st, su = suite(fit(sub), B, 8 + i, p=(x, 0.0, 30.0))
        ends.append(NS(id="ab"[i], st=st, sense=su))
    hop = sensors.Hop(ends[0], ends[1], np.random.default_rng(10))
    hop.step(0.0)
    hop.step(3.0)
    receipt(G, f"Acoustic range at 1 km: spread of the range error over {N} pings", np.std(hop.range[1:] - 1000.0), np.hypot(1000.0 * 0.5 / 1500.0, 0.1), tol,
            "m",
            "Sea-Bird Application Note 06, p.1: 'A CTD can predict absolute SV to something better than 0.5 meters/second' (sound-speed error 0.5 m/s of a "
            "nominal 1500 m/s: the 1500 m/s is a nominal value assumed here, not a quoted one), combined with Blueprint SeaTrac X150 data sheet "
            "(DA-140-P00233-07), p.4: range resolution '+-0.1m (dependant on provided VOS accuracy)'. Reference: hypot(1000 x 0.5 / 1500, 0.1). "
            "Standard error of a spread at N=40000: 0.35 %; tolerance 2 % is 5.7 of them")

    # 9. exact: a sub dead-reckons for 1 h through water that moves at c = (0.15, -0.2) m/s, every random error at zero, never surfacing
    zero = dict(gps=dict(cep_m=0, vel_ms=0), compass=dict(deg=0), depth=dict(m=0), dr=dict(speed_ms=0), acoustic=dict(m=0, c_ms=0))
    c, w, dt_, B = np.array([0.15, -0.2]), np.array([0.4, 0.1]), 5.0, 4
    st, su = suite(fit(sub, **zero), B, 11, p=(0.0, 0.0, 20.0))
    for _ in range(720):
        st.t += dt_
        st.p[:, :2] += (w + c) * dt_
        st.v[:, :2] = w + c
        su.update(st, np.tile([*c, 0.0], (B, 1)), dt_)
    receipt(G, "Dead reckoning in a 0.25 m/s current for 1 h, every random error zero: estimate off by current x time (900 m, the current's direction); "
               "largest departure from that over 4 samples", np.abs((st.p[:, :2] - su.bel.p[:, :2]) - c * 3600.0).max(), 0.0, 1e-6, "m",
            "exact: the sub knows its velocity through the water and not the water's, so each step it misses the current by c dt; floating-point rounding only",
            rel=False)

    # 10. exact: a quad with a GPS and every error at zero flies a random motion (velocity, roll, pitch and yaw drawn anew at every 0.05 s step) for 2 min
    rng = np.random.default_rng(12)
    B, dt_ = 8, 0.05
    st, su = suite(fit(quad, gps=dict(cep_m=0, vel_ms=0), compass=dict(deg=0), baro=dict(m=0)), B, 13, p=(0.0, 0.0, -20.0))
    vn, worst = np.zeros((B, 3)), 0.0
    for _ in range(2400):
        vn = 0.98 * vn + rng.normal(0.0, 0.3, (B, 3))
        st.t += dt_
        st.p += vn * dt_
        st.q[:] = dyn.euler_to_quat(rng.uniform(-0.5, 0.5, B), rng.uniform(-0.5, 0.5, B), rng.uniform(-np.pi, np.pi, B))
        st.v[:] = dyn.bmtv(dyn.quat_to_R(st.q), vn)
        su.update(st, np.zeros((B, 3)), dt_)
        worst = max(worst, np.abs(su.bel.p - st.p).max())
    receipt(G, "With every error zero and a GPS, estimate minus truth through a random 2 min flight: largest position departure over 8 samples", worst, 0.0,
            1e-9, "m", "exact: the fix is the truth of 0.12 s ago, carried forward by the displacement dead-reckoned since", rel=False)


def crosscheck_receipts(results: Any) -> None:
    """Same mission, two independent autopilots on the same physics: ours (fast mode) and ArduPilot SITL.
    Reads the pair recorded in runs/crosscheck.json (SITL runs take minutes, so they aren't rerun here). Like the CFD results, it counts only when it
    carries its stamp and the code that made it is the code that is here."""
    if not (c := stored(results / "crosscheck.json", "Emulator")):
        return
    rec, tag = c
    n0 = len(OUT)
    for drone, x in rec["drones"].items():
        receipt("Emulator", f"{drone}: battery left, fast mode vs {x['firmware']}", x["fast"]["battery_left"],
                x["sitl"]["battery_left"], 0.03, "", "ArduPilot SITL flying the same physics")
        receipt("Emulator", f"{drone}: hold error p95, fast mode vs {x['firmware']}", x["fast"]["hold_p95"],
                x["sitl"]["hold_p95"], 0.5, "m", "absolute difference; both well inside the 3 m tolerance", rel=False)
    _tag(n0, tag)


RESULTS_DEFAULT = "/work/runs"


def main(argv: list[str]) -> int:
    """`python -m cafe.receipts [RESULTS_DIR]` runs every app receipt (RESULTS_DIR, default `RESULTS_DEFAULT`, holds the stored CFD and SITL results and gets
    receipts.json); `python -m cafe.receipts stamp FILE...` stamps stored results (see `stamp_file`). A first word that is no existing directory, and `stamp`
    with no file, is a usage error (exit 2) before any receipt runs: any word used to be taken for the results directory (round 14, M-3)."""
    p = argparse.ArgumentParser(prog="python -m cafe.receipts", description=main.__doc__)
    p.add_argument("words", nargs="*", metavar="RESULTS_DIR | stamp FILE...")
    w = p.parse_args(argv).words
    if w[:1] == ["stamp"]:                                         # see `stamp_file`
        if len(w) < 2:
            p.error("stamp needs at least one FILE")
        try:
            for f in w[1:]:
                print(f"stamped {stamp_file(f)}")
        except ValueError as e:                                     # a ConfigError: the file is missing, not JSON, or not an object; or no commit to name
            sys.exit(f"error: {e}")
        except OSError as e:                                        # a read-only directory (/work is mounted read-only under pm.sh), a full disk
            from cafe.pm.config import os_error_text
            sys.exit(f"error: nothing was stamped: {os_error_text(e)}")
        return 0
    if len(w) > 1 or (w and not (w[0] and pathlib.Path(w[0]).is_dir())):         # "" is Path("."): the current directory, not a word
        p.error(f"{' '.join(w)!r} is not one existing results directory (the only other command is `stamp FILE...`); make the directory first, "
                f"or give no argument for {RESULTS_DEFAULT}")
    results = pathlib.Path(w[0]) if w else pathlib.Path(RESULTS_DEFAULT)
    t0 = time.time()
    geometry_receipts()
    env_receipts()
    weather_receipts()
    dynamics_receipts()
    hull_lift_algebra_receipts()
    ocean_receipts()
    bem_receipts()
    fea_receipts()
    fleet_receipts()
    sensor_receipts()
    cfd_receipts(results)
    crosscheck_receipts(results)
    if results.is_dir():                                            # the default /work/runs is not there on a bare machine; a named one was checked above
        from cafe.pm.config import write_json
        write_json(results / "receipts.json", OUT, indent=1)
    scored = [r for r in OUT if r.get("kind") != "context"]
    bad = [r for r in scored if not r["ok"]]
    print(f"{len(scored) - len(bad)}/{len(scored)} receipts pass, {len(OUT) - len(scored)} context rows ({time.time() - t0:.0f}s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
