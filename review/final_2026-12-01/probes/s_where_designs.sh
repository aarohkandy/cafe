#!/bin/sh
# Batch S: what designs and ocean caches the worker's /work holds, and whether /work is writable
ls /work; ls /work/designs 2>&1 | head -30; ls /work/ocean 2>&1 | head; ls -ld /work /work/designs; touch /work/.s_probe && echo writable && rm /work/.s_probe
