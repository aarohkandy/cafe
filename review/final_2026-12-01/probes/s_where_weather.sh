#!/bin/sh
# Batch S: is there WRF weather on the worker for a real mission run?
echo "WRF_DIR=$WRF_DIR CAFE_WORK=$CAFE_WORK CAFE_DATA=$CAFE_DATA pwd=$(pwd)"
ls -d /work /work/wrf /data 2>&1 | head
find / -xdev \( -name 'wrfout_*' -o -name 'wrfsfc_*' \) 2>/dev/null | head -5
ls /data 2>&1 | head -30
