# Arquitectura y Mejoras: Asistente Virtual para Hyprland (v4)

Este documento recopila las propuestas de arquitectura y optimización para estabilizar y escalar el asistente integrado en **Arch Linux / EndeavourOS** con **Hyprland**.

---

## 1. Migración a Modelos en la Nube (APIs)

* **Problema:** Los modelos locales con Ollama se ven limitados por los 4 GB de VRAM de la RTX 3050, generando cuellos de botella.
* **Mejora:** Delegar el razonamiento, la comprensión de lenguaje natural y el *Tool Calling* (llamada a funciones) a APIs en la nube (Gemini, OpenAI, Claude, etc.).
* **Beneficio:** Libera la GPU local para el renderizado de Hyprland, la interfaz en **Quickshell**, el avatar y el procesamiento de audio en tiempo real.

---

## 2. Desacoplamiento: Intención vs. Ejecución (Solución a errores al abrir apps)

* **Problema:** Al intentar que el modelo transcriba y ejecute directamente, puede adivinar mal y abrir aplicaciones incorrectas.
* **Mejora:** Implementar un flujo de 3 pasos con **salidas estructuradas (JSON)**:
  1. **Transcripción (STT):** Whisper convierte la voz a texto.
  2. **Clasificación de Intención (API):** El modelo no ejecuta nada; solo devuelve un JSON estructurado.

     ```json
     {
       "intent": "open_app",
       "target": "navegador",
       "confidence": 0.95
     }
     ```
  3. **Resolución Local (Python):** Un script local busca `"navegador"` en una tabla/diccionario de alias vinculado a los archivos `.desktop` del sistema o ejecuta coincidencia difusa (*fuzzy matching*).
* **Manejo de incertidumbre (Aprendizaje incremental):**
  * Si la confianza es baja o el alias no existe en la tabla local, el script detiene la ejecución y pregunta: *"No te entendí. ¿Quieres vincular esta frase a una aplicación?"*.
  * Una vez confirmado, guarda el nuevo alias en la base de datos local (JSON/SQLite) para futuras órdenes.
* **Ejecución en Hyprland:** El script envía el comando seguro directamente mediante `hyprctl dispatch exec <ejecutable>`.

---

## 3. Interfaz, Avatar y Ventana Invocable

* **Estructura:** Mantener un cliente ligero usando **Quickshell** (o un cuadro flotante dedicado) invocable mediante un *keybind* o regla de ventana (`windowrule`) en Hyprland.
* **Simplificación del Avatar:** En lugar de animaciones complejas difíciles de mantener, usar estados visuales sencillos (reposo, escuchando, pensando, hablando) controlados por eventos del backend en Python (por ejemplo, imágenes/GIFs/sprites o reactividad simple al volumen de la voz).
* **Modo Dual:** Permitir tanto la interacción directa por voz como un panel de chat de texto para guardar notas, consultar información o revisar salidas largas.

---

## 4. Seguridad y Permisos (Autorización Explícita)

* **Visión de pantalla (Ver lo que haces):** Implementar un *flag* o atajo para capturar la pantalla (ej. con `grim`) y enviarla a la API solo cuando se autorice expresamente.
* **Comandos privilegiados:** Para acciones del sistema o comandos de terminal sensibles, el asistente debe proponer el comando en la interfaz y esperar una confirmación explícita (botón o comando de voz de confirmación) antes de ejecutarlo.

---

## 5. Hoja de Ruta Sugerida

1. **Fase 1 (Core de Voz y Apps):** Conectar Whisper → API (JSON estructurado) → Script Python con tabla de alias → `hyprctl`.
2. **Fase 2 (Interfaz Quickshell):** Crear la ventana flotante invocable con el indicador de estado del avatar y el historial de chat.
3. **Fase 3 (TTS y Respuesta):** Integrar síntesis de voz ligera para que el asistente responda hablando.
4. **Fase 4 (Herramientas Avanzadas):** Añadir búsqueda en internet, lectura de correos, captura de pantalla bajo demanda y ejecución de comandos con confirmación.