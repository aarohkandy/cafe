"""Regression tests for each behaviour of the sensor models in `cafe/sensors.py`, driving `Suite`, `Hop`, `clean` and `resolve` directly (no `mission.World`).
Every number pinned here is the model's own constant or default, and each docstring says which published figure it stands for. The statistical tests use a
fixed seed and a tolerance of at least four standard errors. Sample 0 of a batch of more than one is the nominal run, with no random error by design."""
import types

import numpy as np
import pytest

from cafe import dyn, geom, mission, vehicle
from cafe.pm.jsonio import finite_real
from cafe.sensors import BARO_HZ, C_SOUND, CEP_TO_SIGMA, DAC_MIN_S, DEFAULTS, DEPTH_BANDS, DEPTH_NOISE_M, FOLLOW_AHEAD_S, SURFACE_M, Hop, Suite, clean, resolve

ZERO = dict(gps=dict(cep_m=0, vel_ms=0), compass=dict(deg=0))      # every random error of a boat's sensors at zero
EXACT = dict(ZERO, baro=dict(m=0))                                 # and of a quadcopter's


def veh(kind, **sens):
    """What `Suite` reads of a vehicle: its kind and its resolved sensors."""
    return types.SimpleNamespace(kind=kind, sensors=resolve(kind, clean(sens, kind)))


def still(B, p=(0.0, 0.0, 0.0), t=0.0):
    """A state at rest at `p` (N, E, D; a point or one row per sample) for B samples."""
    st = dyn.State(B, 4, p=p)
    st.t = t
    return st


def facing(st, yaw):
    st.q = np.tile(dyn.euler_to_quat(0.0, 0.0, yaw), (st.p.shape[0], 1))
    return st


def drive(suite, st, seconds, dt, v=(0.0, 0.0, 0.0), flow=(0.0, 0.0, 0.0), floor=None, eta=0.0, each=None):
    """Move the true state at the NED velocity `v` for `seconds` in steps of `dt`, updating `suite` after each; `each(k)` is called after step k."""
    t0, shape = st.t, st.p.shape
    v, flow = np.broadcast_to(np.asarray(v, float), shape), np.broadcast_to(np.asarray(flow, float), shape)
    for k in range(1, round(seconds / dt) + 1):
        st.p = st.p + v * dt
        st.v = dyn.bmtv(dyn.quat_to_R(st.q), v)
        st.t = t0 + k * dt
        suite.update(st, flow, dt, floor, eta)
        if each:
            each(k)


def wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


@pytest.fixture(scope="module")
def torpedo():
    s = geom.SAMPLES["torpedo"]
    return vehicle.build("uuv", s["make"](), dict(s["spec"], sensors={"dvl": {}}))


# 1. resolve

FITTED = {"uav": {"gps", "compass", "baro", "radio"}, "usv": {"gps", "compass", "acoustic", "radio"},
          "uuv": {"gps", "compass", "depth", "dr", "acoustic", "radio"}}


@pytest.mark.parametrize("kind", sorted(FITTED))
def test_a_robot_carries_the_sensors_of_its_kind_at_their_defaults(kind):
    got = resolve(kind)
    assert set(got) == FITTED[kind] and set(resolve(kind, {})) == FITTED[kind] and set(resolve(kind, None)) == FITTED[kind]
    assert all(got[n] == DEFAULTS[n] for n in FITTED[kind])
    got["gps"]["cep_m"] = 99.0                                         # a robot's numbers are its own copy
    assert DEFAULTS["gps"]["cep_m"] != 99.0 and resolve(kind)["gps"]["cep_m"] == DEFAULTS["gps"]["cep_m"]


def test_a_dvl_is_fitted_to_a_sub_only_when_asked():
    assert "dvl" not in resolve("uuv") and "dvl" not in resolve("uuv", {"dvl": False})
    got = resolve("uuv", {"dvl": {}})
    assert set(got) == FITTED["uuv"] | {"dvl"} and got["dvl"] == DEFAULTS["dvl"]
    assert "dvl" in resolve("uuv", clean({"dvl": True}, "uuv"))


@pytest.mark.parametrize("kind, name", [("uav", "gps"), ("uav", "radio"), ("usv", "acoustic"), ("uuv", "gps"), ("uuv", "acoustic"), ("uuv", "radio")])
def test_false_removes_a_removable_sensor_and_nothing_else(kind, name):
    got = resolve(kind, {name: False})
    assert set(got) == FITTED[kind] - {name} and all(got[n] == DEFAULTS[n] for n in got)


def test_an_override_changes_only_its_field():
    got = resolve("uav", {"gps": {"cep_m": 1.5}})
    assert got["gps"] == dict(DEFAULTS["gps"], cep_m=1.5)
    assert all(got[n] == DEFAULTS[n] for n in got if n != "gps")
    sub = resolve("uuv", clean({"dvl": {"pct": 2.0}, "dr": {"speed_ms": 0.1}}, "uuv"))
    assert sub["dvl"] == dict(DEFAULTS["dvl"], pct=2.0) and sub["dr"] == dict(DEFAULTS["dr"], speed_ms=0.1)
    assert sub["gps"] == DEFAULTS["gps"] and sub["acoustic"] == DEFAULTS["acoustic"]


# 2. clean

BAD = [
    ({"lidar": {}}, None, r"unknown sensor 'lidar'"),
    ({"gps": {"foo": 1}}, None, r"unknown field sensors\.gps\.foo"),
    ({"depth": {"m": 1}}, "uav", r"quadcopter has no depth"),
    ({"baro": {}}, "uuv", r"sub has no baro"),
    ({"compass": False}, None, r"sensors\.compass can't be switched off"),
    ({"depth": False}, "uuv", r"sensors\.depth can't be switched off"),
    ({"baro": False}, "uav", r"sensors\.baro can't be switched off"),
    ({"dr": False}, "uuv", r"sensors\.dr can't be switched off"),
    ({"gps": {"cep_m": -1.0}}, None, r"sensors\.gps\.cep_m must be a finite number"),
    ({"gps": {"cep_m": float("nan")}}, None, r"sensors\.gps\.cep_m must be a finite number"),
    ({"gps": {"cep_m": float("inf")}}, None, r"sensors\.gps\.cep_m must be a finite number"),
    ({"gps": {"cep_m": float("-inf")}}, None, r"sensors\.gps\.cep_m must be a finite number"),
    ({"gps": {"cep_m": True}}, None, r"sensors\.gps\.cep_m must be a finite number"),
    ({"gps": {"cep_m": "2.5"}}, None, r"sensors\.gps\.cep_m must be a finite number"),
    ({"gps": {"cep_m": 10 ** 400}}, None, r"sensors\.gps\.cep_m must be a finite number"),
    ({"gps": {"hz": 0}}, None, r"sensors\.gps\.hz must be a finite number, above 0"),
    ({"gps": {"wander_s": 0}}, None, r"sensors\.gps\.wander_s must be a finite number, above 0"),
    ({"dvl": {"max_m": 0}}, None, r"sensors\.dvl\.max_m must be a finite number, above 0"),
    ({"acoustic": {"loss": 1.0}}, None, r"sensors\.acoustic\.loss must be a finite number, from 0 to below 1"),
    ({"acoustic": {"loss": 2.5}}, None, r"sensors\.acoustic\.loss"),
    ({"dvl": {"min_m": 50.0, "max_m": 50.0}}, None, r"sensors\.dvl\.min_m must be below sensors\.dvl\.max_m"),
    ({"dvl": {"min_m": 60.0}}, None, r"sensors\.dvl\.min_m must be below sensors\.dvl\.max_m"),
    ({"gps": 5}, None, r"sensors\.gps must be false, true or an object"),
    ({"gps": [1.0]}, None, r"sensors\.gps must be false, true or an object"),
    ({"gps": "on"}, None, r"sensors\.gps must be false, true or an object"),
    ([1.0], None, r"sensors must be an object"),
    ("gps", None, r"sensors must be an object"),
    (7, None, r"sensors must be an object"),
]


@pytest.mark.parametrize("bad, kind, field", BAD, ids=[f"{i}" for i in range(len(BAD))])
def test_clean_refuses_what_a_design_may_not_say_and_names_the_field(bad, kind, field):
    with pytest.raises(ValueError, match=field):
        clean(bad, kind)


@pytest.mark.parametrize("given, kept", [
    (None, {}), ("", {}), ({}, {}), ({"gps": True}, {"gps": {}}), ({"gps": None}, {}), ({"gps": False}, {"gps": False}),
    ({"gps": {"cep_m": 2}}, {"gps": {"cep_m": 2.0}}), ({"gps": {"cep_m": None}}, {"gps": {}}), ({"compass": {"deg": 0}}, {"compass": {"deg": 0.0}}),
    ({"acoustic": {"loss": 0.5}, "dvl": {"min_m": 1, "max_m": 2}}, {"acoustic": {"loss": 0.5}, "dvl": {"min_m": 1.0, "max_m": 2.0}}),
])
def test_clean_accepts_nothing_true_and_numbers(given, kept):
    assert clean(given) == kept


# 3, 4. the GPS: its rate and its lag

@pytest.mark.parametrize("hz", [DEFAULTS["gps"]["hz"], 2.0, 10.0])
def test_the_gps_fix_changes_only_every_one_over_hz(hz):
    """u-blox NEO-M8N: 5 Hz, so a new fix every 0.2 s however often the estimate is updated; `hz` changes it."""
    st = still(1)
    s = Suite(veh("uav", gps=dict(hz=hz)), st, np.random.default_rng(3))
    seen, changes = [(s.fix.copy(), s.gps_t.copy())], []

    def each(k):
        fix, gps_t = s.fix.copy(), s.gps_t.copy()
        if not np.array_equal(fix, seen[-1][0]):
            changes.append(k * 0.02)
        else:
            assert np.array_equal(gps_t, seen[-1][1])
        seen.append((fix, gps_t))

    drive(s, st, 10.0, 0.02, v=(5.0, 0.0, 0.0), each=each)
    assert len(changes) == round(10.0 * hz)
    np.testing.assert_allclose(np.diff(changes), 1.0 / hz, atol=1e-6)
    assert changes[0] == pytest.approx(1.0 / hz, abs=1e-6)


@pytest.mark.parametrize("lag", [DEFAULTS["gps"]["lag_s"], 0.3])
def test_the_gps_fix_is_of_where_the_vehicle_was_lag_ago_and_the_estimate_carries_it_forward(lag):
    """ArduPilot's u-blox driver: 0.12 s of lag. With no random error the fix is the true position `lag` ago and the estimate is the truth now."""
    p0, v = np.array([10.0, 20.0]), np.array([3.0, -1.0])
    st = still(2, (p0[0], p0[1], -30.0))
    s = Suite(veh("uav", gps=dict(cep_m=0, vel_ms=0, lag_s=lag), compass=dict(deg=0), baro=dict(m=0)), st, np.random.default_rng(4))

    def truth(tau):
        return np.tile(p0 + v * tau, (2, 1))

    seen = []

    def each(k):
        t = k * 0.02
        np.testing.assert_allclose(s.p[:, :2], truth(t), atol=1e-9)
        if s.gps_t[0] not in seen and s.gps_t[0] > 0:
            seen.append(s.gps_t[0])
        np.testing.assert_allclose(s.fix, truth(s.gps_t[0]), atol=1e-9)         # the fix is a true position, at its own time
        if t >= lag + 0.2:
            assert s.gps_t[0] == pytest.approx(t - lag, abs=0.2 + 1e-6) and s.gps_t[0] <= t - lag + 1e-9
            assert np.linalg.norm(s.fix[0] - truth(t)[0]) == pytest.approx(np.linalg.norm(v) * (t - s.gps_t[0]), abs=1e-9)

    drive(s, st, 3.0, 0.02, v=(v[0], v[1], 0.0), each=each)
    assert len(seen) > 10
    assert s.gps_t[0] == pytest.approx(3.0 - lag, abs=1e-6)                   # the last fix of the run: 3.0 is an update step, so it is exactly `lag` old


# 5, 6. the GPS error: its wander and its velocity noise

def test_the_gps_error_wanders_with_the_time_constant_and_at_the_data_sheets_spread():
    """u-blox NEO-M8N 2.5 m CEP, so a circular normal of sigma CEP / 1.1774 per axis; the error is a Gauss-Markov process of time constant 600 s (an
    assumption), so the error 600 s later has the correlation e^-1 with the first and the same spread."""
    B, tau = 6000, DEFAULTS["gps"]["wander_s"]
    st = still(B)
    s = Suite(veh("uav"), st, np.random.default_rng(11))
    e0 = (s.p - st.p)[1:, :2]
    drive(s, st, tau, 0.2)
    e1 = (s.p - st.p)[1:, :2]
    sigma = DEFAULTS["gps"]["cep_m"] * CEP_TO_SIGMA
    assert np.corrcoef(e0.ravel(), e1.ravel())[0, 1] == pytest.approx(np.exp(-1.0), abs=0.035)
    assert rms(e0) == pytest.approx(sigma, rel=0.04) and rms(e1) == pytest.approx(sigma, rel=0.04)
    assert np.abs((s.p - st.p)[0]).max() == 0.0


def test_the_gps_velocity_error_is_the_data_sheets_per_axis_spread():
    """u-blox NEO-M8N: 0.05 m/s velocity accuracy; the estimate's horizontal velocity is the true one plus that, per axis."""
    B, v = 6000, np.array([2.0, -1.0, 0.0])
    st = still(B)
    st.v[:] = v
    s = Suite(veh("uav"), st, np.random.default_rng(6))
    err = (s.vh - v[:2])[1:]
    assert s.gps_ok.all() and np.abs(s.vh[0] - v[:2]).max() < 1e-12
    assert err.std(axis=0) == pytest.approx([DEFAULTS["gps"]["vel_ms"]] * 2, rel=0.04)
    assert np.abs(err.mean(axis=0)).max() < 4 * DEFAULTS["gps"]["vel_ms"] / np.sqrt(B - 1)


# 7. a sub under water

def surface_run(s, st, z, n=1, eta=0.0):
    """n one-second steps with the sub at depth z (down) and a wave elevation eta above it; the `gps_ok` of each."""
    got = []
    for _ in range(n):
        st.p[:, 2] = z
        drive(s, st, 1.0, 1.0, eta=eta)
        got.append(bool(s.gps_ok[0]))
    return got


def test_a_sub_has_no_fix_under_water_and_gets_one_only_after_a_continuous_minute_at_the_surface():
    """No GPS under water. After surfacing the receiver takes `fix_s` = 60 s to a fix (an assumption); a dip below the surface starts the wait again; so
    does a wave over the antenna."""
    fix_s = int(DEFAULTS["gps"]["fix_s"])
    assert fix_s == 60
    st = still(1, (0.0, 0.0, 5.0))
    s = Suite(veh("uuv"), st, np.random.default_rng(7))
    assert not s.gps_ok[0] and not s.up[0]
    assert not any(surface_run(s, st, 5.0, 10)) and not s.up[0]
    assert not any(surface_run(s, st, SURFACE_M, fix_s)) and s.up[0]           # exactly at the limit still counts as out of the water
    assert surface_run(s, st, 0.0, 3) == [True] * 3
    assert surface_run(s, st, SURFACE_M + 0.01, 1) == [False] and not s.up[0]  # a dip resets
    assert not any(surface_run(s, st, 0.0, fix_s)) and surface_run(s, st, 0.0, 2) == [True, True]
    assert not any(surface_run(s, st, 0.0, 100, eta=SURFACE_M + 0.1)) and not s.up[0]     # water over the antenna counts as under
    assert not any(surface_run(s, st, 0.0, fix_s, eta=SURFACE_M - 0.1)) and surface_run(s, st, 0.0, 1, eta=SURFACE_M - 0.1) == [True]


def test_the_wait_for_a_fix_is_the_sensors_fix_s():
    st = still(1, (0.0, 0.0, 5.0))
    s = Suite(veh("uuv", gps=dict(fix_s=10.0)), st, np.random.default_rng(7))
    assert not any(surface_run(s, st, 0.0, 10)) and surface_run(s, st, 0.0, 1) == [True]


# 8. the compass

@pytest.mark.parametrize("deg", [DEFAULTS["compass"]["deg"], 5.0])
def test_the_compass_error_is_one_bias_per_run_of_the_data_sheets_spread(deg):
    """VectorNav VN-100: 2.0 deg RMS heading. One draw per sample, constant in time, none for the nominal sample; the autopilot's attitude carries it."""
    B, yaw = 4000, 0.7
    st = facing(still(B), yaw)
    s = Suite(veh("uav", compass=dict(deg=deg)), st, np.random.default_rng(8))
    err = wrap(s.yaw - yaw)
    assert rms(err[1:]) == pytest.approx(np.radians(deg), rel=0.05)
    assert abs(err[1:].mean()) < 4 * np.radians(deg) / np.sqrt(B - 1) and abs(err[0]) < 1e-12
    np.testing.assert_allclose(wrap(dyn.quat_to_euler(s.bel.q)[:, 2] - yaw), err, atol=1e-12)
    facing(st, -2.5)
    drive(s, st, 100.0, 10.0)
    np.testing.assert_allclose(wrap(s.yaw + 2.5), err, atol=1e-12)
    np.testing.assert_allclose(wrap(dyn.quat_to_euler(s.bel.q)[:, 2] + 2.5), err, atol=1e-12)


# 9. depth

def depth_errors(vehicle_, depths, B=3000, seed=9):
    st = still(B, (0.0, 0.0, depths[0]))
    s = Suite(vehicle_, st, np.random.default_rng(seed))
    out = {}
    for z in depths:
        st.p[:, 2] = z
        s.update(st, np.zeros((B, 3)), 0.0)
        out[z] = s.p[:, 2] - z
    return out


def test_the_depth_error_is_within_the_data_sheet_band_at_that_depth_and_uses_it(torpedo):
    """TE MS5837-30BA: +-50 mbar (0.5 m) to 6 bar, +-100 mbar (1.0 m) to 20 bar, +-200 mbar (2.0 m) to 30 bar, and 0.2 mbar (2 mm) RMS noise."""
    assert DEPTH_BANDS == ((50.0, 0.5), (190.0, 1.0), (np.inf, 2.0)) and DEPTH_NOISE_M == 0.002
    bands = {10.0: 0.5, 50.0: 0.5, 60.0: 1.0, 150.0: 1.0, 190.0: 1.0, 195.0: 2.0, 500.0: 2.0}
    for z, err in depth_errors(torpedo, list(bands)).items():
        band = bands[z]
        assert np.abs(err).max() <= band + 6 * DEPTH_NOISE_M and np.abs(err).max() > 0.9 * band
        assert err[0] == 0.0 and err[1:].std() == pytest.approx(band / np.sqrt(3.0), rel=0.06)


def test_a_depth_m_gives_that_error_at_every_depth():
    for z, err in depth_errors(veh("uuv", depth=dict(m=0.35)), [5.0, 80.0, 400.0]).items():
        assert np.abs(err).max() <= 0.35 + 6 * DEPTH_NOISE_M and np.abs(err).max() > 0.9 * 0.35, z


# 10. the barometer

@pytest.mark.parametrize("m", [DEFAULTS["baro"]["m"], 0.3])
def test_the_barometer_error_has_the_data_sheets_spread_and_is_held_between_samples(m):
    """TE MS5611-01BA03: 0.012 mbar RMS, which the sheet gives as 10 cm; sampled at 50 Hz (an assumption), held between samples."""
    assert BARO_HZ == 50.0
    B, every = 4000, 4
    st = still(B, (0.0, 0.0, -30.0))
    s = Suite(veh("uav", baro=dict(m=m)), st, np.random.default_rng(10))
    errs = [s.p[:, 2] - st.p[:, 2]]

    def each(k):
        errs.append(s.p[:, 2] - st.p[:, 2])
        changed = not np.array_equal(errs[-1][1:], errs[-2][1:])
        assert changed == (k % every == 0)
        assert errs[-1][0] == 0.0

    drive(s, st, 7 * every / (every * BARO_HZ), 1.0 / (every * BARO_HZ), each=each)
    fresh = np.concatenate([e[1:] for k, e in enumerate(errs) if k % every == 0])
    assert len(fresh) == 8 * (B - 1) and rms(fresh) == pytest.approx(m, rel=0.03)


# 11, 12. dead reckoning

def test_dead_reckoning_error_along_the_track_grows_with_the_speed_bias_times_time():
    """The Slocum's dead-reckoned speed bias, 0.03 m/s (Merckelbach, Smeed and Griffiths 2010): over samples the along-track error has the spread
    0.03 m/s x time, grows linearly, and the nominal sample has none."""
    B, T = 4000, 600.0
    st = still(B, (0.0, 0.0, 20.0))
    s = Suite(veh("uuv", compass=dict(deg=0)), st, np.random.default_rng(11))
    off0 = (s.p - st.p)[:, :2]
    drive(s, st, T / 2, 10.0, v=(1.0, 0.0, 0.0))
    half = (s.p - st.p)[:, :2] - off0
    drive(s, st, T / 2, 10.0, v=(1.0, 0.0, 0.0))
    drift = (s.p - st.p)[:, :2] - off0
    assert not s.gps_ok.any()
    assert abs(drift[0, 0]) < 1e-9 and np.abs(drift[:, 1]).max() < 1e-9
    assert drift[1:, 0].std() == pytest.approx(DEFAULTS["dr"]["speed_ms"] * T, rel=0.05)
    assert abs(drift[1:, 0].mean()) < 4 * DEFAULTS["dr"]["speed_ms"] * T / np.sqrt(B - 1)
    np.testing.assert_allclose(drift, 2 * half, atol=1e-8)


def test_with_no_speed_bias_and_no_compass_error_dead_reckoning_adds_no_error():
    st = facing(still(3, (0.0, 0.0, 20.0)), 0.4)
    s = Suite(veh("uuv", dr=dict(speed_ms=0), compass=dict(deg=0)), st, np.random.default_rng(11))
    off0 = (s.p - st.p)[:, :2]
    drive(s, st, 600.0, 10.0, v=1.5 * np.array([np.cos(0.4), np.sin(0.4), 0.0]))
    assert not s.gps_ok.any() and np.abs((s.p - st.p)[:, :2] - off0).max() < 1e-9


def test_with_only_the_compass_error_on_the_cross_track_error_is_distance_times_sin_of_the_bias():
    """VN-100 2.0 deg RMS heading: dead reckoning turns each step by the sample's bias, so the cross-track error after distance D is D sin(bias) and the
    along-track one D (cos(bias) - 1)."""
    B, psi, speed, T = 4000, 0.6, 1.5, 400.0
    st = facing(still(B, (0.0, 0.0, 20.0)), psi)
    s = Suite(veh("uuv", dr=dict(speed_ms=0)), st, np.random.default_rng(12))
    off0 = (s.p - st.p)[:, :2]
    drive(s, st, T, 10.0, v=speed * np.array([np.cos(psi), np.sin(psi), 0.0]))
    drift = (s.p - st.p)[:, :2] - off0
    beta, D = wrap(s.yaw - psi), speed * T
    assert np.abs(beta).max() > 0.01 and beta[0] == 0.0
    along, cross = drift @ [np.cos(psi), np.sin(psi)], drift @ [-np.sin(psi), np.cos(psi)]
    np.testing.assert_allclose(cross, D * np.sin(beta), atol=1e-8)
    np.testing.assert_allclose(along, D * (np.cos(beta) - 1.0), atol=1e-8)


# 13. the DVL

DVL_CURRENT = (0.3, 0.2, 0.0)


@pytest.mark.parametrize("pct", [DEFAULTS["dvl"]["pct"], 3.0])
def test_a_dvl_lock_takes_the_current_out_and_leaves_pct_of_the_distance(pct):
    """Water Linked DVL A50: 1.01 % of speed with bottom lock. Locked, the estimate is the ground velocity the DVL measures, so the current does not
    enter, the error is pct % of the distance with that spread over samples, and the current the robot takes itself to be in is the true one."""
    B, T, speed = 4000, 600.0, 1.0
    st = still(B, (0.0, 0.0, 20.0))
    s = Suite(veh("uuv", dvl=dict(pct=pct), compass=dict(deg=0), dr=dict(speed_ms=0)), st, np.random.default_rng(13))
    off0 = (s.p - st.p)[:, :2]
    drive(s, st, T, 10.0, v=(speed, 0.0, 0.0), flow=DVL_CURRENT, floor=40.0)
    drift = (s.p - st.p)[:, :2] - off0
    assert s.lock.all() and not s.gps_ok.any()
    assert np.abs(drift[:, 1]).max() < 1e-8 and abs(drift[0, 0]) < 1e-9
    assert drift[1:, 0].std() == pytest.approx(pct / 100.0 * speed * T, rel=0.05)
    assert abs(drift[1:, 0].mean()) < 4 * pct / 100.0 * speed * T / np.sqrt(B - 1)
    assert np.abs(s.flow[:, 1] - DVL_CURRENT[1]).max() < 1e-9 and np.abs(s.flow[:, 0] - DVL_CURRENT[0]).max() < 5 * pct / 100.0 * speed


@pytest.mark.parametrize("dvl, floor, locked", [
    ({}, 70.0, True), ({}, 70.1, False), ({}, 20.06, True), ({}, 20.04, False), ({}, None, False),
    (dict(min_m=5.0, max_m=10.0), 27.0, True), (dict(min_m=5.0, max_m=10.0), 24.0, False), (dict(min_m=5.0, max_m=10.0), 31.0, False),
], ids=["far edge", "beyond far", "near edge", "too close", "no floor", "custom in", "custom below", "custom above"])
def test_a_dvl_locks_only_from_min_m_to_max_m_above_the_floor_and_otherwise_the_current_enters(dvl, floor, locked):
    """The sub is 20 m down; the DVL A50 locks from 0.05 to 50 m above the seafloor. Outside, or with no floor known, the estimate is through the water
    and the current takes the sub 0.3 m/s north and 0.2 m/s east off it, unnoticed."""
    T = 100.0
    st = still(3, (0.0, 0.0, 20.0))
    s = Suite(veh("uuv", dvl=dvl, compass=dict(deg=0), dr=dict(speed_ms=0)), st, np.random.default_rng(13))
    off0 = (s.p - st.p)[:, :2]
    drive(s, st, T, 10.0, v=(1.0, 0.0, 0.0), flow=DVL_CURRENT, floor=floor)
    drift = (s.p - st.p)[:, :2] - off0
    if locked:
        assert s.lock.all() and np.abs(drift[:, 1]).max() < 1e-8 and abs(drift[0, 0]) < 1e-9
    else:
        assert not s.lock.any() and np.abs(s.flow[:, :2]).max() == 0.0
        np.testing.assert_allclose(drift, [[-DVL_CURRENT[0] * T, -DVL_CURRENT[1] * T]] * 3, atol=1e-6)


# 14. set and drift

@pytest.mark.parametrize("dive_s", [DAC_MIN_S + 100.0, DAC_MIN_S - 100.0], ids=["long", "short"])
def test_the_current_is_set_from_a_long_dead_reckoned_stretch_and_from_no_shorter_one(dive_s):
    """The Slocum's set and drift (G2 operators manual): the miss at the next fix over the time since the last one is the current, but only from a stretch
    of DAC_MIN_S (600 s) or more."""
    cur, v = np.array([0.1, 0.2]), (1.0, 0.0, 0.0)
    flow = (cur[0], cur[1], 0.0)
    st = still(3, (0.0, 0.0, 10.0))
    s = Suite(veh("uuv"), st, np.random.default_rng(14))
    drive(s, st, dive_s, 10.0, v=v, flow=flow)
    assert not s.gps_ok.any() and np.all(s.c_hat == 0.0)
    np.testing.assert_allclose((s.p - st.p)[0, :2], -cur * dive_s, rtol=1e-6)     # the nominal sample: only what it could not feel
    st.p[:, 2] = 0.0
    drive(s, st, 61.0, 1.0, v=v, flow=flow)
    assert s.gps_ok.all()
    if dive_s < DAC_MIN_S:
        assert np.all(s.c_hat == 0.0)
        return
    np.testing.assert_allclose(s.c_hat[0], cur, rtol=0.02)
    st.p[:, 2] = 10.0
    off = (s.p - st.p)[0, :2]
    drive(s, st, 200.0, 10.0, v=v, flow=flow)                                  # the next dive corrects for it
    assert np.linalg.norm((s.p - st.p)[0, :2] - off) < 0.02 * np.linalg.norm(cur) * 200.0


# 15. the estimate is the truth when every error is zero

@pytest.mark.parametrize("kind, sens", [("uav", EXACT), ("usv", ZERO)])
def test_with_every_error_at_zero_the_estimate_is_the_truth_through_any_motion(kind, sens):
    B, rng = 4, np.random.default_rng(15)
    st = still(B, (5.0, -3.0, -10.0 if kind == "uav" else 0.0))
    s = Suite(veh(kind, **sens), st, np.random.default_rng(1))
    v, worst = np.zeros((B, 3)), 0.0
    for _ in range(300):
        dt = rng.uniform(0.005, 0.05)
        v = v + rng.normal(0.0, 3.0, (B, 3)) * dt
        st.p = st.p + v * dt
        st.q = dyn.euler_to_quat(*rng.uniform(-1.0, 1.0, (3, B)))
        st.v = rng.normal(0.0, 3.0, (B, 3))
        st.t += dt
        s.update(st, np.zeros((B, 3)), dt)
        worst = max(worst, float(np.abs(s.p - st.p).max()))
    assert worst < 1e-9 and np.linalg.norm(st.p[:, :2] - [5.0, -3.0], axis=1).min() > 0.5


# 16. the suite's own generator

def flight(kind, extra, seed):
    st = still(8, (0.0, 0.0, 30.0 if kind == "uuv" else -10.0))
    rng = np.random.default_rng(seed)
    s = Suite(veh(kind, **extra), st, rng)
    drive(s, st, 3.0, 0.25, v=(1.0, 0.5, 0.0), flow=(0.1, 0.0, 0.0), floor=60.0)
    return rng, [s.p.copy(), s.flow.copy(), s.yaw.copy(), s.bel.q.copy(), s.vh.copy()]


@pytest.mark.parametrize("kind, extra", [("uav", {}), ("uuv", {"dvl": {}})])
def test_the_suite_draws_only_from_its_own_generator(kind, extra):
    other, legacy = np.random.default_rng(99), np.random.get_state()
    before = other.bit_generator.state
    rng, first = flight(kind, extra, 5)
    assert other.bit_generator.state == before
    now = np.random.get_state()
    assert now[0] == legacy[0] and np.array_equal(now[1], legacy[1]) and now[2:] == legacy[2:]
    assert rng.bit_generator.state != np.random.default_rng(5).bit_generator.state
    again = flight(kind, extra, 5)[1]
    for x, y in zip(first, again, strict=True):
        np.testing.assert_array_equal(x, y)
    assert not np.array_equal(first[0], flight(kind, extra, 6)[1][0])


# 17. an acoustic range

def duo(ka, kb, pa, pb, B=3, sa=None, sb=None, seed=1):
    """Two drones for a `Hop`: objects with `id`, `st` and `sense`, at pa and pb (a point, or one row per sample)."""
    out = []
    for i, (kind, p, sens) in enumerate(((ka, pa, sa or {}), (kb, pb, sb or {}))):
        st = still(B, p)
        out.append(types.SimpleNamespace(id="ab"[i], st=st, sense=Suite(veh(kind, **sens), st, np.random.default_rng([seed, i]))))
    return out


def at_range(r, depth=40.0):
    """The position of a boat at slant range r (one point per entry) from a sub `depth` metres down at the origin."""
    r = np.atleast_1d(np.asarray(r, float))
    return np.column_stack([np.sqrt(r * r - depth * depth), np.zeros(r.size), np.zeros(r.size)])


SUB = (0.0, 0.0, 40.0)


def test_an_acoustic_range_arrives_after_the_two_way_travel_time_stamped_with_the_ping_and_pings_are_a_second_apart():
    """Sound at 1500 m/s (assumed): a ping at 1 s over a slant range of 600, 1200 and 2100 m is back after 0.8, 1.6 and 2.8 s, so it is delivered at the
    steps 2, 3 and 4, stamped 1; the next ping goes out when the last one is back, and never less than a second after it."""
    r = np.array([600.0, 1200.0, 2100.0])
    a, b = duo("uuv", "usv", SUB, at_range(r))
    hop = Hop(a, b, np.random.default_rng(1))
    true = np.linalg.norm(a.st.p - b.st.p, axis=1)
    first, stamp, got = np.full(3, -1.0), np.full(3, np.nan), np.full(3, np.nan)
    pings, t0 = [[], [], []], hop.t0.copy()
    for t in range(1, 9):
        hop.step(float(t))
        for i in range(3):
            if hop.t0[i] != t0[i]:
                pings[i].append(t)
        t0 = hop.t0.copy()
        new = (first < 0) & ~np.isnan(hop.range)
        first[new], stamp[new], got[new] = t, hop.range_t[new], hop.range[new]
    assert first.tolist() == (1 + np.ceil(2 * r / C_SOUND)).tolist() == [2.0, 3.0, 4.0]
    assert stamp.tolist() == [1.0, 1.0, 1.0] and (hop.via == "acoustic").all()
    assert pings == [list(range(1, 9)), [1, 3, 5, 7], [1, 4, 7]]
    assert got[0] == pytest.approx(true[0], abs=1e-9)                         # the nominal sample: the slant range itself


@pytest.mark.parametrize("sa, sb, c_ms, noise", [
    ({}, {}, DEFAULTS["acoustic"]["c_ms"], DEFAULTS["acoustic"]["m"]),
    (dict(acoustic=dict(c_ms=1.5)), dict(acoustic=dict(m=0.4)), 1.5, 0.4),
], ids=["defaults", "worst of the two"])
def test_the_acoustic_range_has_a_scale_error_per_run_and_noise_per_ping(sa, sb, c_ms, noise):
    """Blueprint SeaTrac X150: 0.1 m; Sea-Bird note 6: a sound speed good to 0.5 m/s of 1500. The pair takes the worse of each. The scale error is one
    draw of spread c_ms / 1500 per run (the same at every ping), the noise one per ping; sample 0 has neither."""
    B, K, R = 4000, 30, 1000.0
    a, b = duo("uuv", "usv", SUB, at_range(np.full(B, R)), B=B, sa=sa, sb=dict(sb))
    hop = Hop(a, b, np.random.default_rng(17))
    true = np.linalg.norm(a.st.p - b.st.p, axis=1)
    errs = []
    for t in range(1, 2 * K + 2):
        hop.step(float(t))
        if t >= 3 and t % 2 == 1:
            assert (hop.range_t == t - 2.0).all()
            errs.append(hop.range - true)
    errs = np.array(errs)
    assert len(errs) == K and np.abs(errs[:, 0]).max() < 1e-9
    assert np.diff(errs[:, 1:], axis=0).std() == pytest.approx(np.sqrt(2.0) * noise, rel=0.03)
    per_run = errs[:, 1:].mean(axis=0)
    assert per_run.std() == pytest.approx(np.hypot(R * c_ms / C_SOUND, noise / np.sqrt(K)), rel=0.06)
    assert abs(per_run.mean()) < 4 * per_run.std() / np.sqrt(B - 1)


def test_nothing_is_measured_beyond_max_m():
    r = np.array([400.0, 499.0, 501.0, 2000.0])
    a, b = duo("uuv", "usv", SUB, at_range(r), B=4)
    hop = Hop(a, b, np.random.default_rng(1), max_m=500.0)
    for t in range(1, 7):
        hop.step(float(t))
    assert (~np.isnan(hop.range)).tolist() == [True, True, False, False]


@pytest.mark.parametrize("ka, sa, kb", [("uuv", {}, "uav"), ("uuv", dict(acoustic=False), "usv"), ("usv", dict(acoustic=False), "uuv")],
                         ids=["a quad", "no modem on the sub", "no modem on the boat"])
def test_nothing_is_measured_if_one_end_has_no_modem(ka, sa, kb):
    pa, pb = ((0.0, 0.0, 40.0), (300.0, 0.0, -20.0)) if kb == "uav" else (SUB, (300.0, 0.0, 0.0))
    if ka == "usv":
        pa, pb = (300.0, 0.0, 0.0), SUB
    a, b = duo(ka, kb, pa, pb, sa=sa)
    hop = Hop(a, b, np.random.default_rng(1))
    for t in range(1, 11):
        hop.step(float(t))
    assert not hop.ac and np.isnan(hop.range).all() and (hop.via == "").all()


@pytest.mark.parametrize("loss", [0.0, 0.2, 0.5])
def test_the_acoustic_loss_is_the_share_of_pings_that_never_arrive(loss):
    """No packet is lost unless `loss` is set (no measured open-ocean figure was found): each ping is lost with that probability. Set on one end, it
    holds for the pair. The nominal run (sample 0 of a batch) loses none, as it has none of the other random errors."""
    B, K = 4000, 30
    a, b = duo("uuv", "usv", SUB, at_range(np.full(B, 1000.0)), B=B, sa=dict(acoustic=dict(loss=loss)))
    hop = Hop(a, b, np.random.default_rng(18))
    arrived = []
    for t in range(1, 2 * K + 2):
        hop.step(float(t))
        if t >= 3 and t % 2 == 1:
            arrived.append(hop.range_t == t - 2.0)
    arrived = np.array(arrived)
    share, n = float(arrived[:, 1:].mean()), K * (B - 1)
    assert abs(share - (1.0 - loss)) <= 4 * np.sqrt(loss * (1.0 - loss) / n) + 1e-12
    assert arrived[:, 0].all()


# 18. the radio

def test_above_water_the_range_is_between_the_two_estimates_and_arrives_at_once_by_radio():
    a, b = duo("uav", "uav", (0.0, 0.0, -20.0), (300.0, 400.0, -20.0), B=5)
    hop = Hop(a, b, np.random.default_rng(3))
    est = np.linalg.norm(a.sense.p - b.sense.p, axis=1)
    assert est[0] == pytest.approx(500.0, abs=1e-9) and np.abs(est - 500.0)[1:].max() > 0.1      # each estimate has its own GPS error
    for t in range(4):
        hop.step(float(t))
        assert (hop.via == "radio").all() and (hop.range_t == t).all()
        np.testing.assert_allclose(hop.range, est, atol=1e-12)


def test_the_radio_is_sent_at_the_slower_of_the_two_rates():
    a, b = duo("uav", "uav", (0.0, 0.0, -20.0), (300.0, 400.0, -20.0), sa=dict(radio=dict(hz=0.5)))
    hop = Hop(a, b, np.random.default_rng(3))
    stamps = []
    for t in range(5):
        hop.step(float(t))
        stamps.append(hop.range_t[0])
    assert stamps == [0.0, 0.0, 2.0, 2.0, 4.0]


def test_the_radio_does_not_reach_under_water_and_does_once_the_sub_is_up():
    a, b = duo("uuv", "uav", SUB, (0.0, 0.0, -20.0), sa=dict(acoustic=False))
    hop = Hop(a, b, np.random.default_rng(3))
    assert hop.rf and not hop.ac
    for t in range(4):
        hop.step(float(t))
    assert np.isnan(hop.range).all() and (hop.via == "").all()
    a.st.p[:, 2] = 0.0
    a.sense.update(a.st, np.zeros((3, 3)), 0.0)
    hop.step(4.0)
    assert a.sense.up.all() and (hop.via == "radio").all() and (hop.range_t == 4.0).all()
    np.testing.assert_allclose(hop.range, np.linalg.norm(a.sense.p - b.sense.p, axis=1), atol=1e-12)


def test_the_radio_does_not_reach_beyond_max_m():
    for max_m, reached in ((500.0, False), (1500.0, True)):
        a, b = duo("uav", "uav", (0.0, 0.0, -20.0), (1000.0, 0.0, -20.0))
        hop = Hop(a, b, np.random.default_rng(3), max_m=max_m)
        for t in range(4):
            hop.step(float(t))
        assert (~np.isnan(hop.range)).all() == reached and np.isnan(hop.range).all() != reached


# 19. the horizontal mode

def test_a_horizontal_acoustic_range_is_the_slant_range_less_the_depth_difference():
    """Both ends know their depth, so the horizontal range is sqrt(slant^2 - dz^2); `max_m` is then a horizontal distance too."""
    B = 50
    a, b = duo("uuv", "usv", (0.0, 0.0, 200.0), (300.0, 0.0, 0.0), B=B)
    slant, horiz = Hop(a, b, np.random.default_rng(7)), Hop(a, b, np.random.default_rng(7), horizontal=True)
    for t in range(1, 5):
        slant.step(float(t))
        horiz.step(float(t))
    dz = a.sense.p[:, 2] - b.sense.p[:, 2]
    assert not np.isnan(horiz.range).any() and (horiz.range < slant.range).all() and slant.range[0] == pytest.approx(np.hypot(300.0, 200.0), abs=1e-9)
    np.testing.assert_allclose(horiz.range ** 2 + dz ** 2, slant.range ** 2, rtol=1e-9)
    assert horiz.range[0] == pytest.approx(300.0, abs=1e-9)
    near, far = Hop(a, b, np.random.default_rng(7), max_m=320.0, horizontal=True), Hop(a, b, np.random.default_rng(7), max_m=320.0)
    for t in range(1, 5):
        near.step(float(t))
        far.step(float(t))
    assert not np.isnan(near.range).any() and np.isnan(far.range).all()


# 20. position reports

def test_a_report_is_carried_forward_by_its_velocity_for_at_most_follow_ahead_s():
    a, b = duo("uav", "uav", (0.0, 0.0, -20.0), (100.0, 0.0, -20.0))
    hop = Hop(a, b, np.random.default_rng(3))
    vel = {"a": np.array([2.0, 1.0, -0.5]), "b": np.array([-1.0, 0.0, 0.0])}
    for x in (a, b):
        drive(x.sense, x.st, 1.0, 1.0, v=vel[x.id])
    hop.step(1.0)
    for x in (a, b):
        p, v = x.sense.p, np.column_stack([x.sense.vh, x.sense.vz])
        assert np.abs(v - vel[x.id]).max() < 0.3 and np.abs(v[:, 2] - vel[x.id][2]).max() < 1e-12
        np.testing.assert_allclose(hop.rep[x.id]["v"], v, atol=1e-12)
        np.testing.assert_allclose(hop.where(x.id, 1.0), p, atol=1e-9)
        np.testing.assert_allclose(hop.where(x.id, 3.0), p + 2.0 * v, atol=1e-9)
        np.testing.assert_allclose(hop.where(x.id, 1.0 + FOLLOW_AHEAD_S + 40.0), p + FOLLOW_AHEAD_S * v, atol=1e-9)
        np.testing.assert_allclose(hop.where(x.id, 0.5), p, atol=1e-9)           # asked for a time before the report: not carried back


def test_an_end_that_hears_nothing_keeps_the_launch_report():
    a, b = duo("uuv", "uav", SUB, (300.0, 0.0, -20.0))
    hop = Hop(a, b, np.random.default_rng(3))
    launch = {x.id: x.sense.p.copy() for x in (a, b)}
    for t in range(1, 6):
        drive(a.sense, a.st, 1.0, 1.0, v=(1.0, 0.0, 0.0))
        hop.step(float(t))
    assert np.linalg.norm(a.sense.p[:, :2] - launch["a"][:, :2], axis=1).min() > 4.0
    for i in ("a", "b"):
        assert (hop.rep[i]["t"] == 0.0).all() and np.isnan(hop.range).all()
        for t in (0.0, 3.0, 100.0):
            np.testing.assert_array_equal(hop.where(i, t), launch[i])


def test_an_acoustic_report_is_of_the_moment_of_the_ping_not_of_its_arrival():
    """A ping at 1 s over 1200 m is back at 2.6 s, delivered at step 3; what each end reported in it is where it was at 1 s."""
    a, b = duo("uuv", "usv", SUB, at_range(1200.0), B=1)
    hop = Hop(a, b, np.random.default_rng(3))
    v = (1.0, 0.0, 0.0)
    drive(a.sense, a.st, 1.0, 1.0, v=v)
    hop.step(1.0)
    p, vel = a.sense.p.copy(), np.column_stack([a.sense.vh, a.sense.vz])
    for t in (2.0, 3.0):
        drive(a.sense, a.st, 1.0, 1.0, v=v)
        hop.step(t)
        assert (hop.rep["a"]["t"] == (1.0 if t == 3.0 else 0.0)).all()
    assert np.linalg.norm(a.sense.p - p) > 1.5
    np.testing.assert_array_equal(hop.rep["a"]["p"], p)
    np.testing.assert_allclose(hop.where("a", 3.0), p + 2.0 * vel, atol=1e-9)
    np.testing.assert_array_equal(hop.rep["b"]["v"], np.column_stack([b.sense.vh, b.sense.vz]))
    assert hop.range_t[0] == 1.0 and hop.report(3.0)["age_s"] == 2.0 and hop.report(3.0)["via"] == "acoustic"


# 21. the report of a live session

def numbers(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from numbers(v)
    elif not isinstance(x, (str, type(None))):
        yield x


FRAME = mission.Frame(10.0, -95.0)
OUT_KEYS = {"lat", "lon", "z", "heading_deg", "ground_speed", "vertical_speed", "position_source", "fix_age_s", "sensors"}


def all_finite(report):
    got = list(numbers(report))
    assert got and all(isinstance(x, float) and finite_real(x) for x in got), report


def test_a_quads_report_has_the_estimate_and_the_latest_reading_of_each_sensor():
    st = facing(still(2, (50.0, 20.0, -20.0)), np.pi / 2)
    st.v[:] = dyn.bmtv(dyn.quat_to_R(st.q), np.broadcast_to([0.0, 3.0, -1.0], (2, 3)))
    s = Suite(veh("uav", **EXACT), st, np.random.default_rng(21))
    r = s.report(FRAME)
    lat, lon = (float(x[0]) for x in FRAME.to_ll(np.array([50.0]), np.array([20.0])))
    assert set(r) == OUT_KEYS and set(r["sensors"]) == {"compass", "gps", "baro"}
    assert (r["lat"], r["lon"]) == pytest.approx((lat, lon), abs=1e-12) and r["z"] == pytest.approx(20.0, abs=1e-9)
    assert r["heading_deg"] == pytest.approx(90.0, abs=1e-9) and r["ground_speed"] == pytest.approx(3.0, abs=1e-9)
    assert r["vertical_speed"] == pytest.approx(1.0, abs=1e-9) and r["position_source"] == "gps" and r["fix_age_s"] == 0.0
    assert set(r["sensors"]["gps"]) == {"lat", "lon", "t"} and r["sensors"]["gps"]["t"] == 0.0
    assert (r["sensors"]["gps"]["lat"], r["sensors"]["gps"]["lon"]) == pytest.approx((lat, lon), abs=1e-12)
    assert r["sensors"]["compass"] == dict(heading_deg=r["heading_deg"], t=0.0) and r["sensors"]["baro"] == dict(z=r["z"], t=0.0)
    for b in (0, 1):
        all_finite(s.report(FRAME, b))


def test_a_boats_report_has_a_compass_and_a_gps_only():
    s = Suite(veh("usv"), still(2), np.random.default_rng(21))
    r = s.report(FRAME, 1)
    assert set(r) == OUT_KEYS and set(r["sensors"]) == {"compass", "gps"} and r["position_source"] == "gps" and r["z"] == 0.0
    all_finite(r)


def test_a_subs_report_says_how_it_knows_where_it_is(torpedo):
    """Under water: no GPS reading and dead reckoning; over the bottom within the DVL's range: the DVL; at the surface for a minute: the GPS."""
    st = still(2, (0.0, 0.0, 30.0))
    s = Suite(torpedo, st, np.random.default_rng(22))
    for b in (0, 1):
        r = s.report(FRAME, b)
        assert set(r) == OUT_KEYS and set(r["sensors"]) == {"compass", "gps", "depth", "dvl"}
        assert r["sensors"]["gps"] is None and r["sensors"]["dvl"] is None and r["position_source"] == "dead reckoning"
        assert r["sensors"]["depth"] == dict(z=r["z"], t=0.0) and r["z"] == pytest.approx(30.0, abs=0.6)
        all_finite(r)
    drive(s, st, 1.0, 0.25, v=(1.5, 0.0, 0.0), floor=60.0)
    r = s.report(FRAME)
    assert r["position_source"] == "dvl" and r["sensors"]["gps"] is None and r["z"] == pytest.approx(30.0, abs=1e-9)
    assert set(r["sensors"]["dvl"]) == {"vn", "ve", "t"} and r["sensors"]["dvl"]["t"] == 1.0
    assert r["sensors"]["dvl"]["vn"] == pytest.approx(1.5, abs=1e-9) and r["sensors"]["dvl"]["ve"] == pytest.approx(0.0, abs=1e-9)
    for b in (0, 1):
        assert s.report(FRAME, b)["sensors"]["dvl"] is not None
        all_finite(s.report(FRAME, b))
    st.p[:, 2] = 0.0
    drive(s, st, 61.0, 1.0, v=(1.5, 0.0, 0.0))
    for b in (0, 1):
        r = s.report(FRAME, b)
        assert r["position_source"] == "gps" and r["sensors"]["dvl"] is None and r["fix_age_s"] == 0.0
        assert set(r["sensors"]["gps"]) == {"lat", "lon", "t"} and 61.0 <= r["sensors"]["gps"]["t"] <= 62.0
        all_finite(r)
