#!/bin/bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
source "$repo/env.sh"
export CONDA_PREFIX="${R2S_SIM_HOME:?Configure R2S_SIM_REL}"
unset PYTHONPATH LD_LIBRARY_PATH
source "$R2S_BUNDLE/system/env.sh"
isaac="$CONDA_PREFIX/lib/python3.11/site-packages/isaacsim"
libs=("$isaac"/extscache/omni.usd.libs-*)
export PYTHONPATH="${libs[0]}" PXR_PLUGINPATH_NAME="${libs[0]}/bin/usd" PXR_WORK_THREAD_LIMIT=4
export LD_LIBRARY_PATH="${libs[0]}/bin:${libs[0]}/bin/deps:$isaac/kit:$isaac/kit/kernel/plugins:$LD_LIBRARY_PATH:$CONDA_PREFIX/lib"
exec "$CONDA_PREFIX/bin/python" -B "$repo/tools/package_x5.py" "${1:?verified x5.json}" "${2:?new output directory}"
