#!/bin/sh
# Batch P follow-up (L10, L19): ruff, mypy, and every test file that reads a file the follow-up touched (p_tests_followup.txt).
ruff check cafe/pm tests; echo "ruff rc=$?"
mypy cafe/pm; echo "mypy rc=$?"
python -m pytest tests/test_acceptance.py tests/test_comms.py tests/test_credibility.py tests/test_config_docs.py tests/test_cli.py tests/test_config.py tests/test_ledger.py tests/test_final_p.py tests/test_report.py tests/test_round16_a.py tests/test_round17_b.py tests/test_round14_survivors.py tests/test_round16_report.py tests/test_round17_a.py tests/test_pipeline.py tests/test_round18_b.py tests/test_round18_c.py tests/test_reproducible.py tests/test_round19_a.py tests/test_round18_m.py tests/test_round19_b.py tests/test_round17_m.py tests/test_round20_b.py tests/test_round20_m.py tests/test_round18_x.py tests/test_round21_e.py tests/test_round22_b.py tests/test_round23_claims.py tests/test_round21_b.py tests/test_round23_m.py tests/test_round23_b.py tests/test_vv.py tests/test_stage3.py tests/test_subgrid.py tests/test_wo_verdict.py tests/test_uas_exact.py tests/test_uas.py tests/test_wo_rans.py -q -q -p no:cacheprovider -n 2 --dist loadfile -rf
echo "pytest rc=$?"
