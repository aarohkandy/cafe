"""Sensor models: what a robot's sensors report, in place of the true state.

Every reading is the truth of a moment ago (lag), times a scale error and plus a bias (both drawn once per run), plus a slow wander, plus noise per
sample; it is sampled at the sensor's rate and only while the sensor can work. `Suite` turns one drone's true state (B Monte Carlo samples) into the
navigation estimate its autopilot flies on and the readings a live session returns; `Hop` is what two drones learn of each other (a measured range and
each end's reported position). The truth stays in `dyn.State`, and every verdict is scored on it.

The numbers, each from the sheet named or marked as an assumption (quotes and links: DECISIONS.md):
  gps       2.5 m CEP (24 h static), 0.05 m/s, 5 Hz: u-blox NEO-M8N data sheet. 0.12 s lag: ArduPilot's u-blox driver. The 600 s the error takes
            to wander and the 60 s to a fix after surfacing are assumptions.
  compass   2.0 deg RMS: VectorNav VN-100 product brief (a calibrated magnetic heading); the magnetometers on autopilot GPS modules publish none.
  depth     +-50 mbar to 6 bar, +-100 to 20 bar, +-200 to 30 bar, and 0.2 mbar RMS: TE MS5837-30BA data sheet.
  baro      0.012 mbar RMS, which the sheet gives as 10 cm: TE MS5611-01BA03 data sheet. Sampled at 50 Hz: an assumption.
  dvl       1.01 % of speed, bottom lock from 0.05 to 50 m above the seafloor, 4 Hz: Water Linked DVL A50 data sheet.
  dr        0.03 m/s: the bias of the Slocum's dead-reckoned horizontal speed (Merckelbach, Smeed and Griffiths 2010); assumed for propeller subs.
  acoustic  0.1 m (Blueprint SeaTrac X150 data sheet) and a sound speed good to 0.5 m/s (Sea-Bird application note 6) of a nominal 1500 m/s
            (assumed). No packet is lost unless `loss` is set: no measured open-ocean figure was found.
  radio     each end sends its own position once a second: an assumption.
Dead reckoning corrected by the current measured at the last surfacing is the Slocum's own method (G2 operators manual: "set and drift").

ponytail: no filter. The estimate is the last position fix carried forward by the measured velocity; roll, pitch, body rates and vertical speed are
read true (IMU noise is in the firmware emulator only), and the errors of two GPS receivers are drawn independently, though real ones near each other
share part of theirs. An estimator with a model of each error replaces this when one is needed.
"""
import collections
import types

import numpy as np

from cafe.dyn import bmtv, bmv, quat_mul, quat_to_euler, quat_to_R
from cafe.pm.jsonio import finite_real

C_SOUND = 1500.0                                   # m/s, nominal (assumed; no sound-speed profile is carried here)
SURFACE_M = 0.5                                    # a sub's antennas are out of the water when its centre is shallower than this (assumed)
DAC_MIN_S = 600.0                                  # a current is only estimated from a submerged stretch this long: GPS error over 600 s is under 0.01 m/s
FOLLOW_AHEAD_S = 5.0                               # a follower carries its leader's last report forward by the reported velocity for at most this (a choice)
CEP_TO_SIGMA = 1.0 / np.sqrt(2.0 * np.log(2.0))    # circular normal error: CEP = sigma sqrt(2 ln 2), so sigma = CEP / 1.1774
DEPTH_BANDS = ((50.0, 0.5), (190.0, 1.0), (np.inf, 2.0))   # MS5837-30BA: (to this depth in m, +- m of sea water), from 50 / 100 / 200 mbar
DEPTH_NOISE_M = 0.002                              # MS5837-30BA: 0.2 mbar RMS
BARO_HZ = 50.0

DEFAULTS = {
    "gps": dict(cep_m=2.5, vel_ms=0.05, hz=5.0, lag_s=0.12, wander_s=600.0, fix_s=60.0),
    "compass": dict(deg=2.0),
    "depth": dict(m=None),                         # None: the data sheet's bands by depth; a number: that +- at every depth
    "baro": dict(m=0.10),
    "dvl": dict(pct=1.01, min_m=0.05, max_m=50.0, hz=4.0),
    "dr": dict(speed_ms=0.03),
    "acoustic": dict(m=0.1, c_ms=0.5, loss=0.0),
    "radio": dict(hz=1.0),
}
FITS = {"uav": ("gps", "compass", "baro", "radio"),
        "usv": ("gps", "compass", "acoustic", "radio"),
        "uuv": ("gps", "compass", "depth", "dvl", "dr", "acoustic", "radio")}
OPTIONAL = ("dvl",)                                # not fitted unless the design asks for it
REMOVABLE = ("gps", "dvl", "acoustic", "radio")    # the rest the autopilot cannot do without
POSITIVE = ("hz", "wander_s", "max_m")
WORD = dict(uav="quadcopter", usv="boat", uuv="sub")


def clean(s, kind=None):
    """The trust boundary for a design's `sensors`: known sensors (of this kind of robot, when `kind` is given) and known fields only, every number
    finite and 0 or above (a rate, a wander time and a DVL's far range above 0; a packet loss below 1). -> the overrides as given: sensor -> False (not
    fitted) or {field: number}. Anything else is a ValueError that names the field."""
    if s is None or s == "":
        return {}
    if not isinstance(s, dict):
        raise ValueError('sensors must be an object such as {"dvl": {}, "gps": {"cep_m": 1.5}}')
    out = {}
    for name, v in s.items():
        if name not in DEFAULTS:
            raise ValueError(f"unknown sensor {name!r}: the sensors are {', '.join(DEFAULTS)}")
        if kind is not None and name not in FITS[kind]:
            raise ValueError(f"a {WORD[kind]} has no {name}: its sensors are {', '.join(FITS[kind])}")
        if v is None:
            continue
        if v is False:
            if name not in REMOVABLE:
                raise ValueError(f"sensors.{name} can't be switched off: the autopilot needs it")
            out[name] = False
            continue
        if v is True:
            v = {}
        if not isinstance(v, dict):
            raise ValueError(f"sensors.{name} must be false, true or an object of numbers")
        o = {}
        for k, x in v.items():
            if k not in DEFAULTS[name]:
                raise ValueError(f"unknown field sensors.{name}.{k}: its fields are {', '.join(DEFAULTS[name])}")
            if x is None:
                continue
            if not finite_real(x) or x < 0 or (x == 0 and k in POSITIVE) or (k == "loss" and x >= 1):
                span = "above 0" if k in POSITIVE else "from 0 to below 1" if k == "loss" else "0 or above"
                raise ValueError(f"sensors.{name}.{k} must be a finite number, {span}")
            o[k] = float(x)
        out[name] = o
    d = out.get("dvl")
    if d:
        d = dict(DEFAULTS["dvl"], **d)
        if d["min_m"] >= d["max_m"]:
            raise ValueError("sensors.dvl.min_m must be below sensors.dvl.max_m")
    return out


def resolve(kind, s=None):
    """The sensors a robot carries: the defaults of its kind with the design's overrides. A sensor that is not fitted is absent."""
    s, out = s or {}, {}
    for name in FITS[kind]:
        v = s.get(name, False if name in OPTIONAL else {})
        if v is not False:
            out[name] = dict(DEFAULTS[name], **v)
    return out


class Suite:
    """One drone's sensors and the navigation estimate built from them, for the B samples of `st`. After `update`:
        bel    the state the autopilot flies on: `p` (N, E, D), `q` (the heading carries the compass error), `v` (body), the rest read true
        flow   the current or wind the robot takes itself to be in (N, E, D)
        fix_t  when each sample last had a position fix
    The generator is the suite's own, so switching the sensors on changes no other draw of a run."""

    def __init__(self, veh, st, rng):
        self.kind, self.B, self.rng = veh.kind, st.p.shape[0], rng
        self.s = s = getattr(veh, "sensors", None) or resolve(veh.kind)
        B = self.B
        self.on = np.ones(B)
        if B > 1:
            self.on[0] = 0.0                      # sample 0 of a Monte Carlo batch is the nominal run: the sensors' limits, none of their random error
        self.sig_gps = s["gps"]["cep_m"] * CEP_TO_SIGMA if "gps" in s else 0.0
        self.wander = self._z(2) * self.sig_gps    # the GPS error (Gauss-Markov), started at its stationary spread
        self.eps_v = np.zeros((B, 2))
        self.yaw_bias = np.radians(s["compass"]["deg"]) * self._z()
        self.depth_u = rng.uniform(-1.0, 1.0, B) * self.on
        self.dvl_scale = self._z() * (s["dvl"]["pct"] / 100.0 if "dvl" in s else 0.0)
        self.stw_bias = self._z() * (s["dr"]["speed_ms"] if "dr" in s else 0.0)
        self.baro, self.next_baro, self.next_gps, self.next_dvl = np.zeros(B), st.t, st.t, st.t
        self.c_hat = np.zeros((B, 2))             # the current the robot corrects its dead reckoning with (set at a surfacing)
        self.p = st.p.copy()
        self.p[:, :2] += self.wander               # launched on a GPS fix (a sub that starts below the surface took it on deck): an assumption
        self.fix, self.gps_t, self.fix_t = self.p[:, :2].copy(), np.full(B, st.t), np.full(B, st.t)
        self.disp, self.prev = np.zeros((B, 2)), st.p[:, :2].copy()
        self.buf = collections.deque()
        self.up_since = np.full(B, np.nan)
        self.had_lock = np.zeros(B, bool)
        self.dvl_v, self.dvl_t = np.full((B, 2), np.nan), st.t
        self.update(st, np.zeros((B, 3)), 0.0)

    def _z(self, *shape):
        return self.rng.normal(0.0, 1.0, (self.B,) + shape) * self.on.reshape((self.B,) + (1,) * len(shape))

    def _gps_up(self, st, eta):
        """(antenna out of the water, a fix is to be had): a sub needs its antenna out for `fix_s` first. `eta` is the wave elevation above it."""
        g = self.s.get("gps")
        if self.kind != "uuv":
            return np.ones(self.B, bool), np.full(self.B, bool(g))
        up = st.p[:, 2] + eta <= SURFACE_M
        self.up_since = np.where(up, np.where(np.isnan(self.up_since), st.t, self.up_since), np.nan)
        return up, up & (st.t - np.nan_to_num(self.up_since, nan=st.t) >= g["fix_s"]) if g else np.zeros(self.B, bool)

    def update(self, st, flow, dt, floor=None, eta=0.0):
        """Advance the sensors and the estimate over one physics step of length `dt`, from the true state after it and the true flow (N, E, D) around
        the drone. `floor` is the seafloor depth under each sample (None: unknown, so no DVL lock); `eta` the wave elevation above it."""
        s, B, t = self.s, self.B, st.t
        cb, sb = np.cos(self.yaw_bias), np.sin(self.yaw_bias)
        rot = lambda v: np.column_stack([cb * v[:, 0] - sb * v[:, 1], sb * v[:, 0] + cb * v[:, 1]])     # a horizontal vector as the biased compass turns it
        qh = quat_mul(np.column_stack([np.cos(self.yaw_bias / 2), np.zeros(B), np.zeros(B), np.sin(self.yaw_bias / 2)]), st.q)
        yaw = quat_to_euler(qh)[:, 2]
        head = np.column_stack([np.cos(yaw), np.sin(yaw)])
        self.up, gps_ok = self._gps_up(st, eta)
        d = s.get("dvl")
        lock = np.zeros(B, bool)
        if d and floor is not None:
            alt = np.asarray(floor, float) - st.p[:, 2]
            lock = (alt >= d["min_m"]) & (alt <= d["max_m"]) & ~gps_ok
        self.had_lock |= lock

        def water(v_true):         # horizontal velocity through the water as compass and speed estimate give it
            return rot(v_true - flow[:, :2]) + self.stw_bias[:, None] * head

        def ground(v_true):        # horizontal ground velocity as the robot knows it, from the true one (N, E)
            return np.where(gps_ok[:, None], v_true + self.eps_v,
                            np.where(lock[:, None], rot(v_true) * (1.0 + self.dvl_scale)[:, None], water(v_true) + self.c_hat))

        if dt > 0:                 # from the true displacement of the step, so that with every error at zero the estimate is the truth exactly
            step = ground((st.p[:, :2] - self.prev) / dt) * dt
            self.p[:, :2] += step
            self.disp += step
        self.prev = st.p[:, :2].copy()

        g = s.get("gps")
        if g:
            self.buf.append((t, st.p[:, :2].copy(), self.disp.copy()))
            while len(self.buf) > 1 and self.buf[1][0] <= t - g["lag_s"] + 1e-9:
                self.buf.popleft()
            if t >= self.next_gps - 1e-9:
                self.next_gps = t + 1.0 / g["hz"]
                a = np.exp(-1.0 / (g["hz"] * g["wander_s"]))
                self.wander = a * self.wander + np.sqrt(1.0 - a * a) * self.sig_gps * self._z(2)
                self.eps_v = g["vel_ms"] * self._z(2)
                tf, pf, df = self.buf[0]            # the fix is of where the antenna was `lag_s` ago
                fix = pf + self.wander
                now = fix + self.disp - df          # carried forward by what was dead-reckoned since
                dac = gps_ok & ~self.had_lock & (t - self.fix_t >= DAC_MIN_S)
                if dac.any():                       # surfaced after a long stretch of dead reckoning: the miss is the current it could not feel
                    self.c_hat[dac] += (now - self.p[:, :2])[dac] / (t - self.fix_t)[dac, None]
                self.p[gps_ok, :2] = now[gps_ok]
                self.fix[gps_ok], self.gps_t[gps_ok], self.fix_t[gps_ok] = fix[gps_ok], tf, t
                self.had_lock[gps_ok] = False

        z = st.p[:, 2]
        if self.kind == "uuv":
            m = s["depth"]["m"]
            band = np.select([z <= b for b, _ in DEPTH_BANDS], [x for _, x in DEPTH_BANDS]) if m is None else m
            self.p[:, 2] = z + self.depth_u * band + DEPTH_NOISE_M * self._z()
        elif self.kind == "uav":
            if t >= self.next_baro - 1e-9:
                self.next_baro, self.baro = t + 1.0 / BARO_HZ, s["baro"]["m"] * self._z()
            self.p[:, 2] = z + self.baro
        else:
            self.p[:, 2] = z

        v_ned = bmv(quat_to_R(st.q), st.v)
        vh = ground(v_ned[:, :2])
        fh = np.where(gps_ok[:, None], flow[:, :2] + self.eps_v, np.where(lock[:, None], vh - water(v_ned[:, :2]), self.c_hat))
        self.flow = np.column_stack([fh, flow[:, 2]])
        if d and t >= self.next_dvl - 1e-9:
            self.next_dvl, self.dvl_t = t + 1.0 / d["hz"], t
            self.dvl_v = np.where(lock[:, None], rot(v_ned[:, :2]) * (1.0 + self.dvl_scale)[:, None], np.nan)
        self.gps_ok, self.lock, self.yaw, self.vh, self.vz = gps_ok, lock, yaw, vh, v_ned[:, 2]
        self.bel = types.SimpleNamespace(p=self.p, q=qh, v=bmtv(quat_to_R(qh), np.column_stack([vh, v_ned[:, 2]])), w=st.w, u=st.u,
                                         energy_wh=st.energy_wh, t=t, accel_body=st.accel_body, alive=st.alive)

    def report(self, frame, b=0):
        """What the robot of sample `b` knows, for a live session: its navigation estimate, and each sensor's latest reading with the time `t` it
        was valid at (a reading keeps its `t` until the sensor samples again; None while the sensor has nothing to give)."""
        s, t = self.s, float(self.bel.t)
        ll = lambda p: tuple(float(x[0]) for x in frame.to_ll(p[b:b + 1, 0], p[b:b + 1, 1]))
        lat, lon = ll(self.p)
        z = float(self.p[b, 2] if self.kind == "uuv" else -self.p[b, 2])
        out = dict(lat=lat, lon=lon, z=z, heading_deg=float(np.degrees(self.yaw[b]) % 360), ground_speed=float(np.hypot(*self.vh[b])),
                   vertical_speed=float(-self.vz[b]), position_source="gps" if self.gps_ok[b] else "dvl" if self.lock[b] else "dead reckoning",
                   fix_age_s=round(t - float(self.fix_t[b]), 2))
        sens = dict(compass=dict(heading_deg=out["heading_deg"], t=round(t, 2)))
        if "gps" in s:
            sens["gps"] = dict(zip(("lat", "lon"), ll(self.fix), strict=True), t=round(float(self.gps_t[b]), 2)) if self.gps_ok[b] else None
        if self.kind != "usv":
            sens["depth" if self.kind == "uuv" else "baro"] = dict(z=z, t=round(t, 2))
        if "dvl" in s:
            got = self.lock[b] and not np.isnan(self.dvl_v[b, 0])        # locked now, and locked at its last ping
            sens["dvl"] = dict(vn=float(self.dvl_v[b, 0]), ve=float(self.dvl_v[b, 1]), t=round(float(self.dvl_t), 2)) if got else None
        return dict(out, sensors=sens)


class Hop:
    """What two drones learn of each other, stepped once a second: a measured range, and each end's own position and velocity as the other end last
    received them. Under water (either antenna wet) it is an acoustic exchange, if both carry a modem: the range is the slant range at the ping, with
    the sound-speed error of the pair and the modem's noise, it lands after the two-way travel time, and pings are at least a second apart. Above water
    it is the radio: each end's own estimate, with no error added and no delay. Nothing passes beyond `max_m` (the range requirement of the pair)."""

    def __init__(self, a, b, rng, max_m=np.inf, horizontal=False):
        self.a, self.b, self.rng, self.max_m, self.horizontal = a, b, rng, float(max_m), horizontal
        B = self.B = a.st.p.shape[0]
        sa, sb = a.sense.s, b.sense.s
        self.ac, self.rf = "acoustic" in sa and "acoustic" in sb, "radio" in sa and "radio" in sb
        self.on = np.ones(B)
        if B > 1:
            self.on[0] = 0.0
        worst = lambda k: max(sa["acoustic"][k], sb["acoustic"][k]) if self.ac else 0.0
        self.noise_m, self.loss = worst("m"), worst("loss")
        self.scale = rng.normal(0.0, 1.0, B) * self.on * worst("c_ms") / C_SOUND
        self.rf_dt = 1.0 / min(sa["radio"]["hz"], sb["radio"]["hz"]) if self.rf else np.inf
        self.range, self.range_t, self.via = np.full(B, np.nan), np.full(B, np.nan), np.full(B, "", dtype=object)
        self.rep = {x.id: dict(p=x.sense.p.copy(), v=np.zeros((B, 3)), t=np.full(B, x.st.t)) for x in (a, b)}     # briefed at launch
        self.cargo = {x.id: (np.zeros((B, 3)), np.zeros((B, 3))) for x in (a, b)}
        self.pending, self.lost = np.zeros(B, bool), np.zeros(B, bool)
        self.t0, self.t1, self.r0, self.next_ac, self.next_rf = np.zeros(B), np.zeros(B), np.zeros(B), np.zeros(B), 0.0

    @staticmethod
    def _own(x):
        return x.sense.p.copy(), np.column_stack([x.sense.vh, x.sense.vz])

    def _deliver(self, m, r, t_valid, cargo, via):
        if not m.any():
            return
        tv = np.broadcast_to(t_valid, (self.B,))
        self.range[m], self.range_t[m], self.via[m] = np.broadcast_to(r, (self.B,))[m], tv[m], via
        for i, (p, v) in cargo.items():
            self.rep[i]["p"][m], self.rep[i]["v"][m], self.rep[i]["t"][m] = p[m], v[m], tv[m]

    def step(self, t):
        a, b = self.a, self.b
        e = a.st.p - b.st.p
        r3 = np.linalg.norm(e, axis=1)
        near = (np.linalg.norm(e[:, :2], axis=1) if self.horizontal else r3) <= self.max_m
        wet = ~a.sense.up | ~b.sense.up
        if self.rf and t >= self.next_rf - 1e-9:
            self.next_rf = t + self.rf_dt
            eh = a.sense.p - b.sense.p
            self._deliver(~wet & near, np.linalg.norm(eh[:, :2] if self.horizontal else eh, axis=1), t, {x.id: self._own(x) for x in (a, b)}, "radio")
        if self.ac:
            land = self.pending & (t >= self.t1 - 1e-9)
            self._deliver(land & ~self.lost, self.r0, self.t0, self.cargo, "acoustic")
            self.pending &= ~land
            go = wet & near & ~self.pending & (t >= self.next_ac - 1e-9)
            if go.any():
                r = r3 * (1.0 + self.scale) + self.noise_m * self.rng.normal(0.0, 1.0, self.B) * self.on
                if self.horizontal:             # both ends know their depth, so the slant range gives the horizontal one
                    r = np.sqrt(np.maximum(r * r - (a.sense.p[:, 2] - b.sense.p[:, 2]) ** 2, 0.0))
                self.r0[go], self.t0[go], self.t1[go] = r[go], t, (t + 2.0 * r3 / C_SOUND)[go]
                self.next_ac[go] = np.maximum(t + 1.0, self.t1)[go]
                self.lost[go] = ((self.rng.random(self.B) < self.loss) & (self.on > 0))[go]      # the nominal run loses none, like its other errors
                for x in (a, b):
                    for kept, new in zip(self.cargo[x.id], self._own(x), strict=True):
                        kept[go] = new[go]
                self.pending |= go

    def where(self, i, t):
        """Where this pair's other end takes drone `i` to be: its last report, carried forward by its reported velocity for at most FOLLOW_AHEAD_S."""
        r = self.rep[i]
        return r["p"] + r["v"] * np.clip(t - r["t"], 0.0, FOLLOW_AHEAD_S)[:, None]

    def report(self, t, b=0):
        """The last measured range of sample `b`, how old it is, and how it came (None until there is one)."""
        if np.isnan(self.range[b]):
            return dict(distance_m=None, age_s=None, via=None)
        return dict(distance_m=float(self.range[b]), age_s=round(float(t - self.range_t[b]), 2), via=str(self.via[b]))
