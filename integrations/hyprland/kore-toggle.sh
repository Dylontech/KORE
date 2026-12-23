#!/usr/bin/env bash
set -eu

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
shell_file="$script_dir/../../ui/quickshell/shell.qml"

if qs ipc --path "$shell_file" call kore toggle >/dev/null 2>&1; then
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

exec qs -p "$shell_file"
