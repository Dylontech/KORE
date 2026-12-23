# Kore | Tecnologías y decisiones técnicas

Lee [el contexto](00_Contexto_completo.md). Este documento separa dependencias de arranque de opciones por validar. No instales todo el catálogo.

## Base para 0.1.0

| Pieza | Elección propuesta | Razón y límite |
|---|---|---|
| Servicio | Python 3.11 o superior, asyncio, FastAPI, Uvicorn | Servicio de usuario, una sola instancia, HTTP sobre socket Unix. |
| Validación y transporte | Pydantic y HTTPX | Esquemas estrictos, límites de espera y cliente para Ollama y el puente local. |
| Configuración | TOML con tomllib | Archivo opcional, entorno para pruebas, ningún secreto en el repositorio. |
| Proveedor | Ollama local, adaptador intercambiable y proveedor de prueba determinista | Elegir un modelo instalado. Nunca descargar ni cambiar a nube automáticamente. |
| Interfaz | Quickshell, Qt 6 y QML | Prototipo aislado con controles reutilizables y colores sustituibles por el tema de end-4. |
| Puente | Ejecutable Python korectl mediante proceso QML | JSON por entrada y salida estándar, sin navegador, sin abrir puertos y sin insertar texto en comandos. |
| Calidad | pytest, pruebas asíncronas, Ruff, qmllint si está disponible | Separar fallos reales de módulos QML ausentes en el entorno de pruebas. |

La interfaz usa un proceso por petición solo en el prototipo. Probar latencia antes de cambiar a conexión persistente para voz o transmisión parcial. Mantener el puente ligero, sin cargar el servidor al importar el cliente.

## Entorno reproducible

- Inspeccionar primero `python --version`, `command -v qs`, `command -v quickshell`, `ollama list` y las rutas de configuración presentes. Distinguir Quickshell de instalaciones antiguas de AGS.
- Crear un entorno virtual del proyecto. Declarar dependencias directas en pyproject.toml, herramientas de desarrollo separadas, registrar versiones probadas y conservar un único archivo de bloqueo acorde al gestor elegido.
- Medir el modelo disponible antes de recomendar otro. Probar primero uno pequeño si ya está instalado. El tamaño en disco no predice por sí solo la VRAM. Registrar contexto, RAM, VRAM y latencia en el equipo real.
- Mantener los recursos gráficos y de voz fuera del núcleo. Verificar licencia de distribución y atribuciones de cada modelo, fuente, voz, prenda y textura antes de empaquetarlos.

## Decisiones para fases posteriores

| Área | Candidatos | Prueba antes de adoptar |
|---|---|---|
| Voz | PipeWire, Faster-Whisper en CPU, Piper es-MX, VAD opcional | Comparar latencia, acento, interrupción y consumo. Empezar con pulsar para hablar. |
| 3D | Godot 4, Blender, GLB, VRM con importador compatible | Validar esqueleto, expresiones, transparencia, entrada y suspensión bajo Wayland. |
| Alternativa visual | Qt Quick 3D o avatar QML por capas | Evaluar ante problemas de composición o carga. Compartir estados de animación. |
| Memoria | SQLite, relaciones indexadas, sqlite-vec y NetworkX opcionales | Probar borrado en cascada, separación por usuario y consultas sin extensiones. |
| Escritorio | Adaptadores hyprctl, D-Bus y portales | Detectar capacidades, permisos y pérdida de foco. Sin terminal genérica accesible al modelo. |
| Desarrollo | TypeScript para VS Code, adaptadores de agentes | Verificar interfaces públicas instaladas y licencias antes de prometer automatización. |
| Móvil | Kotlin y Jetpack Compose | Prototipo de emparejamiento y revocación en red privada independiente del socket local. |

## Experimento gráfico temprano

En una rama aislada comparar panel sin avatar, avatar 2D y personaje 3D de prueba con licencia adecuada. Ensayar 30 FPS visible, 15 en reposo y dibujo suspendido al ocultar. Medir por separado carga base, con Ollama y con un juego. Registrar GPU utilizada, resolución, RAM, VRAM, tiempos de cuadro y efecto en el juego. Repetir tras abrir y cerrar veinte veces. Estos valores son objetivos experimentales.

Godot puede funcionar como ventana independiente para habitación y modo libre. No asumir que una superficie Wayland se puede incrustar en QML. Si no se consigue integración fiable, usar representación QML en el panel y mantener Godot separado. Documentar el resultado antes de elegir el renderizador definitivo.
