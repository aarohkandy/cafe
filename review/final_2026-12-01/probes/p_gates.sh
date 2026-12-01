#!/bin/sh
# Batch P: ruff, mypy and the test files touched after the first affected-tests run (rc of each printed).
ruff check cafe/pm tests; echo "ruff rc=$?"
mypy cafe/pm; echo "mypy rc=$?"
python -m pytest tests/test_final_p.py tests/test_uas.py tests/test_uas_exact.py tests/test_round23_claims.py tests/test_config_docs.py tests/test_glider.py tests/test_report.py tests/test_platform_required.py -q -q -p no:cacheprovider -n 2 --dist loadfile -rf
echo "pytest rc=$?"
