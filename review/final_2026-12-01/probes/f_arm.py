"""C-6: the default quad's arm case, through hangar.fea_cases (whatever rule the checkout has), and the same arm clamped by the old 2 % rule.
Only the arm case is solved (the other cases get a canned result); needs ccx and gmsh (the cafe-pm image)."""
import json
import sys
import tempfile
import numpy as np
from cafe import fea, geom, hangar, shapes, vehicle

kind = "uav"
mesh, parts, hints = shapes.build("quad", shapes.defaults("quad"))
spec = dict(geom.SAMPLES["quad"]["spec"], wheelbase=hints["wheelbase"])
veh = vehicle.build(kind, mesh, spec)
real, got = fea.solve, {}
canned = dict(vm_p99=1e8, nodes=1, applied_force=[0, 0, 0], u_max=0.0, field=None, frequencies_hz=[100.0])


def spy(part, struct, mat, thickness=None, workdir=None, **kw):
    key = pathlib_name(workdir)
    if key == "arm":
        got["kw"], got["part"], got["args"] = kw, part, (struct, mat, thickness)
        return real(part, struct, mat, thickness, workdir=workdir, **kw)
    return dict(canned)


def pathlib_name(p):
    return str(p).rstrip("/").split("/")[-1]


fea.solve = spy
tmp = tempfile.mkdtemp()
out, _ = hangar.fea_cases(kind, mesh, spec, veh, parts, tmp)
case = out["cases"][0]
arm = parts["arm"]
r0, r1 = hangar._ends(arm)
axis = (r1 - r0) / np.linalg.norm(r1 - r0)
old = real(arm, "shell", spec["material"], spec["wall_mm"] / 1000, workdir=tmp + "/old", fixed=lambda nd: (nd - r0) @ axis <= 0.02 * np.linalg.norm(r1 - r0),
           point_loads=got["kw"]["point_loads"], h=got["kw"]["h"])
fx = got["kw"]["fixed"]
res = dict(rule_in_checkout=case["name"], checkout=dict(vm_p99_mpa=case["vm_p99_mpa"], safety_factor=case["safety_factor"], u_max_mm=case["u_max_mm"],
           nodes=case["nodes"], reaction_N=case["reaction_N"]),
           old_rule=dict(vm_p99_mpa=old["vm_p99"] / 1e6, safety_factor=old["safety_factor"], u_max_mm=old["u_max"] * 1e3, nodes=old["nodes"],
                         reaction_N=old["reaction"]),
           tmax=veh.actuators[0].tmax if hasattr(veh.actuators[0], "tmax") else None, body_bounds=parts["body"].bounds.tolist(),
           arm_len=float(np.linalg.norm(r1 - r0)), r0=r0.tolist(), r1=r1.tolist())
print(json.dumps(res, indent=1))
