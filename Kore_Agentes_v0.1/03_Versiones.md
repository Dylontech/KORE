# Kore | Versiones y criterios de aceptación

Plan de desarrollo propuesto. Ninguna versión se marca como publicada. Usar etiquetas vMAJOR.MINOR.PATCH, registrar cambios incompatibles y mantener el número del contrato separado de la versión del producto.

| Meta | Entrega | Condición para cerrar |
|---|---|---|
| 0.1.0 | Chat de texto local y panel QML aislado | Fake y Ollama responden, se limpia la sesión y se recupera ante desconexión sin cambiar end-4. |
| 0.2.0 | Voz mexicana | Pulsar para hablar, transcripción en español, respuesta interrumpible, alternativa textual y micrófono apagado al soltar. |
| 0.3.0 | Integración end-4 | Detectar variante, instalar en copia de prueba, conservar Traductor y Anime, verificar atajos y desinstalación. |
| 0.4.0 | Avatar | Comparar 3D y 2D, expresiones y labios. Ocultar detiene el renderizado. Publicar mediciones. |
| 0.5.0 | Memoria y personalidad | Recuperar un recuerdo autorizado por relación, corregirlo y borrarlo con sus derivados. Separar proyectos. |
| 0.6.0 | Desarrollo y herramientas | Primer flujo autorizado con Codex y VS Code, revisión de cambios y pruebas. Documentar funciones reales de Copilot y alternativa manual. |
| 0.7.0 | Visión y presencia | Captura puntual y permisos por aplicación, revocación efectiva, ventanas emergentes sin foco y libre solo al activarlo. |
| 0.8.0 | Habitación y tienda | Expandir y volver al panel, comprar un dulce y equipar ropa sin perder el inventario al reiniciar. |
| 0.9.0 | Android | Emparejar, recibir un aviso y revocar el dispositivo. Sin acceso público por defecto. |
| 1.0.0 | Distribución | Instalación y desinstalación reproducibles en otro equipo, licencias revisadas, documentación, migración y copia de seguridad. |
| 1.x | Extensiones | Gato, nuevas habitaciones y paquetes comunitarios con compatibilidad declarada. |

## Orden de integración de 0.1

- [ ] M1. Backend y frontend concuerdan con los seis ejemplos de [contrato](02_Estructura.md). Fake funciona sin red ni modelo.
- [ ] M2. El puente envía JSON sin interpolar texto. El panel muestra estados de espera, error, éxito y sesión vacía.
- [ ] M3. Ensayar dos turnos, limpiar, reiniciar el servicio y repetir con un modelo disponible. Diferenciar claramente simulación de inferencia real.
- [ ] M4. Verificar que no hay grabación, capturas, búsquedas, escritura en dotfiles ni persistencia de conversaciones.
- [ ] M5. Documentar comandos exactos y reproducir desde una copia limpia. Si falta Hyprland u Ollama, marcar la prueba pendiente y conservar evidencia parcial.

## Política de entregas

Cada cambio debe incluir objetivo, componentes, pruebas ejecutadas, resultado, forma de revertir y pendientes. Mantener parches para correcciones compatibles. Una nueva operación puede ampliar v1 si los clientes antiguos siguen funcionando. Para romper campos o semántica, preparar contrato nuevo y migración.

Los experimentos de Godot pueden empezar en paralelo, sin añadir dependencias gráficas al chat. No condicionar el progreso de otros módulos a la disponibilidad de un modelo 3D definitivo.
