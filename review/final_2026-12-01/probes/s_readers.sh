#!/bin/sh
# Batch S: the B-8 floor measurement, then every test file that reads a name the batch changed
python review/final_2026-12-01/probes/s_floor.py
sh review/final_2026-12-01/probes/s_tests.sh "tests/test_final_s.py tests/test_story.py tests/test_dyn.py tests/test_reach.py tests/test_round22_d.py tests/test_round23_d.py tests/test_round21_c.py tests/test_round21_e.py tests/test_round20_m.py tests/test_round21_d.py tests/test_round21_m.py tests/test_round16_pb.py tests/test_receipts.py tests/test_audit.py"
