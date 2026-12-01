"""Final review 2026-12-01, batch F: the structure checks. C-4: a pressure load on a solid part is refused, not dropped; C-6: the quad arm is clamped where
it leaves the body. The real-solve test needs ccx and gmsh (the cafe-pm image)."""
import numpy as np
import pytest
import trimesh

from cafe import fea, geom, hangar, shapes, vehicle

BALL = trimesh.creation.icosphere(subdivisions=1, radius=0.1)
SPEC = dict(material="al6061", wall_mm=2.0, mass=5.0)
CANNED = dict(vm_p99=1e8, buckling_factor=1.6, nodes=3, applied_force=[0.0, 0.0, 0.0], field=None, u_max=0.0, frequencies_hz=[100.0])


def test_c4_fea_solve_refuses_a_pressure_load_on_a_solid_before_meshing(monkeypatch):
    """Before: the solid was meshed and solved with the pressure dropped (a zero stress)."""
    monkeypatch.setattr(fea, "mesh_body", lambda *a, **k: pytest.fail("the solid was meshed"))
    with pytest.raises(ValueError, match="solid part is not checked against pressure"):
        fea.solve(BALL, "solid", "al6061", pressure=lambda c, n: np.full(len(c), 1e5))


@pytest.mark.parametrize("kind", ["uuv", "usv"])
def test_c4_a_solid_sub_or_boat_says_it_is_not_checked_against_pressure(kind, monkeypatch, tmp_path):
    """Before: the hull case ran with no load and ended in a division by zero (the page said "FEA failed (ZeroDivisionError)")."""
    monkeypatch.setattr(fea, "solve", lambda *a, **k: pytest.fail("a solid hull was solved"))
    spec = dict(SPEC, structure="solid", design_category="C")
    with pytest.raises(ValueError, match=r"not checked against pressure.*depth limit.*hollow shell"):
        hangar.fea_cases(kind, BALL, spec, None, {}, tmp_path)


def test_c4_the_reason_is_a_not_checked_one_and_the_hangar_prints_it_without_fea_failed(monkeypatch, tmp_path):
    """The lead's follow-up to C-4: the refusal was wrapped as "structure NOT checked: FEA failed (ValueError: ...)", though no solve failed. Both refusals
    are `fea.NotChecked` (a ValueError), and `hangar.run` prints that reason as it is."""
    import inspect
    with pytest.raises(fea.NotChecked):
        fea.solve(BALL, "solid", "al6061", pressure=lambda c, n: np.full(len(c), 1e5))
    with pytest.raises(fea.NotChecked):
        hangar.fea_cases("uuv", BALL, dict(SPEC, structure="solid"), None, {}, tmp_path)
    src = inspect.getsource(hangar.run)
    assert src.index("except fea.NotChecked as e:") < src.index("FEA failed (") and 'msg = f"structure NOT checked: {e}"' in src


def quad():
    mesh, parts, hints = shapes.build("quad", shapes.defaults("quad"))
    spec = dict(geom.SAMPLES["quad"]["spec"], wheelbase=hints["wheelbase"])
    return mesh, parts, spec, vehicle.build("uav", mesh, spec)


def arm_call(monkeypatch, tmp_path, parts, real=False):
    """hangar.fea_cases for the quad with the arm case's arguments kept (and that one case really solved when `real`); the other cases are canned."""
    mesh, _, spec, veh = quad()
    got, solve = {}, fea.solve

    def spy(part, struct, mat, thickness=None, workdir=None, **kw):
        if workdir.name != "arm":
            return dict(CANNED)
        got.update(part=part, args=(struct, mat, thickness), kw=kw)
        return solve(part, struct, mat, thickness, workdir=workdir, **kw) if real else dict(CANNED)
    monkeypatch.setattr(fea, "solve", spy)
    out, _ = hangar.fea_cases("uav", mesh, spec, veh, parts, tmp_path)
    return got, out


def test_c6_the_arm_is_clamped_where_it_leaves_the_body(monkeypatch, tmp_path):
    """Before: only the first 2 % of the arm from the body's centre was clamped, so the length inside the body was a free cantilever."""
    parts = quad()[1]
    got, _ = arm_call(monkeypatch, tmp_path, parts)
    r0, r1 = hangar._ends(parts["arm"])
    u = (r1 - r0) / np.linalg.norm(r1 - r0)
    at = lambda s: got["kw"]["fixed"](np.array([r0 + s * u]))[0]
    lo, hi = parts["body"].bounds
    exit_s = min(((b - r0[i]) / u[i]) for i in range(2) for b in [hi[i]] if u[i] > 0)         # the arm leaves the box through the side it reaches first
    assert at(0.0) and at(0.5 * exit_s) and at(0.97 * exit_s)         # inside the body: held
    assert not at(1.03 * exit_s) and not at(0.5 * np.linalg.norm(r1 - r0)) and not at(np.linalg.norm(r1 - r0))      # outside: free
    assert exit_s > 0.05                                           # (the 2 % rule held 0.0045 m of it)


def test_c6_an_arm_with_no_body_part_keeps_the_two_percent_rule(monkeypatch, tmp_path):
    parts = dict(quad()[1])
    del parts["body"]
    got, _ = arm_call(monkeypatch, tmp_path, parts)
    r0, r1 = hangar._ends(parts["arm"])
    u = (r1 - r0) / np.linalg.norm(r1 - r0)
    fixed = got["kw"]["fixed"]
    assert fixed(np.array([r0]))[0] and fixed(np.array([r0 + 0.004 * u]))[0] and not fixed(np.array([r0 + 0.02 * u]))[0]


def test_c6_a_body_part_that_does_not_touch_the_arm_keeps_the_two_percent_rule(monkeypatch, tmp_path):
    parts = dict(quad()[1])
    parts["body"] = trimesh.creation.box([0.01, 0.01, 0.01])
    parts["body"].apply_translation([-1.0, -1.0, -1.0])
    got, _ = arm_call(monkeypatch, tmp_path, parts)
    r0, r1 = hangar._ends(parts["arm"])
    u = (r1 - r0) / np.linalg.norm(r1 - r0)
    fixed = got["kw"]["fixed"]
    assert fixed(np.array([r0 + 0.004 * u]))[0] and not fixed(np.array([r0 + 0.02 * u]))[0]


def test_c6_an_arm_wholly_inside_the_body_box_keeps_the_two_percent_rule(monkeypatch, tmp_path):
    """The lead's follow-up to C-6: a body part whose bounds hold the whole arm, motor end included (an uploaded design can have one), would clamp every
    node of the arm, the loaded one too. Then nothing is left free, so the old rule stands."""
    parts = dict(quad()[1])
    parts["body"] = trimesh.creation.box([5.0, 5.0, 5.0])
    got, _ = arm_call(monkeypatch, tmp_path, parts)
    r0, r1 = hangar._ends(parts["arm"])
    u = (r1 - r0) / np.linalg.norm(r1 - r0)
    fixed = got["kw"]["fixed"]
    assert fixed(np.array([r0 + 0.004 * u]))[0] and not fixed(np.array([r0 + 0.02 * u]))[0] and not fixed(np.array([r1]))[0]


def test_c6_the_arm_stress_and_deflection_fall_by_the_length_that_is_no_longer_free(monkeypatch, tmp_path):
    """Real CalculiX. Before: the arm case read what the 2 % rule gives (stress 8.28 MPa, tip 0.412 mm on the default quad); the free length is
    0.1455 m, not 0.2205 m, so the deflection (L^3) falls to about 0.29 of that and the stress to about 0.6 of it."""
    parts, real_solve = quad()[1], fea.solve
    got, out = arm_call(monkeypatch, tmp_path / "new", parts, real=True)
    r0, r1 = hangar._ends(parts["arm"])
    axis = (r1 - r0) / np.linalg.norm(r1 - r0)
    old = real_solve(parts["arm"], *got["args"][:2], got["args"][2], workdir=tmp_path / "old", point_loads=got["kw"]["point_loads"], h=got["kw"]["h"],
                    fixed=lambda nd: (nd - r0) @ axis <= 0.02 * np.linalg.norm(r1 - r0))
    new = out["cases"][0]
    assert 0.5 < new["vm_p99_mpa"] * 1e6 / old["vm_p99"] < 0.75
    assert 0.2 < new["u_max_mm"] * 1e-3 / old["u_max"] < 0.4
    assert new["reaction_N"][2] == pytest.approx(old["reaction"][2], rel=1e-3)          # the same thrust is carried
