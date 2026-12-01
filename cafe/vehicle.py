"""Vehicle model: everything the 6-DOF needs, from the mesh, the user's spec and hangar results.

Physics frames: world NED, body FRD (x fwd, y right, z down), moments about the CoG.
Meshes arrive in FLU (geom.py), converted here once. Every coefficient records its source
("cfd", "bem", "estimate") so the UI can say how much to trust a prediction.
"""
from dataclasses import dataclass, field
import numpy as np
import trimesh
from cafe.pm import vv
from cafe.pm.jsonio import finite_real

FLU2FRD = np.diag([1.0, -1.0, -1.0])
RHO = {"water": 1025.0, "air": 1.20}
NU = {"water": 1.19e-6, "air": 1.5e-5}
G = 9.81
# Open-water propeller model: KT = KT0 (1 - J/J0), KQ = KQ0 (1 - J/JQ), J = Va / (n D).
# Air: APC 10x4.7 static coefficients from the UIUC propeller database (CT ~0.11, CP = 2 pi KQ ~0.048);
#   with motor/ESC efficiency 0.79 this gives a 1.8 kg quad hovering at ~5300 rpm and ~220 W, matching
#   T-Motor MN3110 bench data (450 g at ~5500 rpm, ~55 W) — see receipts.
# Water: Wageningen-B-like 4-blade P/D~1 (KT0 0.40, KQ0 0.065, J0 1.0, JQ 1.2): open-water efficiency
#   ~0.5-0.6 near J 0.7, typical of AUV props. ponytail: one generic curve per fluid; a real prop
#   map (or the user's) replaces it.
PROP = {"air": dict(kt0=0.11, kq0=0.0076, j0=0.55, jq=0.75, eta_m=0.79),
        "water": dict(kt0=0.40, kq0=0.065, j0=1.0, jq=1.2, eta_m=0.75)}
TAU_MOTOR = {"air": 0.04, "water": 0.08}
DIRS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


@dataclass
class Actuator:
    pos: np.ndarray            # body FRD, relative to CoG
    dir: np.ndarray            # unit force direction for a positive command
    kind: str = "prop"         # "prop" | "fin" | "buoy" (buoyancy engine) | "mass" (moving pitch mass)
    fluid: str = "water"
    D: float = 0.0             # prop diameter
    pmax: float = 0.0          # max electrical power, W
    tmax: float = 0.0          # static thrust at full command, N
    rev: float = 0.0           # reverse thrust fraction (0 = one-way)
    spin: int = 0              # +1 CCW from above/behind -> +torque about dir axis... see torque()
    wmax: float = 0.0          # rad/s at full command
    qmax: float = 0.0          # shaft torque at full command, N.m
    area: float = 0.0          # fin planform area
    cla: float = 3.0           # fin lift slope, 1/rad
    dmax: float = np.radians(25)
    name: str = ""
    ar: float = 2.0            # fin/wing aspect ratio (induced drag)
    passive: bool = False      # wings: lift from angle of attack only, never commanded
    vb: float = 0.0            # buoyancy engine: +- displaced volume at full command, m3
    tau: float = 0.0           # actuator time constant override (pump, moving mass), s
    mmass: float = 0.0         # moving mass, kg
    dx: float = 0.0            # moving-mass travel at full command, m (+ = forward)

    @staticmethod
    def prop(pos, dir, fluid, D, pmax, rev=0.0, spin=0, name=""):
        """Max motor speed is where electrical power hits pmax at zero advance."""
        rho, c = RHO[fluid], PROP[fluid]
        n = (pmax * c["eta_m"] / (2 * np.pi * c["kq0"] * rho * D ** 5)) ** (1 / 3)     # rev/s
        return Actuator(np.asarray(pos, float), np.asarray(dir, float) / np.linalg.norm(dir), "prop", fluid, D, pmax,
                        c["kt0"] * rho * n ** 2 * D ** 4, rev, spin, 2 * np.pi * n, c["kq0"] * rho * n ** 2 * D ** 5,
                        name=name)


def prop_perf(fluid, D, nmax, rev, u, va):
    """Thrust (along dir), shaft torque and electrical power for command u in [-1,1] (motor speed
    fraction) with axial inflow va (m/s, positive = into the disk from the front). Vectorized."""
    c, rho = PROP[fluid], RHO[fluid]
    n = np.abs(u) * nmax
    J = np.where(u >= 0, np.maximum(va, 0), 0.0) / np.maximum(n * D, 1e-6)   # ponytail: no 4-quadrant map
    kt = c["kt0"] * np.maximum(1 - J / c["j0"], -0.2)
    kq = c["kq0"] * np.maximum(1 - J / c["jq"], 0.05)
    T = np.where(u >= 0, 1.0, -rev) * kt * rho * n ** 2 * D ** 4
    Q = kq * rho * n ** 2 * D ** 5
    return T, Q, 2 * np.pi * n * Q / c["eta_m"]


@dataclass
class Vehicle:
    name: str
    kind: str                       # uuv | usv | uav
    mass: float
    inertia: np.ndarray             # 3x3 about CoG, FRD
    cog: np.ndarray                 # FRD, in the mesh frame (bbox centre / keel origin)
    added_mass: np.ndarray          # 6x6, FRD about CoG (positive matrix: M = M_RB + A)
    volume: float
    actuators: list
    drag: dict                      # dir -> (force coeff vector m^2, moment coeff vector m^3, viscous fraction)
    drag_re: tuple                  # (reference speed, reference nu, length) for friction re-scaling
    rot_damp: np.ndarray            # quadratic rotational damping K (N.m.s^2 / (kg/m^3)) per axis
    panels: tuple = None            # (centres, normals, areas), FRD relative to CoG, water drones
    resistance: tuple = None        # USV: (speeds, R[N]) from free-surface CFD
    windage: np.ndarray = None      # USV: above-water CdA per body axis
    battery_wh: float = 100.0
    hotel_w: float = 5.0
    power_w: float = 100.0
    cells: int = 4
    limits: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    linear_damp: np.ndarray = None  # 6 linear damping coefficients (radiation, BEM) — water drones
    length: float = 1.0
    cob: np.ndarray = None          # centre of buoyancy, FRD relative to CoG (fully submerged)
    cross: dict = None              # hull lift: body axis (1 y, 2 z) -> (alphas, KF, KM) table, see hull_lift

    @property
    def M(self):
        Mrb = np.zeros((6, 6))
        Mrb[:3, :3] = self.mass * np.eye(3)
        Mrb[3:, 3:] = self.inertia
        return Mrb + self.added_mass

    @property
    def fluid(self):
        return "air" if self.kind == "uav" else "water"


# ------------------------------------------------------------------ mass properties

def inertia_estimate(m, kind, mass, spec):
    """Inertia about the CoG in FRD. Uniform solid for hulls; for a quad, 70% central body box
    + 30% at the motors (frames are mostly empty space; batteries sit in the middle)."""
    if kind == "uav":
        w = spec.get("wheelbase", m.extents[:2].max())
        r = w / 2
        body = 0.7 * mass
        bx, by, bz = 0.35 * w, 0.25 * w, m.extents[2]
        I = np.diag([body * (by ** 2 + bz ** 2), body * (bx ** 2 + bz ** 2), body * (bx ** 2 + by ** 2)]) / 12
        mm = 0.3 * mass / 4
        for k in range(4):
            a = np.pi / 4 + k * np.pi / 2
            p = r * np.array([np.cos(a), np.sin(a), 0])
            I += mm * (p @ p * np.eye(3) - np.outer(p, p))
        return I
    if m.is_watertight:
        I = m.moment_inertia * (mass / m.volume)   # trimesh: density 1 -> mass == volume
        return FLU2FRD @ I @ FLU2FRD
    L, B, H = m.extents
    return mass / 12 * np.diag([B ** 2 + H ** 2, L ** 2 + H ** 2, L ** 2 + B ** 2])


def spheroid_added_mass(L, D, rho):
    """Lamb's added-mass coefficients of a prolate spheroid with the body's length and diameter.
    Fallback before (and cross-check for) the BEM result."""
    a, b = L / 2, D / 2
    e = np.sqrt(1 - (b / a) ** 2)
    lg = np.log((1 + e) / (1 - e))
    a0 = 2 * (1 - e ** 2) / e ** 3 * (0.5 * lg - e)
    b0 = 1 / e ** 2 - (1 - e ** 2) / (2 * e ** 3) * lg
    k1, k2 = a0 / (2 - a0), b0 / (2 - b0)
    kp = e ** 4 * (b0 - a0) / ((2 - e ** 2) * (2 * e ** 2 - (2 - e ** 2) * (b0 - a0)))
    md = rho * 4 / 3 * np.pi * a * b ** 2
    Id = md * (a ** 2 + b ** 2) / 5
    return np.diag([k1 * md, k2 * md, k2 * md, 0.0, kp * Id, kp * Id])


def newtonian_drag(cen, nrm, area, v_dir, rot_axis=None, cd=1.2):
    """Windward-face pressure drag per unit 0.5*rho*|v|^2 (translation) or per unit 0.5*rho*w^2
    (rotation about rot_axis through the origin). Bluff-body estimate used before CFD exists and
    for rotational damping, which CFD does not provide here."""
    if rot_axis is None:
        vn = nrm @ np.asarray(v_dir, float)
        vel = np.broadcast_to(v_dir, cen.shape)
    else:
        vel = np.cross(rot_axis, cen)
        vn = np.einsum("ij,ij->i", vel, nrm)
    hit = vn > 0
    f = -(cd * vn[hit] ** 2 * area[hit])[:, None] * nrm[hit]
    return f.sum(0), np.cross(cen[hit], f).sum(0)


# ------------------------------------------------------------------ default actuator layouts

def default_actuators(kind, m_frd, spec):
    L, B, H = m_frd.extents
    P = spec["power_w"]
    if kind == "uav":
        n = spec.get("rotors", 4)
        if n != 4:
            raise ValueError("only quad X layouts for now")
        r = spec.get("wheelbase", max(L, B)) / 2
        D = spec.get("prop_d", 0.254)
        # ArduPilot QUAD X order & spin: 1 FR CCW, 2 RL CCW, 3 FL CW, 4 RR CW (angles clockwise from nose)
        acts = []
        for i, (ang, spin) in enumerate([(45, 1), (-135, 1), (-45, -1), (135, -1)]):
            a = np.radians(ang)
            acts.append(Actuator.prop([r * np.cos(a), r * np.sin(a), -0.25 * H], [0, 0, -1], "air", D, P / n,
                                      spin=spin, name=f"motor{i + 1}"))
        return acts
    D = spec.get("prop_d", 0.076)
    if kind == "usv":
        z = -0.1 * H   # 0.1 H above the keel: a boat's mesh has its keel at z = 0 and FRD z is down (0.4 H was 0.4 H under the keel; final review B-5)
        return [Actuator.prop([-0.45 * L, s * 0.3 * B, z], [1, 0, 0], "water", D, P / 2, rev=0.78, name=n)
                for s, n in ((-1, "port"), (1, "starboard"))]
    layout = spec.get("layout", "torpedo")
    if layout == "torpedo":
        prop = Actuator.prop([-0.5 * L, 0, 0], [1, 0, 0], "water", D, P, rev=0.5, name="stern")
        fin_area = spec.get("fin_area", 0.026 * L * max(B, H))
        r = 0.5 * max(B, H) + 0.02 * L          # fin centre of pressure just outside the hull
        x = -0.42 * L
        # four fins at their real positions so roll rate gives them angle of attack (roll damping) and
        # differential deflection gives roll control. Force direction = fin normal.
        mk = lambda pos, d, n: Actuator(np.array(pos, float), np.array(d, float), "fin", "water", area=fin_area, name=n)
        return [prop, mk([x, 0, -r], [0, 1, 0], "rudder_top"), mk([x, 0, r], [0, 1, 0], "rudder_bottom"),
                mk([x, -r, 0], [0, 0, 1], "elevator_port"), mk([x, r, 0], [0, 0, 1], "elevator_stbd")]
    if layout == "glider":
        # buoyancy glider (Slocum/Seaglider class): pump changes displacement, battery slides to pitch,
        # wings turn sinking into forward glide, small rudder for heading. No propeller.
        vb = spec.get("buoyancy_cc", 400) / 1e6
        span, chord = spec.get("wing_span", B), spec.get("wing_chord", 0.18)   # an uploaded glider's bbox width is its span
        hd = spec.get("hull_d", min(B, H))         # NOT the bbox: a glider's bounding box includes its wings
        half_area = max(span - hd, 0.05) * chord / 2
        ar = (span - hd) ** 2 / (2 * half_area)          # whole wing: span^2 / area
        yw = hd / 2 + (span - hd) / 4              # wing centre of pressure, half way out
        wing = lambda s, n: Actuator(np.array([-0.05 * L, s * yw, 0.0]), np.array([0.0, 0.0, 1.0]), "fin", "water",
                                     area=half_area, cla=2 * np.pi * ar / (ar + 2), ar=ar, passive=True, name=n)
        # the pump sits in the nose (as on a Slocum): pumping also pitches the glider into its dive/climb
        return [Actuator(np.array([0.4 * L, 0.0, 0.0]), np.array([0.0, 0.0, -1.0]), "buoy", "water", vb=vb, tau=spec.get("pump_s", 30.0),
                         pmax=spec.get("power_w", 30.0), name="buoyancy engine"),
                Actuator(np.zeros(3), np.array([1.0, 0, 0]), "mass", "water", mmass=0.15 * spec["mass"],
                         dx=spec.get("mass_travel", 0.02 * L), tau=5.0, name="pitch battery"),
                wing(1, "wing_stbd"), wing(-1, "wing_port"),
                Actuator(np.array([-0.45 * L, 0, -0.5 * H]), np.array([0.0, 1.0, 0.0]), "fin", "water",
                         area=spec.get("rudder_area", 0.08 * L * 0.6 * max(B, H) / 2), ar=1.5, name="rudder")]
    if layout == "vectored6":
        # BlueROV2-style, motor order and thrust directions exactly as ArduSub's "Vectored" frame
        # (AP_Motors6DOF.cpp / SIM_Submarine.cpp, Sub-4.7.1): linear = (forward, lateral, -throttle).
        x, y = 0.35 * L, 0.35 * B
        r2 = np.sqrt(0.5)
        table = [([x, y, 0], [-r2, r2, 0]), ([x, -y, 0], [-r2, -r2, 0]), ([-x, y, 0], [r2, r2, 0]),
                 ([-x, -y, 0], [r2, -r2, 0]), ([0, y, 0], [0, 0, 1]), ([0, -y, 0], [0, 0, 1])]
        return [Actuator.prop(pos, d, "water", D, P / 4, rev=0.78, name=f"M{i + 1}") for i, (pos, d) in enumerate(table)]
    raise ValueError(f"unknown layout {layout}")


# ------------------------------------------------------------------ build

def build(kind, mesh_flu, spec, hangar=None):
    """mesh_flu: normalized geom mesh. hangar: dict with optional 'cfd', 'fs', 'bem', 'fea' results."""
    hangar = hangar or {}
    m = mesh_flu.copy()
    m.apply_transform(np.block([[FLU2FRD, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    m.fix_normals()
    mass = float(spec["mass"])
    sources = {}
    cog = np.asarray(spec["cog"], float) if spec.get("cog") is not None else (
        m.center_mass if m.is_watertight else np.zeros(3))
    if kind == "usv" and spec.get("cog") is None and m.is_watertight:
        # a uniform solid puts the CoG near mid-depth incl. topsides, far higher than any real boat;
        # assume it sits at the waterline (flagged as an estimate — enter the real one)
        from cafe.geom import hydrostatics
        hs0 = hydrostatics(mesh_flu, mass)
        if not hs0["sinks"]:
            cog = np.array([cog[0], cog[1], -hs0["draft"]])   # keel at z=0, FRD up is negative
    if kind == "uuv" and spec.get("cog") is None:
        cog = cog + [0, 0, 0.02 * m.extents[2]]   # ballast low: CoG 2% of height below CoB
    sources["cog"] = "spec" if spec.get("cog") is not None else "estimate"
    I = np.asarray(spec["inertia"], float) if spec.get("inertia") is not None else inertia_estimate(m, kind, mass, spec)
    sources["inertia"] = "spec" if spec.get("inertia") is not None else "estimate"
    cen, nrm, area = m.triangles_center - cog, m.face_normals, m.area_faces
    wet = np.ones(len(area), bool)
    if kind == "usv" and m.is_watertight:
        from cafe.geom import hydrostatics
        hsw = hydrostatics(mesh_flu, mass)
        if not hsw["sinks"]:
            wet = m.triangles_center[:, 2] > -hsw["draft"]      # FRD, keel origin: submerged faces only
    rho = RHO["air" if kind == "uav" else "water"]

    # added mass
    if "bem" in hangar:
        A = np.asarray(hangar["bem"]["added_mass"]); sources["added_mass"] = "bem"
        lin = np.asarray(hangar["bem"].get("damping", np.zeros(6)))
    elif kind == "uav":
        A = np.zeros((6, 6)); sources["added_mass"] = "negligible (air)"; lin = np.zeros(6)
    else:
        L, B, H = m.extents
        # hull diameter, not the bounding box (wings or a tail fin would inflate the "spheroid" enormously)
        A = spheroid_added_mass(L, spec.get("hull_d", np.sqrt(B * H)), rho)
        if kind == "usv":
            A *= 0.5    # half-immersed
        sources["added_mass"] = "estimate (spheroid)"; lin = np.zeros(6)

    # translational drag table, per unit 0.5*rho*U^2
    drag, drag_re = {}, (1.5, NU["air" if kind == "uav" else "water"], m.extents.max())
    if "cfd" in hangar:
        c = hangar["cfd"]
        q = 0.5 * c["rho"] * c["speed"] ** 2
        for d, r in c["dirs"].items():
            f, vis = _vec3(r, "force", d), _vec3(r, "viscous", d)
            F = FLU2FRD @ f / q
            Mo = FLU2FRD @ _vec3(r, "moment", d) / q
            Mc = Mo - np.cross(cog, F)                     # CFD moments are about the mesh origin
            fv = abs(np.dot(vis, DIRS[d])) / max(abs(np.dot(f, DIRS[d])), 1e-12)
            drag[_flip(d)] = (F, Mc, fv, grid_index(c, r.get("gci")))  # a NaN index, a missing key or no stored ratio is inf: not trusted
        drag_re = (c["speed"], c["nu"], c["L"])
        sources["drag"] = "cfd"
    for d, vec in DIRS.items():
        if d in drag:
            continue
        v = np.array(vec, float)      # mesh is already FRD here; labels are FRD
        F, Mo = newtonian_drag(cen[wet], nrm[wet], area[wet], v)
        # add turbulent skin friction on the wetted area (streamlined bodies are friction dominated)
        Re = 1.5 * m.extents.max() / NU["air" if kind == "uav" else "water"]
        # ponytail: HALF the ITTC friction, on purpose. The Newtonian term (Cd 1.2 on every windward face) overstates a streamlined body's pressure drag
        # and the half friction offsets it: a spheroid of L 1.6 m, D 0.19 m at 1.5 m/s gives Cd 0.111 on the frontal area, Hoerner's streamlined-body
        # Cf (1 + 1.5 (d/l)^1.5 + 7 (d/l)^3) on the wetted area 0.116, full friction 0.165 (tests/test_final_h.py). Ceiling: the offset is that of
        # L/D near 8 only. Measured on spheroids of D 0.19 m (review/final_2026-12-01/probes/h_measure.py), estimate over Hoerner: 3.2 at L/D 3, 2.4 at 4,
        # 1.4 at 6, 0.96 at 8.4, 0.68 at 12.6, 0.55 at 21: within the estimate's 30 % spread from about L/D 7 to 12. CFD replaces it.
        F = F - v * 0.075 / (np.log10(Re) - 2) ** 2 * area[wet].sum() * 0.5
        drag[d] = (F, Mo, 0.5, 0.0)     # no mesh GCI for an estimate; its 30 % spread is applied in mission
        sources.setdefault("drag", "estimate (newtonian+ITTC)")
    rot = np.array([abs(newtonian_drag(cen, nrm, area, None, np.eye(3)[k])[1][k]) for k in range(3)])
    cross = None
    if "cfd_aoa" in hangar:
        part = hangar["cfd_aoa"].get("part", hangar["cfd_aoa"].get("mesh"))     # `part` since the final review; a stored result has the string in `mesh`
        A_h = A[:3, :3] if part != "hull" else \
            spheroid_added_mass(hangar["cfd_aoa"]["L"], spec.get("hull_d", np.sqrt(m.extents[1] * m.extents[2])), rho)[:3, :3]
        cross, gci_l = hull_lift(hangar["cfd_aoa"], cog, A_h)
        sources["hull_lift"] = f"cfd ({', '.join(f'{a:g}' for a in cross[next(iter(cross))][0])} deg incidence)"

    acts = default_actuators(kind, m, spec)
    if kind == "usv":
        # A real monohull holds its course because keel, skeg and rudder make lift aft that outweighs the hull's
        # destabilizing Munk moment (A_vv - A_uu) u v. Our hull forces come from on-axis CFD, which carries no such
        # lift, so it is added as a passive skeg pair aft (at the props), sized for a 1.5x margin over Munk.
        # ponytail: a typical margin, not this hull's; enter skeg_area (m^2, total) when the real one is known.
        Lx, By, Hz = m.extents
        xs = -0.4 * Lx
        cla = 2 * np.pi * 1.0 / (1.0 + 2)                # aspect ratio 1
        lever = max(abs(xs - cog[0]), 0.1 * Lx)
        S = float(spec.get("skeg_area") or 1.5 * max(A[1, 1] - A[0, 0], 0.0) / (0.5 * RHO["water"] * cla * lever))
        sources["skeg"] = "spec" if spec.get("skeg_area") else f"estimate ({S:.3f} m2 for 1.5x the Munk moment)"
        if S > 0:
            acts += [Actuator(np.array([xs, s * 0.3 * By, -0.1 * Hz]), np.array([0.0, 1.0, 0.0]), "fin", "water", area=S / 2,   # beside the props
                              cla=cla, ar=1.0, passive=True, name=f"skeg_{n}") for s, n in ((-1, "port"), (1, "stbd"))]
    for a in acts:
        a.pos = a.pos - cog          # layouts are placed on the bbox; dynamics want CoG-relative
    v = Vehicle(name=spec.get("name", kind), kind=kind, mass=mass, inertia=I, cog=cog, added_mass=A,
                volume=float(m.volume) if m.is_watertight else 0.0, actuators=acts, drag=drag, drag_re=drag_re,
                rot_damp=rot, battery_wh=float(spec.get("battery_wh", 100)), hotel_w=float(spec.get("hotel_w", 5)),
                power_w=float(spec["power_w"]), cells=int(spec.get("cells", 4)), sources=sources,
                linear_damp=lin, length=float(m.extents.max()), cross=cross)
    if cross:
        v.limits["lift_gci"] = gci_l
    if "cfd_aoa" in hangar:      # the incidence study's own drag indices: `hangar.grid_warning` counts them, so `mission.drag_sigma` reads them (final C-2)
        v.limits["aoa_gci"] = vv.worst_gci(grid_index(hangar["cfd_aoa"], r.get("gci")) for r in hangar["cfd_aoa"]["dirs"].values())
    if kind in ("uuv", "usv"):
        v.panels, v.limits["panel_volume_correction"] = _panels(mesh_flu, cog, target=600 if kind == "usv" else 1200)
        v.cob = (m.center_mass - cog) if m.is_watertight else np.zeros(3)
    if kind == "usv":
        if "fs" in hangar:
            sp = sorted(hangar["fs"]["speeds"].items(), key=lambda kv: float(kv[0]))
            for U, r in sp:
                if not finite_real(r["resistance"]):                          # a NaN written as null: named here, not a TypeError in the sum below
                    raise ValueError(f"speed {U}: `resistance` is not a finite number")
            V1, R1 = float(sp[0][0]), sp[0][1]["resistance"]
            low = np.linspace(0, V1, 6)[:-1]                  # below the first CFD speed: R1 (V/V1)^2, not linear
            v.resistance = (np.r_[low, [float(k) for k, _ in sp]], np.r_[R1 * (low / V1) ** 2, [r["resistance"] for _, r in sp]])
            v.limits["resistance_gci"] = vv.worst_gci(grid_index(hangar["fs"], r.get("gci")) for _, r in sp)
            sources["resistance"] = "cfd (free surface)"
        v.windage = np.array([1.0 * _proj(m, ax) * 0.5 for ax in range(3)])   # ponytail: ~half the silhouette is above water
        sources["windage"] = "estimate (Cd 1.0 on half silhouette)"
    v.limits = dict(hangar.get("limits", {}), **v.limits)
    v.limits.setdefault("appendage_factor", float(spec.get("appendage_factor", 1.0)))
    if kind == "usv" and m.is_watertight:
        from cafe.geom import hydrostatics
        hs = hydrostatics(mesh_flu, mass, kg=-cog[2])
        v.limits["gm_m"] = hs.get("gm")
        v.limits["design_category"] = spec.get("design_category", "C")
    return v


def _vec3(r, key, d):
    """`r[key]` of the result for direction `d` as three floats, or a ValueError naming the direction and the field: a null item (the NaN that `hangar` writes
    as null), NaN, inf, an integer too large for a float or a wrong length used to be a silent NaN drag or an unnamed TypeError."""
    try:
        raw = r[key]
        ok = len(raw) == 3 and all(finite_real(x) or isinstance(x, (np.integer, np.floating)) for x in raw)     # a bool or a numeral in text is no number
        a = np.asarray(raw, float) if ok else None
    except (KeyError, TypeError, ValueError, OverflowError):     # a result with no such key (an older cache) is the same named ValueError
        a = None
    if a is None or a.shape != (3,) or not np.isfinite(a).all():
        raise ValueError(f"direction {d}: `{key}` is not three finite numbers")
    return a


def study_ratio(study):
    """The refinement ratio a CFD study stored (`refinement_ratio`: the cell-count ratio its grid indices were made at, `cfd.ratio_from_cells`, on the top
    level of an external, incidence or free-surface result), or NaN for a study that stored none. A result written before `9e0bdc7` (2026-10-28) has none:
    its indices were made at the nominal ratio 2 (every stored design's solves to 2.0000; final review), which the cell-count ratio of these grids (1.1 to
    1.5) makes 2.5 to 12 times too small."""
    return float(study["refinement_ratio"]) if has_ratio(study) else float("nan")


def has_ratio(study):
    """Whether a CFD study stored its refinement ratio (a finite real number, `jsonio.finite_real`)."""
    return finite_real((study or {}).get("refinement_ratio"))


def grid_index(study, g):
    """THE reading of a stored grid index (final review, the lead's rule (b)): `vv.gci_value(g)` for a study that stored its refinement ratio, inf (no index)
    for one that did not, whatever its `gci` says. `build` (drag directions, `resistance_gci`, `aoa_gci`), `hull_lift` (through `study_ratio`) and
    `hangar.grid_warning` read every index through it."""
    return vv.gci_value(g) if has_ratio(study) else float("inf")


def hull_lift(c, cog, A3):
    """Hull lift from the incidence runs, as a cross term the on-axis table can't express:
        F(d) = sum_ax d_ax^2 F_ax  +  max(d_x, 0) d_y K_y(a_y)  +  max(d_x, 0) d_z K_z(a_z)   (per unit 0.5 rho U^2)
    with a_ax = atan(|d_ax| / d_x) the incidence in that plane, and at each computed angle
        K = [F(alpha) - cos^2 F(+x) - sin^2 F(side)] / (cos sin)
    tabulated over the computed angles and interpolated linearly in alpha (held beyond the last, like a
    captive-model table). Zero on-axis, so the six CFD directions stay exact; exact at every computed angle.
    Several angles are needed because the sin^2 crossflow term uses the 90 deg drag, which overstates the
    crossflow at small incidence before separation develops (SUBOFF: +51 % side force at 4 deg with one 10 deg
    point). RANS at incidence also contains the potential Munk moment, which dyn adds from added mass
    ((A v) x v); it is subtracted here so it isn't counted twice. Forward motion only.
    ponytail: odd in alpha (hulls symmetric about the plane); a stalled hull past the last angle keeps its K.
    -> ({1: (alphas_deg, KF[n,3], KM[n,3]), 2: ...}, the worst over the planes of the GCI of the normal-force coefficient at the largest angle, at the
    study's own refinement ratio (`refinement_ratio`, the one its drag GCIs use: the nominal 2 made it 3 / (r^2 - 1) times too small: 2.5 at r 1.48, 8.7 at 1.16; final review C-1);
    a study with no stored ratio (written before 2026-10-28) or a plane with no coarse force there has no index, which is inf (`vv.gci_value`); 0.0 only
    for no plane at all)"""
    from cafe.cfd import dvec, gci
    rho, q = c["rho"], 0.5 * c["rho"] * c["speed"] ** 2
    rr = study_ratio(c)                                                  # NaN: `cfd.gci` gives no index
    alphas = sorted(c.get("alphas") or [c["alpha"]])

    def frd(d, F="force", M="moment"):
        Fv = FLU2FRD @ _vec3(c["dirs"][d], F, d) / q
        return Fv, FLU2FRD @ _vec3(c["dirs"][d], M, d) / q - np.cross(cog, Fv)

    out, gcis = {}, []
    for p in c["planes"]:
        ax = 1 if p[1] == "y" else 2
        KFs, KMs = [], []
        for a in alphas:
            lab = f"x{p}{a:g}"
            v = FLU2FRD @ dvec(lab)
            cs = v[0] * v[ax]
            munk = 2 / rho * np.cross(A3 @ v, v)

            def k(F="force", M="moment"):
                (Fa, Ma), (Fx, Mx), (Fs, Ms) = (frd(d, F, M) for d in (lab, "+x", p))
                return (Fa - v[0] ** 2 * Fx - v[ax] ** 2 * Fs) / cs, (Ma - v[0] ** 2 * Mx - v[ax] ** 2 * Ms - munk) / cs

            KF, KM = k()
            KFs.append(KF); KMs.append(KM)
            if a == alphas[-1]:
                try:
                    gcis.append(gci(KF[ax], k("force_coarse", "moment_coarse")[0][ax], ratio=rr))
                except (KeyError, ValueError):             # no coarse force (a null item is one): no index, so not a converged grid
                    gcis.append(None)
        out[ax] = (np.array(alphas, float), np.array(KFs), np.array(KMs))
    return out, vv.worst_gci(gcis)


def cross_k(entry, alpha_deg):
    """Interpolate a hull_lift table at incidence alpha_deg (array) -> (KF[...,3], KM[...,3])."""
    al, KF, KM = entry
    return (np.stack([np.interp(alpha_deg, al, KF[:, i]) for i in range(3)], -1),
            np.stack([np.interp(alpha_deg, al, KM[:, i]) for i in range(3)], -1))


def _flip(d):
    """FLU direction label -> FRD label (y and z change sign)."""
    return d if d[1] == "x" else ("-" if d[0] == "+" else "+") + d[1]


def _proj(m, axis):
    from cafe.geom import projected_area
    return projected_area(m, axis)


def _panels(mesh_flu, cog, target=1200):
    """Hull panels for pressure integration: FRD, CoG-relative. gmsh remesh to ~target flat
    triangles (exact for linear pressure, unlike lumping faces); raw faces if that fails."""
    from cafe.fea import mesh_body
    m = mesh_flu.copy()
    m.apply_transform(np.block([[FLU2FRD, np.zeros((3, 1))], [np.zeros((1, 3)), np.ones((1, 1))]]))
    try:
        h = np.sqrt(m.area / (0.43 * target))
        nodes, el, _ = mesh_body(m, "shell", h, curvature=0)
        p = trimesh.Trimesh(nodes, el[:, :3], process=True)
        if not p.is_watertight:
            raise ValueError("remeshed panels not closed")
    except Exception:
        p = m
        while len(p.faces) < target / 2:
            p = p.subdivide()
    p.fix_normals()
    # ponytail: flat panels inscribed in a curved hull enclose ~1-3% less volume; scale areas so the
    # panel set integrates to the true displacement (exact buoyancy, second-order moment error)
    k = m.volume / p.volume if (m.is_watertight and p.volume > 0) else 1.0
    return (p.triangles_center - cog, p.face_normals, p.area_faces * k), k
