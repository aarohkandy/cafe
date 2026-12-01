"""Final review 2026-12-01, batch S: the story, the telemetry and the mission rules (review/final_2026-12-01/BUILDERS.md, batch S).

Each test fails on mission-story at 8d137f7 and passes with the fix; the hand-back (review/final_2026-12-01/handback_s.md) gives the message each
failed with. A "small World" here is `mission.World` over `FakeEnv`: calm air, slack water, flat sea, no land, no seafloor."""
import ast
import csv
import datetime as dt
import functools
import inspect
import io
import json
import textwrap
import types

import numpy as np
import pytest

from cafe import dyn, env as envm, geom, mission, ocean, shapes, story, vehicle

NS = types.SimpleNamespace


# ---------------------------------------------------------------------------------------------------------- helpers
@functools.lru_cache(maxsize=None)
def veh(name):
    """A sample of `geom.SAMPLES`, or "glider": the shape form's default glider, neutral in sea water (as `receipts` builds it)."""
    if name == "glider":
        m, _, hints = shapes.build("glider", shapes.defaults("glider"))
        return vehicle.build("uuv", m, dict(name="g", mass=geom.RHO_SEA * m.volume, power_w=30, battery_wh=500, hotel_w=0.6, buoyancy_cc=400, **hints))
    s = geom.SAMPLES[name]
    return vehicle.build(s["kind"], s["make"](), s["spec"])


class FakeEnv:
    """Just enough of `env.Env` for `mission.World`: no wind, no current, a flat sea, no land."""
    frozen, has_current = False, True
    sources = dict(current="none (test)", wind="none (test)")

    def __init__(self, t0, hours, *box):
        self.t0 = t0

    def wind_lag_h(self, t):
        return np.zeros(np.shape(t))

    def surface(self, lat, lon, t):
        return dict(land=np.zeros(np.size(lat), bool))

    def at(self, lat, lon, t, z_up):
        n = np.size(lat)
        z2 = np.zeros((n, 2))
        return dict(wind_ne=z2.copy(), current_ne=z2.copy(), u10=np.zeros(n), rho_air=np.full(n, 1.2), rho_water=np.full(n, 1025.0),
                    land=np.zeros(n, bool), wind10_ne=z2.copy(), hs=np.zeros(n), tp=np.full(n, 4.0), wave_to=None, floor=None)


def world(monkeypatch, drones, B=2, hours=1.0):
    monkeypatch.setattr(envm, "Env", FakeEnv)
    return mission.World(dict(t0="2023-03-07T17:00", drones=drones, samples=B, max_hours=hours, seed=1), B)


def run_for(w, seconds):
    while not w.finished and w.t < seconds - mission.TICK / 2:
        w.tick()


def stub(kind="uuv", props=(True, False), cmd=(0.4, 1.0), alive=True, done=False, v=(3.0, 0.0, 4.0), q=(1.0, 0.0, 0.0, 0.0)):
    """A drone as `mission._telemetry` reads it, sample 0 only; each force has its own value."""
    forces = {k: np.array([[1.0, 2.0, 3.0]]) * (i + 1) for i, k in enumerate(("thrust", "surf", "drag", "fluid", "wind"))}
    return NS(stopped=False, fail=np.array([""], object), last=dict(forces=forces, v_r=np.array([[0.0, 3.0, 4.0]]), power=np.array([120.0])),
              last_cmd=np.array([cmd], float), done=np.array([done]), veh=NS(kind=kind), dyn=NS(a_prop=np.array(props, bool)),
              st=NS(alive=np.array([alive]), v=np.array([v], float), q=np.array([q], float), accel_body=np.array([[0.0, 0.0, -1.5 * vehicle.G]])))


def row(t, leg=0, z=0.0, wh=0.0, **tele):
    return dict(t=float(t), lat=[10.0], lon=[-95.0], z=[z], roll=[0.0], pitch=[0.0], yaw=[0.0], wh=[wh], leg=[leg], wind=[0.0, 0.0], current=[0.0, 0.0], **tele)


# ---------------------------------------------------------------------------------------------------------- A-1, B-6: throttle over propellers only
def test_a1_throttle_is_the_largest_propeller_command_not_a_fin_hard_over():
    """Before: thr 1.0 (the elevator at full deflection), with the propeller at 0.4."""
    assert mission._telemetry(stub())["thr"] == 0.4


def test_a1_a_robot_with_no_propeller_has_no_throttle():
    """Before: thr 1.0 for a glider (its pump is always at +-1)."""
    assert mission._telemetry(stub(props=(False, False, False), cmd=(-1.0, 0.3, 0.0)))["thr"] is None


def test_a1_a_glider_in_a_small_world_has_no_throttle_no_full_power_and_no_saturation(monkeypatch):
    """Before: every telemetry row had thr 1.0, the timeline said "Motors at full power" at t = 0, and d.sat grew every step."""
    w = world(monkeypatch, [dict(id="g", vehicle=veh("glider"), start=[10.0, -95.0, 5.0], legs=[dict(type="goto", to=[10.01, -95.0, 60.0])])])
    run_for(w, 30.0)
    d = w.drones[0]
    tele = [r for r in d.track if "f" in r]
    assert len(tele) >= 25 and all(r["thr"] is None for r in tele)
    assert np.all(d.sat == 0.0)
    assert not [e for e in story.events(d.track, d.legs, "uuv", 1000.0, 0.15) if e["kind"] == "limit"]


def test_a1_a_track_with_a_null_throttle_gets_no_limit_lines_and_no_error():
    """Before: `None >= 0.98` was a TypeError."""
    tr = [row(t, thr=None, f=dict(thrust=[0, 0, 0], drag=[0, 0, 0], fluid=[0, 0, 0], wind=[0, 0, 0])) for t in range(0, 60, 5)]
    assert "limit" not in [e["kind"] for e in story.events(tr, [dict(type="hold", minutes=1)], "uuv", 100.0, 0.15)]


def test_a1_the_limit_lines_make_no_claim_of_a_cause():
    tr = [row(t, thr=1.0 if t < 30 else 0.5) for t in range(0, 60, 5)]
    lim = [(e["t"], e["text"]) for e in story.events(tr, [dict(type="hold", minutes=1)], "usv", 100.0, 0.15) if e["kind"] == "limit"]
    assert lim == [(0.0, "A motor is at full power"), (30.0, "No motor is at full power any more")]


# ---------------------------------------------------------------------------------------------------------- A-7: thrust is the propellers
ENV0 = dict(flow_ned=np.zeros((1, 3)), wind_ned=np.zeros((1, 3)), rho_air=1.2, rho_water=1025.0)


@pytest.mark.parametrize("name", ["torpedo", "glider", "wigley", "quad"])
def test_a7_thrust_plus_surfaces_is_the_old_actuator_force(name):
    """`thrust` is the propellers' part of what `actuator_forces` returns and `surf` the rest, to rounding. Before: no `surf` (a KeyError)."""
    v = veh(name)
    d = dyn.Dynamics(v, 1)
    z = dict(uuv=5.0, uav=-30.0, usv=mission._float_depth(v) if v.kind == "usv" else 0.0)[v.kind]
    st = dyn.State(1, len(v.actuators), p=[0.0, 0.0, z])
    st.v[:] = [1.2, 0.3, 0.1]
    st.w[:] = [0.05, -0.04, 0.1]
    orig, got, norms = d.actuator_forces, [], []
    d.actuator_forces = lambda s, v_r: got.append(orig(s, v_r)) or got[-1]
    cmd = np.full((1, len(v.actuators)), 0.6)
    calm = envm.Waves(0.0, 1.0, 0.0) if v.kind == "usv" else None             # a boat floats on its panels; the others take Archimedes
    for _ in range(50):
        f = d.step(st, cmd, ENV0, 0.01, calm)["forces"]
        assert np.allclose(f["thrust"] + f["surf"], got[-1][0], rtol=1e-12, atol=1e-12)
        norms.append((np.linalg.norm(f["thrust"]), np.linalg.norm(f["surf"])))
    props, others = d.a_prop.any(), (~d.a_prop).any()
    assert (max(n for n, _ in norms) > 0.01) == props and (max(n for _, n in norms) > 1e-6) == others, norms
    if not others:
        assert all(n == 0.0 for _, n in norms)


# ---------------------------------------------------------------------------------------------------------- A-2: "Stopped" only when it stopped
def _limits_reasons():
    """The fixed start of every reason `mission._limits` passes to `first(mask, why)`."""
    out = []
    for n in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(mission._limits)))):
        if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "first":
            a = n.args[1]
            out.append(a.value if isinstance(a, ast.Constant) else a.values[0].value)
    return out


def test_a2_every_reason_limits_can_set_is_classified_once_and_no_class_is_stale():
    reasons = _limits_reasons()
    assert len(reasons) == 8, reasons
    for why in reasons:
        assert sum(why.startswith(p) for p, _ in story.REASONS) == 1, why
    for p, _ in story.REASONS:
        assert any(why.startswith(p) for why in reasons), p


@pytest.mark.parametrize("fail,text", [
    ("went below rated depth (200 m = collapse / 1.5)", "Fails here: went below rated depth (200 m = collapse / 1.5). It carries on."),
    ("statically unstable (GM <= 0: centre of gravity too high)", "Fails here: statically unstable (GM <= 0: centre of gravity too high). It carries on."),
    ("hit the seafloor (about 120 m deep here)", "Fails here: hit the seafloor (about 120 m deep here). It carries on."),
    ("capsized", "Stopped: capsized"), ("battery empty", "Stopped: battery empty"), ("hit the water", "Stopped: hit the water")])
def test_a2_the_fail_line_says_stopped_only_for_a_reason_that_ends_the_run(fail, text):
    """Before: "Stopped: went below rated depth ..." for a sub that drove on and finished its leg."""
    tr = [row(0), row(100, stop=fail), row(500, leg=1)]
    ev = story.events(tr, [dict(type="goto", to=[10.0, -95.0])], "uuv", 100.0, 0.15, fail=fail)
    assert [(e["t"], e["text"]) for e in ev if e["kind"] == "fail"] == [(100.0, text)]


# ---------------------------------------------------------------------------------------------------------- A-3, A-4: speed and a dead robot
def test_a3_speed_over_the_ground_is_horizontal_in_the_world_frame():
    """Before: 5.0, the norm of the body velocity with its vertical part."""
    assert mission._telemetry(stub())["spd"] == 3.0
    rolled = stub(v=(0.0, 0.0, 2.0), q=tuple(dyn.euler_to_quat(np.pi / 2, 0.0, 0.0)))        # body down is world west when rolled 90 degrees
    assert mission._telemetry(rolled)["spd"] == 2.0
    assert mission._telemetry(stub())["spd_w"] == 5.0


def test_a4_a_dead_boat_drifts_and_shows_it_with_no_power_and_no_throttle():
    """Before: spd 0, spd_w 0, every force [0, 0, 0] and g None while the boat drifts."""
    t = mission._telemetry(stub(kind="usv", alive=False))
    assert t["spd"] == 3.0 and t["spd_w"] == 5.0 and t["g"] == 1.5 and t["pw"] == 0.0 and t["thr"] == 0.0
    assert t["f"] == dict(thrust=[1.0, 2.0, 3.0], surf=[2.0, 4.0, 6.0], drag=[3.0, 6.0, 9.0], fluid=[4.0, 8.0, 12.0], wind=[5.0, 10.0, 15.0])
    assert mission._telemetry(stub(kind="uuv", alive=False, props=(False, False)))["thr"] is None


HELD = [dict(kind="uav", alive=False), dict(kind="usv", done=True), dict(kind="uav", done=True)]


@pytest.mark.parametrize("held", HELD, ids=["dead quad", "parked boat", "parked quad"])
def test_a4_a_parked_robot_and_a_dead_quad_are_held(held):
    t = mission._telemetry(stub(**held))
    assert (t["spd"], t["spd_w"], t["pw"], t["g"], t["thr"]) == (0.0, 0.0, 0.0, None, 0.0)
    assert t["f"] == {k: [0.0, 0.0, 0.0] for k in ("thrust", "surf", "drag", "fluid", "wind")}


def test_a4_a_running_robot_reports_power_and_every_force():
    t = mission._telemetry(stub())
    assert t["pw"] == 120.0 and t["g"] == 1.5 and t["f"]["surf"] == [2.0, 4.0, 6.0]


# ---------------------------------------------------------------------------------------------------------- A-6, A-13: the timeline
def test_a6_a_sub_that_starts_below_2_m_gets_its_deepest_point():
    """Before: no depth line at all."""
    tr = [row(0, z=-20.0), row(10, z=-90.0), row(20, z=-170.0), row(30, z=-100.0)]
    dep = [(e["t"], e["text"]) for e in story.events(tr, [dict(type="hold", minutes=1)], "uuv", 100.0, 0.15) if e["kind"] == "depth"]
    assert dep == [(20.0, "Deepest point: 170.0 m below the surface")]


def test_a6_a_sub_that_never_goes_below_its_start_gets_no_deepest_point():
    """The lead's follow-up to A-6: a sub that holds at its 20 m start read "Deepest point: 20.0 m" at t = 0, beside a start line that says the same depth."""
    tr = [row(0, z=-20.0), row(10, z=-20.0), row(20, z=-12.0)]
    ev = story.events(tr, [dict(type="hold", minutes=1)], "uuv", 100.0, 0.15)
    assert [e for e in ev if e["kind"] == "depth"] == [] and "20 m below the surface" in ev[0]["text"]


def test_a6_a_sub_that_stays_shallow_gets_no_depth_line():
    tr = [row(0, z=-0.5), row(10, z=-1.5)]
    assert "depth" not in [e["kind"] for e in story.events(tr, [dict(type="hold", minutes=1)], "uuv", 100.0, 0.15)]


def test_a13_a_leg_finished_before_the_first_record_gets_its_arrive_line_at_the_first_row():
    """Before: no "Reaches the start" line, the timeline went from the start straight to the hold."""
    tr = [row(1, leg=1), row(181, leg=2)]
    ev = story.events(tr, [dict(type="goto", to="start"), dict(type="hold", minutes=3)], "usv", 100.0, 0.15)
    assert [(e["t"], e["kind"], e["text"]) for e in ev if e["t"] == 1.0] == [
        (1.0, "start", "Starts at 10.00000, -95.00000"), (1.0, "leg", "Heads back to the start, 0 m away"),
        (1.0, "arrive", "Reaches the start after 1 s; battery 100% left"), (1.0, "leg", "Holds position for 3 min")]


# ---------------------------------------------------------------------------------------------------------- A-10: rows against COLUMNS
def test_a10_rows_put_every_value_under_its_own_column():
    """A distinct value per column. Before: no `surfaces_*` columns (the list was 31 long)."""
    r = dict(t=1.0, lat=[2.0], lon=[3.0], z=[4.0], roll=[5.0], pitch=[6.0], yaw=[7.0], spd=8.0, spd_w=9.0, pw=10.0, wh=[25.0], g=12.0, thr=13.0,
             f=dict(thrust=[14.0, 15.0, 16.0], drag=[17.0, 18.0, 19.0], surf=[20.0, 21.0, 22.0], fluid=[23.0, 24.0, 26.0], wind=[27.0, 28.0, 29.0]),
             wind=[30.0, 31.0], current=[32.0, 33.0], leg=[34])
    got = dict(zip(story.COLUMNS, story.rows([r], 100.0)[0], strict=True))
    want = dict(t_s=1.0, lat=2.0, lon=3.0, z_m=4.0, roll_deg=5.0, pitch_deg=6.0, yaw_deg=7.0, speed_mps=8.0, speed_through_fluid_mps=9.0, power_w=10.0,
                energy_used_wh=25.0, battery_left_frac=0.75, g=12.0, throttle=13.0, thrust_x_n=14.0, thrust_y_n=15.0, thrust_z_n=16.0, drag_x_n=17.0,
                drag_y_n=18.0, drag_z_n=19.0, surfaces_x_n=20.0, surfaces_y_n=21.0, surfaces_z_n=22.0, fluid_x_n=23.0, fluid_y_n=24.0, fluid_z_n=26.0,
                windforce_x_n=27.0, windforce_y_n=28.0, windforce_z_n=29.0, wind_n_mps=30.0, wind_e_mps=31.0, current_n_mps=32.0, current_e_mps=33.0, leg=34)
    assert list(got) == list(want) and got == want


def test_a10_an_old_row_has_empty_surfaces():
    r = row(0, f=dict(thrust=[1, 2, 3], drag=[4, 5, 6], fluid=[7, 8, 9], wind=[0, 0, 0]))
    got = dict(zip(story.COLUMNS, story.rows([r], 100.0)[0], strict=True))
    assert [got[f"surfaces_{a}_n"] for a in "xyz"] == [None] * 3 and got["fluid_z_n"] == 9 and got["throttle"] is None


# ---------------------------------------------------------------------------------------------------------- A-11, E-2: the result says what the robot was
def _old_world_result(tmp_path, monkeypatch, r):
    from cafe import app
    monkeypatch.setattr(app, "DESIGNS", tmp_path / "designs")
    monkeypatch.setattr(app, "MISSIONS", tmp_path / "missions")
    m = dict(drones=[dict(id="sub", design="gone", legs=[dict(type="hold", minutes=1)])], reserve=0.15, max_hours=1)
    d = tmp_path / "missions" / "m1"
    d.mkdir(parents=True)
    (d / "mission.json").write_text(json.dumps(m))
    (d / "result.json").write_text(json.dumps(dict(drones=dict(sub=r))))
    return app


def test_a11_a_run_whose_design_was_deleted_keeps_its_kind_and_battery(tmp_path, monkeypatch):
    """Before: the deleted design's spec.json was the only source, so kind was "" (no start depth) and the battery None (no battery lines, empty CSV column)."""
    track = [row(0, z=-20.0, wh=0.0), row(30, z=-25.0, wh=30.0), row(60, leg=1, z=-25.0, wh=60.0)]
    app = _old_world_result(tmp_path, monkeypatch, dict(track=track, kind="uuv", battery_wh=100.0, nominal_reason=""))
    ev = app.get_mission("m1")["result"]["drones"]["sub"]["events"]
    assert ev[0]["text"] == "Starts at 10.00000, -95.00000, 20 m below the surface"
    assert [e["text"] for e in ev if e["kind"] == "battery"] == ["Battery down to 75%", "Battery down to 50%"]
    rows = list(csv.DictReader(io.StringIO(app.drone_csv("m1", "sub").body.decode())))
    assert [r["battery_left_frac"] for r in rows] == ["1.0", "0.7", "0.4"]


def test_a11_an_older_run_still_reads_the_design(tmp_path, monkeypatch):
    app = _old_world_result(tmp_path, monkeypatch, dict(track=[row(0, wh=0.0), row(30, wh=50.0)], nominal_reason=""))
    (tmp_path / "designs" / "gone").mkdir(parents=True)
    (tmp_path / "designs" / "gone" / "spec.json").write_text(json.dumps(dict(kind="usv", battery_wh=200.0)))
    rows = list(csv.DictReader(io.StringIO(app.drone_csv("m1", "sub").body.decode())))
    assert [r["battery_left_frac"] for r in rows] == ["1.0", "0.75"]


def test_a11_summary_stores_the_kind_and_the_nominal_capacity(monkeypatch):
    """Before: neither key was in the result."""
    w = world(monkeypatch, [dict(id="q", vehicle=veh("quad"), start=[10.0, -95.0, 30.0], legs=[dict(type="hold", minutes=0.05)])])
    run_for(w, 5.0)
    r = w.result()["drones"]["q"]
    assert r["kind"] == "uav" and r["battery_wh"] == veh("quad").battery_wh


# ---------------------------------------------------------------------------------------------------------- B-1: a hold after a follow
def test_b1_a_hold_after_a_follow_holds_where_the_follow_ended():
    """Before: hold_at stayed at the start ([0, 0, -30] here), so the robot flew back there and every run failed its hold."""
    p = np.array([[400.0, -250.0, -30.0]])
    d = NS(st=NS(t=600.0, alive=np.array([True]), p=p.copy()), leg=np.array([0]), leg_t0=np.array([0.0]), hold_at=np.array([[0.0, 0.0, -30.0]]),
           legs=[dict(type="follow", target="lead", minutes=10, tol_m=5.0), dict(type="hold", minutes=5, tol_m=5.0)], arrive=np.full((2, 1), np.nan),
           err=[[], []], dt=0.0025, veh=NS(kind="uav"), glider=False, ap=NS(v_cruise=np.array([5.0]), v_max=10.0), loiter_r=0.0)
    by_id = {"lead": NS(st=NS(p=np.array([[400.0, -250.0, 0.0]])))}
    mission._advance_legs(d, np.array([0.0]), 1, by_id)
    assert d.leg[0] == 1 and np.array_equal(d.hold_at, p)
    tgt, _, _ = mission._targets(d, by_id, 1)
    assert np.array_equal(tgt, p)


# ---------------------------------------------------------------------------------------------------------- B-3: a hold of 30 s or less
def test_b3_a_hold_of_30_s_or_less_is_not_judged(monkeypatch):
    """Before: no error point in 24 s (the first 30 s are settling), so every run failed "hold error over 3 m" and the verdict was NO-GO."""
    w = world(monkeypatch, [dict(id="q", vehicle=veh("quad"), start=[10.0, -95.0, 30.0], legs=[dict(type="hold", minutes=0.4)])], B=3)
    run_for(w, 60.0)
    r = w.result()["drones"]["q"]
    assert w.drones[0].done.all() and r["nominal_ok"] and r["legs"][0]["err95_m_p50"] is None
    assert not [x for x in r["reasons"] if "hold error" in x["reason"]], r["reasons"]


# ---------------------------------------------------------------------------------------------------------- B-7: gusts are timed by the airspeed
def test_b7_the_gust_process_is_given_the_quads_airspeed(monkeypatch):
    """In still air the airspeed is the quad's own speed. Before: the wind speed (0) was passed, so the nominal run's airspeed read 0 all flight."""
    seen, step = [], envm.Gusts.step

    def spy(self, dt_s, alt_m, w20, airspeed):
        d = w.drones[0]
        own = np.linalg.norm(dyn.bmv(dyn.quat_to_R(d.st.q), d.st.v) - np.column_stack([d.env["wind_ne"], np.zeros(len(airspeed))]), axis=1)
        seen.append((np.array(airspeed, float), own))
        return step(self, dt_s, alt_m, w20, airspeed)
    monkeypatch.setattr(envm.Gusts, "step", spy)
    w = world(monkeypatch, [dict(id="q", vehicle=veh("quad"), start=[10.0, -95.0, 30.0], legs=[dict(type="goto", to=[10.003, -95.0, 30.0])])])
    run_for(w, 15.0)
    assert max(a[0] for a, _ in seen) > 3.0
    assert all(np.allclose(a, own) for a, own in seen)


# ---------------------------------------------------------------------------------------------------------- B-8: the seafloor
def test_b8_the_seafloor_is_the_last_wet_level(monkeypatch):
    """Columns: wet down to 10 m (first dry level 20 m), wet everywhere, dry everywhere (land). Before: 20 m for the first."""
    u = np.zeros((2, 4, 1, 3))
    u[:, 2:, 0, 0] = np.nan
    u[:, :, 0, 2] = np.nan
    u[0, 1, 0, 0] = np.nan                                   # wet at one time only is still wet
    monkeypatch.setattr(ocean, "_hycom", lambda *a, **k: dict(t_s=np.array([0.0, 3600.0]), depth=np.array([0.0, 10.0, 20.0, 30.0]), lat=np.array([10.0]),
                                                             lon=np.array([265.0, 265.1, 265.2]), u=u, v=u.copy()))
    fl = ocean.currents(dt.datetime(2023, 3, 7), 1.0, (9.9, 10.1), (-95.0, -94.8))["floor"]
    assert fl[0, 0] == 10.0 and np.isnan(fl[0, 1]) and fl[0, 2] == 0.0, fl


def test_b7_the_firmware_bridge_gives_the_gust_process_the_airspeed_too():
    """The same mistake in `cafe/emulator.py` (batch S's sibling, made by the lead): `Sim.step` handed `Gusts.step` the wind speed. A text pin: a `Sim` needs
    the weather files."""
    from cafe import emulator
    src = inspect.getsource(emulator.Sim.step)
    assert "np.array([sp]))" not in src and "0.95, air)" in src and "dyn.bmv(dyn.quat_to_R(st.q), st.v) - w" in src
