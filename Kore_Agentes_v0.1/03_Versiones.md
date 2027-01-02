# Kore | Versiones y criterios de aceptación

Estado revisado el 29 de diciembre de 2026, con la 0.1.1 publicada. Una meta se cierra solo cuando cumple toda su condición. El [README](../README.md) describe el uso y las novedades de cada versión.

Los demás documentos de esta carpeta conservan el encargo inicial. Donde mencionan Ollama o modelos locales ya no aplican: el chat y el dictado usan solo API externas desde el 25 de diciembre de 2026.

## Versiones publicadas

| Versión | Fecha | Contenido |
|---|---|---|
| [0.1.0](https://github.com/Dylontech/KORE/releases/tag/v0.1.0) | 29 de diciembre de 2026 | Primera versión. Además del chat y el panel, adelanta buena parte de las metas 0.2 a 0.5. |
| [0.1.1](https://github.com/Dylontech/KORE/releases/tag/v0.1.1) | 29 de diciembre de 2026 | Corrige el apagado del servicio. |

También incluyen funciones que no estaban en el plan: control de Hyprland y rutinas, archivos y comandos con autorización, búsqueda web, recordatorios y alarmas, Gmail en solo lectura, WhatsApp, iniciativa y el dock de notificaciones para end-4.

## Metas

| Meta | Entrega | Condición para cerrar | Estado |
|---|---|---|---|
| 0.1.0 | Chat de texto y panel QML aislado | Fake y una API responden, se limpia la sesión y se recupera ante desconexión sin cambiar end-4. | Publicada |
| 0.2.0 | Voz mexicana | Transcripción en español, respuesta interrumpible, alternativa textual y micrófono apagado al terminar el dictado si no estaba activo. | Parcial |
| 0.3.0 | Integración end-4 | Detectar variante, instalar en copia de prueba, conservar Traductor y Anime, verificar atajos y desinstalación. | Parcial |
| 0.4.0 | Avatar | Comparar 3D y 2D, expresiones y labios. Ocultar detiene el renderizado. Publicar mediciones. | Implementada |
| 0.5.0 | Memoria y personalidad | Recuperar un recuerdo autorizado por relación, corregirlo y borrarlo con sus derivados. Separar proyectos. | Implementada |
| **0.6.0** | **Desarrollo y herramientas** | Primer flujo autorizado con Claude Code y VS Code, revisión de cambios y pruebas. Documentar funciones reales de Copilot y alternativa manual. | **Siguiente** |
| 0.7.0 | Visión y presencia | Captura puntual y permisos por aplicación, revocación efectiva, ventanas emergentes sin foco y libre solo al activarlo. | Parcial |
| 0.8.0 | Habitación y tienda | Expandir y volver al panel, comprar un dulce y equipar ropa sin perder el inventario al reiniciar. | Parcial |
| 0.9.0 | Android | Emparejar, recibir un aviso y revocar el dispositivo. Sin acceso público por defecto. | Sin empezar |
| 1.0.0 | Distribución | Instalación y desinstalación reproducibles en otro equipo, licencias revisadas, documentación, migración y copia de seguridad. | Parcial |
| 1.x | Extensiones | Gato, nuevas habitaciones y paquetes comunitarios con compatibilidad declarada. | Sin empezar |

## Pendiente en las metas parciales

**0.2.0, voz.** Funcionan «Oye Kore», el dictado por API, las respuestas con Piper y el botón **Callar**. El dictado se activa con un clic y termina con el silencio, en lugar de mantener pulsado.

- [ ] Elegir una voz mexicana. La predeterminada es argentina (`es_AR-daniela-high`).

**0.3.0, end-4.** Funcionan el informe de compatibilidad, la copia de prueba con reversión y el dock de notificaciones, que es opcional.

- [ ] Integrar el panel en la configuración activa de end-4, conservando Traductor y Anime.
- [ ] Verificar los atajos en esa integración. Hoy el usuario añade el suyo a mano.

**0.4.0, avatar.** Funcionan un avatar 3D y otro 2D de texto, a elegir, con estados de reposo, escucha, pensamiento, habla, autorización y desconexión.

- [x] Sincronizar los labios con el audio.
- [x] Comparar con un avatar 3D. Se mantienen [los dos](../ui/quickshell/README.md#consumo-3d-o-2d).
- [x] Publicar mediciones de consumo con el panel visible y oculto.

**0.7.0, visión.** Kore mira el monitor o una ventana cuando se lo piden, muestra la imagen antes de enviarla y recuerda el permiso por programa.

- [x] Captura puntual con permiso por aplicación y revocación.
- [ ] Ventanas emergentes sin foco.
- [ ] Modo libre, solo al activarlo.

**0.8.0, habitación.** Funcionan expandir el panel a pantalla completa y volver sin perder el chat, y una habitación con cuatro zonas: clóset, librero, escritorio y cama.

- [x] Crear la habitación.
- [x] Cambiar la ropa de Kore desde el clóset.
- [ ] Crear la tienda y el inventario.

**1.0.0, distribución.** Existen el instalador, el desinstalador y la licencia GPL-3.0.

- [ ] Probar la instalación en otro equipo.
- [ ] Revisar las licencias de dependencias, voces y recursos gráficos.
- [ ] Ofrecer copia de seguridad, restauración y migración de los datos.

## Siguiente meta: 0.6.0

Kore ya abre proyectos de VS Code y avisa de cambios sin commit, y ejecuta tareas con un agente en una copia, con revisión del diff, y recibe diagnósticos de VS Code. El agente elegido es Claude Code, en lugar de Codex, desde el 31 de diciembre de 2026. El resto del diseño previsto en [Futuros](04_Futuros.md#codex-copilot-y-android) no cambia.

- [x] Recibir de VS Code los diagnósticos seleccionados, con consentimiento. Los resultados de sus pruebas no: esa API sigue siendo experimental y las extensiones normales no pueden usarla. Los sustituye el botón **Probar**.
- [x] Crear una tarea para Claude Code con proyecto, rama, objetivo, límites y criterios, y autorizarla antes de empezar.
- [x] Ejecutarla en una copia aparte, sin comandos ni cambios en el proyecto.
- [x] Consultar el estado de la tarea y cancelarla por chat.
- [x] Mostrar las tareas en el panel.
- [x] Mostrar el diff antes de aceptar los cambios. Si hay un conflicto, detener la escritura y conservar los cambios ajenos.
- [x] Ejecutar las pruebas del proyecto, con permiso y aisladas, y mostrar su resultado antes de aceptar.
- [ ] Documentar qué permite Copilot y la alternativa manual cuando no haya una interfaz compatible.

## Política de entregas

- Usar etiquetas `vMAJOR.MINOR.PATCH`, registrar los cambios incompatibles y mantener el número del contrato separado de la versión del producto.
- Los números de las metas no cambian. La próxima versión con funciones nuevas será la 0.6.0, aunque queden pendientes de metas anteriores, que pueden entregarse en cualquier versión. Los parches, como la 0.1.1, solo llevan correcciones compatibles.
- Cada cambio debe incluir objetivo, componentes, pruebas ejecutadas, resultado, forma de revertir y pendientes.
- Una nueva operación puede ampliar v1 si los clientes antiguos siguen funcionando. Para romper campos o semántica, preparar contrato nuevo y migración.
- Antes de publicar: CI en verde, pruebas del panel en local porque la CI no tiene Quickshell, versión y novedades actualizadas en el README, etiqueta y Release.

Los experimentos de Godot pueden avanzar en paralelo, sin añadir dependencias gráficas al chat. No condicionar el progreso de otros módulos a la disponibilidad de un modelo 3D definitivo.
