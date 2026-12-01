import sys, importlib
print(sys.version)
for m in ("trimesh", "fastapi", "starlette", "httpx", "multipart", "python_multipart", "gmsh", "manifold3d", "netCDF4", "pytest"):
    try:
        x = importlib.import_module(m); print(m, getattr(x, "__version__", "?"))
    except Exception as e:
        print(m, "MISSING", type(e).__name__, e)
import shutil; print("gmsh bin", shutil.which("gmsh"))
