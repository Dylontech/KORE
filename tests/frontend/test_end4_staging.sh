#!/usr/bin/env bash
set -eu

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
temporary_root="$(mktemp -d)"
trap 'rm -rf "$temporary_root"' EXIT

mkdir -p "$temporary_root/end4-copy/config"
printf 'Inteligencia Traductor Anime SUPER\n' > "$temporary_root/end4-copy/config/example.conf"

bash "$project_root/integrations/end4/install.sh" \
    --end4-copy "$temporary_root/end4-copy" \
    --staging-root "$temporary_root/staging" >/dev/null

install_root="$temporary_root/staging/kore-end4"
test -f "$install_root/quickshell/shell.qml"
test -f "$install_root/compatibility-report.txt"
grep -q 'FOUND traductor' "$install_root/compatibility-report.txt"
grep -q 'FOUND anime' "$install_root/compatibility-report.txt"
grep -q 'FOUND atajos' "$install_root/compatibility-report.txt"
test -f "$temporary_root/end4-copy/config/example.conf"

bash "$project_root/integrations/end4/uninstall.sh" \
    --staging-root "$temporary_root/staging" >/dev/null
test ! -e "$install_root"
test -f "$temporary_root/end4-copy/config/example.conf"

echo "Staging end-4 y reversión verificados correctamente"
