"""D-1: a glTF with a data: buffer and an external image uri, an OBJ with mtllib, a GLB (binary buffer), loaded from bytes with no resolver (trimesh 5.1.1)."""
import base64, io, json, pathlib, tempfile
import numpy as np, trimesh
tri = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32).tobytes()
g = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
     "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "material": 0}]}],
     "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}], "textures": [{"source": 0}], "images": [{"uri": "/etc/hostname"}],
     "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
                   {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC2"}],
     "bufferViews": [{"buffer": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 24}],
     "buffers": [{"uri": "data:application/octet-stream;base64," + base64.b64encode(tri + np.zeros(6, np.float32).tobytes()).decode(), "byteLength": 60}]}
raw = json.dumps(g).encode()
for name, f, ext in (("gltf + external image uri", raw, "gltf"),
                     ("obj + mtllib", b"mtllib ../mat.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl a\nf 1 2 3\n", "obj"),
                     ("glb", trimesh.creation.box().export(file_type="glb"), "glb")):
    try:
        m = trimesh.load(io.BytesIO(f), file_type=ext, force="mesh"); print(f"{name:28s} LOADED {len(m.faces)} face(s)")
    except Exception as e:
        print(f"{name:28s} refused: {type(e).__name__}: {str(e)[:100]}")
