"""What happens when: the nominal run's 1 Hz track (sample 0) turned into a timeline of plain-language events and a set of peaks.
Pure Python, no numpy. Reads only what the track holds: a run made before the telemetry keys existed (`spd`, `pw`, `g`, `thr`, `f`) still gets
its legs, battery, depth, roll, current and wind. Track `z` is metres UP (altitude; a robot under water has a negative z, depth = -z)."""
import math

LEVELS = (0.75, 0.50, 0.25)         # battery fractions announced on the way down; the mission's reserve is added to them
FULL = 0.98                         # throttle at or above this is "full power" (the same threshold the simulator counts as saturated)
FULL_FOR_S = 10.0                   # ...for this long before it is called a limit
MAX_LIMIT_PAIRS = 3
PEAK_KEYS = ("thrust_n", "drag_n", "g", "roll_deg", "speed_mps", "power_w")
# Every failure reason `mission._limits` can set (by its start) and whether it ends the run: a robot that capsizes, runs aground, empties its battery
# or (a quad) hits the water is dead; one that goes below its rated or collapse depth, touches the seafloor or is statically unstable carries on.
# tests/test_final_s.py reads the reasons from `_limits` and fails on one that is not here.
REASONS = (("capsized", True), ("ran aground", True), ("battery empty", True), ("hit the water", True),
           ("went below rated depth", False), ("went below predicted collapse depth", False), ("hit the seafloor", False), ("statically unstable", False))


# The first seconds of a run are the simulation settling from its starting pose (a boat set down on a wave, rotors spinning up),
# not something the robot meets at sea: peaks and the peak events are taken after them. The track rows themselves keep every second.
SETTLE_S = 10.0


def _dist_m(a, b, c, d):
    """Great-circle distance in metres between (lat, lon) = (a, b) and (c, d)."""
    p, q = math.radians(a), math.radians(c)
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(d - b) / 2) ** 2
    return 12742000.0 * math.asin(min(1.0, math.sqrt(h)))


def _dur(s):
    s = int(round(s))
    return f"{s} s" if s < 90 else f"{round(s / 60)} min" if s < 5400 else f"{s // 3600} h {s % 3600 // 60:02d} min"


def _len(m):
    return f"{m / 1000:.1f} km" if m >= 1000 else f"{m:.0f} m"


def _norm(v):
    return math.sqrt(sum(x * x for x in v))


def _series(track):
    """(key, rows -> value) pairs for each peak: the value at every row that has it as (t, value)."""
    def per(f):
        return [(r["t"], f(r)) for r in track if r["t"] >= SETTLE_S and f(r) is not None]
    return dict(
        thrust_n=per(lambda r: _norm(r["f"]["thrust"]) if "f" in r else None),
        drag_n=per(lambda r: _norm(r["f"]["drag"]) if "f" in r else None),
        g=per(lambda r: r.get("g")),
        roll_deg=per(lambda r: abs(r["roll"][0]) if r.get("roll") else None),
        speed_mps=per(lambda r: r.get("spd")),
        power_w=per(lambda r: r.get("pw")),
        current_mps=per(lambda r: _norm(r["current"]) if r.get("current") else None),
        wind_mps=per(lambda r: _norm(r["wind"]) if r.get("wind") else None))


def _peak(s):
    t, v = max(s, key=lambda x: x[1])
    return dict(v=round(v, 3), t=t)


def peaks(track):
    """Largest value of each measured quantity in the nominal run and when it happened. Only the keys the track supports."""
    return {k: _peak(s) for k, s in _series(track).items() if s and k in PEAK_KEYS}


def _at(row):
    return dict(t=row["t"], lat=row["lat"][0], lon=row["lon"][0], z=row["z"][0])


def events(track, legs, kind, battery_wh, reserve, fail="", max_s=None):
    """Timeline of the nominal run: list of dict(t, kind, text, lat, lon, z) sorted by time. `legs` are the mission's leg specs
    (type, to, minutes, target), `battery_wh` the usable capacity, `reserve` the battery fraction the mission must keep."""
    if not track:
        return []
    ev = []

    def add(row, k, text):
        ev.append(dict(_at(row), kind=k, text=text))

    r0, rl = track[0], track[-1]
    home = (r0["lat"][0], r0["lon"][0])
    ords, n = {}, 0                       # waypoint number of each goto leg
    for i, l in enumerate(legs):
        if l["type"] == "goto":
            n += 1
            ords[i] = n

    def left(row):
        return 1 - row["wh"][0] / battery_wh if battery_wh and row.get("wh") else None

    def start_text(i, row):
        l = legs[i]
        if l["type"] == "goto":
            to = home if l.get("to") == "start" else tuple(l["to"][:2])
            where = "back to the start" if l.get("to") == "start" else f"for waypoint {ords[i]}"
            return f"Heads {where}, {_len(_dist_m(row['lat'][0], row['lon'][0], to[0], to[1]))} away"
        if l["type"] == "hold":
            return f"Holds position for {_dur(60 * l['minutes'])}"
        return f"Follows {l.get('target', 'another robot')} for {_dur(60 * l['minutes'])}"

    def end_text(i, row):
        l, b = legs[i], left(row)
        what = {"goto": f"Reaches {'the start' if l.get('to') == 'start' else 'waypoint ' + str(ords.get(i))}", "hold": "Finishes holding",
                "follow": f"Finishes following {l.get('target', 'the other robot')}"}[l["type"]]
        return f"{what} after {_dur(row['t'])}" + (f"; battery {b:.0%} left" if b is not None else "")

    down = -r0["z"][0] if kind == "uuv" else 0.0
    add(r0, "start", f"Starts at {r0['lat'][0]:.5f}, {r0['lon'][0]:.5f}" + (f", {down:.0f} m below the surface" if down > 2.0 else ""))
    cur, finished_at = 0, None
    if legs:
        add(r0, "leg", start_text(0, r0))
    for row in track:                     # from the first row: a leg can end in the first tick, before the first record (a goto "start")
        L = row["leg"][0]
        if L > cur:
            for i in range(cur, min(L, len(legs))):
                add(row, "arrive", end_text(i, row))
            if L < len(legs):
                add(row, "leg", start_text(L, row))
            elif finished_at is None:
                finished_at = row
            cur = L

    if kind == "uuv":
        deep = [(r["z"][0], r) for r in track]
        first = next((r for z, r in deep if -z > 2.0), None)
        if first and first is not r0:
            add(first, "depth", "Dives below 2 m")
        z, r = min(deep, key=lambda x: x[0])
        if -z > 2.0 and r is not r0:      # also for a sub that starts below 2 m; not for one that never goes below where it starts (the start line says that depth)
            add(r, "depth", f"Deepest point: {-z:.1f} m below the surface")

    marks = [(f, f"Battery down to {f:.0%}") for f in LEVELS if f > reserve]
    marks.append((reserve, f"Battery reaches the {reserve:.0%} reserve"))
    for f, text in marks:
        row = next((r for r in track if (left(r) is not None and left(r) <= f)), None)
        if row:
            add(row, "battery", text)

    if any("thr" in r for r in track):
        runs, a = [], None                              # [start row, end row or None] of each stretch at full throttle
        for r in track:
            full = (r.get("thr") or 0) >= FULL         # null: no propeller (a glider)
            if full and a is None:
                a = r
            if not full and a is not None:
                runs.append((a, r)); a = None
        if a is not None:
            runs.append((a, None))
        runs = [(s, e) for s, e in runs if ((e or rl)["t"] - s["t"]) >= FULL_FOR_S]
        for s, e in runs[:MAX_LIMIT_PAIRS]:
            add(s, "limit", "A motor is at full power")
            if e:
                add(e, "limit", "No motor is at full power any more")
        if len(runs) > MAX_LIMIT_PAIRS:
            add(runs[MAX_LIMIT_PAIRS][0], "limit", f"{len(runs) - MAX_LIMIT_PAIRS} more stretches at full power")

    by_t = {r["t"]: r for r in track}
    names = dict(thrust_n=("thrust", "N"), drag_n=("drag", "N"), g=("load", "g"), roll_deg=("roll", "deg"))
    for k, s in _series(track).items():
        if k in names and s:
            v = _peak(s)
            if v["v"] >= 0.05:
                add(by_t[v["t"]], "peak", f"Highest load: {v['v']:.2f} g" if k == "g" else f"Largest {names[k][0]}: {v['v']:.1f} {names[k][1]}")
        if k in ("current_mps", "wind_mps") and s and (kind != "uuv" or k == "current_mps") and (kind != "uav" or k == "wind_mps"):
            v = _peak(s)
            if v["v"] >= 0.05:
                add(by_t[v["t"]], "peak", f"Strongest {k[:-4]} met: {v['v']:.2f} m/s")

    if fail:
        ends = next((e for why, e in REASONS if fail.startswith(why)), None)
        text = f"Stopped: {fail}" if ends else f"Fails here: {fail}. It carries on." if ends is False else f"Fails here: {fail}"
        add(next((r for r in track if r.get("stop")), rl), "fail", text)      # `stop` marks the row it happened; an old track has none: its last row
    if finished_at is not None:
        b = left(finished_at)
        add(finished_at, "end", f"Finished {'its one leg' if len(legs) == 1 else f'all {len(legs)} legs'} after {_dur(finished_at['t'])}" + (f"; battery {b:.0%} left" if b is not None else ""))
    elif not fail:
        i = min(rl["leg"][0], len(legs) - 1)
        add(rl, "end", f"Ran out of time after {_dur(max_s or rl['t'])}, still on leg {i + 1} of {len(legs)} ({start_text(i, rl).split(',')[0].lower()})")
    return [e for _, e in sorted(enumerate(ev), key=lambda x: (x[1]["t"], x[0]))]


AXES = "xyz"
COLUMNS = (["t_s", "lat", "lon", "z_m", "roll_deg", "pitch_deg", "yaw_deg", "speed_mps", "speed_through_fluid_mps", "power_w", "energy_used_wh",
            "battery_left_frac", "g", "throttle"] + [f"{n}_{a}_n" for n in ("thrust", "drag", "surfaces", "fluid", "windforce") for a in AXES] +
           ["wind_n_mps", "wind_e_mps", "current_n_mps", "current_e_mps", "leg"])


def rows(track, battery_wh):
    """The nominal run, one list per track row in COLUMNS order; what an old track lacks is None (an empty cell in the CSV)."""
    out = []
    for r in track:
        s0 = lambda k: r[k][0] if r.get(k) else None
        f = r.get("f") or {}
        forces = [x for n in ("thrust", "drag", "surf", "fluid", "wind") for x in (f.get(n) or [None] * 3)]
        wh = s0("wh")
        out.append([r["t"], s0("lat"), s0("lon"), s0("z"), s0("roll"), s0("pitch"), s0("yaw"), r.get("spd"), r.get("spd_w"), r.get("pw"), wh,
                    None if wh is None or not battery_wh else round(1 - wh / battery_wh, 4), r.get("g"), r.get("thr"), *forces,
                    *(r.get("wind") or [None, None]), *(r.get("current") or [None, None]), s0("leg")])
    return out
