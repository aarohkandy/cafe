"""Live sessions: YOUR fleet code drives the drones, the simulator supplies physics and weather.

    create  -> World with one run per drone (no Monte Carlo) and an "external" leg per drone
    step    -> set each drone's target (lat, lon, depth/altitude, optional speed), advance N seconds
    state   -> what each robot knows (its navigation estimate, its sensors' readings, the measured range of every range
               requirement), the battery, and under `truth` where everything really is, to score with

The built-in autopilots fly to the targets (like a GUIDED-mode autopilot would), so your code is tested
at the level it actually works: deciding where each drone should be. They fly on the same estimate your code
reads (`cafe/sensors.py`), unless the session is created with "sensors": "perfect".
"""
import threading, time, uuid
import numpy as np

from cafe import dyn
from cafe.mission import World, TICK, z_to_down
from cafe.pm.jsonio import finite_real   # stdlib only: the live image has no pyyaml, which `cafe.pm.config` imports

SESSIONS = {}
LOCK = threading.Lock()
MAX_SESSIONS = 4
MAX_DRONES = 12
IDLE_S = 3600


def create(body, load_vehicle):
    with LOCK:
        for sid in [k for k, s in SESSIONS.items() if time.time() - s["used"] > IDLE_S]:
            SESSIONS.pop(sid)
        if len(SESSIONS) >= MAX_SESSIONS:
            raise ValueError("too many live sessions open; end one first")
    drones, links = body.get("drones"), body.get("links") or []
    if not (all(isinstance(v, list) and all(isinstance(x, dict) for x in v) for v in (drones, links)) and isinstance(body.get("t0"), str)):
        raise ValueError("drones must be a list of objects, links a list of objects and t0 a date-time string")
    if not (1 <= len(drones) <= MAX_DRONES):
        raise ValueError(f"a live session takes 1 to {MAX_DRONES} drones")
    from cafe import env as envm
    import datetime as dt
    t0 = dt.datetime.fromisoformat(body["t0"])
    # A session's weather and ocean are loaded when it is created (two days of 3-D HYCOM took ~15 min on first
    # use), and a session ends after an hour idle, so it covers `hours` (default 6) rather than all it could.
    hours = body.get("hours", 6)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not (0.5 <= hours <= 48):
        raise ValueError("hours must be a number from 0.5 to 48")
    avail = envm.hours_after(t0)          # a World of H hours reads weather out to t0 + H + 2 h (mission.World)
    # sensors are on unless the session asks for "perfect": your code is then tested on what the robots would know, not on the truth
    mission = dict(t0=body["t0"], max_hours=max(0.5, min(float(hours), avail - 2)), samples=1, seed=body.get("seed", 0), links=links,
                   sensors=body.get("sensors", "on"),
                   drones=[dict(id=x["id"], vehicle=load_vehicle(x["design"]), start=x["start"], legs=[{"type": "external"}],
                                **{k: x[k] for k in ("surface_min",) if x.get(k) is not None}) for x in body["drones"]])
    w = World(mission, B=1)
    sid = uuid.uuid4().hex          # the id is the only key to the session: keep it unguessable
    with LOCK:
        SESSIONS[sid] = dict(world=w, used=time.time(), lock=threading.Lock())
    return sid, state(w)


def get(sid):
    s = SESSIONS.get(sid)
    if s is None:
        raise KeyError(sid)
    s["used"] = time.time()
    return s


def step(sid, seconds, targets):
    s = get(sid)
    w = s["world"]
    if not (0 < seconds <= 600):
        raise ValueError("step between 0 and 600 seconds at a time")
    if not isinstance(targets or {}, dict):
        raise ValueError("targets must be {drone_id: {lat, lon, z, speed}}")
    with s["lock"]:
        new = {}                          # check every target first: a bad one changes nothing
        for did, tg in (targets or {}).items():
            d = w.by_id.get(did)
            if d is None:
                raise ValueError(f"no drone {did!r} in this session")
            bad = ValueError(f"{did}: target needs numeric lat, lon (and optional z, speed)")
            try:
                lat, lon, z, speed = tg["lat"], tg["lon"], tg.get("z", 0), tg.get("speed")
            except (KeyError, TypeError):
                raise bad
            if not all(finite_real(v) for v in (lat, lon, z)) or not (speed is None or finite_real(speed)):    # no bool, text, NaN or integer too big for a float
                raise bad
            lat, lon, z, speed = float(lat), float(lon), float(z), None if speed is None else float(speed)
            if not (-90 <= lat <= 90):
                raise ValueError(f"{did}: target is not a real position")
            if speed is not None and not (0 < speed <= float(np.max(d.ap.v_max))):
                raise ValueError(f"{did}: speed must be above 0 and at most {float(np.max(d.ap.v_max)):.2f} m/s")
            if d.veh.kind != "usv" and z < 0:
                raise ValueError(f"{did}: z is {'depth' if d.veh.kind == 'uuv' else 'altitude'} and must be >= 0")
            if d.veh.kind != "uav" and w.E.surface(lat, lon, w.t)["land"].any():
                raise ValueError(f"{did}: target is on land")
            n, e = w.frame.to_ne(lat, lon)
            p = np.array([n, e, d.st.p[0, 2] if d.veh.kind == "usv" else z_to_down(d.veh.kind, z)])
            new[did] = (p, speed)
        for did, (p, speed) in new.items():
            leg = w.by_id[did].legs[0]
            leg["_p"], leg["_speed"] = p, speed
        for _ in range(int(round(seconds / TICK))):
            w.tick()
        return state(w)


def state(w):
    """One shape, sensors on or perfect. The top level of a drone is what the robot knows: its navigation estimate (the position its own autopilot
    flies on) and, under `sensors`, each sensor's latest reading. `truth` is the true state, which a real robot cannot read: it is there to score
    with. A link's `distance_m` is the last measured range (None until there is one) and its `truth` the true distance and whether it is in range.
    With perfect sensors the two are the same numbers."""
    out = dict(t=round(w.t, 2), sensors=w.sensors, drones={}, links=[])
    for d in w.drones:
        lat, lon = w.frame.to_ll(d.st.p[:, 0], d.st.p[:, 1])
        R = dyn.quat_to_R(d.st.q)[0]
        v = R @ d.st.v[0]
        eul = np.degrees(dyn.quat_to_euler(d.st.q)[0])
        e = d.env
        flow = e["wind_ne"][0] if d.veh.kind == "uav" else e["current_ne"][0]
        truth = dict(lat=float(lat[0]), lon=float(lon[0]), z=float(-d.st.p[0, 2]) if d.veh.kind != "uuv" else float(d.st.p[0, 2]),
                     heading_deg=float(eul[2] % 360), ground_speed=float(np.hypot(v[0], v[1])), vertical_speed=float(-v[2]))
        known = d.sense.report(w.frame) if d.sense else dict(truth, position_source="truth", fix_age_s=0.0, sensors=None)
        out["drones"][d.id] = dict(
            known, z_meaning="depth (m)" if d.veh.kind == "uuv" else "altitude (m)",
            battery_left=float(1 - d.st.energy_wh[0] / d.veh.battery_wh), alive=bool(d.st.alive[0]), failure=str(d.fail[0]) or None,
            truth=dict(truth, flow_ne=[float(x) for x in flow], flow_kind="wind" if d.veh.kind == "uav" else "current"))
    for lk in w.links:
        e = lk.a.st.p[0] - lk.b.st.p[0]
        dist = float(np.linalg.norm(e[:2] if lk.horizontal else e))
        hop = w.hops.get(frozenset((lk.a.id, lk.b.id)))
        seen = hop.report(w.t) if hop else dict(distance_m=dist, age_s=0.0, via="truth")
        out["links"].append(dict(seen, a=lk.a.id, b=lk.b.id, max_m=lk.max_m, truth=dict(distance_m=dist, in_range=dist <= lk.max_m)))
    return out


def end(sid):
    with LOCK:
        SESSIONS.pop(sid, None)
