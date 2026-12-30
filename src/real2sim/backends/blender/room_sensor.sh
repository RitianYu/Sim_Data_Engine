#!/bin/bash
set -euo pipefail
export CONDA_PREFIX="${R2S_SIM_HOME:?Configure the Luminis runtime}"
unset PYTHONPATH LD_LIBRARY_PATH PYOPENGL_PLATFORM MUJOCO_GL
source "$R2S_BUNDLE/system/env.sh"
export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$CONDA_PREFIX/lib" PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
camera=$1
shift
for raw in "$@"; do
    "$CONDA_PREFIX/bin/python" "$camera" "$raw" "${raw%.npy}.png"
done
