#!/usr/bin/env bash
# Draws the notifications of end-4 as a dock under the workspaces. Safe to run again.
set -eu

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source_dir="$script_dir/notification-dock"
emojis="$(cd "$script_dir/../.." && pwd)/2D/Emojis"
end4_root="${XDG_CONFIG_HOME:-$HOME/.config}/quickshell/ii"

case "$#:${1:-}" in
    0:) ;;
    2:--end4-root) end4_root="$2" ;;
    *) echo "Uso: $0 [--end4-root DIR]" >&2; exit 2 ;;
esac

target="$end4_root/modules/ii/notificationPopup"
popup="$target/NotificationPopup.qml"
[ -f "$popup" ] || {
    echo "No se encontró el popup de end-4: $popup" >&2
    exit 1
}
[ -d "$emojis" ] || echo "Aviso: falta $emojis; se usará el icono de cada aplicación" >&2

# After a reload end-4 sometimes starts with an empty history and overwrites the saved one.
# Keep the fullest copy, so that running this again does not replace a good one.
history="${XDG_CACHE_HOME:-$HOME/.cache}/quickshell/notifications/notifications.json"
if [ -f "$history" ]; then
    kept="$(stat -c %s -- "$history.kore-backup" 2>/dev/null || echo 0)"
    [ "$(stat -c %s -- "$history")" -le "$kept" ] || cp -p -- "$history" "$history.kore-backup"
fi

# An update of end-4 brings its own popup back; that newer one is what must be restored later.
if ! grep -q 'Kore notification dock' "$popup"; then
    cp -p -- "$popup" "$popup.kore-backup"
fi

path="${emojis//\\/\\\\}"
path="${path//\"/\\\"}"
rules="$(<"$source_dir/emojis.js")"
printf '%s\n' "${rules/@KORE_EMOJIS@/"$path"}" > "$target/emojis.js.kore-new"
cp -- "$source_dir/NotificationDock.qml" "$target/NotificationDock.qml.kore-new"
cp -- "$source_dir/NotificationPopup.qml" "$popup.kore-new"
for file in emojis.js NotificationDock.qml NotificationPopup.qml; do
    mv -f -- "$target/$file.kore-new" "$target/$file"
done
# Quickshell does not notice replaced files. This makes it reload once, with everything in place.
touch -c -- "$end4_root/shell.qml"

printf 'Dock de notificaciones instalado en %s\n' "$target"
