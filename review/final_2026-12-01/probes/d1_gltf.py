"""D-1: does geom.load follow a glTF buffer uri (and an OBJ mtllib) to a file outside the upload's folder? Run on the worker's image (trimesh 5.1.1)."""
import base64, json, pathlib, struct, tempfile, io
import numpy as np, trimesh
from cafe import geom

root = pathlib.Path(tempfile.mkdtemp(prefix="d1_", dir=str(pathlib.Path.home() / "cafe" / "tmp") if (pathlib.Path.home() / "cafe" / "tmp").exists() else None))
print("work dir", root)
(root / "up").mkdir()
# one triangle: 3 float32 vertices (36 bytes) in a file OUTSIDE the upload folder
tri = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32).tobytes()
(root / "secret.bin").write_bytes(tri)
gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}],
        "bufferViews": [{"buffer": 0, "byteLength": 36}],
        "buffers": [{"uri": "../secret.bin", "byteLength": 36}]}
p = root / "up" / "upload.gltf"
p.write_text(json.dumps(gltf))
try:
    m = geom._read(p)
    print("LOADED the outside file:", len(m.faces), "face(s)", m.vertices.tolist())
except Exception as e:
    print("REFUSED:", type(e).__name__, e)
# a data: uri still works?
gltf["buffers"] = [{"uri": "data:application/octet-stream;base64," + base64.b64encode(tri).decode(), "byteLength": 36}]
p.write_text(json.dumps(gltf))
try:
    m = geom._read(p); print("data: uri gltf loads:", len(m.faces), "face(s)")
except Exception as e:
    print("data: uri gltf REFUSED:", type(e).__name__, e)
# a good single-file GLB and an STL
box = trimesh.creation.box((1, 2, 3))
for ext in ("glb", "stl"):
    q = root / "up" / f"good.{ext}"; box.export(q)
    try:
        m = geom._read(q); print(ext, "loads:", len(m.faces), "faces", m.extents.tolist())
    except Exception as e:
        print(ext, "REFUSED:", type(e).__name__, e)
# OBJ with an mtllib outside
(root / "mat.mtl").write_text("newmtl a\nKd 1 0 0\n")
(root / "up" / "m.obj").write_text("mtllib ../mat.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl a\nf 1 2 3\n")
try:
    m = geom._read(root / "up" / "m.obj"); print("obj loads:", len(m.faces), "face(s); material:", type(getattr(m.visual, "material", None)).__name__, getattr(getattr(m.visual, "material", None), "name", None))
except Exception as e:
    print("obj REFUSED:", type(e).__name__, e)
