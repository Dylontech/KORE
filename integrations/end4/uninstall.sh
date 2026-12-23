#!/usr/bin/env bash
set -eu

staging_root=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --staging-root)
            [ "$#" -ge 2 ] || exit 2
            staging_root="$2"
            shift 2
            ;;
        -h|--help)
            echo "Uso: $0 --staging-root DIR"
            exit 0
            ;;
        *)
            echo "Uso: $0 --staging-root DIR" >&2
            exit 2
            ;;
    esac
done

[ -n "$staging_root" ] && [ "$staging_root" != "/" ] || {
    echo "Indica un staging-root válido" >&2
    exit 2
}

install_root="$staging_root/kore-end4"
marker="$install_root/install-manifest.txt"
[ -f "$marker" ] || {
    echo "No se encontró el marcador de Kore; no se elimina nada: $install_root" >&2
    exit 1
}
grep -q '^active_configuration_modified=false$' "$marker" || {
    echo "El marcador no es válido; no se elimina nada: $install_root" >&2
    exit 1
}

rm -rf -- "$install_root"
printf 'Staging de Kore eliminado: %s\n' "$install_root"
