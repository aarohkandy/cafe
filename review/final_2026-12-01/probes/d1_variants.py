"""D-1 variants on trimesh 5.1.1: an absolute uri, an encoded ../, a uri to a file in the upload's own folder, a symlink; loaded by path (geom._read as it is) and from bytes."""
import io, json, os, pathlib, tempfile
import numpy as np, trimesh
from cafe import geom

root = pathlib.Path(tempfile.mkdtemp(prefix="d1v_"))
(root / "up").mkdir()
tri = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32).tobytes()
(root / "secret.bin").write_bytes(tri)
(root / "up" / "sibling.bin").write_bytes(tri)
os.symlink(root / "secret.bin", root / "up" / "link.bin")


def gl(uri):
    return {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]}],
            "bufferViews": [{"buffer": 0, "byteLength": 36}], "buffers": [{"uri": uri, "byteLength": 36}]}


cases = {"absolute": str(root / "secret.bin"), "encoded ../": "..%2fsecret.bin", "own folder": "sibling.bin", "symlink in folder": "link.bin",
         "file: url": (root / "secret.bin").as_uri()}
for name, uri in cases.items():
    p = root / "up" / "upload.gltf"
    p.write_text(json.dumps(gl(uri)))
    for how in ("path", "bytes"):
        try:
            m = trimesh.load(p, force="mesh") if how == "path" else trimesh.load(io.BytesIO(p.read_bytes()), file_type="gltf", force="mesh")
            print(f"{name:18s} {how:5s} LOADED {len(m.faces)} face(s)")
        except Exception as e:
            print(f"{name:18s} {how:5s} refused: {type(e).__name__}: {str(e)[:90]}")
