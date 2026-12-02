#!/bin/sh
# Batch L: every test file that reads cafe.mission, cafe.emulator or cafe.live (directly, or through app, story, reach, receipts, uas), then ruff.
# Prints pytest's own exit code.
FILES="tests/test_final_l.py tests/test_final_s.py tests/test_final_h.py tests/test_final_v.py tests/test_reach.py tests/test_receipts.py tests/test_story.py
tests/test_dyn.py tests/test_uas.py tests/test_audit.py tests/test_round16_pb.py tests/test_round17_c.py tests/test_round20_m.py tests/test_round21_c.py
tests/test_round21_d.py tests/test_round21_e.py tests/test_round21_m.py tests/test_round22_d.py tests/test_round23_d.py"
python -m pytest $FILES -q -q -p no:cacheprovider -W ignore::DeprecationWarning > /app/l_pytest.out 2>&1; rc=$?
grep -aE "^(FAILED|ERROR)|^[.sxFE]+ *(\[ *[0-9]+%\])?$" /app/l_pytest.out | tail -40
grep -aE "^[.sxFE]+ *(\[ *[0-9]+%\])?$" /app/l_pytest.out | sed "s/ *\[.*//" | tr -d "\n" | fold -w1 | sort | uniq -c
echo "pytest rc=$rc"
ruff check cafe/pm tests --output-format concise; echo "ruff rc=$?"
