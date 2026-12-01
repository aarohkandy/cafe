"""Public ocean data for the mission box, used when the weather files carry no ocean:

  currents  HYCOM GOFS 3.1 analysis (expt_93.0): 3-D, 1/12 deg, 3-hourly, Jan 2018 - Sep 2024 (OPeNDAP; the
            GLBv grid until Feb 2020, the GLBy grid from Dec 2018)
  waves     NOAA WAVEWATCH III global (NWW3_Global_Best): Hs, peak period, peak direction, hourly, 0.5 deg (ERDDAP)

Each request is cut to the box/time window, fetched once and cached under /work/ocean, so a mission or
reachability map re-run costs nothing. If a server is down the caller falls back to labelled estimates.
"""
import datetime as dt, hashlib, json, os, pathlib, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
import numpy as np

from cafe import atomic
from cafe.pm.jsonio import load_json

CACHE = pathlib.Path(os.environ.get("CAFE_WORK", "/work")) / "ocean"
HYCOM = ("https://tds.hycom.org/thredds/dodsC/GLBy0.08/expt_93.0/uv3z",     # same experiment, same units and
         "https://tds.hycom.org/thredds/dodsC/GLBv0.08/expt_93.0/uv3z")     # 0-360 longitudes; first that covers t0
WW3 = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/NWW3_Global_Best"
WW3_180 = "https://pae-paha.pacioos.hawaii.edu/erddap/griddap/ww3_global_lon180"
EPOCH = dt.datetime(2000, 1, 1)
# tds.hycom.org can accept the connection and then never answer (2026-10: a 134 KB time axis returned 0 bytes in
# 120 s), and netCDF4/libcurl have no timeout. So every HYCOM read runs in a child process we can kill. The axes
# (time, lat, lon, depth: small) get a short deadline and are cached forever (expt_93.0 is a closed experiment);
# the box/time slice gets a long one (a 48 h box can take minutes). After a failure HYCOM is not
# retried for DOWN_S, so a dead server costs one deadline per few minutes, not one per mission.
HYCOM_AXES_S = float(os.environ.get("CAFE_HYCOM_AXES_S", 90))
HYCOM_SLICE_S = float(os.environ.get("CAFE_HYCOM_SLICE_S", 300))
DOWN_S = 600


def _key(*a):
    return hashlib.sha1(json.dumps(a, default=str).encode()).hexdigest()[:16]


def currents(t0, hours, lat_range, lon_range, max_depth=250.0):
    """-> dict(t_s [seconds after t0], depth [m, positive down], lat, lon (0-360), u, v [t, depth, lat, lon] m/s,
    floor [lat, lon] seafloor depth as the model's last wet level (nan = deeper than max_depth))."""
    out = _hycom("uv3z", dict(u="water_u", v="water_v"), "hycom", t0, hours, lat_range, lon_range, max_depth)
    # seafloor: the last level above the first one missing everywhere in time. The real bottom lies between the two; the last wet level is the
    # conservative reading (the first dry one let a sub go up to a level gap, 25 to 50 m below 100 m, into the bottom). Land (no wet level) stays level 0.
    wet = ~np.isnan(out["u"]).all(0)                        # [depth, lat, lon]
    out["floor"] = np.where(wet.all(0), np.nan, out["depth"][np.maximum(np.argmin(wet, axis=0) - 1, 0)])
    return out


def temp_salt(t0, lat_range, lon_range, max_depth=250.0):
    """-> dict(t_s, depth, lat, lon, temp [deg C, in situ], salt [psu, practical]) on the same HYCOM grid as currents,
    at the one HYCOM time nearest t0. ponytail: density held for the mission (3-hourly HYCOM can't resolve the internal
    waves that move it faster); a quarter of the download, which tds.hycom.org needed 330 s for at 4 times (2026-10)."""
    return _hycom("ts3z", dict(temp="water_temp", salt="salinity"), "hycom_ts", t0, 0.0, lat_range, lon_range, max_depth, nearest=True)


def _hycom(dataset, names, tag, t0, hours, lat_range, lon_range, max_depth, nearest=False):
    """One HYCOM expt_93.0 dataset cut to the box/time window, cached. uv3z and ts3z share every axis (checked
    2026-10-28 on GLBy), so the uv3z axes index both. names: {output key: HYCOM variable}."""
    lo0, lo1 = sorted(np.mod(lon_range, 360.0))
    key = _key(tag, t0.isoformat(), round(hours, 2), [round(x, 3) for x in lat_range], [round(lo0, 3), round(lo1, 3)], max_depth)
    f = CACHE / f"{tag}_{key}.npz"
    if f.exists():
        z = np.load(f)
        return {k: z[k] for k in z.files}
    down = CACHE / f"{tag}_down"        # per dataset: a slow T/S read must not cost the next mission its currents
    if down.exists() and time.time() - down.stat().st_mtime < DOWN_S:
        raise TimeoutError(f"HYCOM did not answer {time.time() - down.stat().st_mtime:.0f} s ago; not retrying for {DOWN_S} s")
    want0 = (t0 - EPOCH).total_seconds() / 3600 - 3
    want1 = want0 + hours + 6
    try:
        spans = []
        for url in HYCOM:
            ax = _axes(url)
            th = ax["time"]                                  # hours since 2000-01-01
            k = np.where((th >= want0) & (th <= want1))[0]
            if len(k):
                if nearest:
                    k = k[[np.argmin(np.abs(th[k] - want0 - 3))]]
                break
            spans.append(f"{EPOCH + dt.timedelta(hours=float(th[0])):%Y-%m-%d} to {EPOCH + dt.timedelta(hours=float(th[-1])):%Y-%m-%d}")
        else:
            raise ValueError(f"HYCOM has no data for {t0:%Y-%m-%d} (covers {', '.join(spans)})")
        lat, lon, dep = ax["lat"], ax["lon"], ax["depth"]
        j = np.where((lat >= min(lat_range) - 0.1) & (lat <= max(lat_range) + 0.1))[0]
        i = np.where((lon >= lo0 - 0.1) & (lon <= lo1 + 0.1))[0]
        d = np.where(dep <= max_depth)[0]
        d = np.r_[d, d[-1] + 1] if d[-1] + 1 < len(dep) else d
        sl = [int(x) for x in (k[0], k[-1] + 1, d[0], d[-1] + 1, j[0], j[-1] + 1, i[0], i[-1] + 1)]
        tmp = atomic.tmp_name(f)         # a name nobody can guess, of its own per call (two missions may fetch the same box); the child writes it with O_EXCL
        try:
            _child("_slice", url.rsplit("/", 1)[0] + "/" + dataset, json.dumps(sl), json.dumps(names), tmp, deadline=HYCOM_SLICE_S)
            with np.load(tmp) as z:
                got = {n: z[n] for n in names}
        finally:
            tmp.unlink(missing_ok=True)
    except (TimeoutError, RuntimeError):
        CACHE.mkdir(parents=True, exist_ok=True)
        down.touch()
        raise
    down.unlink(missing_ok=True)
    out = dict(t_s=(np.asarray(th[k], float) - (t0 - EPOCH).total_seconds() / 3600) * 3600, depth=np.asarray(dep[d], float),
               lat=np.asarray(lat[j], float), lon=np.asarray(lon[i], float), **got)
    CACHE.mkdir(parents=True, exist_ok=True)
    atomic.write_with(f, lambda fh: np.savez_compressed(fh, **out))      # a kill leaves the old file or none (P-R15A-3)
    return out


def _child(*args, deadline):
    """Run `python -m cafe.ocean <args>` and kill it after `deadline` s: a hung OPeNDAP read can't be interrupted
    from inside the process, but a child can be killed. Raises TimeoutError (deadline) or RuntimeError (it failed)."""
    try:
        r = subprocess.run([sys.executable, "-m", "cafe.ocean", *map(str, args)], capture_output=True, text=True, timeout=deadline,
                           cwd=pathlib.Path(__file__).parent.parent)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"HYCOM gave no answer within {deadline:.0f} s")
    if r.returncode:
        raise RuntimeError("HYCOM read failed: " + (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1][:200])


def _axes(url):
    """time/lat/lon/depth of one HYCOM experiment, read once (under HYCOM_AXES_S) and cached on disk."""
    f = CACHE / f"hycom_axes_{_key(url)}.npz"
    if not f.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        _child("_axes", url, f, deadline=HYCOM_AXES_S)
    z = np.load(f)
    return {k: z[k] for k in z.files}


def _child_axes(url, out):
    import netCDF4
    ds = netCDF4.Dataset(url)
    axes = {k: np.asarray(ds[k][:], float) for k in ("time", "lat", "lon", "depth")}
    atomic.write_with(out, lambda fh: np.savez(fh, **axes))           # a temporary of its own, O_EXCL, then os.replace (round 16, S2)


def _child_slice(url, sl, names, out):
    import netCDF4
    k0, k1, d0, d1, j0, j1, i0, i1 = load_json(sl)
    ds = netCDF4.Dataset(url)
    s = (slice(k0, k1), slice(d0, d1), slice(j0, j1), slice(i0, i1))
    arrays = {n: np.ma.filled(ds[v][s].astype(float), np.nan) for n, v in load_json(names).items()}
    atomic.write_with(out, lambda fh: np.savez(fh, **arrays))        # the parent reads `out` only once it is whole (and the child's own temporary is O_EXCL)


def _get(url):
    """GET with retries: ERDDAP throws the odd 5xx/timeout under load. A 4xx is an answer, not a hiccup."""
    import time
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read().decode()
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 2 or (isinstance(e, urllib.error.HTTPError) and e.code < 500):
                raise
            time.sleep(5 * 3 ** attempt)


def waves(t0, hours, lat_range, lon_range):
    """-> dict(t_s, lat, lon (0-360), hs [m], tp [s], dir_from [deg, nautical]) on the WW3 grid."""
    lo0, lo1 = sorted(np.mod(lon_range, 360.0))
    key = _key("ww3", t0.isoformat(), round(hours, 2), [round(x, 3) for x in lat_range], [round(lo0, 3), round(lo1, 3)])
    f = CACHE / f"ww3_{key}.npz"
    if f.exists():
        z = np.load(f)
        return {k: z[k] for k in z.files}
    ta = (t0 - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:00:00Z")
    tb = (t0 + dt.timedelta(hours=hours + 1)).strftime("%Y-%m-%dT%H:00:00Z")
    la0, la1 = min(lat_range) - 0.5, max(lat_range) + 0.5
    w180 = lambda x: (x + 180.0) % 360.0 - 180.0
    # the same UH/NCEP model from two servers: NOAA's copy (0-360 lon) proxies PacIOOS, and the proxy has
    # broken before while PacIOOS's own -180..180 copy kept working
    sources = [(WW3, lo0 - 0.5, lo1 + 0.5)]
    if w180(lo0 - 0.5) < w180(lo1 + 0.5):               # (not across the dateline)
        sources.append((WW3_180, w180(lo0 - 0.5), w180(lo1 + 0.5)))
    text, errs = None, []
    for base, a, b in sources:
        sel = f"[({ta}):({tb})][(0.0)][({la0}):({la1})][({a}):({b})]"
        url = base + ".csv?" + ",".join(v + urllib.parse.quote(sel) for v in ("Thgt", "Tper", "Tdir"))
        try:
            text = _get(url)
            break
        except (urllib.error.URLError, TimeoutError) as e:
            errs.append(f"{base.rsplit('/', 1)[-1]}: {e}")
    if text is None:
        raise ValueError("WAVEWATCH III unavailable (" + "; ".join(errs) + ")")
    rows = [l.split(",") for l in text.splitlines()[2:] if l.strip()]
    if not rows:
        raise ValueError("WAVEWATCH III returned no data for this box/time")
    tt = sorted({r[0] for r in rows}); la = sorted({float(r[2]) for r in rows}); lo = sorted({float(r[3]) for r in rows})
    shape = (len(tt), len(la), len(lo))
    hs, tp, di = (np.full(shape, np.nan) for _ in range(3))
    ti = {t: n for n, t in enumerate(tt)}; ji = {x: n for n, x in enumerate(la)}; ii = {x: n for n, x in enumerate(lo)}
    num = lambda s: float(s) if s not in ("", "NaN") else np.nan
    for r in rows:
        a = (ti[r[0]], ji[float(r[2])], ii[float(r[3])])
        hs[a], tp[a], di[a] = num(r[4]), num(r[5]), num(r[6])
    secs = np.array([(dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%SZ") - t0).total_seconds() for t in tt])
    out = dict(t_s=secs, lat=np.array(la), lon=np.mod(np.array(lo), 360.0), hs=hs, tp=tp, dir_from=di)
    CACHE.mkdir(parents=True, exist_ok=True)
    atomic.write_with(f, lambda fh: np.savez_compressed(fh, **out))      # a kill leaves the old file or none (P-R15A-3)
    return out


def _deadline_check():
    """The deadline must fire on a server that accepts the connection and never answers (what tds.hycom.org did)."""
    import socket, threading
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5)
    held = []
    threading.Thread(target=lambda: [held.append(srv.accept()) for _ in range(9)], daemon=True).start()
    global HYCOM_AXES_S
    HYCOM_AXES_S, t = 4.0, time.time()
    try:
        _axes(f"http://127.0.0.1:{srv.getsockname()[1]}/thredds/dodsC/blackhole")
    except TimeoutError as e:
        assert 3.5 < time.time() - t < 8, time.time() - t
        print("deadline ok:", e, f"({time.time() - t:.1f} s)")
        return
    raise AssertionError("a server that never answers did not hit the deadline")


if __name__ == "__main__" and sys.argv[1:2] == ["_axes"]:
    _child_axes(*sys.argv[2:])
elif __name__ == "__main__" and sys.argv[1:2] == ["_slice"]:
    _child_slice(*sys.argv[2:])
elif __name__ == "__main__" and sys.argv[1:2] == ["deadline"]:
    _deadline_check()          # ./run.sh python -m cafe.ocean deadline
elif __name__ == "__main__":
    t0 = dt.datetime(2023, 3, 7, 17)
    c = currents(t0, 6, (9.5, 10.5), (-95.5, -94.5))
    print("HYCOM", c["u"].shape, "depths", c["depth"][:6], "...", c["depth"][-1], "surface u mean", np.nanmean(c["u"][:, 0]))
    assert c["u"].shape[1] == len(c["depth"]) and np.isfinite(c["u"][:, 0]).any()
    c2 = currents(t0, 6, (9.5, 10.5), (-95.5, -94.5))          # cached
    assert np.array_equal(np.nan_to_num(c["u"]), np.nan_to_num(c2["u"]))
    try:
        w = waves(t0, 6, (9.5, 10.5), (-95.5, -94.5))
        print("WW3 Hs", np.nanmean(w["hs"]), "Tp", np.nanmean(w["tp"]))
    except Exception as e:
        print("WW3 unavailable right now:", type(e).__name__, str(e)[:120])
    print("ocean ok")
