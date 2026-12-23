# Kore 0.1.0

Base inicial del servicio local de chat de Kore. Esta entrega implementa el contrato v1, un proveedor fake determinista y un adaptador para Ollama local. No modifica end-4, Hyprland ni captura pantalla, audio o conversaciones persistentes.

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

## Estado de verificación

- Pruebas API y contrato: `3 passed`.
- Compilación y pruebas backend: correctas en `.venv`.
- Ollama: disponible mediante `KORE_PROVIDER=ollama` y `KORE_MODEL`; no se modifica automáticamente el proveedor.
- Panel Quickshell aislado: cargado correctamente con el smoke test frontend.
- El panel incluye copiar respuestas, confirmación de limpieza, scroll, nombres accesibles y reintento de mensajes/servicio.
- La fase de integración end-4 tiene un staging opcional, informe de compatibilidad y reversión protegida; no modifica la configuración activa.
- La integración con end-4, persistencia, voz, memoria, captura de pantalla, internet y ejecución de comandos siguen fuera del alcance de 0.1.

