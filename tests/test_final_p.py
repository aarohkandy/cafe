"""Final review (2026-12-01), batch P: the pre-mission simulator. One test per fix; each failed on the unchanged code (`mission-story`, 8d137f7)."""
import importlib
import json
import re

import numpy as np
import pytest

import cafe.receipts as R
from cafe.pm import budget, pipeline, report, stage1, whatif
from cafe.pm.env import perturb, tao
from cafe.pm.env.protocol import AnalyticEnv
from cafe.pm.physics import glider
from cafe.pm.stats import sequential
from tests.fixtures import pm_run
from tests.test_pipeline import (  # noqa: F401  (data, fake_stage1 and table are fixtures)
    cheap_plan, data, fake_stage1, run_stage, synthetic_ctx, table)
from tests.test_platform_required import _leaf, copy_of
from tests.test_report import edit_json, load, plain
from tests.test_round16_report import data_dir  # noqa: F401  (autouse)
from tests.test_uas import G, axis_angle, sim_with

coare = importlib.import_module("cafe.pm.env.coare")
AIR = dict(t=301.15, rh=0.98, sst=301.15, p=101000.0, lat=0.0)        # near-saturated air at the sea temperature, the pressure in Pa as `_air_at` gives it


# ------------------------------------------------------------------ H-1, H-2: the mooring humidity


def test_h1_the_mooring_lift_gives_qair_the_pressure_in_mb_so_saturated_air_at_the_sea_temperature_lifts_as_neutral(monkeypatch):
    """`coare.qair` takes mb; `wind_to_10m` gave it the mooring's 101000 Pa, so the air was about 75 times too dry and COARE lifted a 6 m/s wind at 4 m by
    1.0541 where near-neutral air (zeta(4 m) +0.002) lifts it as the neutral log profile does, 1.0785."""
    c, log = float(tao.wind_to_10m(6.0, 4.0, "coare", AIR)), float(tao.wind_to_10m(6.0, 4.0))
    assert c / log == pytest.approx(1.0, abs=0.005)                        # 0.12 % now; -2.3 % with the pressure in Pa
    seen = []
    real = coare.qair
    monkeypatch.setattr(coare, "qair", lambda tc, p, rh: (seen.append(np.asarray(p, float)), real(tc, p, rh))[1])
    tao.wind_to_10m(np.array([6.0, 7.0]), 4.0, "coare", AIR)
    assert len(seen) == 1 and np.allclose(seen[0], 1010.0)


def test_h2_the_receipts_lift_the_humid_air_with_the_pressure_in_mb_and_the_docstring_states_the_measured_gap():
    """The receipts' context row (80 % humidity, air = SST, 6 m/s) was 1.0540 with the Pa pressure; with mb it is 1.0684, 0.9 % under the neutral lift,
    where the docstring and the row's source said 2 to 3 %."""
    R.OUT.clear()
    tao.receipts()
    row = next(r for r in R.OUT if r["claim"].startswith("wind lift 4 m -> 10 m at 6 m/s: COARE with 80 % humidity"))
    assert row["value"] == pytest.approx(1.0684, abs=2e-4)
    gap = f"{(row['reference'] / row['value'] - 1) * 100:.1f}"
    assert gap == "0.9" and f"by {gap} % at 6 m/s with 80 % humidity" in " ".join(tao.__doc__.split()) and f"about {gap} % smaller" in row["source"]
    assert "2-3 %" not in tao.__doc__


# ------------------------------------------------------------------ F-2: the 3-D wind test


class Env2D(AnalyticEnv):
    """A gridded environment with the switch and no 3-D fields: `GriddedEnv` without `orca/wrf3d.zarr` (`use_3d` True, `w3` None)."""
    use_3d = True
    w3 = None


def test_f2_the_3d_wind_test_asks_for_the_fields_and_the_switch_and_a_wrapper_forwards_both():
    env = Env2D()
    assert not whatif.has_3d_wind(env) and not whatif.has_3d_wind(AnalyticEnv())
    env.w3 = {}
    assert whatif.has_3d_wind(env)
    env.use_3d = False
    assert not whatif.has_3d_wind(env)
    wrapped = object.__new__(perturb.PerturbedEnv)                           # PerturbedEnv hands what it does not override to the env it wraps
    wrapped.env = Env2D()
    wrapped.env.w3 = {}
    assert whatif.has_3d_wind(wrapped)
    with whatif.wind_2d(Env2D(), "uas"):
        pass
    no3d = Env2D()
    with whatif.wind_2d(no3d, "uas"):
        assert no3d.use_3d is True                                          # nothing to switch off: left alone (it was switched before)


def test_f2_without_3d_fields_the_uas_base_row_of_the_training_table_is_the_runs_own(tmp_path, table, fake_stage1, monkeypatch):  # noqa: F811
    """DECISIONS 1098 rebuilds the UAS base row from one batch only when the environment has the 3-D wind; every gridded environment passed the old test."""
    env = Env2D()
    ctx = cheap_plan(synthetic_ctx(tmp_path, 48), 10.0)
    ctx._env = env
    calls, real = [], stage1.run_batch

    def run_batch(mission, e, members, seed, pri, marg, scales=None):
        calls.append([v["id"] for v in mission["vehicles"]])
        b = real(mission, e, members, seed, pri, marg, scales)
        return dict(vehicles={v["id"]: b["vehicles"][v["id"]] for v in mission["vehicles"]})       # a solo mission has only its own vehicle
    monkeypatch.setattr(stage1, "run_batch", run_batch)
    run_stage(pipeline.s_emulator, ctx, "emulator")
    df = whatif.read_table(table)
    assert calls == [] and df[df["vehicle"] == "uas"].iloc[0]["n_members"] == 48 and env.use_3d is True


# ------------------------------------------------------------------ F-1, H-4: the report


@pytest.fixture
def run(tmp_path):
    d = tmp_path / "run"
    d.mkdir()
    return d


def test_f1_the_contribution_table_has_a_caption_that_says_what_a_yes_means(run):
    m, plan = pm_run.make_run(run)
    report.write(run, m, plan)
    h = (run / "report" / "index.html").read_text()
    cap = f"<p>{report.html.escape(report.CONTRIB_CAPTION)}</p>"
    assert h.index(cap) + len(cap) == h.index("<div class=scroll><table><tr><th>Vehicle or link<th>CFD<th>FEA<th>Emulator</tr>")
    assert "it does not change the verdict" in report.CONTRIB_CAPTION and not re.search(r"\d", report.CONTRIB_CAPTION.replace("stage 1b", ""))
    assert report.check_rendered(load(run), h) == []


def test_h4_the_failed_members_are_counted_once_per_vehicle_not_listed_under_every_window(run):
    """`s_windows` writes the same list into every window of a vehicle; the page printed all of it after each window (468 instants, three times)."""
    m, plan = pm_run.make_run(run)
    times = [pm_run.T0 + 3600.0 * h for h in (30, 14, 20)]
    edit_json(run / "windows" / "windows.json", lambda d: [w.update(basis=pm_run.BASIS[True], failed_at=sorted(times)) for w in d["glider_eq"]])
    report.write(run, m, plan)
    h = (run / "report" / "index.html").read_text()
    t = plain(h)
    assert "3 members failed in all, the first at 2023-03-02 02:00:00Z and the last at 2023-03-02 18:00:00Z." in t
    assert "2023-03-02 08:00:00Z" not in t and t.count("2023-03-02 18:00:00Z") == 1 and "those members failed at" not in t
    assert report.check_rendered(load(run), h) == [] and report.check_traceability(load(run)) == []


# ------------------------------------------------------------------ G-1: the SITL accelerometer


def test_g1_the_sitl_accelerometer_is_sent_in_the_body_frame_whatever_the_attitude():
    """Facing north and accelerating east at 2 m/s2: forward 0, right 2, down -g (FRD). The world vector was sent: forward 2, right 0."""
    s = sim_with(axis_angle([0, 0, 1], 90), sf=(2.0, 0.0, G))
    assert np.allclose(json.loads(s.reply())["imu"]["accel_body"], [0.0, 2.0, -G], atol=1e-6)
    s = sim_with(axis_angle([0, 1, 0], 20), sf=(0.0, 0.0, G / np.cos(np.radians(20.0))))      # facing east, nose 20 deg down: the thrust axis tilted
    a = json.loads(s.reply())["imu"]["accel_body"]
    assert np.allclose(a, [-G * np.tan(np.radians(20.0)), 0.0, -G], atol=1e-6)


# ------------------------------------------------------------------ G-3: a Slocum pitch the model cannot fly


@pytest.mark.parametrize("pitch", [65.0, 89.0, 0.01])
def test_g3_a_slocum_pitch_outside_the_flown_range_is_refused_at_load_naming_the_field(tmp_path, pitch):
    with pytest.raises(ValueError, match=r"slocum\.yaml:params\.pitch_deg: .* must be a finite number from 0\.05 to 60"):
        glider.load_platform(copy_of(tmp_path, "slocum", _leaf(None, "pitch_deg", pitch)))


def test_g3_the_shipped_slocum_and_a_seaglider_above_60_degrees_still_load(tmp_path):
    assert glider.load_platform("slocum")["pitch_deg"] == 26.0
    assert glider.load_platform(copy_of(tmp_path, "slocum", _leaf(None, "pitch_deg", 60.0)))["pitch_deg"] == 60.0
    assert glider.load_platform(copy_of(tmp_path, "seaglider", _leaf(None, "pitch_deg", 65.0)))["pitch_deg"] == 65.0
    P = glider.load_platform(copy_of(tmp_path, "slocum", _leaf(None, "pitch_deg", 60.0)))
    assert bool(glider.slocum_steady(1027.0, 0.0, 0.0, 200.0, 60.0, P).ok)                  # the bound itself flies


# ------------------------------------------------------------------ G-4: the ensemble's minimum size


def test_g4_the_ensemble_stop_docstring_gives_the_minimum_sizes_the_budgets_have():
    doc = " ".join(sequential.ensemble_stop.__doc__.split())
    assert budget.N_MIN == {"ci": 8, "quick": 32, "4h": 73, "overnight": 73}
    assert "73 for 4h and overnight, 32 for quick, 8 for ci" in doc and "outside --budget quick" not in doc
