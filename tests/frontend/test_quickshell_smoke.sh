#!/usr/bin/env bash
set -eu

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
output="$(mktemp)"
trap 'rm -f "$output"' EXIT

if ! command -v qs >/dev/null 2>&1; then
    echo "qs no está instalado; se omite el smoke test frontend" >&2
    exit 0
fi

set +e
QT_QPA_PLATFORM=offscreen timeout 3s qs -p "$project_root/ui/quickshell/shell.qml" >"$output" 2>&1
status=$?
set -e

if [ "$status" -ne 124 ] && [ "$status" -ne 0 ]; then
    cat "$output"
    exit "$status"
fi

if ! grep -q "Configuration Loaded" "$output"; then
    cat "$output"
    echo "Quickshell no confirmó la carga de la configuración" >&2
    exit 1
fi

echo "Quickshell cargó shell.qml correctamente"
