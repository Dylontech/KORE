#!/usr/bin/env bash
# Installs Kore for the current user, running from this folder. Safe to run again, also to update.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
unit="$config/systemd/user/kored.service"
panel="$config/quickshell/kore"
launcher="$HOME/.local/bin/kore-panel"
mark="# Instalado por Kore desde $root"
venv="$root/.venv"
bridge="$config/google-chrome/NativeMessagingHosts/com.kore.browser.json"
models="$venv/share/kore"

usage() {
    cat <<USAGE
Uso: ./install.sh [--voice] [--tts] [--whatsapp] [--chrome] [--vscode] [--all]

Sin opciones instala el servicio y el panel. Puedes añadir lo demás después:
  --voice     «Oye Kore» y permisos por voz (Vosk; descarga 39 MB)
  --tts       Respuestas en voz alta (Piper; descarga el modelo de voz)
  --whatsapp  Puente de WhatsApp (Node 22.13 o posterior; lee antes su riesgo en el README)
  --chrome    Permite que la extensión de Chrome hable con Kore (la extensión se carga a mano)
  --vscode    Extensión de VS Code para encargar problemas a Claude Code
  --all       Todo lo anterior; la de VS Code, solo si está instalado
USAGE
}
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }
warn() { printf 'Aviso: %s\n' "$*" >&2; }
step() { printf '\n==> %s\n' "$*"; }
need() { command -v "$1" >/dev/null || die "falta $1${2:+ ($2)}."; }

voice=0 tts=0 whatsapp=0 chrome=0 vscode=0
for option in "$@"; do
    case "$option" in
        --voice) voice=1 ;;
        --tts) tts=1 ;;
        --whatsapp) whatsapp=1 ;;
        --chrome) chrome=1 ;;
        --vscode) vscode=1 ;;
        --all) voice=1 tts=1 whatsapp=1 chrome=1; ! command -v code >/dev/null || vscode=1 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done

# --- Check everything before changing anything ---

[ "$(id -u)" -ne 0 ] || die "ejecuta el instalador con tu usuario, sin sudo."
case "$root" in
    *[\"\\%\$]*|*$'\n'*) die "la ruta de esta carpeta tiene caracteres que systemd interpreta: $root" ;;
esac
need systemctl "systemd de usuario"
[ -n "${XDG_RUNTIME_DIR:-}" ] || die "XDG_RUNTIME_DIR no está definido; usa una sesión de usuario normal."
if [ ! -x "$venv/bin/python" ]; then
    need python3
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "se necesita Python 3.11 o posterior."
fi
if ((voice || tts)); then need curl; need sha256sum; fi
if ((voice)); then need unzip; need pw-record PipeWire; fi
if ((tts)); then need pw-play PipeWire; fi
if ((vscode)); then need code "VS Code"; fi
if ((whatsapp)); then
    need node; need npm; need qrencode
    node -e 'const [a, b] = process.versions.node.split(".").map(Number); process.exit(a > 22 || (a === 22 && b >= 13) ? 0 : 1)' ||
        die "WhatsApp necesita Node 22.13 o posterior."
fi
if [ -e "$panel" ] || [ -L "$panel" ]; then
    [ "$(readlink -f -- "$panel")" = "$root/ui/quickshell" ] ||
        die "$panel ya existe y no es de esta copia de Kore. Desinstala la otra o mueve esa ruta."
fi
for file in "$unit" "$launcher"; do
    if [ -e "$file" ] || [ -L "$file" ]; then
        [ -f "$file" ] || die "$file no es un archivo normal."
        grep -q '^# Instalado por Kore desde ' "$file" || [ ! -e "$file.kore-backup" ] ||
            die "$file no lo creó este instalador y ya hay una copia en $file.kore-backup. Mueve una de las dos."
    fi
done

# --- This folder ---

step "Entorno de Python"
[ -x "$venv/bin/python" ] || python3 -m venv "$venv"
extras=()
if ((voice)); then extras+=(voice); fi
if ((tts)); then extras+=(tts); fi
target="$root"
if ((${#extras[@]})); then target+="[$(IFS=,; echo "${extras[*]}")]"; fi
"$venv/bin/python" -m pip install --disable-pip-version-check -q -c "$root/requirements-dev.lock" -e "$target"

temporary=""
trap '[ -z "$temporary" ] || rm -rf -- "$temporary"' EXIT
fetch() {  # URL, sha256, destination. A partial or altered download is never left in place.
    curl -fL --retry 2 -o "$3" "$1"
    printf '%s  %s\n' "$2" "$3" | sha256sum -c --quiet - || die "la descarga no coincide con la esperada: $1"
}
if ((voice || tts)); then
    mkdir -p "$models"
    temporary="$(mktemp -d "$models/.descarga.XXXXXX")"
fi
if ((voice)); then
    step "Modelo de Vosk"
    name=vosk-model-small-es-0.42
    if [ -f "$models/$name/am/final.mdl" ]; then
        echo "Ya estaba instalado."
    else
        [ ! -e "$models/$name" ] || die "$models/$name está incompleto. Bórralo y vuelve a ejecutar."
        fetch "https://alphacephei.com/vosk/models/$name.zip" \
            09b239888f633ef2f0b4e09736e3d9936acfd810bc65d53fad45261762c6511f "$temporary/vosk.zip"
        unzip -q "$temporary/vosk.zip" -d "$temporary"
        mv -- "$temporary/$name" "$models/$name"
    fi
fi
if ((tts)); then
    step "Voz de Piper"
    name=es_AR-daniela-high.onnx
    base=https://huggingface.co/rhasspy/piper-voices/resolve/b35e8d70c72a6e090b48d2886a80bce91d8a9593/es/es_AR/daniela/high
    if [ -f "$models/$name" ] && [ -f "$models/$name.json" ]; then
        echo "Ya estaba instalada."
    else
        fetch "$base/$name" 7ceb1fc0dab349418c5b54a639ae9ee595212d7c9ea422220d8419163d5cc985 "$temporary/$name"
        fetch "$base/$name.json" aedbf69647e1d754c62ecf8e0366ca5f16af3e768e3c6b5329af6eb6bde3852b "$temporary/$name.json"
        mv -f -- "$temporary/$name" "$temporary/$name.json" "$models/"
    fi
fi
if ((whatsapp)); then
    step "Puente de WhatsApp"
    (cd "$root/integrations/whatsapp" && npm ci --ignore-scripts --no-fund)
fi

# --- The user's session ---

place() {  # Writes stdin to $1 with mode $2. Keeps a file that this installer did not write.
    mkdir -p "$(dirname "$1")"
    if [ -e "$1" ] && ! grep -q '^# Instalado por Kore desde ' "$1"; then
        mv -- "$1" "$1.kore-backup"
        echo "Se guardó el archivo anterior en $1.kore-backup"
    fi
    cat > "$1.kore-new"
    chmod "$2" "$1.kore-new"
    mv -f -- "$1.kore-new" "$1"
}

if ((chrome)); then
    step "Extensión de Chrome"
    mkdir -p "$(dirname "$bridge")"
    # The checks above leave no character in the path that JSON has to escape.
    cat > "$bridge" <<BRIDGE
{
  "name": "com.kore.browser",
  "description": "Kore",
  "type": "stdio",
  "path": "$root/integrations/chrome/host",
  "allowed_origins": ["chrome-extension://$(cat "$root/integrations/chrome/extension-id")/"]
}
BRIDGE
fi

if ((vscode)); then
    step "Extensión de VS Code"
    [ -n "$temporary" ] || temporary="$(mktemp -d)"
    "$venv/bin/python" "$root/integrations/vscode/pack.py" "$temporary/kore.vsix"
    code --install-extension "$temporary/kore.vsix" --force
fi

step "Servicio y panel"
if [ ! -L "$panel" ]; then
    mkdir -p "$(dirname "$panel")"
    ln -s "$root/ui/quickshell" "$panel"
fi
place "$launcher" 755 <<LAUNCHER
#!/usr/bin/env bash
$mark
export KORE_UI_MOCK=0
export PATH=$(printf %q "$venv/bin"):"\$PATH"
if [ "\${1:-}" = --greet ]; then  # At login.
    qs --no-duplicate --daemonize --config kore
    exec qs ipc --config kore call kore greet
fi
qs ipc --config kore call kore toggle >/dev/null 2>&1 && exit 0
exec qs --no-duplicate --config kore
LAUNCHER
place "$unit" 644 <<UNIT
$mark
[Unit]
Description=Kore local chat daemon

[Service]
Type=simple
ExecStart="$venv/bin/kored"
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable kored.service
systemctl --user restart kored.service

ready=0
for _ in {1..40}; do
    if "$venv/bin/korectl" health >/dev/null 2>&1; then ready=1; break; fi
    sleep 0.25
done
((ready)) || die "el servicio no responde. Revisa: journalctl --user -u kored -n 30"

command -v qs >/dev/null || warn "falta Quickshell (qs): el servicio funciona, pero el panel no se abrirá."
cat <<DONE

Kore está instalado y en ejecución.
  Abrir el panel:  $launcher
  Primer paso:     configura tu API en ⚙ → Chat
  Desinstalar:     $root/uninstall.sh

$( ((!chrome)) || cat <<CHROME
Falta cargar la extensión, una vez en cada cuenta de Chrome donde la quieras:
  1. Abre chrome://extensions y activa «Modo de desarrollador».
  2. Pulsa «Cargar descomprimida» y elige $root/integrations/chrome/extension

CHROME
)
Kore se ejecuta desde esta carpeta: no la muevas ni la borres sin desinstalar antes.
Para el atajo Ctrl+Super+Alt+K, añade tú la línea a tu configuración de Hyprland:
  Lua:   hl.bind("CTRL + SUPER + ALT + K", hl.dsp.exec_cmd("~/.local/bin/kore-panel"))
  .conf: bind = CTRL SUPER ALT, K, exec, ~/.local/bin/kore-panel
Para que Kore se abra y te salude al iniciar sesión:
  Lua:   hl.on("hyprland.start", function () hl.exec_cmd("~/.local/bin/kore-panel --greet") end)
  .conf: exec-once = ~/.local/bin/kore-panel --greet
DONE
