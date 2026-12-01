"""Batch S: the actuators of the sample boats (which have skegs)."""
from cafe import geom, shapes, vehicle
from cafe.app import SHAPE_SAMPLES

s = geom.SAMPLES["wigley"]
v = vehicle.build(s["kind"], s["make"](), s["spec"])
print("wigley", [(a.name, a.kind, round(float(a.area), 4)) for a in v.actuators], v.sources.get("skeg"))
shape, spec = SHAPE_SAMPLES["tern"]
m, _, hints = shapes.build(shape, shapes.defaults(shape))
v = vehicle.build("usv", m, dict(spec, **hints))
print("tern", [(a.name, a.kind, round(float(a.area), 4)) for a in v.actuators], v.sources.get("skeg"))
