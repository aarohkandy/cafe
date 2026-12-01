"""cafe.story: the timeline and the peaks of a track. Plain asserts; run each test_ function (the cafe image has no pytest)."""
from cafe import story

LEGS = [dict(type="goto", to=[10.0, -95.0 + 0.01]), dict(type="hold", minutes=3)]
WH = 100.0


def row(t, leg=0, wh=0.0, lon=-95.0, z=0.0, thr=None, f=None, g=None, roll=0.0, cur=(0.0, 0.0), wind=(0.0, 0.0)):
    r = dict(t=float(t), lat=[10.0] * 2, lon=[lon] * 2, z=[z] * 2, roll=[roll] * 2, pitch=[0.0] * 2, yaw=[0.0] * 2, wh=[wh] * 2, leg=[leg] * 2,
             wind=list(wind), current=list(cur))
    if thr is not None:
        r.update(thr=thr, f=f or dict(thrust=[3, 4, 0], drag=[-1, 0, 0], fluid=[0, 0, -9], wind=[0, 0, 0]), g=g or 1.0, spd=1.0, spd_w=1.0, pw=50.0)
    return r


def kinds(ev):
    return [e["kind"] for e in ev]


def test_leg_change_gives_arrive_and_next_leg():
    tr = [row(0), row(60, wh=10), row(120, leg=1, wh=20, lon=-94.99), row(300, leg=2, wh=30, lon=-94.99)]
    ev = story.events(tr, LEGS, "usv", WH, 0.15)
    assert [e["t"] for e in ev] == sorted(e["t"] for e in ev)
    assert kinds(ev)[0] == "start"
    texts = {e["kind"]: e["text"] for e in ev if e["t"] == 120}
    assert texts["arrive"] == "Reaches waypoint 1 after 2 min; battery 80% left", texts
    assert texts["leg"] == "Holds position for 3 min", texts
    assert "Heads for waypoint 1, 1.1 km away" in [e["text"] for e in ev]
    end = ev[-1]
    assert end["kind"] == "end" and end["t"] == 300 and end["text"].startswith("Finished all 2 legs after 5 min; battery 70% left"), end


def test_battery_crossings_and_reserve():
    tr = [row(0), row(10, wh=30), row(20, wh=55), row(30, wh=80), row(40, wh=90)]
    ev = [e for e in story.events(tr, LEGS, "usv", WH, 0.15) if e["kind"] == "battery"]
    assert [(e["t"], e["text"]) for e in ev] == [(10, "Battery down to 75%"), (20, "Battery down to 50%"), (30, "Battery down to 25%"),
                                                  (40, "Battery reaches the 15% reserve")], ev


def test_fail_and_out_of_time():
    tr = [row(0), row(50, wh=20)]
    ev = story.events(tr, LEGS, "usv", WH, 0.15, fail="battery empty")
    assert ev[-1]["kind"] == "fail" and ev[-1]["text"] == "Stopped: battery empty" and "end" not in kinds(ev)
    tr[0]["stop"] = "capsized"                      # the row that records it wins over the last row
    assert [e["t"] for e in story.events(tr, LEGS, "usv", WH, 0.15, fail="capsized") if e["kind"] == "fail"] == [0.0]
    del tr[0]["stop"]
    ev = story.events(tr, LEGS, "usv", WH, 0.15, max_s=7200)
    assert ev[-1]["kind"] == "end" and ev[-1]["text"].startswith("Ran out of time after 2 h 00 min, still on leg 1 of 2 (heads for waypoint 1)"), ev[-1]


def test_old_track_without_telemetry():
    tr = [row(0), row(60, roll=-12.0, cur=(0.3, 0.4), wind=(3.0, 4.0)), row(120, leg=2)]
    ev = story.events(tr, LEGS, "usv", WH, 0.15)
    peak = {e["text"] for e in ev if e["kind"] == "peak"}
    assert peak == {"Largest roll: 12.0 deg", "Strongest current met: 0.50 m/s", "Strongest wind met: 5.00 m/s"}, peak
    assert "limit" not in kinds(ev)
    assert set(story.peaks(tr)) == {"roll_deg"} and story.peaks(tr)["roll_deg"] == dict(v=12.0, t=60.0)
    assert story.events([], LEGS, "usv", WH, 0.15) == [] and story.peaks([]) == {}


def test_depth_is_minus_z_for_uuv_only():
    tr = [row(0), row(10, z=-1.0), row(20, z=-5.0), row(30, z=-3.0)]
    ev = story.events(tr, LEGS, "uuv", WH, 0.15)
    assert [(e["t"], e["text"]) for e in ev if e["kind"] == "depth"] == [(20, "Dives below 2 m"), (20, "Deepest point: 5.0 m below the surface")]
    assert "depth" not in kinds(story.events(tr, LEGS, "uav", WH, 0.15))


def test_full_power_stretches_and_peaks():
    tr = [row(t, thr=1.0 if (t < 30 or 100 <= t < 105 or 200 <= t < 220) else 0.5, g=2.5 if t == 10 else 1.0) for t in range(0, 300, 5)]
    ev = story.events(tr, LEGS, "usv", WH, 0.15)
    lim = [(e["t"], e["text"]) for e in ev if e["kind"] == "limit"]
    assert lim == [(0, "Motors at full power: it cannot go faster here"), (30, "Motors ease off full power"),
                   (200, "Motors at full power: it cannot go faster here"), (220, "Motors ease off full power")], lim   # 5 s stretch is not a limit
    p = story.peaks(tr)
    assert p["thrust_n"] == dict(v=5.0, t=10.0) and p["drag_n"]["v"] == 1.0 and p["power_w"]["v"] == 50.0 and p["speed_mps"]["v"] == 1.0
    assert p["g"] == dict(v=2.5, t=10.0)


def test_more_than_three_stretches_are_counted():
    tr = [row(t, thr=1.0 if t % 60 < 30 else 0.5) for t in range(0, 600, 5)]
    lim = [e["text"] for e in story.events(tr, LEGS, "usv", WH, 0.15) if e["kind"] == "limit"]
    assert len(lim) == 7 and lim[-1] == "7 more stretches at full power", lim


def test_peaks_skip_the_launch_settling():
    tr = [dict(t=t, lat=[10.0], lon=[-95.0], z=[0.0], roll=[0.0], leg=[0], wh=[0.0], g=g) for t, g in ((0.0, 2.0), (5.0, 1.9), (10.0, 1.1), (20.0, 1.3))]
    assert story.peaks(tr)["g"] == dict(v=1.3, t=20.0)
