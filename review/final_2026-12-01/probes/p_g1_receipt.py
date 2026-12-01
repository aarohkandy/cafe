"""Final review, batch P, G-1: the SITL receipt rows themselves (`uas._sitl_receipts`, as `uas.receipts` runs them), N times, with this checkout's code.
bin/pmx.sh python review/final_2026-12-01/probes/p_g1_receipt.py 3"""
import sys

import cafe.receipts as R
from cafe.pm.physics import uas

P = uas.load_platform()
for k in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3):
    R.OUT.clear()
    uas._sitl_receipts(P, None, R)
    for r in R.OUT:
        print(f"trial {k}: {'PASS' if r['ok'] else 'FAIL' if r['ok'] is False else ' -- '} {r['claim'][:90]}: {r['value']:.4g}")
