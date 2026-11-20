"""Sensor models in the firmware emulator (`cafe/emulator.py`): what SITL is told of the robot's sensors, the navigation error carried by the position
it is sent, its GPS switched off while a sub has no position source, and a mission script that acts on what the firmware reports. No firmware runs
here: these are the deterministic parts. Every test fails on the tree before the sensor models (c7ca35e): `firmware_params` takes no `sensors`, `Sim`
takes no generator and has no `offset`, `has_position` or `reported`, and `Runner._goal` returns two values."""
import json
import math
import types

import numpy as np
import pytest

from cafe import dyn, emulator, geom, shapes, vehicle
from cafe.mission import Frame
from tests.test_sensors import Sea

FRAME = Frame(10.0, -95.0)


@pytest.fixture(scope="module")
def quad():
    s = geom.SAMPLES["quad"]
    return vehicle.build("uav", s["make"](), dict(s["spec"]))


@pytest.fixture(scope="module")
def rov():
    m, parts, hints = shapes.build("pod", shapes.defaults("pod"))
    spec = dict(name="rov", mass=geom.RHO_SEA * m.volume, power_w=600, battery_wh=500, hotel_w=10, **hints)
    return lambda **sens: vehicle.build("uuv", m, dict(spec, sensors=sens))


@pytest.fixture
def sim():
    """`emulator.Sim` over the flat ocean on a free SITL port; `sim(veh, z, sensors_on)`. The sockets are closed afterwards."""
    made = []

    def make(veh, z=2.0, sensors=True, floor=4000.0):
        Sea.floor = floor
        s = emulator.Sim(emulator.free_instance({x.i for x in made}), dict(id=f"v{len(made)}", start=[10.0, -95.0, z]), veh, FRAME,
                         Sea(None, 1, None, None), 0.0, np.random.default_rng(5) if sensors else None)
        made.append(s)
        return s
    yield make
    Sea.floor = 4000.0
    for s in made:
        s.sock.close()


def test_the_firmware_is_told_the_gps_rate_lag_and_velocity_error_and_the_noise_of_its_barometer(quad, rov):
    """SITL draws each error uniformly within +- its parameter (SIM_GPS.cpp, AP_Baro_SITL.cpp at Copter-4.7.1), so a parameter is sqrt(3) x the RMS."""
    p = emulator.firmware_params(quad, 5.0, True)
    assert (p["SIM_GPS1_HZ"], p["SIM_GPS1_LAG_MS"]) == (5, 120)
    assert p["SIM_GPS1_VERR_X"] == p["SIM_GPS1_VERR_Y"] == pytest.approx(0.05 * math.sqrt(3), abs=1e-4)
    assert p["SIM_BARO_RND"] == pytest.approx(0.10 * math.sqrt(3), abs=1e-4)
    assert emulator.firmware_params(rov(), 0.5, True)["SIM_BARO_RND"] == pytest.approx(0.002 * math.sqrt(3), abs=1e-5)      # a sub's is its depth sensor
    plain = emulator.firmware_params(quad, 5.0)
    assert not [k for k in plain if k.startswith(("SIM_GPS", "SIM_BARO"))] and {k: p[k] for k in plain} == plain


def test_the_position_sent_to_the_firmware_carries_the_navigation_error_and_nothing_else_does(sim, quad, rov):
    s = sim(quad)
    s.st.w[0], s.st.v[0] = [0.1, -0.2, 0.3], [1.0, 2.0, -0.5]
    s.sense.p[0] = s.st.p[0] + [3.0, -4.0, 0.7]                               # the estimate is 3 m north, 4 m west and 0.7 m below the truth
    j = json.loads(s.reply())
    assert j["position"] == pytest.approx(list(s.st.p[0] - s.home + [3.0, -4.0, 0.0]))        # a quad's height error is SITL's own barometer noise
    assert j["imu"]["gyro"] == [0.1, -0.2, 0.3] and j["quaternion"] == s.st.q[0].tolist()
    assert j["velocity"] == pytest.approx(list(dyn.quat_to_R(s.st.q)[0] @ s.st.v[0]))
    u = sim(rov(), z=5.0)
    u.sense.p[0] = u.st.p[0] + [3.0, -4.0, 0.7]
    assert json.loads(u.reply())["position"] == pytest.approx(list(u.st.p[0] - [u.home[0], u.home[1], 0.0] + [3.0, -4.0, 0.7]))   # a sub's depth error too
    t = sim(quad, sensors=False)
    assert t.sense is None and json.loads(t.reply())["position"] == pytest.approx(list(t.st.p[0] - t.home)) and (t.offset() == 0).all()


def test_a_sub_has_a_position_source_only_at_the_surface_or_with_a_dvl_locked_on_the_seafloor(sim, quad, rov):
    still = [1500] * 16
    deep = sim(rov(), z=5.0)
    deep.step(still, 0.0025)
    assert not deep.has_position()                                            # under water, no DVL
    locked = sim(rov(dvl={}), z=5.0, floor=30.0)                              # 25 m above the seafloor: inside the DVL's 0.05 to 50 m
    locked.step(still, 0.0025)
    assert locked.sense.lock[0] and locked.has_position()
    far = sim(rov(dvl={}), z=5.0, floor=4000.0)
    far.step(still, 0.0025)
    assert not far.has_position()
    assert sim(quad).has_position() and sim(rov(), z=5.0, sensors=False).has_position()      # a quad always; sensors off: as before


def runner(s, sims=None, legs=()):
    r = emulator.Runner(s.i, dict(id=s.id, legs=list(legs)), s, sims or {s.id: s}, FRAME, lambda text: None, 600)
    r.sent = []
    r.m = types.SimpleNamespace(param_set_send=lambda *a: r.sent.append(a), target_system=1, target_component=1)
    return r


def test_the_gps_of_the_firmware_is_switched_once_per_change_of_the_position_source(sim, rov):
    r = runner(sim(rov(), z=5.0))
    r._gps(True)
    assert r.sent == [] and r.blind_at is None                                # it starts on: the launch fix
    r.sim.st.t = 52.0
    r._gps(False)
    r._gps(False)
    assert r.sent == [("SIM_GPS1_ENABLE", 0)] and r.blind_at == 52.0
    r._gps(True)
    r.sim.st.t = 90.0
    r._gps(False)
    assert r.sent == [("SIM_GPS1_ENABLE", 0), ("SIM_GPS1_ENABLE", 1), ("SIM_GPS1_ENABLE", 0)]
    assert r.blind_at == 52.0                                                 # a failed run names the first time it had none


def test_the_mission_script_acts_on_the_position_the_firmware_reports(sim, quad):
    s = sim(quad)
    r = runner(s)
    assert (r._where() == s.st.p[0]).all()                                    # nothing reported yet: the truth
    n, e = FRAME.to_ne(10.0001, -95.0002)
    msg = types.SimpleNamespace(get_type=lambda: "GLOBAL_POSITION_INT", get_srcSystem=lambda: 1, lat=int(10.0001e7), lon=int(-95.0002e7),
                                relative_alt=12500)                       # millimetres above home
    queue = [msg]
    r.m.recv_match = lambda blocking=False: queue.pop(0) if queue else None
    r._drain()
    assert s.reported == pytest.approx([n, e, s.home[2] - 12.5], abs=0.02) and (r._where() == s.reported).all()
    hold = dict(type="hold", minutes=1)
    sent, true, by_time = r._goal(hold)
    assert (sent == s.reported).all() and (true == s.reported).all() and by_time           # it holds where the firmware says it is
    plain = sim(quad, sensors=False)
    plain.reported = np.array([9.0, 9.0, 9.0])
    assert (runner(plain)._where() == plain.st.p[0]).all()                    # sensors off: the truth, whatever was reported


def test_a_follower_is_sent_to_where_its_leaders_firmware_reports_itself_and_scored_on_where_the_leader_is(sim, quad):
    lead, me = sim(quad), sim(quad)
    lead.st.p[0] = [50.0, 20.0, -30.0]
    lead.reported = np.array([53.0, 16.0, -30.5])
    leg = dict(type="follow", target=lead.id, offset=[0, 0, 10], minutes=1)
    sent, true, by_time = runner(me, {lead.id: lead, me.id: me})._goal(leg)
    assert sent == pytest.approx([53.0, 16.0, -40.5]) and true == pytest.approx([50.0, 20.0, -40.0]) and by_time
    point = dict(type="goto", to=[10.0005, -95.0, 20])
    sent, true, by_time = runner(me)._goal(point)
    assert (sent == true).all() and not by_time
