"""Batch S, B-8: how far the seafloor moves, first dry HYCOM level (before) against the last wet level (after), on every cached HYCOM slice on the
worker (/work/ocean/hycom_*.npz; read only). Per slice: the wet columns that have a bottom within the slice, and the shift in metres."""
import glob

import numpy as np

shifts, n_files = [], 0
for f in sorted(glob.glob("/work/ocean/hycom_[0-9a-f]*.npz")):
    with np.load(f) as z:
        if "u" not in z.files:
            continue
        u, dep = z["u"], z["depth"]
    n_files += 1
    wet = ~np.isnan(u).all(0)
    first_dry = np.argmin(wet, axis=0)
    has_bottom = ~wet.all(0) & wet.any(0)                   # sea columns whose bottom is inside the slice
    old = dep[first_dry][has_bottom]
    new = dep[np.maximum(first_dry - 1, 0)][has_bottom]
    shifts += list(old - new)
    print(f.rsplit("/", 1)[1], "levels", len(dep), "deepest", dep[-1], "columns with a bottom", int(has_bottom.sum()), "of", wet[0].size,
          "old floor range", (float(old.min()), float(old.max())) if old.size else None)
s = np.array(shifts)
print("files", n_files, "columns", s.size)
if s.size:
    print("shift m: min", s.min(), "median", np.median(s), "max", s.max(), "by value", dict(zip(*np.unique(s, return_counts=True))))
