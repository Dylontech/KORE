# Kore 0.1.0

Base inicial del servicio local de chat de Kore. Esta entrega implementa el contrato v1,
proveedores fake, Ollama, DeepSeek, Gemini, GPT y Grok, además de configuración desde el
panel. No modifica end-4 ni la configuración activa de Hyprland.

## Desarrollo

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
PYTHONPATH=src .venv/bin/python -m pytest -q
```

## Ejecutar con fake

`kored` requiere `XDG_RUNTIME_DIR` y crea el socket privado en `$XDG_RUNTIME_DIR/kore/kored.sock`.

```bash
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:?Usa un runtime dir de usuario válido}"
export KORE_PROVIDER=fake
PYTHONPATH=src .venv/bin/python -m kore.kored
```

En otra terminal:

```bash
PYTHONPATH=src .venv/bin/python -m kore.korectl health
printf '%s\n' '{"session_id":"panel-1","request_id":"turn-1","message":"Hola, Kore"}' | PYTHONPATH=src .venv/bin/python -m kore.korectl chat
printf '%s\n' '{"session_id":"panel-1"}' | PYTHONPATH=src .venv/bin/python -m kore.korectl clear
```

## Ollama

No descarga modelos ni cambia de proveedor automáticamente. Configura un modelo instalado antes de iniciar:

```bash
KORE_PROVIDER=ollama KORE_MODEL=nombre-del-modelo PYTHONPATH=src .venv/bin/python -m kore.kored
```

Cada solicitud limita Ollama a 8192 tokens de contexto y 2048 tokens de salida para evitar generaciones ilimitadas y reducir el uso de memoria.

## API externa para tareas grandes

Las conversaciones normales continúan en el proveedor local. Si el mensaje contiene una
solicitud operativa (por ejemplo, modificar el sistema, crear un archivo, interactuar con
una aplicación o lanzar Codex), Kore muestra primero una autorización en el panel. Solo
después de aceptarla envía el mensaje y el contexto temporal de la sesión a un endpoint
compatible con OpenAI y solicita un **plan**. Esta versión no ejecuta comandos, no crea
archivos y no abre aplicaciones por sí sola.

Configura el endpoint sin guardar la clave en el repositorio:

```bash
export KORE_EXTERNAL_URL=https://api.openai.com/v1
export KORE_EXTERNAL_MODEL=nombre-del-modelo
export KORE_EXTERNAL_API_KEY='tu-clave'
KORE_PROVIDER=ollama KORE_MODEL=nombre-del-modelo-local kored
```

También se aceptan `external_url`, `external_model` y `external_api_key` en
`$XDG_CONFIG_HOME/kore/config.toml`; las variables de entorno tienen prioridad. Si no se
configura la API externa, las solicitudes operativas devuelven un diagnóstico y no salen
del equipo.

Para reapertura en Hyprland, usa [kore-toggle.sh](integrations/hyprland/kore-toggle.sh) en
el atajo `Ctrl+Super+Alt+K`; reutiliza la instancia existente mediante Quickshell IPC.

## Estado de verificación

- Pruebas API y contrato: `5 passed`.
- Compilación y pruebas backend: correctas en `.venv`.
- Ollama: disponible mediante `KORE_PROVIDER=ollama` y `KORE_MODEL`; no se modifica automáticamente el proveedor.
- Panel Quickshell aislado: cargado correctamente con el smoke test frontend.
- El panel incluye copiar respuestas, confirmación de limpieza, scroll, nombres accesibles y reintento de mensajes/servicio.
- La fase de integración end-4 tiene un staging opcional, informe de compatibilidad y reversión protegida; no modifica la configuración activa.
- La integración con end-4, persistencia, voz, memoria, captura de pantalla, internet y ejecución de comandos siguen fuera del alcance de 0.1.
- API externa de planificación: implementada con consentimiento explícito y endpoint compatible con OpenAI; ejecución de planes queda pendiente para la fase 0.6.

