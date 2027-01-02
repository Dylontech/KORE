#!/usr/bin/env bash
# Reverts what install.sh changed outside this folder. Never deletes the user's data.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
unit="$config/systemd/user/kored.service"
panel="$config/quickshell/kore"
launcher="$HOME/.local/bin/kore-panel"
bridge="$config/google-chrome/NativeMessagingHosts/com.kore.browser.json"
mark="# Instalado por Kore desde $root"

[ "$#" -eq 0 ] || { echo "Uso: ./uninstall.sh" >&2; exit 2; }
[ "$(id -u)" -ne 0 ] || { echo "Error: ejecútalo con tu usuario, sin sudo." >&2; exit 1; }

ours() { [ -f "$1" ] && grep -qxF -- "$mark" "$1"; }
remove() {
    rm -f -- "$1"
    echo "Eliminado: $1"
    if [ -e "$1.kore-backup" ] || [ -L "$1.kore-backup" ]; then
        mv -- "$1.kore-backup" "$1"
        echo "Restaurado el archivo anterior: $1"
    fi
}

if ours "$unit"; then
    systemctl --user disable --now kored.service
    remove "$unit"
    systemctl --user daemon-reload
elif [ -e "$unit" ]; then
    echo "Se conserva $unit: no lo creó el instalador de esta copia."
fi
if [ -L "$panel" ] && [ "$(readlink -f -- "$panel")" = "$root/ui/quickshell" ]; then
    # The panel cannot work without the service. It is found through this link.
    ! command -v qs >/dev/null || qs kill --config kore >/dev/null 2>&1 || true
    rm -- "$panel"
    echo "Eliminado: $panel"
fi
if ours "$launcher"; then
    remove "$launcher"
elif [ -e "$launcher" ]; then
    echo "Se conserva $launcher: no lo creó el instalador de esta copia."
fi
if [ -f "$bridge" ] && grep -qF -- "\"$root/integrations/chrome/host\"" "$bridge"; then
    rm -- "$bridge"
    echo "Eliminado: $bridge"
    echo "Quita la extensión Kore desde chrome://extensions."
fi

if compgen -G "$HOME/.vscode/extensions/kore.kore-*" >/dev/null && command -v code >/dev/null; then
    code --uninstall-extension kore.kore || echo "Quita la extensión Kore desde VS Code."
fi

cat <<DONE

Kore está desinstalado. No se borró nada de esto:
  Ajustes y claves:       $config/kore
  Chats, memoria y demás: $data/kore
  Programa y modelos:     $root
Si añadiste el atajo a Hyprland, quítalo. Si instalaste el dock de end-4, usa integrations/end4/uninstall-dock.sh.
DONE
