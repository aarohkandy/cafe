"""Sensor models of the cafe app (`cafe/sensors.py`): what a robot's sensors report, the navigation estimate its autopilot flies on, and the scoring
that stays on the truth. Every test here fails on the tree before the sensor models (c7ca35e): there is no `cafe.sensors`, `mission.World` takes no
`sensors`, and the autopilot reads the true state."""
import contextlib
import json
import pathlib
import re

import numpy as np
import pytest

from cafe import dyn, env as envm, geom, mission, sensors, shapes, vehicle
from cafe.pm.jsonio import finite_real

T0 = "2023-03-07T17:00:00"


class Sea:
    """A flat ocean in place of `env.Env`: one current and one wind everywhere, no land, no waves, a flat seafloor. The class attributes are the sea
    of the next `World`."""
    frozen, has_current = False, True
    current, wind, floor = (0.0, 0.0), (0.0, 0.0), 4000.0

    def __init__(self, t0, hours, lat_range, lon_range):
        self.t0 = self.data_time = t0
        self.sources = dict(wind="flat", current="flat", waves="flat")

    def wind_lag_h(self, t_s):
        return np.zeros(np.shape(t_s))

    def surface(self, lat, lon, t_s):
        return dict(land=np.zeros(np.size(lat), bool))

    def at(self, lat, lon, t_s, z_up):
        n = np.size(lat)
        rep = lambda v: np.tile(np.asarray(v, float), (n, 1))
        return dict(wind_ne=rep(self.wind), current_ne=rep(self.current), u10=np.full(n, float(np.hypot(*self.wind))), ust=np.full(n, 0.01),
                    rho_air=np.full(n, 1.2), rho_water=np.full(n, 1025.0), land=np.zeros(n, bool), wind10_ne=rep(self.wind), hs=np.zeros(n),
                    tp=np.full(n, 8.0), wave_to=np.zeros(n), floor=np.full(n, self.floor))


@pytest.fixture
def sea(monkeypatch):
    """`mission.World` over the flat ocean; set `sea.current`, `sea.wind` or `sea.floor` before making a world."""
    monkeypatch.setattr(envm, "Env", Sea)
    for k, v in (("current", (0.0, 0.0)), ("wind", (0.0, 0.0)), ("floor", 4000.0)):
        monkeypatch.setattr(Sea, k, v)
    return Sea


@pytest.fixture(scope="module")
def quad():
    s = geom.SAMPLES["quad"]
    return lambda **sens: vehicle.build("uav", s["make"](), dict(s["spec"], sensors=sens))


@pytest.fixture(scope="module")
def glider():
    m, parts, hints = shapes.build("glider", shapes.defaults("glider"))
    spec = dict(name="g", mass=geom.RHO_SEA * m.volume, power_w=30, battery_wh=500, hotel_w=0.6, buoyancy_cc=400, **hints)
    return lambda **sens: vehicle.build("uuv", m, dict(spec, sensors=sens))


def world(drones, B=1, hours=1.0, **kw):
    return mission.World(dict(t0=T0, max_hours=hours, samples=B, drones=drones, **kw), B=B)


def run(w, seconds):
    while w.t < seconds - 1e-9:
        w.tick()
    return w


def still(B, p=(0.0, 0.0, 0.0), t=0.0):
    """A state at rest at `p` (N, E, D) for B samples."""
    st = dyn.State(B, 4, p=p)
    st.t = t
    return st


EXACT = dict(gps=dict(cep_m=0, vel_ms=0), compass=dict(deg=0), baro=dict(m=0))       # every error of a quad's sensors at zero


def test_the_world_flies_on_the_truth_unless_sensors_are_on(sea, quad):
    leg = [dict(type="goto", to=[10.0005, -95.0, 20])]
    assert world([dict(id="q", vehicle=quad(), start=[10.0, -95.0, 2], legs=leg)]).by_id["q"].sense is None
    w = world([dict(id="q", vehicle=quad(), start=[10.0, -95.0, 2], legs=leg)], sensors="perfect")
    assert w.sensors == "perfect" and w.by_id["q"].sense is None and w.hops == {}
    w = world([dict(id="q", vehicle=quad(), start=[10.0, -95.0, 2], legs=leg)], sensors="on")
    assert w.sensors == "on" and isinstance(w.by_id["q"].sense, sensors.Suite)
    with pytest.raises(ValueError, match='sensors must be "on" or "perfect"'):
        world([dict(id="q", vehicle=quad(), start=[10.0, -95.0, 2], legs=leg)], sensors="yes")


def test_with_every_error_at_zero_the_estimate_is_the_truth_and_the_flight_is_the_same_flight(sea, quad):
    leg = [dict(type="goto", to=[10.0005, -95.0, 20])]
    a = run(world([dict(id="q", vehicle=quad(), start=[10.0, -95.0, 2], legs=leg)], sensors="perfect"), 15)
    b = run(world([dict(id="q", vehicle=quad(**EXACT), start=[10.0, -95.0, 2], legs=leg)], sensors="on"), 15)
    q = b.by_id["q"]
    assert np.abs(q.sense.p - q.st.p).max() < 1e-9                            # the GPS fix is 0.12 s old and carried forward: still the truth
    assert np.abs(q.st.p - a.by_id["q"].st.p).max() < 1e-6 and np.linalg.norm(q.st.p[0] - q.start) > 5


def test_the_gps_error_is_the_data_sheets_cep(quad):
    """u-blox NEO-M8N: 2.5 m CEP, so half of the fixes are within 2.5 m of the truth."""
    B = 4000
    s = sensors.Suite(quad(), still(B), np.random.default_rng(1))
    err = np.linalg.norm(s.p[1:, :2], axis=1)                                 # sample 0 is the nominal run of a batch
    assert np.median(err) == pytest.approx(2.5, rel=0.05)
    assert np.linalg.norm(s.p[0, :2]) == 0.0


def test_a_submerged_glider_dead_reckons_and_the_current_it_cannot_feel_is_its_error(sea, glider):
    sea.current = (0.0, 0.2)                                                  # 0.2 m/s to the east
    w = run(world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], legs=[dict(type="goto", to=[10.2, -95.0, 100])])], B=2, sensors="on"), 600)
    g = w.by_id["g"]
    assert g.st.p[0, 2] > 5 and not g.sense.gps_ok[0]                         # under water: no fix
    off = g.st.p[0, :2] - g.sense.p[0, :2]                                    # the nominal run: no random error, only what it cannot know
    assert off[1] == pytest.approx(0.2 * 600, rel=0.01) and abs(off[0]) < 1.0


# ---------------------------------------------------------------------------------------------------------------- helpers for what follows
@contextlib.contextmanager
def flat_sea(**attrs):
    """`sea` for a module-scoped fixture: the flat ocean, with `current`, `wind` or `floor` set, for as long as the block runs."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(envm, "Env", Sea)
        for k, v in dict(dict(current=(0.0, 0.0), wind=(0.0, 0.0), floor=4000.0), **attrs).items():
            mp.setattr(Sea, k, v)
        yield


@pytest.fixture(scope="module")
def boat():
    s, built = geom.SAMPLES["wigley"], {}

    def make(**sens):
        if repr(sens) not in built:
            built[repr(sens)] = vehicle.build("usv", s["make"](), dict(s["spec"], sensors=sens))
        return built[repr(sens)]
    return make


def app():
    from cafe import app as a
    return a


def refused(fn, *args):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        fn(*args)
    assert e.value.status_code == 400
    return e.value.detail


def numbers(x):
    """Every number in a nested answer (a bool is no number)."""
    if isinstance(x, dict):
        for v in x.values():
            yield from numbers(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from numbers(v)
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        yield x


def metres(a, b):
    """Distance between two {lat, lon} answers."""
    return float(np.hypot(np.radians(b["lat"] - a["lat"]), np.radians(b["lon"] - a["lon"]) * np.cos(np.radians(a["lat"]))) * mission.EARTH)


def dist(a, b):
    return float(np.linalg.norm(np.asarray(a, float)[:2] - np.asarray(b, float)[:2]))


@pytest.fixture
def lv(sea, monkeypatch):
    """`cafe.live` over the flat ocean, with the weather on disk out of the picture and no sessions of anyone else's."""
    from cafe import live
    monkeypatch.setattr(envm, "hours_after", lambda t0, root=None, cap=48.0: 48.0)
    monkeypatch.setattr(live, "SESSIONS", {})
    return live


def open_session(lv, robots, **body):
    """robots: id -> (vehicle, [lat, lon, z]). -> (session id, the state `create` returns, the session's World)."""
    body = dict(t0=T0, drones=[dict(id=i, design=i, start=s) for i, (_, s) in robots.items()], **body)
    sid, st = lv.create(body, lambda did: robots[did][0])
    return sid, st, lv.get(sid)["world"]


def watch(w, seconds, probe, every=50):
    """Tick to `seconds`, calling `probe()` after every `every` ticks (50 = each simulated second)."""
    n = 0
    while w.t < seconds - 1e-9:
        w.tick()
        n += 1
        if n % every == 0:
            probe()
    return w


DRONE_KEYS = {"lat", "lon", "z", "heading_deg", "ground_speed", "vertical_speed", "position_source", "fix_age_s", "sensors", "z_meaning", "battery_left",
              "alive", "failure", "truth"}
TRUTH_KEYS = {"lat", "lon", "z", "heading_deg", "ground_speed", "vertical_speed", "flow_ne", "flow_kind"}
LINK_KEYS = {"distance_m", "age_s", "via", "a", "b", "max_m", "truth"}


# ------------------------------------------------------------------------------------------------------------------------ 1: the design's sensors
def test_vehicle_build_carries_the_designs_sensors(quad, glider):
    assert quad().sensors == sensors.resolve("uav") and set(quad().sensors) == {"gps", "compass", "baro", "radio"}
    assert quad().sensors["gps"] == dict(cep_m=2.5, vel_ms=0.05, hz=5.0, lag_s=0.12, wander_s=600.0, fix_s=60.0)
    assert set(glider().sensors) == {"gps", "compass", "depth", "dr", "acoustic", "radio"}                      # a DVL is not fitted unless asked for
    g = quad(gps=dict(cep_m=1.5)).sensors["gps"]
    assert g["cep_m"] == 1.5 and g["vel_ms"] == 0.05 and g["lag_s"] == 0.12                                    # an override changes its own field only
    assert glider(dvl={}).sensors["dvl"] == dict(pct=1.01, min_m=0.05, max_m=50.0, hz=4.0)
    assert set(quad(gps=False).sensors) == {"compass", "baro", "radio"}


@pytest.mark.parametrize("bad, text", [(dict(gps=dict(cep_m=-1)), r"sensors\.gps\.cep_m must be a finite number, 0 or above"),
                                       (dict(gps=dict(hz=0)), r"sensors\.gps\.hz must be a finite number, above 0"),
                                       (dict(gps=dict(bogus=1)), r"unknown field sensors\.gps\.bogus"),
                                       (dict(dvl={}), "a quadcopter has no dvl"),
                                       (dict(compass=False), r"sensors\.compass can't be switched off"),
                                       (dict(sonar={}), "unknown sensor 'sonar'")])
def test_vehicle_build_refuses_an_invalid_sensor_entry(quad, bad, text):
    with pytest.raises(ValueError, match=text):
        quad(**bad)


# ------------------------------------------------------------------------------------------------------------------------ 2: clean_spec
QUAD_NEED = ("mass", "power_w", "battery_wh")


def test_clean_spec_keeps_a_valid_sensors_object():
    a = app()
    spec = dict(mass=1.8, power_w=1400, battery_wh=111, sensors={"gps": {"cep_m": 1.5}, "radio": False})
    assert a.clean_spec(spec, QUAD_NEED, "uav")["sensors"] == {"gps": {"cep_m": 1.5}, "radio": False}
    assert a.clean_spec(dict(spec, sensors={"dvl": {}}), ("power_w", "battery_wh"), "uuv")["sensors"] == {"dvl": {}}
    assert a.clean_spec(dict(spec, sensors={}), QUAD_NEED, "uav")["sensors"] == {}
    assert a.clean_spec(dict(spec, sensors={"dvl": {}}), QUAD_NEED)["sensors"] == {"dvl": {}}                    # no kind given: no kind to check against


@pytest.mark.parametrize("sens, kind, text", [({"dvl": {}}, "uav", "a quadcopter has no dvl"),
                                              ({"dr": {}}, "usv", "a boat has no dr"),
                                              ({"depth": {}}, "uav", "a quadcopter has no depth"),
                                              ({"sonar": {}}, "uuv", "unknown sensor 'sonar'"),
                                              ({"gps": {"cep_m": float("nan")}}, "uav", r"sensors\.gps\.cep_m must be a finite number"),
                                              ({"gps": {"cep_m": -1}}, "uav", r"sensors\.gps\.cep_m must be a finite number, 0 or above"),
                                              ({"gps": {"hz": 0}}, "uav", "above 0"),
                                              ({"acoustic": {"loss": 1.0}}, "usv", "from 0 to below 1"),
                                              ({"compass": False}, "uav", "can't be switched off"),
                                              ("gps", "uav", "sensors must be an object")])
def test_clean_spec_answers_400_for_an_invalid_sensors_object(sens, kind, text):
    a = app()
    detail = refused(a.clean_spec, dict(mass=1.8, power_w=1400, battery_wh=111, sensors=sens), QUAD_NEED, kind)
    assert re.search(text, detail)


# ------------------------------------------------------------------------------------------------------------------------ 3: check_fleet
@pytest.fixture
def fleet(tmp_path, monkeypatch):
    a = app()
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "status.json").write_text('{"state": "done"}')
    monkeypatch.setattr(a, "DESIGNS", tmp_path)
    leg = dict(type="hold", minutes=5)
    return a, lambda extra=None, **top: dict(drones=[dict(id="g", design="d", start=[1.0, 2.0, 3.0], legs=[leg], **(extra or {}))], **top)


def test_check_fleet_writes_sensors_on_into_a_body_that_has_none(fleet):
    a, make = fleet
    body = make()
    assert [d["id"] for d in a.check_fleet(body)] == ["g"] and body["sensors"] == "on"


@pytest.mark.parametrize("ok", ["on", "perfect"])
def test_check_fleet_keeps_on_and_perfect(fleet, ok):
    a, make = fleet
    body = make(sensors=ok)
    a.check_fleet(body)
    assert body["sensors"] == ok


@pytest.mark.parametrize("bad", ["x", "ON", "", True, 1, None, []], ids=["x", "ON", "empty", "true", "one", "null", "list"])
def test_check_fleet_refuses_any_other_sensors_value(fleet, bad):
    a, make = fleet
    assert 'sensors must be "on" or "perfect"' in refused(a.check_fleet, make(sensors=bad))


@pytest.mark.parametrize("bad", [0, True, False, float("nan"), 2000, 1441, -5], ids=["0", "true", "false", "nan", "2000", "1441", "-5"])
def test_check_fleet_refuses_a_surface_min_that_is_no_number_of_minutes_in_range(fleet, bad):
    a, make = fleet
    assert "surface_min" in refused(a.check_fleet, make(dict(surface_min=bad)))


def test_check_fleet_accepts_a_surface_min_of_30(fleet):
    a, make = fleet
    assert a.check_fleet(make(dict(surface_min=30)))[0]["surface_min"] == 30


# ------------------------------------------------------------------------------------------------------------------------ 4: live.create
def test_live_create_passes_sensors_through_defaults_to_on_and_refuses_anything_else(lv, glider):
    robots = dict(g=(glider(), [10.0, -95.0, 5]))
    for body, want in (({}, "on"), (dict(sensors="on"), "on"), (dict(sensors="perfect"), "perfect")):
        sid, st, w = open_session(lv, robots, **body)
        assert w.sensors == want and st["sensors"] == want and lv.state(w)["sensors"] == want
        assert isinstance(w.by_id["g"].sense, sensors.Suite) == (want == "on")
    with pytest.raises(ValueError, match='sensors must be "on" or "perfect"'):
        open_session(lv, robots, sensors="x")
    assert len(lv.SESSIONS) == 3                                                          # the refused one opened nothing


# ------------------------------------------------------------------------------------------------------------------------ 5: the state, sensors on
def test_live_state_of_a_quad_with_sensors_on_is_what_it_knows_and_the_truth_under_truth(lv, quad):
    sid, st, w = open_session(lv, dict(q=(quad(), [10.0, -95.0, 10])))
    s = lv.step(sid, 1.0, {})
    assert set(s) == {"t", "sensors", "drones", "links"} and s["sensors"] == "on" and s["t"] == 1.0 and s["links"] == []
    d = s["drones"]["q"]
    assert set(d) == DRONE_KEYS and set(d["truth"]) == TRUTH_KEYS and set(d["sensors"]) == {"compass", "gps", "baro"}
    assert set(d["sensors"]["gps"]) == {"lat", "lon", "t"} and set(d["sensors"]["compass"]) == {"heading_deg", "t"} and set(d["sensors"]["baro"]) == {"z", "t"}
    assert d["position_source"] == "gps" and d["z_meaning"] == "altitude (m)" and d["truth"]["flow_kind"] == "wind" and d["failure"] is None
    off = metres(d, d["truth"])
    assert 0.1 < off < 30.0                                                               # a GPS error: metres, and not more than a few CEPs
    lat, lon = w.frame.to_ll(w.by_id["q"].sense.p[0, 0], w.by_id["q"].sense.p[0, 1])
    assert (d["lat"], d["lon"]) == (float(lat), float(lon))                               # the top level is the estimate the autopilot flies on
    assert d["z"] == pytest.approx(10.0, abs=1.0) and d["truth"]["z"] == pytest.approx(10.0, abs=0.5)
    assert all(finite_real(x) for x in numbers(s))
    assert json.dumps(s, allow_nan=False)                                                 # no NaN or infinity anywhere: it goes out as JSON


# ------------------------------------------------------------------------------------------------------------------------ 6: the state, perfect
def test_live_state_with_perfect_sensors_is_the_truth_at_the_top_level_too(lv, boat, glider):
    robots = dict(b=(boat(), [10.0, -95.0, 0]), g=(glider(), [10.003, -95.0, 5]))
    sid, st, w = open_session(lv, robots, sensors="perfect", links=[dict(a="b", b="g", max_m=1000)])
    s = lv.step(sid, 2.0, {})
    assert s["sensors"] == "perfect" and w.hops == {}
    for i in ("b", "g"):
        d = s["drones"][i]
        assert set(d) == DRONE_KEYS and set(d["truth"]) == TRUTH_KEYS
        for k in ("lat", "lon", "z", "heading_deg", "ground_speed", "vertical_speed"):
            assert d[k] == d["truth"][k]
        assert d["sensors"] is None and d["position_source"] == "truth" and d["fix_age_s"] == 0.0
    (lk,) = s["links"]
    assert set(lk) == LINK_KEYS and set(lk["truth"]) == {"distance_m", "in_range"} and lk["via"] == "truth" and lk["age_s"] == 0.0
    assert lk["distance_m"] == lk["truth"]["distance_m"] and lk["truth"]["distance_m"] == pytest.approx(333.6, abs=5.0) and lk["truth"]["in_range"]
    assert all(finite_real(x) for x in numbers(s))


# ------------------------------------------------------------------------------------------------------------------------ 7: sampling rate
def test_the_gps_reading_changes_every_0_2_s_and_trails_the_session_by_its_lag(lv, quad):
    sid, st, w = open_session(lv, dict(q=(quad(), [10.0, -95.0, 10])))
    last = st["drones"]["q"]["sensors"]["gps"]["t"]
    assert last == 0.0
    changes = []                                                                          # (session time, the reading's own time) at each change
    for _ in range(100):
        s = lv.step(sid, 0.02, {})
        g = s["drones"]["q"]["sensors"]["gps"]["t"]
        if g != last:
            changes.append((s["t"], g))
            last = g
    c = np.array(changes)
    assert len(c) in (9, 10)                                                              # fixes at 0.2, 0.4 ... 2.0 s
    assert np.abs(np.diff(c[:, 1]) - 0.2).max() < 0.015                                   # 5 Hz (the clock of the reading is rounded to 0.01 s)
    assert (c[:, 0] - c[:, 1]).min() > 0.115 and (c[:, 0] - c[:, 1]).max() < 0.145        # each is of where the antenna was 0.12 s before the session's clock


# ------------------------------------------------------------------------------------------------------------------------ 8: the measured range
def test_a_links_range_comes_by_radio_above_water_and_by_sound_below_and_a_quad_hears_no_sound(lv, quad, boat, glider):
    robots = dict(b=(boat(), [10.0, -95.0, 0]), q=(quad(), [10.001, -95.0, 20]), g=(glider(), [9.996, -95.0, 5]))
    links = [dict(a="q", b="b", max_m=2000), dict(a="g", b="b", max_m=2000), dict(a="q", b="g", max_m=2000)]
    sid, st, w = open_session(lv, robots, links=links)
    s = lv.step(sid, 3.0, {})
    by = {(lk["a"], lk["b"]): lk for lk in s["links"]}
    assert all(set(lk) == LINK_KEYS for lk in by.values())
    radio = by["q", "b"]
    assert radio["via"] == "radio" and radio["age_s"] >= 0.0
    assert radio["distance_m"] != radio["truth"]["distance_m"] and abs(radio["distance_m"] - radio["truth"]["distance_m"]) < 15.0
    sound = by["g", "b"]
    r = sound["truth"]["distance_m"]
    assert sound["via"] == "acoustic" and 2.0 * r / 1500.0 <= sound["age_s"] < 3.0       # it lands after the two-way travel time
    assert sound["distance_m"] != r and abs(sound["distance_m"] - r) < 5.0
    assert (by["q", "g"]["distance_m"], by["q", "g"]["age_s"], by["q", "g"]["via"]) == (None, None, None)
    assert by["q", "g"]["truth"]["distance_m"] == pytest.approx(556.0, abs=30.0)


# ------------------------------------------------------------------------------------------------------------------------ 9: a controller is fed the estimate
def test_a_controller_driven_through_the_live_api_gets_the_estimate_and_is_scored_on_the_truth(lv, quad):
    sid, st, w = open_session(lv, dict(q=(quad(), [10.0, -95.0, 10])))
    target = dict(lat=10.0003, lon=-95.0, z=10)                                           # 33 m north
    d = st["drones"]["q"]
    for _ in range(40):
        if metres(d, target) < 0.5:
            break
        d = lv.step(sid, 2.0, dict(q=target))["drones"]["q"]
    assert metres(d, target) < 1.0                                                        # by what it knows, it is there
    truth = d["truth"]
    assert 0.2 < metres(d, truth) < 15.0                                                  # and really it is off by the GPS error
    n, e = w.frame.to_ne(truth["lat"], truth["lon"])
    assert (n, e) == pytest.approx(tuple(w.by_id["q"].st.p[0, :2]), abs=1e-3)             # `truth` is the physics
    assert truth["z"] == pytest.approx(-w.by_id["q"].st.p[0, 2], abs=1e-9)
    n, e = w.frame.to_ne(d["lat"], d["lon"])
    assert (n, e) == pytest.approx(tuple(w.by_id["q"].sense.p[0, :2]), abs=1e-3)          # `lat` and `lon` are the estimate


# ------------------------------------------------------------------------------------------------------------------------ missions: shared runs
GOTO_N = [10.00135, -95.0, 100]                                                          # 150 m north of the start


@pytest.fixture(scope="module")
def crossing(glider):
    """A glider sent 150 m north across a 0.2 m/s current to the east, with sensors on and perfect, each world run until its drone has arrived (the
    perfect one crabs into the current, which is slow: only its nominal run). mode -> (world, true east offset every 10 s); "arrival" -> the nominal
    sample's estimate and true position the moment it took itself to have arrived, with sensors on."""
    out = {}
    with flat_sea(current=(0.0, 0.2)):
        for mode in ("on", "perfect"):
            w = world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], legs=[dict(type="goto", to=GOTO_N, tol_m=10)])], B=2, hours=1.0, sensors=mode)
            g, east = w.by_id["g"], []
            while not w.finished and not (mode == "perfect" and not np.isnan(g.arrive[0, 0])):
                w.tick()
                if "arrival" not in out and mode == "on" and not np.isnan(g.arrive[0, 0]):
                    out["arrival"] = (g.sense.p[0].copy(), g.st.p[0].copy())
                if int(round(w.t / 0.02)) % 500 == 0:
                    east.append(g.st.p[0, 1])
            out[mode] = (w, np.array(east))
    return out


def trace_glider(glider, mode, until):
    """A glider told to come up for a GPS fix every 10 minutes in a 0.2 m/s current. -> (world, rows), a row each second of the nominal sample:
    (time, true depth, a fix is being taken, time of its last fix, estimate error in m, the current it corrects with)."""
    w = world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], surface_min=10, legs=[dict(type="goto", to=[10.2, -95.0, 100])])],
              B=2, hours=1.0, sensors=mode)
    d, rows = w.by_id["g"], []

    def row():
        s = d.sense
        rows.append((w.t, d.st.p[0, 2], s is not None and bool(s.gps_ok[0]), 0.0 if s is None else s.fix_t[0],
                     0.0 if s is None else np.linalg.norm(s.p[0, :2] - d.st.p[0, :2]), None if s is None else s.c_hat[0].copy()))
    return watch(w, until, row), rows


@pytest.fixture(scope="module")
def surfaced(glider):
    with flat_sea(current=(0.0, 0.2)):
        return {mode: trace_glider(glider, mode, 1800) for mode in ("on", "perfect")}


# ---------------------------------------------------------------------------------------------------------------- 10: the autopilot flies on the estimate
def test_the_autopilot_flies_on_the_estimate_so_a_current_it_cannot_feel_carries_it_off_its_line(crossing):
    w, east = crossing["on"]
    g = w.by_id["g"]
    point, eta = g.legs[0]["_p"], g.arrive[0, 0]
    est, true = crossing["arrival"]
    assert dist(est, point) < 10.0                                                          # by its own reckoning it is on the point
    assert dist(true, g.st.p[0]) < 1e-9 and g.nav_err[0, 0] == pytest.approx(dist(true, est), abs=1e-9)    # its error: where it is, from where it thinks it is
    assert true[1] - point[1] == pytest.approx(0.2 * eta, rel=0.02)                       # in truth the current has carried it that far downstream
    assert dist(true, point) == pytest.approx(g.miss[0, 0], abs=1e-9) and g.miss[0, 0] > 100.0
    w, east_perfect = crossing["perfect"]
    g = w.by_id["g"]
    assert g.miss[0, 0] <= 10.0 and abs(east_perfect).max() < 0.4 * abs(east).max()      # told the current, it holds its line to a fraction of that


# ------------------------------------------------------------------------------------------------------------------------ 11: a goto is scored on the truth
def test_a_goto_that_ended_far_from_its_point_in_truth_fails_for_navigation_error(crossing):
    on = crossing["on"][0].result()["drones"]["g"]
    (leg,) = on["legs"]
    assert leg["tol_m"] == 10 and leg["miss_m_p50"] > 100.0 and leg["miss_m_p90"] >= leg["miss_m_p50"]
    assert leg["nav_err_m_p50"] > 100.0 and leg["nav_err_m_p90"] >= leg["nav_err_m_p50"]
    assert on["nominal_ok"] is False and on["nominal_reason"] == "goto ended over 10 m from where it took itself to be (navigation error)"
    assert [(r["reason"], r["share"]) for r in on["reasons"]] == [("goto ended over 10 m from where it took itself to be (navigation error)", 1.0)]
    assert [a for a in on["advice"] if a.startswith("navigation:")]
    perfect = crossing["perfect"][0].result()["drones"]["g"]
    assert not {"miss_m_p50", "miss_m_p90", "nav_err_m_p50", "nav_err_m_p90"} & set(perfect["legs"][0])
    assert perfect["nominal_ok"] is True and perfect["nominal_reason"] == ""
    assert not [r for r in perfect["reasons"] if "navigation" in r["reason"]] and not [a for a in perfect["advice"] if a.startswith("navigation:")]


@pytest.mark.parametrize("sens", [dict(), dict(gps=dict(cep_m=0.1))], ids=["default sensors", "gps 0.1 m"])
def test_a_small_sensor_error_under_a_wide_tolerance_never_fails_a_goto_for_navigation(sea, quad, sens):
    """A leg ends when the drone believes it is within the tolerance, so the true distance from the point is the tolerance plus or minus the error: what
    fails it is the error itself being over the tolerance, never the error being above zero."""
    w = world([dict(id="q", vehicle=quad(**sens), start=[10.0, -95.0, 10], legs=[dict(type="goto", to=[10.0003, -95.0, 10], tol_m=10)])],
              B=8, hours=0.1, sensors="on")
    while not w.finished:
        w.tick()
    d = w.by_id["q"]
    res = w.result()["drones"]["q"]
    assert (~np.isnan(d.arrive[0])).all() and (d.nav_err[0] <= 10.0).all() and np.nanmax(d.nav_err[0][1:]) > 0.0       # every sample got there, with some error
    assert not [r for r in res["reasons"] if "navigation" in r["reason"]] and "navigation error" not in res["nominal_reason"]
    assert not [a for a in res["advice"] if a.startswith("navigation:")] and res["legs"][0]["nav_err_m_p90"] < 10.0


def test_an_error_over_the_tolerance_fails_the_goto_in_every_sample(crossing):
    d = crossing["on"][0].by_id["g"]
    assert (d.nav_err[0] > d.legs[0]["tol_m"]).all()                                      # both samples of the dead-reckoning glider in the current


# ------------------------------------------------------------------------------------------------------------------------ 15: a glider comes up for a fix
def test_a_glider_surfaces_for_a_fix_when_its_interval_is_up_and_dives_again(surfaced):
    w, rows = surfaced["on"]
    t, z, ok, fix = (np.array([r[i] for r in rows], float) for i in (0, 1, 2, 3))
    up = t[z <= sensors.SURFACE_M]
    assert up.size and up[0] < 2400.0                                                      # within 40 minutes
    assert ok.any()
    got = int(np.argmax(ok))
    assert t[got] - up[0] >= 59.0                                                          # a fix takes a minute with the antenna out
    assert fix[got - 1] == 0.0 and fix[got] == pytest.approx(t[got], abs=1.0)              # `fix_t` moves to the time of the fix
    assert z[got:].max() > 90.0                                                            # and then it dives, down to its band again
    w, rows = surfaced["perfect"]
    z = np.array([r[1] for r in rows])
    assert w.by_id["g"].sense is None and not any(r[2] for r in rows)
    assert z.min() > 3.0                                                                   # its saw-tooth turns about 1 m above its top depth (5 m)


# ------------------------------------------------------------------------------------------------------------------------ 16: set and drift
def test_the_surfacing_gives_the_glider_the_current_and_its_error_then_grows_far_more_slowly(surfaced):
    w, rows = surfaced["on"]
    t = np.array([r[0] for r in rows])
    err = np.array([r[4] for r in rows])
    got = int(np.argmax([r[2] for r in rows]))
    assert rows[got][5] == pytest.approx([0.0, 0.2], abs=0.02)                             # the nominal run: the current it could not feel, within 10 %
    before = err[np.searchsorted(t, 600.0)] - err[0]                                       # the first ten minutes
    after = err[np.searchsorted(t, t[got] + 600.0)] - err[got]                             # the ten minutes after the fix
    assert before == pytest.approx(0.2 * 600, rel=0.05) and 0.0 <= after < 0.05 * before


# ------------------------------------------------------------------------------------------------------------------------ 12: a hold is scored on the truth
def hold_world(vehicle, B, mode):
    return world([dict(id="q", vehicle=vehicle, start=[10.0, -95.0, 10], legs=[dict(type="hold", minutes=1.2, tol_m=3.0)])], B=B, hours=0.1, sensors=mode)


def test_a_hold_is_scored_against_the_truth_so_the_gps_error_is_its_error(sea, quad):
    on = run(hold_world(quad(), 6, "on"), 73).result()["drones"]["q"]["legs"][0]
    exact = run(hold_world(quad(**EXACT), 2, "on"), 73).result()["drones"]["q"]["legs"][0]
    assert 1.0 < on["err95_m_p50"] < 8.0                                                  # the GPS error of the runs that have one (CEP 2.5 m)
    assert on["err95_m_nominal"] < 0.3 and exact["err95_m_nominal"] < 0.3 and exact["err95_m_p50"] < 0.3


# ------------------------------------------------------------------------------------------------------------------------ 13: a follower aims at the report
def chase(sea, glider, boat, mode):
    sea.current = (0.0, 0.3)                                                              # across the leader's way north: 0.3 m/s to the east
    legs = [dict(type="goto", to=[10.2, -95.0, 100])]
    return world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], legs=legs),
                  dict(id="b", vehicle=boat(), start=[10.0, -95.0, 0], legs=[dict(type="follow", target="g", offset=[0, 0, 0], minutes=20, tol_m=10)])],
                 B=2, hours=1.0, sensors=mode)


def boat_gaps(w, until=400.0, since=200.0):
    """The boat's mean distance, over the last stretch of the run, from the glider's believed position and from its true one (the boat swings about
    its aim point by tens of metres in the current, so one instant says little)."""
    g, b, gaps = w.by_id["g"], w.by_id["b"], []
    def gap():
        if w.t >= since:
            gaps.append((dist(b.st.p[0], g.sense.p[0]) if g.sense else np.nan, dist(b.st.p[0], g.st.p[0])))
    watch(w, until, gap, every=250)
    return np.mean(gaps, axis=0)


def test_a_boat_following_a_submerged_glider_ends_by_where_the_glider_reported_itself(sea, glider, boat):
    w = chase(sea, glider, boat, "on")
    to_believed, to_true = boat_gaps(w)
    assert dist(w.by_id["g"].sense.p[0], w.by_id["g"].st.p[0]) == pytest.approx(0.3 * 400, rel=0.1)    # the glider has no way to feel the current
    assert to_believed < 45.0 and to_true > 60.0 and to_true > 1.8 * to_believed  # about the believed position, not the true one
    assert boat_gaps(chase(sea, glider, boat, "perfect"))[1] < 40.0                                    # told the truth, it is about the true one


# ------------------------------------------------------------------------------------------------------------------------ 14: a quad cannot hear a glider
def test_a_quad_hears_nothing_from_a_submerged_glider_and_a_boat_hears_it(sea, quad, glider, boat):
    follow = [dict(type="follow", target="g", offset=[0, 0, 0], minutes=5, tol_m=10)]
    w = world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], legs=[dict(type="goto", to=[10.2, -95.0, 100])]),
               dict(id="q", vehicle=quad(), start=[10.0, -95.0, 10], legs=follow),
               dict(id="b", vehicle=boat(), start=[10.0005, -95.0, 0], legs=follow)], B=2, hours=0.2, sensors="on")
    launch = w.by_id["g"].sense.p.copy()
    run(w, 20)
    by_quad, by_boat = w.by_id["q"].peer["g"], w.by_id["b"].peer["g"]
    assert by_quad is w.hops[frozenset(("g", "q"))] and by_boat is w.hops[frozenset(("g", "b"))]
    assert (by_quad.rep["g"]["t"] == 0.0).all() and np.array_equal(by_quad.rep["g"]["p"], launch) and np.isnan(by_quad.range).all()
    assert (by_boat.rep["g"]["t"] > 15.0).all() and (by_boat.rep["g"]["t"] <= 20.0).all()
    assert np.abs(by_boat.rep["g"]["p"] - launch).max() > 0.5 and (by_boat.via == "acoustic").all()


# ------------------------------------------------------------------------------------------------------------------------ 17: the world's own randomness
def test_the_worlds_own_draws_and_its_flight_are_the_same_with_sensors_on_perfect_or_unsaid(sea, glider, boat):
    sea.current = (0.0, 0.1)

    def make(**kw):
        return world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], legs=[dict(type="goto", to=[10.01, -95.0, 100])]),
                      dict(id="b", vehicle=boat(), start=[10.0005, -95.0, 0], legs=[dict(type="goto", to=[10.01, -95.0])])], B=4, hours=0.5, seed=5, **kw)
    on, perfect, said_nothing = make(sensors="on"), make(sensors="perfect"), make()
    other = world(on.mission["drones"], B=4, hours=0.5, seed=6)
    for w in (on, said_nothing):
        for k in ("jitter", "bias_c", "z_w"):
            assert np.array_equal(getattr(w, k), getattr(perfect, k)), k
        for i in ("g", "b"):
            assert w.by_id[i].scale.keys() == perfect.by_id[i].scale.keys()
            assert all(np.array_equal(w.by_id[i].scale[k], perfect.by_id[i].scale[k]) for k in perfect.by_id[i].scale), i
    assert np.abs(perfect.bias_c[1:]).min() > 0.0 and not np.array_equal(other.bias_c, perfect.bias_c)      # the draws are real, and the seed moves them
    run(perfect, 5), run(said_nothing, 5)
    for i in ("g", "b"):
        assert np.array_equal(perfect.by_id[i].st.p, said_nothing.by_id[i].st.p) and np.array_equal(perfect.by_id[i].st.q, said_nothing.by_id[i].st.q)
    assert np.abs(perfect.by_id["g"].st.p[:, 2] - 5).max() > 0.0                                            # they did move


# ------------------------------------------------------------------------------------------------------------------------ 18: the nominal run
def test_sample_0_of_a_batch_has_no_sensor_error_and_the_single_sample_of_a_live_session_has(sea, glider):
    legs = [dict(type="goto", to=[10.01, -95.0, 100])]
    batch = world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], legs=legs)], B=4, sensors="on")
    s = batch.by_id["g"].sense
    assert s.yaw_bias[0] == 0.0 and (s.yaw_bias[1:] != 0.0).all()
    assert np.array_equal(s.p[0], batch.by_id["g"].st.p[0]) and (s.wander[0] == 0.0).all() and (s.wander[1:] != 0.0).all()
    run(batch, 10)
    assert (s.wander[0] == 0.0).all() and (s.wander[1:] != 0.0).all() and s.depth_u[0] == 0.0 and (s.depth_u[1:] != 0.0).all()
    single = world([dict(id="g", vehicle=glider(), start=[10.0, -95.0, 5], legs=legs)], B=1, sensors="on").by_id["g"].sense
    assert single.yaw_bias[0] != 0.0 and (single.wander[0] != 0.0).all() and single.depth_u[0] != 0.0


# ------------------------------------------------------------------------------------------------------------------------ 19: the result says which
def test_the_result_says_whether_the_sensors_were_on(crossing):
    assert crossing["on"][0].result()["sensors"] == "on" and crossing["perfect"][0].result()["sensors"] == "perfect"


# ------------------------------------------------------------------------------------------------------------------------ a finished drone
def test_the_estimate_of_a_finished_drone_stays_where_it_finished(sea, glider):
    """A drone that has done its legs is recovered: its true position is frozen, and so is where it takes itself to be. Dead reckoning went on for it
    (a sub at rest in a current reckoned itself moving against it), so a follower was sent after a leader that had stopped."""
    sea.current = (0.0, 0.2)
    near, far = [dict(type="goto", to=[10.0002, -95.0, 100], tol_m=40)], [dict(type="goto", to=[10.2, -95.0, 100])]
    w = world([dict(id="a", vehicle=glider(), start=[10.0, -95.0, 5], legs=near), dict(id="b", vehicle=glider(), start=[10.001, -95.0, 5], legs=far)],
              B=2, sensors="on")
    a = w.by_id["a"]
    while not a.done.all():
        w.tick()
    est, true, t = a.sense.p.copy(), a.st.p.copy(), w.t
    run(w, t + 120)
    assert w.t >= t + 119 and np.array_equal(a.st.p, true) and np.array_equal(a.sense.p, est)
    assert not w.by_id["b"].done.any()                                                    # the world went on: the other glider is still under way


def test_a_glider_with_no_gps_does_not_come_up_for_a_fix_it_cannot_take(sea, glider):
    """A glider comes up when a fix is due and dives again once it has one. One with its GPS removed never gets one: it came up when the interval was
    over and stayed at the surface for the rest of the mission."""
    legs, deepest = [dict(type="goto", to=[10.2, -95.0, 100])], {}
    for name, sens in (("gps", {}), ("none", dict(gps=False))):
        w = run(world([dict(id="g", vehicle=glider(**sens), start=[10.0, -95.0, 5], surface_min=1, legs=legs)], B=2, sensors="on"), 400)
        d = w.by_id["g"]
        deepest[name] = d.max_depth[0]
        assert (getattr(d.ap, "surfacing", None) is None) == (name == "none")
    assert deepest["none"] > 50.0 and deepest["gps"] < 35.0                               # one dives on; the other is called up every minute


# ------------------------------------------------------------------------------------------------------------------------ the form and the robot's page
STATIC = pathlib.Path(__file__).parent.parent / "cafe" / "static"


def test_the_form_is_offered_the_sensors_of_the_model():
    got = app().sensor_defaults()
    assert got == dict(defaults=sensors.DEFAULTS, fits=sensors.FITS, optional=sensors.OPTIONAL, removable=sensors.REMOVABLE)
    assert '"cep_m": 2.5' in json.dumps(got, allow_nan=False)                             # it goes out as plain JSON


def test_a_robots_page_is_told_what_it_navigates_with(tmp_path, monkeypatch):
    a = app()
    monkeypatch.setattr(a, "DESIGNS", tmp_path)
    specs = dict(sub=dict(kind="uuv", name="s", sensors=dict(dvl={}, gps=dict(cep_m=1.5))), quad=dict(kind="uav", name="q"), broken=dict(name="no kind"))
    for name, spec in specs.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "spec.json").write_text(json.dumps(spec))
        (tmp_path / name / "status.json").write_text('{"state": "done"}')
    sub = a.get_design("sub")["sensors"]
    assert sub == sensors.resolve("uuv", dict(dvl={}, gps=dict(cep_m=1.5))) and sub["gps"]["cep_m"] == 1.5 and sub["dvl"] == sensors.DEFAULTS["dvl"]
    assert a.get_design("quad")["sensors"] == sensors.resolve("uav") and a.get_design("broken")["sensors"] is None


def test_the_forms_sensor_fields_are_fields_of_the_model_and_the_page_fits_a_server_without_them():
    """The Sensors group of the Add-a-robot form: hidden until the server says it has sensor models (`/api/sensors`), every sensor it names is one of
    the model's, every number field is a field of that sensor, and there is a tick for each sensor that can be left off or asked for. A server without
    sensor models (an older backend under this page) keeps the sentence that is true of it, and is sent no `sensors`."""
    html, js = (STATIC / "index.html").read_text(), (STATIC / "app.js").read_text()
    group = re.search(r'<fieldset class="group" id="sensor-group" hidden>(.*?)</fieldset>', html, re.S).group(1)
    assert set(re.findall(r'data-sensor="(\w+)"', group)) <= set(sensors.DEFAULTS)
    numbers = re.findall(r'name="s_([a-z]+)_([a-z_]+)"', group)
    assert len(numbers) == 3 and all(field in sensors.DEFAULTS[name] for name, field in numbers)
    ticks = set(re.findall(r'type="checkbox" name="s_([a-z]+)"', group))
    assert ticks == set(sensors.REMOVABLE) and set(sensors.OPTIONAL) <= ticks
    assert re.search(r'type="checkbox" name="s_dvl">', group) and not re.search(r'name="s_dvl" checked', group)      # a DVL is not fitted unless asked for
    assert 'class="hint if-sensors"' in html and 'class="hint if-no-sensors"' in html
    old = re.search(r'<p class="hint if-no-sensors">(.*?)</p>', html, re.S).group(1)
    assert "sensor noise and dropouts are not simulated" in old
    assert "sensor noise and dropouts are not simulated" not in re.search(r'<p class="hint if-sensors">(.*?)</p>', html, re.S).group(1)
    assert 'api("/api/sensors")' in js and "if (!sensorDefs) return null;" in js and '!k.startsWith("s_")' in js
