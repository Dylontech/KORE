#!/usr/bin/env bash
set -eu

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
shell_file="$script_dir/../../ui/quickshell/shell.qml"

if qs ipc call kore toggle >/dev/null 2>&1; then
    exit 0
fi

exec qs -p "$shell_file"
