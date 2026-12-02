"""Final review 2026-12-01, batch L: a boat's launch pose (review/final_2026-12-01/handback_l.md).

A boat was put at its calm-water depth before its waves existed, so at t = 0 it sat at mean sea level, up to Hs / 2 under or over the
surface at its position, at rest in moving water. Each test fails on mission-story at 1857a3f; the hand-back gives the messages."""
import functools

import numpy as np

from cafe import dyn, emulator, env as envm, geom, mission, vehicle

HS = 1.76      # the significant wave height of the run in which the Skiff capsized in its first second (10 N 95 W, 2023-03-07 17:00)


@functools.lru_cache(maxsize=None)
def veh(name):
    s = geom.SAMPLES[name]
    return vehicle.build(s["kind"], s["make"](), s["spec"])


class WavySea:
    """Just enough of `env.Env` for `mission.World` and `emulator.Sim`: calm air, slack water, no land, and a sea of HS."""
    frozen, has_current = False, True
    sources = dict(current="none (test)", wind="none (test)")

    def __init__(self, t0=None, hours=None, *box):
        self.t0 = t0

    def wind_lag_h(self, t):
        return np.zeros(np.shape(t))

    def surface(self, lat, lon, t):
        return dict(land=np.zeros(np.size(lat), bool))

    def at(self, lat, lon, t, z_up):
        n = np.size(lat)
        z2 = np.zeros((n, 2))
        return dict(wind_ne=z2.copy(), current_ne=z2.copy(), u10=np.zeros(n), rho_air=np.full(n, 1.2), rho_water=np.full(n, 1025.0),
                    land=np.zeros(n, bool), wind10_ne=z2.copy(), hs=np.full(n, HS), tp=None, wave_to=None, floor=None)


def skiff_world(monkeypatch, B=8, seed=0):
    monkeypatch.setattr(envm, "Env", WavySea)
    drones = [dict(id="skiff", vehicle=veh("wigley"), start=[10.0, -95.0, 0], legs=[dict(type="hold", minutes=1)])]
    return mission.World(dict(t0="2023-03-07T17:00", drones=drones, samples=B, max_hours=0.1, seed=seed), B)


def assert_launched_on_sea(st, waves, v):
    x, y = st.p[:, None, 0], st.p[:, None, 1]
    eta = waves.eta(x, y, 0.0)[:, 0]
    assert np.abs(eta).max() > 1e-3                      # the sea is not flat where it starts (the tolerance below is 1e-9)
    np.testing.assert_allclose(-st.p[:, 2], -mission._float_depth(v) + eta, atol=1e-9)
    water = waves.orbital(x, y, -st.p[:, None, 2], 0.0)[0][:, 0] * [1, 1, -1]
    assert np.abs(water).max() > 1e-3
    np.testing.assert_allclose(dyn.bmv(dyn.quat_to_R(st.q), st.v), water, atol=1e-9)


def test_l1_a_boat_in_a_world_starts_on_the_surface_at_its_position_moving_with_the_water(monkeypatch):
    w = skiff_world(monkeypatch)
    assert_launched_on_sea(w.drones[0].st, w.drones[0].waves, veh("wigley"))


def test_l2_the_tender_skiff_is_not_thrown_over_in_its_first_seconds(monkeypatch):
    """Seed 3: one of the 8 samples capsized at 74 degrees in its first 3 s when set down at mean sea level at rest (probes/l_search.py)."""
    w = skiff_world(monkeypatch, seed=3)
    d = w.drones[0]
    while w.t < 3.0:
        w.tick()
    assert not (d.fail == "capsized").any(), (d.fail, d.max_roll.round(1))
    assert d.max_roll.max() < 30, d.max_roll.round(1)


def test_l3_the_emulator_starts_a_boat_the_same_way():
    v = veh("wigley")
    sim = emulator.Sim(emulator.free_instance(set()), dict(id="skiff", start=[10.0, -95.0, 0]), v, mission.Frame(10.0, -95.0), WavySea(), 0.0)
    try:
        assert_launched_on_sea(sim.st, sim.waves, v)
    finally:
        sim.sock.close()


def test_l4_a_boat_set_at_its_calm_water_depth_floats_at_its_weight():
    """`_float_depth` bisected with the panel-force cache of its first pose, so the panels dry there stayed dry: the Skiff's CoG came out 0.18 m
    deep, where calm water lifts 2.15 times its weight (0.03 m of freeboard). Its geometry puts it at draft - KG."""
    v = veh("wigley")
    z = mission._float_depth(v)
    st = dyn.State(1, len(v.actuators), p=[0, 0, z])
    up = -dyn.Dynamics(v, 1).panel_forces(st, np.eye(3)[None], envm.Waves(0.0, 1.0, 0.0), 0.0)[0][0, 2]
    assert abs(up / (v.mass * mission.G) - 1) < 1e-3, up / (v.mass * mission.G)
    s = geom.SAMPLES["wigley"]
    hs = geom.hydrostatics(s["make"](), s["spec"]["mass"])
    assert abs(z - (hs["draft"] + s["spec"]["cog"][2])) < 0.01, (z, hs["draft"])
