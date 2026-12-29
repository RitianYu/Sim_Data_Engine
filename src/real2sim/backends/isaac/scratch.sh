# The launcher owns exactly one private, node-local scratch directory.
# Preserve worker evidence even when the simulation fails or is interrupted.
finish_isaac_worker() {
    local rc=$?
    trap - EXIT INT TERM HUP
    if [[ -n "${pid:-}" ]]; then
        if kill -0 "$pid" 2>/dev/null; then
            kill -TERM "$pid" 2>/dev/null || :
        fi
        wait "$pid" 2>/dev/null || :
    fi
    if [[ -d "$R2S_ISAAC_SCRATCH/kit/logs" ]]; then
        if ! tar -czf "$slot/kit-logs.tar.gz" -C "$R2S_ISAAC_SCRATCH/kit" logs; then
            printf 'Log archive failed, scratch retained: %s\n' "$R2S_ISAAC_SCRATCH" >&2
            echo 1 > "$slot/exit"
            exit 1
        fi
    fi
    if ! rm -rf -- "$R2S_ISAAC_SCRATCH"; then
        printf 'Scratch cleanup failed: %s\n' "$R2S_ISAAC_SCRATCH" >&2
        rc=1
    fi
    printf '%s\n' "$rc" > "$slot/exit"
    exit "$rc"
}

prepare_isaac_worker() {
    local base free files total
    base=$(realpath -e "${R2S_NODE_TMP:-/tmp}") || return 1
    [[ -d "$base" && -w "$base" ]] || return 1
    read -r free files total < <(stat -f -c '%a %d %c' "$slot")
    if (( free == 0 || (total > 0 && files < 50000) )); then
        echo "Insufficient output storage or inodes for Isaac worker" >&2
        return 1
    fi
    if (( $(df -Pk "$base" | awk 'END {print $4}') < 1048576 )); then
        echo "Isaac node scratch needs 1 GiB of free space" >&2
        return 1
    fi
    read -r files total < <(stat -f -c '%d %c' "$base")
    if ((total > 0 && files < 50000)); then
        echo "Insufficient inodes for Isaac node scratch" >&2
        return 1
    fi
    R2S_ISAAC_SCRATCH=$(mktemp -d -- "$base/real2sim-isaac.XXXXXXXXXX") || return 1
    export R2S_ISAAC_SCRATCH
    readonly R2S_ISAAC_SCRATCH
    pid=
    trap finish_isaac_worker EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    trap 'exit 129' HUP
    printf '%s %s\n' "$(hostname)" "$R2S_ISAAC_SCRATCH" > "$slot/scratch"
    export HOME="$R2S_ISAAC_SCRATCH/home" TMPDIR="$R2S_ISAAC_SCRATCH/tmp"
    export XDG_CACHE_HOME="$HOME/.cache" XDG_CONFIG_HOME="$HOME/.config" XDG_DATA_HOME="$HOME/.local/share"
    mkdir -p "$TMPDIR" "$XDG_CACHE_HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$R2S_ISAAC_SCRATCH"/{kit/cache,mesh}
    if [[ -n "${ARX_SHADER_CACHE:-}" ]]; then
        test -d "$ARX_SHADER_CACHE"
        cp -a -- "$ARX_SHADER_CACHE/." "$R2S_ISAAC_SCRATCH/kit/cache/nv_shadercache"
    fi
}
