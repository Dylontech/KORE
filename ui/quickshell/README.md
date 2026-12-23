# Panel Quickshell aislado

Ejecutar desde la raíz del proyecto:

```bash
KORE_UI_MOCK=1 qs -p ui/quickshell/shell.qml
```

El mock es el modo predeterminado y muestra `Simulación`. Para usar `korectl` real:

```bash
KORE_UI_MOCK=0 qs -p ui/quickshell/shell.qml
```

La ventana es independiente y no modifica end-4 ni Hyprland. El transporte real requiere que `korectl` esté en `PATH` y que `kored` esté ejecutándose.

## Configuración y reapertura

El botón `⚙` abre la configuración de proveedor. Permite seleccionar `ollama`, `deepseek`,
`gemini`, `gpt` o `grok`, indicar modelo, endpoint y clave. La clave se guarda únicamente
en la configuración local de Kore con permisos privados.

La ventana se oculta al cerrarla para conservar la sesión y expone el IPC `kore toggle`.
Para usar `Ctrl+Super+Alt+K` en Hyprland, agrega a tu configuración activa:

```ini
bind = CTRL SUPER ALT, K, exec, /ruta/al/repositorio/integrations/hyprland/kore-toggle.sh
```

El script reutiliza la instancia existente y solo inicia Quickshell si todavía no existe.

## Mejoras del panel 0.1

- `Copiar` copia cada respuesta de Kore al portapapeles.
- `Limpiar` pide confirmación antes de borrar la conversación.
- El historial tiene barra de desplazamiento y se desplaza al final al añadir mensajes.
- Los controles tienen nombres accesibles y el editor permite seleccionar texto.
- Los errores de servicio muestran `Reintentar`; el botón distingue entre recuperar el servicio y repetir el último mensaje.
- El transporte CLI informa JSON inválido, errores del servicio y salidas no exitosas de `korectl`.

## Prueba frontend

Smoke test sin modificar la sesión gráfica:

```bash
bash tests/frontend/test_quickshell_smoke.sh
```

La prueba usa `QT_QPA_PLATFORM=offscreen`, espera `Configuration Loaded` y termina el proceso después de la carga. La prueba visual manual se realiza en una sesión Hyprland con el comando del panel real; se deben comprobar copiar, limpiar con cancelación/confirmación, scroll, error y reintento.

