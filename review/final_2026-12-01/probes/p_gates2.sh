#!/bin/sh
# Batch P: ruff after the line fix, and the statements this batch added under physics, stats and env run by the tests (coverage, missing lines).
ruff check cafe/pm tests; echo "ruff rc=$?"
python -m pytest tests/test_final_p.py tests/test_uas.py tests/test_tao.py -q -q -p no:cacheprovider -n 2 --dist loadfile \
  --cov=cafe.pm.physics.uas --cov=cafe.pm.physics.glider --cov=cafe.pm.env.tao --cov=cafe.pm.stats.sequential --cov-report=term-missing
echo "pytest rc=$?"
