#!/bin/bash
# Load only the shared, validated Isaac Sim 5.1 runtime.
set -euo pipefail
run=$(realpath "$1")
title=$2
script=$(realpath "$3")
shift 3
slot="$run/$title"
mkdir -p "$slot"
gpu=${GPU:-1}
# Honor a per-run, per-host failed-device map on new launches only.
if [[ "$run" == */exp_output/* ]]; then
    prefix=${run%%/exp_output/*}/exp_output
    child=${run#"$prefix/"}
    route="$prefix/${child%%/*}/dispatch/$(hostname)/$gpu"
    if [[ -s "$route" ]]; then
        IFS= read -r selected < "$route"
        [[ "$selected" =~ ^[0-9]+$ ]] || exit 2
        gpu=$selected
    fi
fi
printf '%s %s %s\n' "$(hostname)" "${GPU:-1}" "$gpu" > "$slot/device"
cache=${ISAAC_CACHE:?Set ISAAC_CACHE to the prepared Luminis runtime}
test -s "$cache/ready"
export CONDA_PREFIX="${R2S_SIM_HOME:?Configure R2S_SIM_REL}"
test -x "$CONDA_PREFIX/bin/python"
unset PYTHONPATH LD_LIBRARY_PATH PYOPENGL_PLATFORM MUJOCO_GL
bundle=${R2S_BUNDLE:?Configure R2S_BUNDLE}
source "$bundle/system/env.sh"
export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$CONDA_PREFIX/lib"
export PATH="$CONDA_PREFIX/bin:$ROOT/deps/usr/bin:$PATH"
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
export OMNI_KIT_ACCEPT_EULA=YES OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
export CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_HOME=/usr/local/cuda
export CUDA_VISIBLE_DEVICES=$(nvidia-smi -i "$gpu" --query-gpu=uuid --format=csv,noheader)

if [[ $(basename "$script") == curobo_worker.py ]]; then
    curobo="${R2S_LAB_HOME:?Configure R2S_LAB_REL}/third_party/curobo"
    test -s "$curobo/curobo/motion_planner.py"
    export PYTHONPATH="$curobo:$bundle/benchmark_deps"
    cache_dir="$(dirname "$script")/../../../../runtime/curobo"
    export WARP_CACHE_PATH="$cache_dir/warp" TORCH_EXTENSIONS_DIR="$cache_dir/extensions"
    export PYTORCH_KERNEL_CACHE_PATH="$cache_dir/torch/kernels"
    mkdir -p "$PYTORCH_KERNEL_CACHE_PATH"
fi
if [[ $(basename "$script") == native_run.py ]]; then
    export SIM="$CONDA_PREFIX/lib/python3.11/site-packages"
    LAB="${R2S_LAB_HOME:?Configure R2S_LAB_REL}"
    export PYTHONPATH="$bundle/benchmark_deps:$SIM/cmeel.prefix/lib/python3.11/site-packages"
    export LD_LIBRARY_PATH="$LD_LIBRARY_PATH:$SIM/cmeel.prefix/lib"
    for dir in "$LAB"/third_party/IsaacLab/source/isaaclab*; do
        export PYTHONPATH="$PYTHONPATH:$dir"
    done
    if [[ "$3" == dojo ]]; then
        export DOJO="${R2S_DOJO_HOME:?Configure R2S_DOJO_REL}"
        test -f "$DOJO/src/eval_client/eval_env.py"
        export PYTHONPATH="$PYTHONPATH:$DOJO:$DOJO/XPolicyLab:$LAB/third_party/curobo"
    fi
fi
if [[ $(basename "$script") == native_overlay.py ]]; then
    isaac="$CONDA_PREFIX/lib/python3.11/site-packages/isaacsim"
    libs=("$isaac"/extscache/omni.usd.libs-*)
    test -d "${libs[0]}/bin/usd"
    export PYTHONPATH="${libs[0]}" PXR_PLUGINPATH_NAME="${libs[0]}/bin/usd" PXR_WORK_THREAD_LIMIT=4
    export LD_LIBRARY_PATH="${libs[0]}/bin:${libs[0]}/bin/deps:$isaac/kit:$isaac/kit/kernel/plugins:$LD_LIBRARY_PATH"
fi
export TERM=dumb GPU="$gpu" SLOT="$slot"
export HOME="$slot/home" TMPDIR="$slot/tmp"
export XDG_CACHE_HOME="$HOME/.cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
mkdir -p "$TMPDIR" "$HOME" "$XDG_CACHE_HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$slot"/{kit,mesh}
if [[ -n "${ARX_SHADER_CACHE:-}" ]]; then
    mkdir -p "$slot/kit/cache"
    tar -C "$(dirname "$ARX_SHADER_CACHE")" -cf - nv_shadercache | tar -C "$slot/kit/cache" -xf -
fi
log="$slot/log"
cd "$slot"
"$CONDA_PREFIX/bin/python" -u "$script" "$@" >"$log" 2>&1 &
pid=$!
echo "$pid" > pid
while kill -0 "$pid" 2>/dev/null; do
    echo "$(date -Is) $(stat -c %s "$log") $(nvidia-smi -i "$gpu" --query-gpu=memory.used,utilization.gpu --format=csv,noheader)" >> monitor
    sleep 4
done
rc=0
wait "$pid" || rc=$?
if [[ "$rc" == 0 ]] && { [[ ! -s "$slot/complete.json" ]] || grep -qE "Samples per pixel clamped|Traceback \(most recent call last\)|\[Fatal\]" "$log"; }; then rc=1; fi
echo "$rc" > exit
exit "$rc"
