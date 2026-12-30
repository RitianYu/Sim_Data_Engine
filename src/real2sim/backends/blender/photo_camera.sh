#!/bin/bash
# Use the site's existing OpenEXR-enabled OpenCV runtime.
set -euo pipefail
export CONDA_PREFIX="${R2S_SIM_HOME:?Configure the Luminis runtime}"
unset PYTHONPATH LD_LIBRARY_PATH PYOPENGL_PLATFORM MUJOCO_GL
source "$R2S_BUNDLE/system/env.sh"
export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$CONDA_PREFIX/lib" OPENCV_IO_ENABLE_OPENEXR=1
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
exec "$CONDA_PREFIX/bin/python" "$(dirname "$0")/photo_camera.py" "$1"
