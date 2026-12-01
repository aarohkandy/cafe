#!/bin/sh
# Batch S: the given test files (default: the batch's own), then the gate's lint. Prints pytest's own exit code.
FILES=${1:-"tests/test_final_s.py tests/test_story.py"}
python -m pytest $FILES -q -q -p no:cacheprovider -W ignore::DeprecationWarning > /app/s_pytest.out 2>&1; rc=$?
grep -aE "^(FAILED|ERROR)|Error|^[.sxFE]+ *(\[ *[0-9]+%\])?$" /app/s_pytest.out | tail -30
echo "pytest rc=$rc"
ruff check cafe/pm tests --output-format concise; echo "ruff rc=$?"
