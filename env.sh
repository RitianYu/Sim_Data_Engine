# Source from bash or zsh. Never execute the contents of the machine profile.
if [ -n "${ZSH_VERSION:-}" ]; then
    _r2s_file=${(%):-%x}
else
    _r2s_file=${BASH_SOURCE[0]}
fi
_r2s_config="$(cd "$(dirname "$_r2s_file")" && pwd)/configs/environment.local.env"

_r2s_load_profile() {
    local line key value cache_file
    if [ -f "$_r2s_config" ]; then
        while IFS= read -r line || [ -n "$line" ]; do
            case "$line" in ''|'#'*) continue ;; esac
            key=${line%%=*}
            value=${line#*=}
            case "$key" in
                SIM_PY|BLENDER|R2S_X5_ASSETS|REAL2SIM_ASSETS|R2S_DATA|R2S_BUNDLE|R2S_CACHE_DIR|ISAAC_CACHE|R2S_PROCESSOR_PY|R2S_CHECKPOINT|R2S_HABITAT_PY)
                    case "$value" in /*) ;; *) echo "$key requires an absolute path" >&2; return 2 ;; esac ;;
                R2S_SIM_REL|R2S_LAB_REL|R2S_DOJO_REL)
                    case "$value" in ''|/*|..|../*|*/../*|*/..) echo "Unsafe runtime path for $key" >&2; return 2 ;; esac ;;
                R2S_HOSTS) ;;
                *) echo "Unknown setting in $_r2s_config" >&2; return 2 ;;
            esac
            [ "$line" != "$key" ] || return 2
            # Explicit process variables take precedence over local defaults.
            if ! printenv "$key" >/dev/null; then export "$key=$value"; fi
        done <"$_r2s_config"
    fi
    if [ -z "${ISAAC_CACHE:-}" ] && [ -n "${R2S_CACHE_DIR:-}" ]; then
        cache_file="$R2S_CACHE_DIR/$(hostname).cache"
        if [ -r "$cache_file" ]; then
            ISAAC_CACHE=$(cat "$cache_file")
            case "$ISAAC_CACHE" in /*) export ISAAC_CACHE ;; *) echo "Invalid runtime location $cache_file" >&2; return 2 ;; esac
        fi
    fi
    if [ -n "${ISAAC_CACHE:-}" ]; then
        if [ -n "${R2S_SIM_REL:-}" ]; then export R2S_SIM_HOME="$ISAAC_CACHE/$R2S_SIM_REL"; fi
        if [ -n "${R2S_LAB_REL:-}" ]; then export R2S_LAB_HOME="$ISAAC_CACHE/$R2S_LAB_REL"; fi
        if [ -n "${R2S_DOJO_REL:-}" ]; then export R2S_DOJO_HOME="$ISAAC_CACHE/$R2S_DOJO_REL"; fi
    fi
    if [ -n "${REAL2SIM_ASSETS:-}" ]; then
        export R2S_LIBRARY="$REAL2SIM_ASSETS/library"
        export R2S_X5_MANIFEST="$R2S_LIBRARY/rig/x5.json"
    else
        unset R2S_LIBRARY R2S_X5_MANIFEST
    fi
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=4 PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
}
_r2s_load_profile || return 2
unset -f _r2s_load_profile
unset _r2s_file _r2s_config
