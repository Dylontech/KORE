#!/usr/bin/env bash
set -eu

root=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --root)
            [ "$#" -ge 2 ] || exit 2
            root="$2"
            shift 2
            ;;
        -h|--help)
            echo "Uso: $0 --root DIR"
            exit 0
            ;;
        *)
            echo "Uso: $0 --root DIR" >&2
            exit 2
            ;;
    esac
done

[ -n "$root" ] && [ -d "$root" ] || {
    echo "La raíz de end-4 no existe: $root" >&2
    exit 1
}

printf 'Kore end-4 compatibility report\n'
printf 'root=%s\n\n' "$root"

check_pattern() {
    label="$1"
    pattern="$2"
    if grep -RIlE --exclude-dir=.git --exclude-dir=node_modules "$pattern" "$root" 2>/dev/null | head -n 1 | grep -q .; then
        printf 'FOUND %-12s pattern=%s\n' "$label" "$pattern"
    else
        printf 'PENDING %-10s pattern=%s\n' "$label" "$pattern"
    fi
}

check_pattern 'inteligencia' 'Inteligencia|intelligence|assistant'
check_pattern 'traductor' 'Traductor|Translator|translator'
check_pattern 'anime' 'Anime|anime'
check_pattern 'atajos' 'shortcut|Shortcut|keybind|bindsym|SUPER|ALT'

printf '\nNo se modificaron archivos durante esta verificación.\n'
