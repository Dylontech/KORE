# Kore 0.1.0 | Encargo para el agente de frontend

> Implementa una vista Quickshell/QML aislada para conversar por texto con Kore. Lee 00, 01, 02 y 03. Trabaja en ui/quickshell/ y tests/frontend/. No edites el backend, la configuración activa de Hyprland ni los archivos de end-4. Entrega una interfaz ejecutable, un transporte simulado y otro real que respeten [el contrato](02_Estructura.md).

## Composición visual

La referencia es el panel oscuro y estrecho de end-4. En la captura, la barra superior de la aplicación queda fuera del panel. Dentro aparecen Inteligencia, Traductor y Anime, un centro vacío con icono de cerebro y un compositor abajo. La integración futura sustituye solo el contenido de Inteligencia. En esta entrega aislada no falsifiques pestañas funcionales.

| Zona | Comportamiento |
|---|---|
| Cabecera | Nombre Kore, estado del servicio y proveedor. Etiqueta «Simulación» siempre visible en modo de prueba. |
| Identidad | Monograma K o recurso original local pequeño, acento esmeralda, fondo carbón y bordes redondeados. Reservar espacio plegable para el futuro avatar. |
| Vacío | «Hola, soy Kore. ¿En qué trabajamos hoy?» como bienvenida visual, sin crear un turno artificial. |
| Conversación | Historial desplazable con autor, texto seleccionable, ajuste de palabras y botón para copiar. Distinguir pendientes y errores con texto además de color. |
| Compositor | Campo multilínea, enviar, limpiar conversación y reintentar cuando proceda. Sin micrófono, cámara ni controles sin implementar. |

Probar ancho de 360 a 480 px y alturas de 600 a 1000 px con escalado del escritorio. El historial cede espacio antes que el compositor. No tapar la última línea. Mantener posición al leer mensajes antiguos y desplazar al final si ya se estaba allí.

## Piezas propuestas

- `shell.qml` crea una ventana de ensayo independiente. `KorePanel.qml` recibe el transporte y el tema. Solo el contenedor conoce detalles de Quickshell.
- `Theme.qml` centraliza colores, escala, tipografía y radios. Evitar importaciones de módulos privados de end-4 en la vista reutilizable.
- `ChatHistory.qml`, `Composer.qml` y `StatusHeader.qml` presentan datos. `ChatController.qml` posee sesión, historial visible, borrador y solicitud pendiente.
- `MockTransport.qml` reproduce los ejemplos y permite forzar retraso, error y recuperación. `CliTransport.qml` ejecuta korectl. Ambos presentan las mismas operaciones y notificaciones.

## Secuencia de trabajo

1. Inspecciona el ejecutable y módulos QML disponibles. Comprueba la sintaxis de lanzamiento local mediante la ayuda instalada. Usa una configuración separada sin reiniciar la sesión de end-4. Registra el comando realmente comprobado.
2. Implementa el transporte de prueba seleccionable con `KORE_UI_MOCK=1`. Sin esa variable, usa el puente real. Si no existe, informa del problema en vez de simular éxito.
3. Al iniciar, genera un session_id válido por instancia. Ejecuta health y comprueba api_version=1. Distingue servicio disponible de proveedor listo. Si cambia el servicio y se pierde el contexto, informa de que la memoria es temporal. No prometas detectar reinicios silenciosos.
4. Usa el proceso de Quickshell disponible en la versión instalada. Invoca mediante una lista fija de argumentos, por ejemplo `["korectl","chat"]`. Escribe una línea JSON serializada en stdin cuando esté listo. No uses bash -c, interpolación de shell, archivos temporales ni texto del usuario en argumentos. Acumula stdout hasta completar la respuesta. Analiza JSON aunque el código de salida sea distinto de cero.
5. Enter envía, Shift+Enter inserta salto y Tab recorre controles. Impide doble envío y mensajes vacíos. Respeta composición del teclado. Muestra el turno una vez como pendiente y conserva su texto hasta éxito. El usuario puede preparar otro borrador sin perderlo.
6. Valida sesión e identificador en respuestas correctas. Descarta eventos de operaciones vencidas. Si transcurren 70 segundos, libera la vista y ofrece reintento. Reutiliza el ID para texto idéntico, genera otro si se edita. Renderiza siempre texto plano, incluido HTML recibido.
7. Deshabilita limpiar mientras haya una petición activa. Con historial, pide confirmación y llama clear. Vacía la vista solo tras cleared=true de la sesión correcta. Al ocultar conserva el borrador y detén animaciones. Al destruir, libera el proceso sin detener kored.

## Matriz mínima de aceptación

| Acción | Resultado esperado |
|---|---|
| Abrir con mock | Indicador de simulación, bienvenida y foco accesible |
| Enviar «Hola, Kore» dos veces con doble pulsación rápida | Un turno pendiente y una sola respuesta al primer envío |
| Pegar comillas, emoji, saltos y etiquetas HTML | Contenido literal sin ejecución ni recortes |
| Enviar con servicio apagado | Aviso claro, texto recuperable, reintento manual |
| Recibir JSON roto o respuesta vieja | Error controlado o descarte, sin mezclar sesiones |
| Leer arriba mientras llega respuesta | El scroll permanece en el mensaje leído |
| Limpiar y cancelar, luego confirmar | Primero conserva, después vacía al confirmar el servidor |
| Probar con kored fake y luego Ollama | Proveedor correcto y ningún éxito inventado |

Entrega capturas si hay sesión gráfica, resultados de comprobación QML, instrucciones de ejecución y límites observados. Si falta Wayland, informa que la revisión visual sigue pendiente. No simules que el panel ya está integrado en end-4.
