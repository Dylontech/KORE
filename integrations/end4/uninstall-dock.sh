#!/usr/bin/env bash
# Gives end-4 its own notification popup back.
set -eu

end4_root="${XDG_CONFIG_HOME:-$HOME/.config}/quickshell/ii"
case "$#:${1:-}" in
    0:) ;;
    2:--end4-root) end4_root="$2" ;;
    *) echo "Uso: $0 [--end4-root DIR]" >&2; exit 2 ;;
esac

target="$end4_root/modules/ii/notificationPopup"
popup="$target/NotificationPopup.qml"
[ -f "$popup.kore-backup" ] || {
    echo "No hay una copia del popup original; no se cambia nada: $target" >&2
    exit 1
}

# After a reload end-4 sometimes starts with an empty history and overwrites the saved one.
# Keep the fullest copy, so that running this again does not replace a good one.
history="${XDG_CACHE_HOME:-$HOME/.cache}/quickshell/notifications/notifications.json"
if [ -f "$history" ]; then
    kept="$(stat -c %s -- "$history.kore-backup" 2>/dev/null || echo 0)"
    [ "$(stat -c %s -- "$history")" -le "$kept" ] || cp -p -- "$history" "$history.kore-backup"
fi

if [ ! -f "$popup" ] || grep -q 'Kore notification dock' "$popup"; then
    mv -f -- "$popup.kore-backup" "$popup"
else
    rm -f -- "$popup.kore-backup"  # An update of end-4 already restored it.
fi
rm -f -- "$target/NotificationDock.qml" "$target/emojis.js"
touch -c -- "$end4_root/shell.qml"  # Makes a running Quickshell reload.
printf 'Popup original de end-4 restaurado en %s\n' "$target"
