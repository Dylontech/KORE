# Integración opcional con end-4

Salvo el [dock de notificaciones](#dock-de-notificaciones), esta carpeta prepara la fase 0.3 sin modificar la configuración activa de
Hyprland, Quickshell ni end-4. El repositorio no incluye una copia real de
end-4, por lo que la instalación requiere una copia de prueba indicada
explícitamente.

## Flujo seguro

1. Crea o selecciona una copia de prueba de end-4 fuera de la configuración activa.
2. Ejecuta `install.sh` con esa copia y un directorio de staging separado.
3. Revisa `compatibility-report.txt` e `install-manifest.txt`.
4. Abre el panel aislado con `run-panel.sh`.
5. Solo después de una revisión manual se podrá preparar un adaptador específico
   para la variante detectada. Este paquete no reemplaza automáticamente ningún
   módulo de end-4.
6. Ejecuta `uninstall.sh` para quitar únicamente el staging generado.

## Preparar una copia de prueba

```bash
bash integrations/end4/install.sh \
  --end4-copy /ruta/a/una/copia/de/prueba/end-4 \
  --staging-root /tmp/kore-end4-staging
```

La copia de prueba se analiza en modo lectura. El staging contiene una copia de
`ui/quickshell/`, un lanzador y los informes; no contiene cambios aplicados a
end-4.

## Verificar compatibilidad sin instalar

```bash
bash integrations/end4/verify.sh --root /ruta/a/una/copia/de/prueba/end-4
```

La verificación busca referencias a Inteligencia, Traductor, Anime y atajos,
pero no presupone nombres de archivos ni rutas concretas. La ausencia de una
coincidencia se reporta como pendiente, no se corrige automáticamente.

## Reversión

```bash
bash integrations/end4/uninstall.sh --staging-root /tmp/kore-end4-staging
```

El script solo acepta un staging que contenga el marcador generado por Kore.
No recibe ni elimina la copia de prueba de end-4.

## Dock de notificaciones

Dibuja todas las notificaciones del escritorio, no solo las de Kore, como una píldora bajo los números de
escritorio. Con el ratón encima se despliega con el texto completo, los botones y un emoji, y el tiempo se
detiene. **Modifica la configuración activa de end-4**: sustituye `NotificationPopup.qml` y guarda el original
como `NotificationPopup.qml.kore-backup`. El historial de la barra lateral no cambia.

```bash
bash integrations/end4/install-dock.sh    # Se puede repetir.
bash integrations/end4/uninstall-dock.sh  # Restaura el popup original.
```

Ambos usan `~/.config/quickshell/ii`; indica otra ruta con `--end4-root DIR`. Al terminar, Quickshell recarga
la barra y los botones de las notificaciones ya abiertas dejan de funcionar. Si una actualización de end-4
recupera su popup, vuelve a ejecutar `install-dock.sh`.

**Historial:** al recargar, end-4 a veces no lee el historial de notificaciones y lo sobrescribe con el siguiente
aviso. Ambos scripts guardan antes la copia más completa en
`~/.cache/quickshell/notifications/notifications.json.kore-backup`. Contiene el texto de tus notificaciones; bórrala
cuando no la necesites.

**Emojis:** se leen de `2D/Emojis`, que no se incluye en el repositorio. Las reglas de
[emojis.js](notification-dock/emojis.js) eligen la imagen según la aplicación y el título; gana la primera que
coincide. Tras editarlas, repite la instalación. Si falta una imagen, aparece el icono de la aplicación.
