# Panel Quickshell aislado

Ejecutar desde la raíz del proyecto:

```bash
KORE_UI_MOCK=1 qs -p ui/quickshell/shell.qml
```

El mock es el modo predeterminado y muestra `Simulación`. Para usar `korectl` real:

```bash
KORE_UI_MOCK=0 qs -p ui/quickshell/shell.qml
```

La ventana es independiente y no modifica end-4 ni Hyprland. El transporte real requiere que
`korectl` y `kored` estén en `PATH`; el atajo intenta arrancar `kored` automáticamente si no
encuentra una instancia activa.

## Configuración y reapertura

El botón `⚙` abre la configuración de proveedor. Permite seleccionar `ollama`, `deepseek`,
`gemini`, `gpt` o `grok`, indicar modelo, endpoint y clave. La clave se guarda únicamente
en la configuración local de Kore con permisos privados.

Para mantener el chat local, guarda primero Ollama. Después marca **Configurar API
para tareas avanzadas** y guarda un modelo remoto. En el panel real, pide por ejemplo
«Crea saludo.txt con el texto Hola». Revisa el modelo y el mensaje antes de pulsar
**Enviar a la API**; luego verifica la ruta y el contenido antes de **Aplicar cambio**.
Cancelar no modifica archivos. El modo Simulación no realiza operaciones.
Consulta el [alcance y la papelera](../../README.md#cambios-de-archivos-con-autorización).

La ventana se oculta al cerrarla para conservar la sesión y expone el IPC `kore toggle`.
Para probar la copia aislada con `Ctrl+Super+Alt+K` en Hyprland, agrega a tu configuración activa:

```ini
bind = CTRL SUPER ALT, K, exec, /ruta/al/repositorio/integrations/hyprland/kore-toggle.sh
```

El script reutiliza la instancia existente y solo inicia Quickshell si todavía no existe.
Por defecto inicia la versión de prueba (`KORE_UI_MOCK=1`) desde este repositorio. Para
probar el backend real, inicia el atajo con `KORE_UI_MOCK=0`.

## Mejoras del panel 0.1

- `Copiar` copia cada respuesta de Kore al portapapeles.
- `Editar` permite corregir cualquier mensaje propio, incluso si falló. `Reenviar`
  (Ctrl+Enter) retoma la conversación desde ahí y sustituye los mensajes posteriores.
  Cancelar conserva el original y el borrador. Editar no revierte cambios en archivos
  ni reutiliza autorizaciones.
- `Limpiar` pide confirmación antes de borrar la conversación.
- El historial tiene barra de desplazamiento y se desplaza al final al añadir mensajes.
- Los controles tienen nombres accesibles y el editor permite seleccionar texto.
- Los errores de servicio muestran `Reintentar`; el botón distingue entre recuperar el servicio y repetir el último mensaje.
- El transporte CLI informa JSON inválido, errores del servicio y salidas no exitosas de `korectl`.
- El estado de conexión de Ollama comprueba que haya un modelo configurado y que el servicio responda.

## Prueba frontend

Smoke test sin modificar la sesión gráfica:

```bash
bash tests/frontend/test_quickshell_smoke.sh
```

La prueba usa `QT_QPA_PLATFORM=offscreen`, espera `Configuration Loaded` y termina el proceso después de la carga. La prueba visual manual se realiza en una sesión Hyprland con el comando del panel real; se deben comprobar copiar, limpiar con cancelación/confirmación, scroll, error y reintento.

