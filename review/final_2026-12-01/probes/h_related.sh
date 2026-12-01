# Batch H: the test files that read what batch H changed (vehicle, geom, hangar, cfd, receipts, mission's drag spread, a boat's dynamics), then ruff.
cd /app
python -m pytest -q -q -p no:cacheprovider -m "not network" \
  tests/test_final_h.py tests/test_cfd_main.py tests/test_cfd.py tests/test_config.py tests/test_receipts.py tests/test_dyn.py tests/test_round15_a.py \
  tests/test_round17_e.py tests/test_round18_f.py tests/test_round19_f.py tests/test_round20_m.py tests/test_round21_d.py tests/test_round21_c.py \
  tests/test_round21_m.py tests/test_round22_m.py tests/test_round22_d.py tests/test_round23_c.py tests/test_usv.py tests/test_round17_f.py \
  tests/test_reach.py tests/test_wo_rans.py tests/test_round16_pb.py tests/test_round18_m.py tests/test_round18_d.py tests/test_round19_d.py \
  tests/test_round19_m.py tests/test_round20_d.py tests/test_round21_e.py tests/test_round22_c.py tests/test_round23_d.py tests/test_story.py \
  tests/test_vv.py tests/test_waves.py tests/test_hycom.py tests/test_tao.py tests/test_bathy.py tests/test_emulator.py tests/test_uas.py \
  tests/test_subgrid.py tests/test_wo_fea.py tests/test_glider.py
echo "pytest rc=$?"
ruff check cafe/pm tests
echo "ruff rc=$?"
