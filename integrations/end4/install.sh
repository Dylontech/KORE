#!/usr/bin/env bash
set -eu

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/../.." && pwd)"
end4_copy=""
staging_root=""

usage() {
    echo "Uso: $0 --end4-copy DIR --staging-root DIR" >&2
    exit 2
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --end4-copy)
            [ "$#" -ge 2 ] || usage
            end4_copy="$2"
            shift 2
            ;;
        --staging-root)
            [ "$#" -ge 2 ] || usage
            staging_root="$2"
            shift 2
            ;;
        -h|--help)
            usage
            ;;
        *)
            usage
            ;;
    esac
done

[ -n "$end4_copy" ] && [ -d "$end4_copy" ] || {
    echo "La copia de end-4 no existe: $end4_copy" >&2
    exit 1
}
[ -n "$staging_root" ] || usage
[ "$staging_root" != "/" ] || {
    echo "Se rechaza / como staging-root" >&2
    exit 1
}

install_root="$staging_root/kore-end4"
if [ -e "$install_root" ]; then
    echo "El staging ya existe; usa uninstall.sh o elige otra ruta: $install_root" >&2
    exit 1
fi

mkdir -p "$install_root"
cp -R "$repo_root/ui/quickshell" "$install_root/quickshell"
bash "$script_dir/verify.sh" --root "$end4_copy" > "$install_root/compatibility-report.txt"

cat > "$install_root/install-manifest.txt" <<EOF
Kore end-4 staging
source=$repo_root/ui/quickshell
end4_copy=$end4_copy
created=$install_root
active_configuration_modified=false
EOF

cat > "$install_root/run-panel.sh" <<'EOF'
#!/usr/bin/env bash
set -eu
cd "$(dirname "${BASH_SOURCE[0]}")/quickshell"
exec qs -p shell.qml "$@"
EOF
chmod +x "$install_root/run-panel.sh"

printf 'Staging preparado en %s\n' "$install_root"
printf 'Revisa %s antes de cualquier integración manual.\n' "$install_root/compatibility-report.txt"
