#!/bin/bash
set -euo pipefail
repo=$(cd "$(dirname "$0")" && pwd)
source "$repo/env.sh"
if [[ -z "${SIM_PY:-}" || "$SIM_PY" != /* || ! -x "$SIM_PY" ]]; then
    printf '%s\n' 'Real2Sim | agent, library, motion, labels, inference, diagnose, recipe, photo, scan, navigation' \
      'Configure an absolute SIM_PY in configs/environment.local.env.' \
      'Copy configs/environment.example.env and see docs/installation.md.' >&2
    if [[ "${1:-}" == --help || "${1:-}" == -h ]]; then exit 0; fi
    exit 2
fi
unset LD_LIBRARY_PATH PYOPENGL_PLATFORM MUJOCO_GL __EGL_VENDOR_LIBRARY_FILENAMES
export PYTHONPATH="$repo/src"
exec "$SIM_PY" -P -u -m real2sim "$@"
