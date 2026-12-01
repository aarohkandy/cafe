"""Final review 2026-12-01, batch H: the Hangar's numbers.

C-1: the hull-lift grid index uses the study's own refinement ratio (`refinement_ratio`), not the nominal 2; a study with no stored ratio has no index.
C-2: `hangar.grid_warning` and `mission.drag_sigma` read the same indices: the incidence study's directions (`v.limits["aoa_gci"]`, which `drag_sigma` reads
once the lead's two-line change to it is merged) and the hull-lift index (which the warning now counts).
C-3: the GM the Hangar shows is the one the dynamics use (`geom.report` takes the `kg` that `vehicle.build` uses).
C-8: `geom.projected_area` counts the cells whose centres are inside, not the grid points on both edges.
B-5: a boat's propellers and skegs sit 0.1 H above the keel, not 0.4 H under it.
B-4: the no-CFD drag estimate's half friction is held to Hoerner's streamlined-body drag (a pin of arithmetic that does not change).
Rule (b), the lead's: a CFD result that stored no `refinement_ratio` has no grid index anywhere (`vehicle.grid_index`), and the Hangar says why.
Surprise 2: `hangar.run` keeps the incidence study's `mesh` (cells, mesh check) and puts "hull" or "full" in `part`.
Each test of a fix fails on the tree at 8d137f7 (the hand-back has the messages)."""
import json
import math
import pathlib

import numpy as np
import pytest
import trimesh

from cafe import cfd, geom, hangar, mission, shapes, vehicle
from cafe.pm import vv

INF = math.inf
REAL = pathlib.Path(__file__).parent / "fixtures" / "cfd_real"
H, EST = mission.SIG["drag_cfd"], mission.SIG["drag_est"]


def incidence(coarse=1.2, ratio=1.25, gci=0.1, planes=("+y", "+z")):
    """The shape `cfd.characterize_incidence` returns: every coarse force and moment is `coarse` times the fine one, so the hull-lift coefficient of the coarse
    grid is `coarse` times the fine one too (it is linear in the three forces) and its two-grid GCI is 3 |coarse - 1| / (ratio^2 - 1) exactly."""
    rng = np.random.default_rng(1)
    labels = ["+x", *planes, *(f"x{p}{a:g}" for p in planes for a in (5.0, 10.0))]
    dirs = {}
    for lab in labels:
        f, mo = rng.normal(size=3), rng.normal(size=3)
        dirs[lab] = dict(force=f.tolist(), moment=mo.tolist(), force_coarse=(coarse * f).tolist(), moment_coarse=(coarse * mo).tolist(), gci=gci)
    out = dict(rho=1025.0, speed=1.5, L=1.0, alphas=[5.0, 10.0], planes=list(planes), dirs=dirs)
    if ratio is not None:
        out["refinement_ratio"] = ratio
    return out


def quad():
    """The real quad result with the ratio its stored `gci`s were made at (2: it predates `refinement_ratio`), so that it reads as a study that stored one."""
    s = geom.SAMPLES["quad"]
    return s["kind"], s["make"](), s["spec"], dict(json.loads((REAL / "quad.external.json").read_text()), refinement_ratio=2.0)


# ---------------------------------------------------------------------------------------------------------- C-1
def test_c1_the_lift_index_is_taken_at_the_studys_own_refinement_ratio():
    """K coarse 1.2 x fine at a cell-count ratio of 1.25: GCI 3 x 0.2 / (1.25^2 - 1) = 1.067, not trusted. Before: 0.2 (ratio 2), a trusted narrow spread."""
    _, g = vehicle.hull_lift(incidence(), np.zeros(3), np.zeros((3, 3)))
    assert g == pytest.approx(0.6 / (1.25 ** 2 - 1)) and not vv.gci_trusted(g)
    _, g = vehicle.hull_lift(incidence(coarse=1.02, ratio=1.3), np.zeros(3), np.zeros((3, 3)))
    assert g == pytest.approx(0.06 / (1.3 ** 2 - 1)) and vv.gci_trusted(g)


@pytest.mark.parametrize("ratio", [None, float("nan"), "1.25", True, 1.0, 0.8], ids=["missing", "nan", "text", "bool", "one", "below one"])
def test_c1_a_study_with_no_usable_ratio_has_no_lift_index(ratio):
    """A result written before 2026-10-28 stored no `refinement_ratio` (every stored sample design's incidence study). Before: the nominal 2 was assumed."""
    inc = incidence(coarse=1.02)
    if ratio is None:
        del inc["refinement_ratio"]
    else:
        inc["refinement_ratio"] = ratio
    assert vehicle.hull_lift(inc, np.zeros(3), np.zeros((3, 3)))[1] == INF


def test_c1_an_untrusted_lift_index_gives_the_estimates_spread():
    kind, mesh, spec, ext = quad()
    v = vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": dict(incidence(), rho=ext["rho"], speed=ext["speed"])})
    assert v.limits["lift_gci"] == pytest.approx(1.0667, abs=1e-4) and mission.drag_sigma(v) == EST


# ---------------------------------------------------------------------------------------------------------- C-2
def test_c2_the_warning_counts_the_lift_index():
    """Every direction of both studies converged (0.1), the lift index not (1.067): the mission takes the estimate's spread, so the hangar must say so.
    Before: no warning (the warning read the directions only)."""
    kind, mesh, spec, ext = quad()
    res = {"cfd": ext, "cfd_aoa": dict(incidence(), rho=ext["rho"], speed=ext["speed"])}
    w = hangar.grid_warning(res)
    assert w and "GCI up to 107%" in w and "the spread of an estimate" in w
    res["cfd_aoa"].pop("refinement_ratio")
    assert "run before the grid ratio was stored" in hangar.grid_warning(res)                       # rule (b): the cause is named


def test_c2_build_stores_the_incidence_studys_worst_direction_index():
    kind, mesh, spec, ext = quad()
    inc = dict(incidence(coarse=1.02), rho=ext["rho"], speed=ext["speed"])
    inc["dirs"]["x+z5"]["gci"] = 0.45
    v = vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": inc})
    assert v.limits["aoa_gci"] == 0.45
    inc["dirs"]["+y"].pop("gci")
    assert vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": inc}).limits["aoa_gci"] == INF      # a missing index is no index, as everywhere
    assert "aoa_gci" not in vehicle.build(kind, mesh, spec, {"cfd": ext}).limits


@pytest.mark.parametrize("case", ["all converged", "an incidence direction", "the lift index", "an on-axis direction"])
def test_c2_the_warning_and_the_spread_read_the_same_indices(case):
    """Whenever the mission takes the estimate's spread for a CFD drag table the hangar warns, and only then. 'an incidence direction' passes only with the
    lead's change to `mission.drag_sigma` (it reads `v.limits["aoa_gci"]`); before it the spread was hypot(0.10, 0.12) under a warning that said otherwise."""
    kind, mesh, spec, ext = quad()
    ext = json.loads(json.dumps(ext))
    inc = dict(incidence(coarse=1.02, gci=0.12), rho=ext["rho"], speed=ext["speed"])
    if case == "an incidence direction":
        inc["dirs"]["x+y10"]["gci"] = 0.45
    elif case == "the lift index":
        inc = dict(incidence(coarse=1.2, gci=0.12), rho=ext["rho"], speed=ext["speed"])
    elif case == "an on-axis direction":
        ext["dirs"]["+y"]["gci"] = 0.45
    res = {"cfd": ext, "cfd_aoa": inc}
    sigma = mission.drag_sigma(vehicle.build(kind, mesh, spec, res))
    warned = hangar.grid_warning(res) is not None
    assert warned == (case != "all converged") and (sigma == EST) == warned
    if not warned:
        assert sigma == pytest.approx(math.hypot(H, 0.12))


# ---------------------------------------------------------------------------------------------------------- C-3
def test_c3_the_hangar_shows_the_gm_the_dynamics_use(tmp_path):
    """The example Skiff: shown -0.044 m (a uniform-solid KG: the page said it capsizes), simulated +0.038 m. Through `hangar.run` itself, no CFD or FEA."""
    s = geom.SAMPLES["wigley"]
    s["make"]().export(tmp_path / "mesh.stl")
    (tmp_path / "spec.json").write_text(json.dumps(dict(s["spec"], kind="usv")))
    res = hangar.run(tmp_path, skip=("bem", "cfd", "fea"))
    assert "errors" not in res
    gm = hangar.load_vehicle(tmp_path).limits["gm_m"]
    assert res["geometry"]["gm"] == pytest.approx(gm, abs=1e-9) and 0.03 < gm < 0.045
    assert res["geometry"]["kg"] == pytest.approx(-s["spec"]["cog"][2])


def test_c3_report_with_no_kg_keeps_the_uniform_solid():
    m = geom.sample_wigley()
    assert geom.report(m, "usv", 44.4)["kg"] == pytest.approx(m.center_mass[2])
    assert geom.report(m, "usv", 44.4, kg=0.05)["kg"] == 0.05


# ---------------------------------------------------------------------------------------------------------- C-8
@pytest.mark.parametrize("ext", [[1.0, 0.1, 0.1], [2.5, 0.7, 0.45], [1.0, 1.0, 1.0], [0.37, 0.11, 0.053]])
def test_c8_the_projected_area_of_a_box_is_its_face(ext):
    """A face a x b on cells of h = max(a, b) / 400 counts round(a / h) x round(b / h) cells: within h (a + b) / 2 + h^2 / 4 of a b, exact where h divides
    both sides. Before: (a / h + 1)(b / h + 1) cells, h (a + b) + h^2 high (+0.5 % on a cube, +2.8 % on a 10:1 face)."""
    b = trimesh.creation.box(ext)
    for ax in range(3):
        a, c = [ext[i] for i in range(3) if i != ax]
        h = max(a, c) / 400
        assert abs(geom.projected_area(b, ax) - a * c) <= h * (a + c) / 2 + h * h / 4 + 1e-12


def test_c8_a_face_whose_sides_are_whole_cells_is_exact():
    """Before: 0.10278 for 0.1 (+2.78 %) and 1.00503 for 1 (+0.50 %)."""
    assert geom.projected_area(trimesh.creation.box([1.0, 0.1, 0.1]), 1) == pytest.approx(0.1, rel=1e-9)
    assert geom.projected_area(trimesh.creation.box([1.0, 1.0, 1.0]), 0) == pytest.approx(1.0, rel=1e-9)


def test_c8_the_projected_area_of_a_disc():
    """A control, not a regression test: a disc has no edge along the grid, so the old count had no first-order bias on it either."""
    c = trimesh.creation.cylinder(radius=0.3, height=0.05, sections=256)
    exact = 0.5 * 256 * 0.3 ** 2 * math.sin(2 * math.pi / 256)                # the 256-gon, not the circle
    assert geom.projected_area(c, 2) == pytest.approx(exact, rel=2e-3)


# ---------------------------------------------------------------------------------------------------------- B-5
@pytest.mark.parametrize("sample", ["wigley", "tern"])
def test_b5_a_boats_propellers_and_skegs_are_above_its_keel(sample):
    """The mesh has its keel at z = 0 and FRD z is down, so the hull spans z = -H to 0 (FRD, mesh origin). Before: z = +0.4 H, under the keel."""
    if sample == "wigley":
        m, spec = geom.sample_wigley(), geom.SAMPLES["wigley"]["spec"]
    else:
        m = shapes.build("monohull", dict(length=2.5, beam=0.7, depth=0.45))[0]        # the example Tern (app.SHAPE_SAMPLES)
        spec = dict(mass=150.0, power_w=600.0)
    v = vehicle.build("usv", m, spec)
    Hz = m.extents[2]
    low = {a.name: (a.pos + v.cog)[2] for a in v.actuators if a.kind == "prop" or a.name.startswith("skeg")}
    assert set(low) == {"port", "starboard", "skeg_port", "skeg_stbd"}
    assert all(z == pytest.approx(-0.1 * Hz) for z in low.values()), low


# ---------------------------------------------------------------------------------------------------------- B-4
def test_b4_the_estimates_half_friction_is_within_its_own_spread_of_hoerner():
    """A prolate spheroid, L 1.6 m, D 0.19 m, through `vehicle.build`'s estimate (1.5 m/s, sea water): Cd 0.111 on the frontal area. Hoerner's streamlined
    body, Cf (1 + 1.5 (d/l)^1.5 + 7 (d/l)^3) on the wetted area with the same ITTC Cf: 0.116. Full friction would give 0.165, 1.43 times Hoerner, outside the
    estimate's 30 % (`mission.SIG["drag_est"]`), so this also holds the 0.5 in place."""
    L, D = 1.6, 0.19
    m = trimesh.creation.icosphere(subdivisions=5)
    m.apply_scale([L / 2, D / 2, D / 2])
    m = geom.normalize(m, "uuv")
    v = vehicle.build("uuv", m, dict(mass=1.0, power_w=100.0))
    A = math.pi * D ** 2 / 4
    cf = 0.075 / (math.log10(1.5 * L / vehicle.NU["water"]) - 2) ** 2
    hoerner = cf * (1 + 1.5 * (D / L) ** 1.5 + 7 * (D / L) ** 3) * m.area / A
    cd = -v.drag["+x"][0][0] / A
    assert v.sources["drag"].startswith("estimate") and abs(cd / hoerner - 1) <= EST
    assert cd == pytest.approx(0.111, abs=0.002) and hoerner == pytest.approx(0.1156, abs=0.001)


def test_c1_the_on_axis_drag_index_is_still_the_one_the_study_stored():
    """Control for C-1: the on-axis directions' index is the stored `gci`, untouched (the ratio change is in the lift index only)."""
    kind, mesh, spec, ext = quad()
    v = vehicle.build(kind, mesh, spec, {"cfd": ext})
    assert {d: c[3] for d, c in v.drag.items()} == {vehicle._flip(d): r["gci"] for d, r in ext["dirs"].items()}
    assert cfd.gci(1.0, 1.2, ratio=1.25) == pytest.approx(0.6 / 0.5625)


# ---------------------------------------------------------------------------------------------------------- rule (b): no stored ratio, no index
STORED = dict(quad="quad.external.json", torpedo="torpedo.external.json", wigley="wigley.surface.json")


@pytest.mark.parametrize("name", list(STORED))
def test_rule_b_a_result_with_no_stored_ratio_has_no_index_and_the_hangar_says_why(name):
    """The three real results (made before `9e0bdc7`: no `refinement_ratio`, indices at the nominal 2). Before: trusted, spreads 0.120, 0.157, 0.105."""
    s = geom.SAMPLES[name]
    res = json.loads((REAL / STORED[name]).read_text())
    assert "refinement_ratio" not in res
    h = {"fs" if name == "wigley" else "cfd": res}
    v = vehicle.build(s["kind"], s["make"](), s["spec"], h)
    assert mission.drag_sigma(v) == EST
    w = hangar.grid_warning(h)
    assert w.startswith("CFD grid study not usable: this robot's CFD was run before the grid ratio was stored") and "run its setup again" in w
    assert "the spread of an estimate" in w
    v = vehicle.build(s["kind"], s["make"](), s["spec"], {k: dict(r, refinement_ratio=2.0) for k, r in h.items()})     # the same study with its ratio
    assert mission.drag_sigma(v) < EST and hangar.grid_warning({k: dict(r, refinement_ratio=2.0) for k, r in h.items()}) is None


def test_rule_b_every_reader_goes_through_the_one_rule():
    kind, mesh, spec, ext = quad()
    inc = dict(incidence(coarse=1.02), rho=ext["rho"], speed=ext["speed"])
    v = vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": inc})
    assert all(np.isfinite(c[3]) for c in v.drag.values()) and v.limits["aoa_gci"] == 0.1 and np.isfinite(v.limits["lift_gci"])
    ext.pop("refinement_ratio")
    inc.pop("refinement_ratio")
    v = vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": inc})
    assert all(c[3] == INF for c in v.drag.values()) and v.limits["aoa_gci"] == INF and v.limits["lift_gci"] == INF
    for bad in (None, "2", True, float("nan"), float("inf")):
        assert vehicle.grid_index(dict(refinement_ratio=bad), 0.05) == INF
    assert vehicle.grid_index(dict(refinement_ratio=1.3), 0.05) == 0.05 and vehicle.grid_index(dict(refinement_ratio=1.3), None) == INF


def test_rule_b_only_the_study_without_a_ratio_is_named():
    """An incidence study without its ratio beside an on-axis study with one: still no index, still the cause named."""
    kind, mesh, spec, ext = quad()
    inc = dict(incidence(coarse=1.02), rho=ext["rho"], speed=ext["speed"])
    inc.pop("refinement_ratio")
    assert "run its setup again" in hangar.grid_warning({"cfd": ext, "cfd_aoa": inc})
    inc["refinement_ratio"] = 1.25
    assert hangar.grid_warning({"cfd": ext, "cfd_aoa": inc}) is None


# ---------------------------------------------------------------------------------------------------------- surprise 2: the incidence study's mesh is kept
def test_s2_a_new_incidence_study_keeps_its_cell_count_and_mesh_check(tmp_path, monkeypatch):
    """Through `hangar.run` (BEM and FEA skipped, the two CFD studies stood in for by results of their shape). Before: `mesh` became the string "full"."""
    s = geom.SAMPLES["torpedo"]
    s["make"]().export(tmp_path / "mesh.stl")
    (tmp_path / "spec.json").write_text(json.dumps(dict(s["spec"], kind="uuv")))
    ext = dict(json.loads((REAL / "torpedo.external.json").read_text()), refinement_ratio=1.43)
    inc = dict(incidence(coarse=1.02), rho=ext["rho"], speed=ext["speed"], L=ext["L"], mesh=dict(cells=123456, failed_checks=2))
    monkeypatch.setattr(cfd, "cached", lambda key, stl, log, compute: compute())
    monkeypatch.setattr(cfd, "characterize_external", lambda *a, **k: json.loads(json.dumps(ext)))
    monkeypatch.setattr(cfd, "characterize_incidence", lambda *a, **k: json.loads(json.dumps(inc)))
    res = hangar.run(tmp_path, skip=("bem", "fea"))
    assert "errors" not in res
    aoa = json.loads((tmp_path / "result.json").read_text())["hangar"]["cfd_aoa"]
    assert aoa["mesh"] == dict(cells=123456, failed_checks=2) and aoa["part"] == "full"


def test_s2_build_reads_part_and_the_old_mesh_string_alike():
    """`part` == "hull" takes the hull's own spheroid added mass for the Munk term; a stored result has the same string in `mesh`."""
    kind, mesh, spec, ext = quad()
    base = dict(incidence(coarse=1.02), rho=ext["rho"], speed=ext["speed"])
    new = vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": dict(base, part="hull", mesh=dict(cells=1, failed_checks=0))})
    old = vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": dict(base, mesh="hull")})
    full = vehicle.build(kind, mesh, spec, {"cfd": ext, "cfd_aoa": dict(base, part="full")})
    km = lambda v: v.cross[1][2]                                                     # noqa: E731  (the yaw-moment table, which holds the Munk term)
    assert np.array_equal(km(new), km(old)) and not np.array_equal(km(new), km(full))
