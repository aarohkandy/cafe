"""D-1 / follow-up 10c: does trimesh 5.1.1 build a path resolver from an open binary file handle given with file_type? (a glTF whose buffer uri names a file beside it)"""
import json, os, pathlib, tempfile
import numpy as np, trimesh
root = pathlib.Path(tempfile.mkdtemp(prefix="d1h_"))
(root / "up").mkdir()
tri = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32).tobytes()
(root / "up" / "sibling.bin").write_bytes(tri); (root / "secret.bin").write_bytes(tri)
for uri in ("sibling.bin", "../secret.bin"):
    g = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}],
         "bufferViews": [{"buffer": 0, "byteLength": 36}], "buffers": [{"uri": uri, "byteLength": 36}]}
    p = root / "up" / "upload.gltf"; p.write_text(json.dumps(g))
    with open(p, "rb") as f:
        try:
            m = trimesh.load(f, file_type="gltf", force="mesh"); print(uri, "handle: LOADED", len(m.faces), "face(s)  (a resolver was built from the handle's name)")
        except Exception as e:
            print(uri, "handle: refused", type(e).__name__, str(e)[:80])
# OBJ mtllib via a handle
(root / "up" / "mat.mtl").write_text("newmtl a\nKd 1 0 0\n")
(root / "up" / "m.obj").write_text("mtllib mat.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl a\nf 1 2 3\n")
opened = []
real = open
import builtins
def spy(file, *a, **k):
    opened.append(str(file)); return real(file, *a, **k)
builtins.open = spy
try:
    with real(root / "up" / "m.obj", "rb") as f:
        m = trimesh.load(f, file_type="obj", force="mesh")
finally:
    builtins.open = real
print("obj handle: loaded", len(m.faces), "face(s); files opened by name:", [pathlib.Path(o).name for o in opened])
