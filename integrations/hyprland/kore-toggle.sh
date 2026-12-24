#!/usr/bin/env bash
set -eu

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
shell_file="$script_dir/../../ui/quickshell/shell.qml"

if [[ ${1:-} == --voice ]]; then
    if status=$(qs ipc --path "$shell_file" call kore startVoice 2>/dev/null); then
        printf '%s\n' "$status"
        exit 0
    fi
    export KORE_UI_MOCK=0 KORE_START_HIDDEN=1
elif qs ipc --path "$shell_file" call kore toggle >/dev/null 2>&1; then
    exit 0
fi

if [[ ${KORE_UI_MOCK:-1} == 0 ]]; then
    if [[ -x "$script_dir/../../.venv/bin/korectl" ]]; then
        export PATH="$script_dir/../../.venv/bin:$PATH"
    fi
    if command -v kored >/dev/null && ! korectl settings >/dev/null 2>&1; then
        kored &
        for attempt in {1..30}; do
            [[ -S "${XDG_RUNTIME_DIR:?}/kore/kored.sock" ]] && break
            sleep 0.05
        done
    fi
fi

if [[ ${1:-} == --voice ]]; then
    # A hot reload must not turn a muted microphone back on.
    qs -n -d -p "$shell_file"
    exec qs ipc --path "$shell_file" call kore startVoice
fi
exec qs -p "$shell_file"
