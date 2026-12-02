"""Final review, batch V: the web server (D-1, D-3, D-4, D-5, D-6, D-7, D-8, D-9, D-10, B-2 and L-1).

Every test fails on the tree at 8d137f7 and passes with the change; the guard tests (a good file still loads, a good body is still taken) pass on both.
The routes are called as functions (the worker's image has no httpx, so no `TestClient`), the way `tests/test_round23_d.py` does; the middleware is driven by
a bare ASGI call."""
import asyncio
import datetime as dt
import gzip
import inspect
import io
import json
import pathlib
import subprocess
import threading
import time
import types

import numpy as np
import pytest
import trimesh
from fastapi import HTTPException
from starlette.datastructures import UploadFile

from cafe import atomic, geom, live, worker


def app():
    from cafe import app as a
    return a


def refused(fn, *args, code=400, **kw):
    with pytest.raises(HTTPException) as e:
        fn(*args, **kw)
    assert e.value.status_code == code
    return e.value.detail


# ---------------------------------------------------------------------------------------------------------- D-1: a model is loaded from its bytes
TRI = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32).tobytes()


def gltf(uri):
    return {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}],
            "bufferViews": [{"buffer": 0, "byteLength": 36}], "buffers": [{"uri": uri, "byteLength": 36}]}


def data_uri():
    import base64
    return "data:application/octet-stream;base64," + base64.b64encode(TRI).decode()


@pytest.fixture
def up(tmp_path):
    (tmp_path / "up").mkdir()
    (tmp_path / "secret.bin").write_bytes(TRI)
    (tmp_path / "up" / "sibling.bin").write_bytes(TRI)
    return tmp_path


@pytest.mark.parametrize("uri", ["sibling.bin", "../secret.bin", "SECRET_ABS"], ids=["a file beside it", "a file outside its folder", "an absolute path"])
def test_d1_a_gltf_buffer_that_names_another_file_is_refused(up, uri):
    """Before: the file beside the upload was read through trimesh's path resolver (1 face loaded); the other two were refused only by the trimesh version's own
    rule, with trimesh's words."""
    uri = str(up / "secret.bin") if uri == "SECRET_ABS" else uri
    p = up / "up" / "upload.gltf"
    p.write_text(json.dumps(gltf(uri)))
    with pytest.raises(ValueError, match="reads its data from another file"):
        geom._read(p)


@pytest.mark.parametrize("text", ["[1, 2]", "{\"buffers\": 5}", "not json", "{\"buffers\": [5, null]}"])
def test_d1_a_gltf_that_is_not_the_shape_the_check_reads_is_left_to_trimesh_to_refuse(up, text, monkeypatch):
    """The check reads `buffers[*].uri`; a file of another shape must reach trimesh (which says what is wrong with it), not die in the check."""
    class Reached(Exception):
        pass

    monkeypatch.setattr(trimesh, "load", lambda *a, **k: (_ for _ in ()).throw(Reached()))
    p = up / "up" / "upload.gltf"
    p.write_text(text)
    with pytest.raises(Reached):
        geom._read(p)


def test_d1_trimesh_is_given_bytes_never_a_path(up, monkeypatch):
    """The property itself, whatever the trimesh version: a path gives trimesh a resolver on the folder; bytes give it none
    (an OBJ's mtllib is never opened)."""
    seen = []
    real = trimesh.load
    monkeypatch.setattr(trimesh, "load", lambda f, **kw: (seen.append(f), real(f, **kw))[1])
    p = up / "up" / "m.obj"
    p.write_text("mtllib ../secret.bin\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    assert len(geom._read(p).faces) == 1
    assert len(seen) == 1 and isinstance(seen[0], io.BytesIO)


def test_d1_a_good_model_of_each_kind_still_loads(up):
    box = trimesh.creation.box((1, 2, 3))
    for ext in ("glb", "stl", "ply", "obj", "off", "3mf"):
        p = up / "up" / f"good.{ext}"
        try:
            box.export(p)
        except Exception:                                    # a format this trimesh cannot write is not the test's subject
            continue
        assert sorted(geom._read(p).extents.round(3)) == [1.0, 2.0, 3.0], ext
    p = up / "up" / "upload.gltf"
    p.write_text(json.dumps(gltf(data_uri())))
    assert len(geom._read(p).faces) == 1                      # an inline (data:) buffer is one file


def test_d1_a_cad_file_is_meshed_in_a_temporary_folder_that_is_removed(tmp_path, monkeypatch):
    """The folder of `mkdtemp` with its `m.stl` was never removed (D-3); it is a `TemporaryDirectory` now, and the mesh is read before it goes."""
    seen = []

    def fake_run(cmd, **kw):
        out = pathlib.Path(cmd[2].split("gmsh.write(")[1].rstrip(")").strip("'"))
        seen.append((out, kw))
        trimesh.creation.box((1, 2, 3)).export(out)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    src = tmp_path / "upload.step"
    src.write_text("x")
    assert sorted(geom._read(src).extents.round(3)) == [1.0, 2.0, 3.0]
    out, kw = seen[0]
    assert not out.exists() and not out.parent.exists()
    assert kw["timeout"] == geom.CAD_TIMEOUT_S == 300


def test_d3_a_cad_file_that_gmsh_cannot_mesh_in_time_is_a_clear_refusal(tmp_path, monkeypatch):
    def hang(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(subprocess, "run", hang)
    src = tmp_path / "upload.step"
    src.write_text("x")
    with pytest.raises(ValueError, match=r"upload\.step: gmsh took longer than 300 s"):
        geom._read(src)


def gmsh_paths(cmd):
    """The input and output paths a fake gmsh run was given (they are in the program text, as the real ones are)."""
    code = cmd[2]
    return pathlib.Path(code.split("importShapes(")[1].split(")")[0].strip("'")), pathlib.Path(code.split("gmsh.write(")[1].rstrip(")").strip("'"))


def test_d9_a_cad_failure_carries_gmsh_s_last_lines_and_no_server_path(tmp_path, monkeypatch):
    """Before: a CalledProcessError whose text is the whole inline program. Follow-up 11: gmsh's own words can name the input, the temporary output and other
    paths of the server; no directory of it may reach the reply."""
    src = tmp_path / "designs" / "x-1" / "upload.step"
    src.parent.mkdir(parents=True)
    src.write_text("x")
    seen = []

    def bad(cmd, **kw):
        i, out = gmsh_paths(cmd)
        seen.append(out)
        err = ("Traceback (most recent call last):\n  File \"<string>\", line 3\n"
               f"Exception: Could not import {i}: no solids in the file; wrote nothing to {out}; "
               f"plugin /opt/gmsh/lib/occ.so failed ({i.parent}/..) " + "z" * 600 + "\n")
        raise subprocess.CalledProcessError(1, cmd, "", err)

    monkeypatch.setattr(subprocess, "run", bad)
    with pytest.raises(ValueError) as e:
        geom._read(src)
    msg = str(e.value)
    assert "no solids in the file" in msg and "import gmsh" not in msg
    assert str(tmp_path) not in msg and str(seen[0].parent) not in msg and "/opt/gmsh" not in msg and "/" not in msg.split("gmsh could not read it")[1]
    assert len(msg) < 450


def test_d3_a_cad_mesh_over_the_size_cap_is_refused_before_it_is_read(tmp_path, monkeypatch):
    """Follow-up 10a: the upload cap says nothing of the STL gmsh writes from a small STEP file."""
    app()                                                    # the route module reads the cap when it is imported: import it before the cap is lowered
    monkeypatch.setattr(geom, "MAX_MODEL_BYTES", 2 << 20)

    def fake_run(cmd, **kw):
        gmsh_paths(cmd)[1].write_bytes(b"x" * ((2 << 20) + 1))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(trimesh, "load", lambda *a, **k: pytest.fail("a model over the cap was parsed"))
    src = tmp_path / "upload.step"
    src.write_text("x")
    with pytest.raises(ValueError, match=r"upload\.step: the model is 2 MB as triangles, over the 2 MB the server reads"):
        geom._read(src)
    assert app().MAX_UPLOAD == 200 * 1024 * 1024


def test_d3_at_most_two_models_are_parsed_at_once(designs, tmp_path, monkeypatch):
    """Follow-up 10b: `create_design` runs in the thread pool, and each parse holds its file in memory."""
    now, peak, lock, release = [0], [0], threading.Lock(), threading.Event()
    real = geom.load

    def slow(*args, **kw):
        with lock:
            now[0] += 1
            peak[0] = max(peak[0], now[0])
        release.wait(5)
        with lock:
            now[0] -= 1
        return real(*args, **kw)

    monkeypatch.setattr(geom, "load", slow)
    stl = trimesh.creation.capsule(1.0, 0.1).export(file_type="stl")
    out = []
    threads = [threading.Thread(target=lambda: out.append(designs.create_design(upload(stl), SPEC)["status"])) for _ in range(6)]
    for t in threads:
        t.start()
    time.sleep(0.5)
    assert peak[0] == 2                                      # two are inside; four wait for them
    release.set()
    for t in threads:
        t.join(30)
    assert peak[0] == 2 and out == ["queued"] * 6


# ---------------------------------------------------------------------------------------------------------- D-3, D-9: the upload route
@pytest.fixture
def designs(tmp_path, monkeypatch):
    a = app()
    monkeypatch.setattr(a, "DESIGNS", tmp_path)
    return a


def upload(data, name="boat.stl"):
    return UploadFile(file=io.BytesIO(data), filename=name)


SPEC = json.dumps(dict(kind="uuv", power_w=50, battery_wh=500, name="x"))


def test_d3_create_design_is_a_plain_def_so_it_runs_in_the_thread_pool():
    """Before: an `async def`, which FastAPI runs on the event loop itself, so every other request waited for the parse."""
    a = app()
    assert not inspect.iscoroutinefunction(a.create_design)
    mine = [r for r in a.app.routes if getattr(getattr(r, "endpoint", None), "__module__", "") == "cafe.app"]
    assert not [r.path for r in mine if inspect.iscoroutinefunction(r.endpoint)], "a blocking route on the event loop"


def test_d3_a_model_is_stored_and_characterization_queued(designs, tmp_path):
    out = designs.create_design(upload(trimesh.creation.capsule(1.0, 0.1).export(file_type="stl"), "my boat.stl"), SPEC)
    d = tmp_path / out["id"]
    assert out["status"] == "queued" and (d / "mesh.stl").exists() and (d / "upload.stl").exists() and (d / "spec.json").exists()


def test_d3_an_upload_over_the_cap_is_a_413_and_leaves_no_folder(designs, tmp_path, monkeypatch):
    assert designs.MAX_UPLOAD == 200 * 1024 * 1024
    monkeypatch.setattr(designs, "MAX_UPLOAD", 3 << 20)
    detail = refused(designs.create_design, upload(b"x" * ((3 << 20) + 1)), SPEC, code=413)
    assert "over 3 MB" in detail and list(tmp_path.iterdir()) == []
    assert designs.create_design(upload(trimesh.creation.capsule(1.0, 0.1).export(file_type="stl")), SPEC)["status"] == "queued"      # under the cap: taken


def test_d9_an_unreadable_model_names_the_uploaded_file_and_not_the_server_path(designs, tmp_path):
    detail = refused(designs.create_design, upload(b"not a model at all", "my boat.stl"), SPEC)
    assert "my boat.stl" in detail and "upload.stl" not in detail and str(tmp_path) not in detail and list(tmp_path.iterdir()) == []


def test_d9_a_cad_failure_says_what_gmsh_said(designs, tmp_path, monkeypatch):
    def bad(cmd, **kw):
        i, out = gmsh_paths(cmd)
        raise subprocess.CalledProcessError(1, cmd, "", f"Exception: surface 7 has no area in {i} (see {out})\n")

    monkeypatch.setattr(subprocess, "run", bad)
    detail = refused(designs.create_design, upload(b"ISO-10303", "part.step"), SPEC)
    assert "part.step" in detail and "surface 7 has no area" in detail and "upload.step" not in detail and list(tmp_path.iterdir()) == []
    assert str(tmp_path) not in detail and "tmp" not in detail.replace("temporary", "")


# ---------------------------------------------------------------------------------------------------------- D-4: re-run, delete and the worker
def design(tmp_path, did, state, **spec):
    d = tmp_path / did
    d.mkdir()
    atomic.write_json(d / "spec.json", dict(name=did, kind="uuv", **spec))
    atomic.write_json(d / "status.json", dict(state=state))
    return d


@pytest.mark.parametrize("state", ["queued", "running"])
def test_d4_a_design_that_is_queued_or_running_cannot_be_re_run(designs, tmp_path, state):
    """Before: `queued` was written over whatever it was, so a running design's re-run was lost, or the worker marked a finished one failed."""
    d = design(tmp_path, "x", state)
    assert "already waiting or being characterized" in refused(designs.rerun_design, "x", code=409)
    assert json.loads((d / "status.json").read_text()) == dict(state=state)


@pytest.mark.parametrize("state, said", [("queued", "waiting to be characterized"), ("running", "being characterized right now")])
def test_d4_a_design_that_is_queued_or_running_cannot_be_deleted(designs, tmp_path, state, said):
    d = design(tmp_path, "x", state)
    assert said in refused(designs.delete_design, "x", code=409) and d.exists()


@pytest.mark.parametrize("state", ["done", "failed"])
def test_d4_a_finished_design_can_still_be_re_run_and_deleted(designs, tmp_path, state):
    d = design(tmp_path, "x", state)
    assert designs.rerun_design("x")["status"] == "queued"
    atomic.write_json(d / "status.json", dict(state=state))
    assert designs.delete_design("x") == {"deleted": "x"} and not d.exists()


class Stop(Exception):
    pass


def test_d4_the_worker_survives_a_folder_deleted_between_its_look_and_its_write(tmp_path, monkeypatch):
    """Before: `FileNotFoundError` out of `write_json` ended `main()`, and no job of any kind started until the worker was restarted."""
    import shutil
    monkeypatch.setattr(worker, "WORK", tmp_path)
    for k in worker.KINDS:
        (tmp_path / k).mkdir()
    gone, kept = design(tmp_path / "designs", "gone", "queued"), design(tmp_path / "designs", "kept", "queued")
    started = []
    real = atomic.write_json

    def write(path, obj):
        if path.parent == gone and obj.get("state") == "running":
            shutil.rmtree(gone)                                    # a user's delete lands between the worker's look and its write
        return real(path, obj)

    monkeypatch.setattr(atomic, "write_json", write)
    monkeypatch.setattr(worker.subprocess, "Popen", lambda cmd, **kw: started.append(cmd[-1]) or types.SimpleNamespace(poll=lambda: None))
    monkeypatch.setattr(worker.time, "sleep", lambda s: (_ for _ in ()).throw(Stop()))
    with pytest.raises(Stop):                                      # the loop reached its sleep: it did not die on the missing folder
        worker.main()
    assert started == [str(kept)] or started == []                 # `designs` has one slot: the vanished folder is skipped, the other may or may not be first
    assert not gone.exists()


def test_d4_a_folder_that_vanishes_before_the_sort_is_skipped_too(tmp_path):
    assert worker._mtime(tmp_path / "nothing") == 0.0 and worker._mtime(tmp_path) > 0


# ---------------------------------------------------------------------------------------------------------- D-5, D-6, B-2: check_fleet and the times
@pytest.fixture
def fleet(tmp_path, monkeypatch):
    a = app()
    monkeypatch.setattr(a, "DESIGNS", tmp_path)
    for did, kind in (("q", "uav"), ("b", "usv"), ("u", "uuv")):
        d = tmp_path / did
        d.mkdir()
        (d / "status.json").write_text('{"state": "done"}')
        (d / "spec.json").write_text(json.dumps(dict(kind=kind)))
    drone = lambda i, dsg="b", **kw: dict(id=i, design=dsg, start=[1.0, 2.0, 3.0], legs=[dict(type="hold", minutes=5)], **kw)       # noqa: E731
    return a, drone, dict(t0="2023-03-07T17:00:00", drones=[drone("a")])


def test_d5_a_cleared_within_box_names_the_step(fleet):
    """Before: `tol_m: 0` was accepted, and every run of the mission failed "hold error over 0 m" (a NO-GO)."""
    a, drone, good = fleet
    legs = [dict(type="goto", to=[1.0, 2.0, 3.0]), dict(type="hold", minutes=5, tol_m=0)]
    detail = refused(a.check_fleet, dict(good, drones=[dict(drone("a"), legs=legs)]))
    assert detail.startswith("a: step 2 (hold): the 'within ... m' distance must be a number above 0") and "empty box" in detail


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), "5", None, True, [5]], ids=repr)
def test_d5_tol_m_is_a_finite_number_above_0(fleet, bad):
    a, drone, good = fleet
    for t in ("goto", "hold", "follow"):
        leg = dict(type=t, tol_m=bad, minutes=5, to=[1.0, 2.0, 3.0], target="b")
        assert "'within ... m'" in refused(a.check_fleet, dict(good, drones=[dict(drone("a"), legs=[leg]), drone("b")]))


def test_d5_a_good_tol_m_and_no_tol_m_are_taken(fleet):
    a, drone, good = fleet
    for kw in (dict(), dict(tol_m=0.5), dict(tol_m=100)):
        assert a.check_fleet(dict(good, drones=[dict(drone("a"), legs=[dict(type="hold", minutes=5, **kw)])]))


@pytest.mark.parametrize("bad", [1.5, -0.01, 0.81, 100, float("nan"), float("inf"), "0.15", None, True], ids=repr)
def test_d5_the_reserve_is_from_0_to_0_8(fleet, bad):
    """Before: `reserve: 1.5` (150 % typed in the page's box) made every run "under 150% battery reserve"; a negative one switched the rule off."""
    a, drone, good = fleet
    assert "reserve must be a number from 0 to 0.8" in refused(a.check_fleet, dict(good, reserve=bad))


@pytest.mark.parametrize("ok", [0, 0.0, 0.15, 0.8, 1e-9], ids=repr)
def test_d5_the_reserve_it_took_it_takes(fleet, ok):
    a, drone, good = fleet
    assert a.check_fleet(dict(good, reserve=ok))


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), "fast", True, [3]], ids=repr)
def test_d5_a_drones_speed_is_finite_and_above_0_when_given(fleet, bad):
    a, drone, good = fleet
    assert "a: speed must be a number above 0" in refused(a.check_fleet, dict(good, drones=[drone("a", speed=bad)]))


def test_d5_a_drones_speed_it_took_it_takes(fleet):
    a, drone, good = fleet
    assert a.check_fleet(dict(good, drones=[drone("a", speed=2.5)])) and a.check_fleet(dict(good, drones=[drone("a", speed=None)]))


@pytest.mark.parametrize("field", ["from_min", "until_min"])
@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), "soon", True, [1]], ids=repr)
def test_d5_a_links_window_is_finite_and_not_negative(fleet, field, bad):
    a, drone, good = fleet
    body = dict(good, drones=[drone("a"), drone("b")], links=[dict(a="a", b="b", max_m=100.0, **{field: bad})])
    assert f"link a-b: {field} must be a number of minutes, 0 or more" in refused(a.check_fleet, body)


@pytest.mark.parametrize("bad", [5, "0,0,5", [0, 0], [0, 0, 0, 0], [0, 0, "5"], [0, 0, float("nan")], [0, 0, True], None], ids=repr)
def test_d5_a_follow_offset_is_three_finite_numbers(fleet, bad):
    """Before: any `offset` was accepted, and a wrong one failed in the worker when `mission._targets` read it as three numbers."""
    a, drone, good = fleet
    leg = dict(type="follow", target="b", minutes=5, offset=bad)
    assert "a: step 1 (follow): offset must be three numbers" in refused(a.check_fleet, dict(good, drones=[dict(drone("a"), legs=[leg]), drone("b")]))


def test_d5_a_follow_offset_it_took_it_takes(fleet):
    a, drone, good = fleet
    for kw in (dict(), dict(offset=[0, 0, 30]), dict(offset=[-5.5, 2, 0])):
        assert a.check_fleet(dict(good, drones=[dict(drone("a"), legs=[dict(type="follow", target="b", minutes=5, **kw)]), drone("b")]))


def test_d5_a_links_window_it_took_it_takes(fleet):
    a, drone, good = fleet
    for kw in (dict(), dict(from_min=0, until_min=22), dict(from_min=5.5), dict(until_min=None, from_min=None)):
        assert a.check_fleet(dict(good, drones=[drone("a"), drone("b")], links=[dict(a="a", b="b", max_m=100.0, **kw)]))


@pytest.mark.parametrize("bad", [1.5, -1, "x", True, False, None, [1], {"a": 1}, float("nan")], ids=repr)
def test_d6_a_seed_is_a_whole_number_not_negative(fleet, bad):
    """Before: a text or fractional seed was accepted and failed in `np.random.default_rng` (a 500 from /api/live)."""
    a, drone, good = fleet
    assert "seed must be a whole number, 0 or more" in refused(a.check_fleet, dict(good, seed=bad))


@pytest.mark.parametrize("ok", [0, 1, 123456789012345678901234567890])
def test_d6_the_seed_it_took_it_takes(fleet, ok):
    a, drone, good = fleet
    assert a.check_fleet(dict(good, seed=ok))


def test_d5_a_mission_takes_at_most_12_robots(fleet):
    a, drone, good = fleet
    assert a.MAX_DRONES == live.MAX_DRONES == 12
    assert a.check_fleet(dict(good, drones=[drone(f"d{i}") for i in range(12)]))
    assert "at most 12 robots (it has 13)" in refused(a.check_fleet, dict(good, drones=[drone(f"d{i}") for i in range(13)]))


@pytest.mark.parametrize("t0", ["not a time", "2023-13-45T00:00", "", "yesterday"])
def test_d6_a_t0_that_does_not_parse_is_a_400(fleet, t0):
    a, drone, good = fleet
    assert "t0 must be a date and time such as 2023-03-07T17:00 (UTC)" in refused(a.check_fleet, dict(good, t0=t0))


@pytest.mark.parametrize("s, want", [
    ("2023-03-07T17:00:00", "2023-03-07T17:00:00"), ("2023-03-07T17:00", "2023-03-07T17:00:00"),
    ("2023-03-07T17:00:00Z", "2023-03-07T17:00:00"), ("2023-03-07T17:00:00+00:00", "2023-03-07T17:00:00"),
    ("2023-03-07T17:00:00+02:00", "2023-03-07T15:00:00"), ("2023-03-07T17:00:00-08:00", "2023-03-08T01:00:00")])
def test_d6_a_time_with_a_zone_is_converted_to_utc_and_made_naive(s, want):
    """Before: an aware `t0` was a TypeError (`can't subtract offset-naive and offset-aware datetimes`) at the first lookup in the weather catalogue."""
    t = app()._utc_naive(s)
    assert t.tzinfo is None and t.isoformat() == want


def test_d6_every_route_that_takes_a_time_goes_through_the_one_reading(fleet, monkeypatch, tmp_path_factory):
    a, drone, good = fleet
    aware = dict(good, t0="2023-03-07T17:00:00+02:00")
    # missions
    root = tmp_path_factory.mktemp("r")
    monkeypatch.setattr(a, "MISSIONS", root / "missions")
    monkeypatch.setattr(a, "EMU", root / "emulations")
    (root / "missions").mkdir(), (root / "emulations").mkdir()
    mid = a.create_mission(aware)["id"]
    assert json.loads((root / "missions" / mid / "mission.json").read_text())["t0"] == "2023-03-07T15:00:00"
    # emulations: a new body, and a stored mission with a zone in it
    eid = a.create_emulation(aware)["id"]
    assert json.loads((root / "emulations" / eid / "emulation.json").read_text())["t0"] == "2023-03-07T15:00:00"
    (root / "emulations" / eid / "status.json").write_text('{"state": "done"}')
    atomic.write_json(root / "missions" / mid / "mission.json", aware)
    eid2 = a.create_emulation(dict(mission=mid))["id"]
    assert json.loads((root / "emulations" / eid2 / "emulation.json").read_text())["t0"] == "2023-03-07T15:00:00"
    # live
    got = []
    monkeypatch.setattr(live, "create", lambda body, load: (got.append(body), ("sid", {}))[1])
    a.live_create(aware)
    assert got[0]["t0"] == "2023-03-07T15:00:00"
    # the map's field and the reach map
    from cafe import env as envm, hangar
    seen = []

    def env(t0, *args, **kw):
        seen.append(t0)
        raise ValueError("stop here")

    monkeypatch.setattr(envm, "Env", env)
    refused(a.env_field, "2023-03-07T17:00:00Z", 1.0, 2.0, 3.0, 4.0)
    assert seen[-1] == dt.datetime(2023, 3, 7, 17) and seen[-1].tzinfo is None
    assert "t must be a date and time" in refused(a.env_field, "garbage", 1.0, 2.0, 3.0, 4.0)
    veh = types.SimpleNamespace(kind="usv", limits={})
    monkeypatch.setattr(hangar, "load_vehicle", lambda d: veh)
    refused(a.reach_map, "b", 1.0, 2.0, "2023-03-07T17:00:00+01:00")
    assert seen[-1] == dt.datetime(2023, 3, 7, 16) and seen[-1].tzinfo is None
    assert "t must be a date and time" in refused(a.reach_map, "b", 1.0, 2.0, "garbage")


def test_d6_a_naive_t0_is_stored_as_it_was(fleet, monkeypatch, tmp_path):
    a, drone, good = fleet
    monkeypatch.setattr(a, "MISSIONS", tmp_path / "missions")
    (tmp_path / "missions").mkdir()
    mid = a.create_mission(dict(good, name="n", t0="2023-03-07T17:00:00"))["id"]
    assert json.loads((tmp_path / "missions" / mid / "mission.json").read_text()) == dict(good, name="n", t0="2023-03-07T17:00:00")


# B-2: a quad at the ground
@pytest.mark.parametrize("start", [[1.0, 2.0], [1.0, 2.0, 0], [1.0, 2.0, 1.99], [1.0, 2.0, -3]], ids=repr)
def test_b2_a_quad_that_starts_under_2_m_is_refused(fleet, start):
    """Before: accepted, and the quad was dead in its first step: every run "hit the water", a NO-GO of 0 %."""
    a, drone, good = fleet
    detail = refused(a.check_fleet, dict(good, drones=[dict(drone("a", "q"), start=start)]))
    assert detail.startswith("a: the start is ") and "a quad must be at least 2 m up" in detail and "take-off or landing" in detail


def test_b2_a_quad_goto_under_2_m_names_the_step(fleet):
    a, drone, good = fleet
    for to in ([1.0, 2.0], [1.0, 2.0, 0], [1.0, 2.0, 1.0]):
        legs = [dict(type="hold", minutes=5), dict(type="goto", to=to)]
        assert refused(a.check_fleet, dict(good, drones=[dict(drone("a", "q"), legs=legs)])).startswith("a: step 2, the goto point is ")


def test_b2_a_quad_at_2_m_or_more_and_a_way_back_to_the_start_are_taken(fleet):
    a, drone, good = fleet
    legs = [dict(type="goto", to=[1.0, 2.0, 2.0]), dict(type="goto", to="start"), dict(type="goto", to=[1.0, 2.0, 30])]
    assert a.check_fleet(dict(good, drones=[dict(drone("a", "q"), start=[1.0, 2.0, 2], legs=legs)]))


def test_b2_a_boat_and_a_sub_at_0_are_not_quads(fleet):
    a, drone, good = fleet
    for dsg in ("b", "u"):
        legs = [dict(type="goto", to=[1.0, 2.0]), dict(type="goto", to=[1.0, 2.0, 0])]
        assert a.check_fleet(dict(good, drones=[dict(drone("a", dsg), start=[1.0, 2.0], legs=legs)]))


def test_b2_a_live_session_start_of_a_quad_is_held_to_the_same_rule(fleet, monkeypatch):
    a, drone, good = fleet
    monkeypatch.setattr(live, "create", lambda body, load: ("sid", {}))
    assert "a quad must be at least 2 m up" in refused(a.live_create, dict(good, drones=[dict(id="a", design="q", start=[1.0, 2.0, 0.5])]))
    assert a.live_create(dict(good, drones=[dict(id="a", design="q", start=[1.0, 2.0, 5.0])])) == dict(id="sid", state={})


def test_b2_the_reach_map_takes_a_quads_altitude_as_the_mission_does(fleet, monkeypatch):
    """Before: z = 0 (or any value below 2 m, which a mission refuses) was taken as 30 m."""
    a, drone, good = fleet
    from cafe import env as envm, hangar, reach
    monkeypatch.setattr(hangar, "load_vehicle", lambda d: types.SimpleNamespace(kind="uav", limits={}))
    asked = []
    monkeypatch.setattr(envm, "Env", lambda *args, **kw: types.SimpleNamespace(has_current=True, sources=[], frozen=False, data_time=dt.datetime(2023, 3, 7)))
    monkeypatch.setattr(reach, "reach", lambda veh, E, lat, lon, hours, zu, **kw: asked.append(zu) or dict(hours=[[1.0]], outside_cells=0))
    t = "2023-03-07T17:00:00"
    assert "a quad must be at least 2 m up" in refused(a.reach_map, "q", 1.0, 2.0, t, z=0.0)
    assert "a quad must be at least 2 m up" in refused(a.reach_map, "q", 1.0, 2.0, t, z=1.9)
    assert asked == []
    a.reach_map("q", 1.0, 2.0, t)                       # no z given: the documented 30 m
    a.reach_map("q", 1.0, 2.0, t, z=45.0)
    a.reach_map("q", 1.0, 2.0, t, z=-12.0)              # the sign was never read for a quad
    assert asked == [30.0, 45.0, 12.0]


# ---------------------------------------------------------------------------------------------------------- D-7: the external firmware's port
def test_d7_the_log_line_names_the_instances_port_not_the_list_position(tmp_path, monkeypatch):
    """Before: `9002 + 10 * i` with `i` the drone's place in the list; the Sim listens on the instance `free_instance` chose (3 here: 0 to 2 were busy)."""
    from cafe import emulator, env as envm, hangar

    class Sim:
        def __init__(self, i, spec, veh, frame, E, t_offset):
            self.i = i

    class Booting(Exception):          # `run` reports any error as a failed status; the line is written before it
        pass

    d = tmp_path / "emulations" / "e1"
    d.mkdir(parents=True)
    (tmp_path / "designs").mkdir()
    atomic.write_json(d / "emulation.json", dict(t0="2023-03-07T17:00:00", max_hours=1, drones=[
        dict(id="ext", design="x", external=True, start=[10.0, -95.0, 0], legs=[dict(type="hold", minutes=1)])]))
    monkeypatch.setattr(envm, "Env", lambda *a, **k: object())
    monkeypatch.setattr(hangar, "load_vehicle", lambda p: types.SimpleNamespace(kind="usv"))
    monkeypatch.setattr(emulator, "free_instance", lambda taken: 3)
    monkeypatch.setattr(emulator, "Sim", Sim)
    real = atomic.write_json

    def write(p, o, **kw):
        if o.get("step") == "booting autopilots":
            raise Booting()
        return real(p, o, **kw)

    monkeypatch.setattr(atomic, "write_json", write)
    emulator.run(d)
    assert json.loads((d / "status.json").read_text())["state"] == "failed"
    log = (d / "log.txt").read_text()
    assert "ext: waiting for external firmware on udp 9032" in log and "udp 9002" not in log


# ---------------------------------------------------------------------------------------------------------- D-8: live sessions
@pytest.fixture
def blocked_world(monkeypatch):
    """`live.create` with the World stubbed to wait for a signal: the minutes a real one takes to load."""
    from cafe import env as envm
    gate, inside = threading.Event(), threading.Semaphore(0)
    monkeypatch.setattr(live, "SESSIONS", {})
    monkeypatch.setattr(live, "BUILDING", 0, raising=False)
    monkeypatch.setattr(envm, "hours_after", lambda t0: 100.0)

    def world(mission, B):
        inside.release()
        assert gate.wait(10)
        return types.SimpleNamespace(mission=mission)

    monkeypatch.setattr(live, "World", world)
    monkeypatch.setattr(live, "state", lambda w: "state")
    return gate, inside


def test_d8_concurrent_creates_cannot_pass_the_cap_together(blocked_world):
    """Before: every request that arrived while a World was loading had passed the cap check, so 6 requests gave 6 sessions."""
    gate, inside = blocked_world
    body = dict(t0="2023-03-07T17:00:00", drones=[dict(id="a", design="d", start=[1.0, 2.0, 3.0])])
    results, errors = [], []

    def go():
        try:
            results.append(live.create(body, lambda did: did)[0])
        except ValueError as e:
            errors.append(str(e))

    threads = [threading.Thread(target=go) for _ in range(live.MAX_SESSIONS + 2)]
    for t in threads:
        t.start()
    for _ in range(live.MAX_SESSIONS):
        assert inside.acquire(timeout=10)                  # four are loading their World at once
    time.sleep(0.3)
    gate.set()
    for t in threads:
        t.join(15)
    assert len(results) == len(live.SESSIONS) == live.MAX_SESSIONS and len(errors) == 2 and all("too many live sessions" in e for e in errors)
    assert live.BUILDING == 0


def test_d8_a_session_that_fails_to_build_gives_its_slot_back(blocked_world, monkeypatch):
    gate, inside = blocked_world
    gate.set()
    body = dict(t0="2023-03-07T17:00:00", drones=[dict(id="a", design="d", start=[1.0, 2.0, 3.0])])
    for _ in range(live.MAX_SESSIONS + 2):
        with pytest.raises(ValueError, match="takes 1 to 12 drones"):
            live.create(dict(body, drones=[]), lambda did: did)
    assert live.BUILDING == 0
    for _ in range(live.MAX_SESSIONS):
        live.create(body, lambda did: did)
    with pytest.raises(ValueError, match="too many live sessions"):
        live.create(body, lambda did: did)


def test_d8_reading_a_session_waits_for_its_step(monkeypatch):
    """Before: `GET /api/live/{sid}` read the world while a step was changing it."""
    a = app()
    s = dict(world="w", used=time.time(), lock=threading.Lock())
    monkeypatch.setitem(live.SESSIONS, "sid", s)
    monkeypatch.setattr(live, "state", lambda w: f"state of {w}")
    out = []
    with s["lock"]:                                         # a step is running
        t = threading.Thread(target=lambda: out.append(a.live_get("sid")))
        t.start()
        t.join(0.4)
        assert t.is_alive() and out == []
    t.join(5)
    assert out == ["state of w"]
    assert "no such live session" in refused(a.live_get, "nothing", code=404)


# ---------------------------------------------------------------------------------------------------------- D-10: example designs
def test_d10_a_sample_design_half_made_by_a_restart_is_rebuilt_at_the_next_start(tmp_path, monkeypatch):
    """Before: `if not d.exists()`: a folder with no `spec.json` was left, invisible to the list and failing every sample mission."""
    a = app()
    monkeypatch.setattr(a, "DESIGNS", tmp_path / "designs")
    monkeypatch.setattr(a, "MISSIONS", tmp_path / "missions")
    monkeypatch.setattr(a, "EMU", tmp_path / "emulations")
    (tmp_path / "designs" / "sample-tern").mkdir(parents=True)
    (tmp_path / "designs" / "sample-tern" / "mesh.stl").write_text("half")
    a._startup()
    d = tmp_path / "designs"
    assert json.loads((d / "sample-tern" / "spec.json").read_text())["sample"] is True
    assert (d / "sample-tern" / "status.json").exists() and (d / "sample-tern" / "mesh.stl").stat().st_size > 100
    names = sorted(p.name for p in d.iterdir())
    assert "sample-petrel" in names and all((d / n / "spec.json").exists() for n in names), names
    assert not (tmp_path / ".building" / "sample-tern").exists()
    before = {p: p.stat().st_mtime_ns for p in d.glob("*/spec.json")}
    a._startup()                                              # a design that is whole is left alone
    assert before == {p: p.stat().st_mtime_ns for p in d.glob("*/spec.json")}


def test_d10_a_sample_is_built_beside_the_designs_and_renamed_into_place(tmp_path):
    a = app()
    d = tmp_path / "designs" / "sample-x"
    d.parent.mkdir()                                          # `_startup` makes the folder before the samples
    seen = []

    def build(t):
        seen.append(t)
        t.mkdir(parents=True)
        (t / "spec.json").write_text("{}")
        assert not (tmp_path / "designs" / "sample-x").exists()          # nothing in the designs folder while it is half-made

    a._sample(d, build)
    assert (d / "spec.json").exists() and not seen[0].exists() and seen[0].parent.parent == tmp_path
    a._sample(d, lambda t: pytest.fail("built twice"))


def test_d10_a_build_that_dies_leaves_nothing_in_the_designs_folder(tmp_path):
    a = app()
    d = tmp_path / "designs" / "sample-x"
    d.parent.mkdir()

    def build(t):
        t.mkdir(parents=True)
        raise OSError("disk full")

    with pytest.raises(OSError):
        a._sample(d, build)
    assert not d.exists()


# ---------------------------------------------------------------------------------------------------------- L-1: the gzip middleware
def asgi_get(a, path, accept="gzip"):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        sent.append(m)

    scope = dict(type="http", asgi=dict(version="3.0"), http_version="1.1", method="GET", path=path, raw_path=path.encode(), query_string=b"", root_path="",
                 scheme="http",
                 server=("t", 80), client=("c", 1), headers=[(b"accept-encoding", accept.encode())] if accept else [])
    asyncio.run(a.app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, body


@pytest.fixture
def run(tmp_path, monkeypatch):
    a = app()
    monkeypatch.setattr(a, "MISSIONS", tmp_path)
    d = tmp_path / "m1"
    d.mkdir()
    atomic.write_json(d / "mission.json", dict(drones=[dict(id="a", design="x", legs=[])]))
    events = [dict(t=i, kind="note", text="a long sentence about what happened at this moment " * 3, lat=1.0, lon=2.0, z=3.0) for i in range(60)]
    atomic.write_json(d / "result.json", dict(drones=dict(a=dict(events=events, track=[1]))))
    return a, events


def test_l1_a_big_answer_is_gzipped_and_a_download_keeps_its_file_name(run):
    a, events = run
    status, h, body = asgi_get(a, "/api/missions/m1/events.csv")
    assert status == 200 and h["content-encoding"] == "gzip" and h["content-disposition"] == 'attachment; filename="m1-events.csv"'
    assert h["content-type"].startswith("text/csv") and int(h["content-length"]) == len(body)
    text = gzip.decompress(body).decode()
    assert text.splitlines()[0] == "robot,t_s,kind,text,lat,lon,z_m" and len(text.splitlines()) == 61 and len(body) < len(text) / 4
    status, h, plain = asgi_get(a, "/api/missions/m1/events.csv", accept="")
    assert status == 200 and "content-encoding" not in h and plain.decode() == text and h["content-disposition"] == 'attachment; filename="m1-events.csv"'


def test_l1_a_json_answer_is_gzipped_and_reads_back_the_same(run, tmp_path, monkeypatch):
    a, events = run
    monkeypatch.setattr(a, "DESIGNS", tmp_path / "designs")
    d = tmp_path / "designs" / "x"
    d.mkdir(parents=True)
    atomic.write_json(d / "spec.json", dict(name="x", kind="uuv"))
    atomic.write_json(d / "status.json", dict(state="done"))
    atomic.write_json(d / "result.json", dict(big=[round(i * 0.37, 3) for i in range(5000)]))
    status, h, body = asgi_get(a, "/api/designs/x")
    assert status == 200 and h["content-encoding"] == "gzip" and h["content-type"] == "application/json"
    assert json.loads(gzip.decompress(body))["result"]["big"][3] == 1.11
    status, h, small = asgi_get(a, "/api/designs/zzz")
    assert status == 404 and "content-encoding" not in h

# ---------------------------------------------------------------------------------------------------------- the lead: a stored design's grid warning is today's
def test_a_stored_design_shows_the_grid_warning_the_code_gives_its_stored_cfd_now():
    """The final review's rule (DECISIONS 1132): a CFD study stored with no refinement ratio has no grid index, so the mission spreads its drag as an
    estimate's. The page showed only the warnings stored when the setup last ran, so the six stored designs said nothing. Before: `_design_summary` returned
    `res["warnings"]` as stored."""
    a = app()
    study = dict(dirs={"+x": dict(gci=0.05)})
    old = dict(warnings=["no hull lift: skipped"], hangar=dict(cfd=study))
    got = a._warnings(old)
    assert got[0] == "no hull lift: skipped" and len(got) == 2 and got[1].startswith("CFD grid study not usable") and "run its setup again" in got[1]
    assert a._warnings(dict(warnings=["no hull lift: skipped"], hangar=dict(cfd=dict(study, refinement_ratio=1.3)))) == ["no hull lift: skipped"]
    stale = dict(warnings=["CFD grid study not converged: an old sentence", "x"], hangar=dict(cfd=dict(study, refinement_ratio=1.3)))
    assert a._warnings(stale) == ["x"]                                   # a stored grid sentence is replaced by what the code says now (here: nothing)
    assert a._warnings(dict(warnings=["x"])) == ["x"] and a._warnings({}) == [] and a._warnings(dict(warnings=None)) == []      # no hangar yet (a design still queued)
    kept = ["CFD grid study not converged: stored", "x"]                 # what cannot be worked out again is not taken away: no stored CFD, or one that cannot be read
    assert a._warnings(dict(warnings=kept)) == kept and a._warnings(dict(warnings=kept, hangar=dict(cfd=5))) == kept
    assert a._warnings(dict(warnings=kept, hangar=dict(cfd=dict(dirs=[1, 2])))) == kept and a._warnings(dict(warnings=kept, hangar=dict(cfd=dict(dirs={"+x": 0})))) == kept
