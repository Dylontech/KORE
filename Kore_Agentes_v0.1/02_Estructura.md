# Kore | Estructura y contrato compartido

**Contrato v1 para 0.1.0** · Fuente común para [backend](05_Backend_inicial.md) y [frontend](06_Frontend_inicial.md). Si un cambio afecta al otro agente, actualizar aquí y en los ejemplos antes de integrarlo.

## Repositorio propuesto

| Ruta relativa | Propietario | Contenido |
|---|---|---|
| docs/kore/ | Integración | Estos siete documentos, decisiones y evidencias |
| contracts/v1/ | Backend | Esquemas JSON y ejemplos compartidos |
| pyproject.toml, src/kore/ | Backend | Paquete, entradas kored y korectl |
| src/kore/api/ | Backend | Rutas HTTP y conversión de errores |
| src/kore/core/ | Backend | Configuración, sesión y reglas de conversación |
| src/kore/providers/ | Backend | Adaptadores fake y Ollama |
| tests/backend/ | Backend | Pruebas unitarias, contrato y proceso real |
| ui/quickshell/ | Frontend | shell.qml aislado, componentes, tema y transporte |
| tests/frontend/ | Frontend | Casos de QML y guion visual |
| integrations/end4/ | Frontend desde 0.3 | Adaptador opcional, instalación y reversión |
| tests/e2e/, README.md | Integración | Arranque, pruebas cruzadas y diagnóstico |

No crear directorios vacíos para funciones futuras. El núcleo desconoce QML. La vista desconoce Ollama. El puente traduce operaciones de la interfaz al servicio y conserva sus respuestas JSON.

## Contrato mínimo

El servicio escucha en `$XDG_RUNTIME_DIR/kore/kored.sock`. El cliente lee la misma ruta. En pruebas se define XDG_RUNTIME_DIR temporal privado. HTTP local sin puerto TCP. Entrada y salida UTF-8. El puente imprime exactamente una línea JSON en stdout, incluidos errores controlados. Diagnóstico sin contenido en stderr. Salida 0 en éxito y distinta de 0 en error.

| Operación | Proceso con argumentos constantes | Ruta | Entrada |
|---|---|---|---|
| Estado | korectl health | GET /v1/health | Sin entrada |
| Conversar | korectl chat | POST /v1/chat | Un objeto JSON terminado en salto de línea por stdin |
| Limpiar | korectl clear | POST /v1/clear | Un objeto con session_id por stdin |

Para cada operación con entrada, leer una línea y responder sin esperar EOF. JSON.stringify escapa los saltos del mensaje. Sin shell. Un envío simultáneo por sesión. Los turnos previos los mantiene el servidor en RAM. Al reiniciar se pierden.

### Ejemplos canónicos para fixtures

Guardar los objetos siguientes como archivos separados bajo contracts/v1/. El frontend puede copiarlos a su adaptador de prueba mientras se prepara el backend.

**health.ok.json** · 200 indica proceso vivo. provider identifica el proveedor configurado, sin garantizar disponibilidad del modelo.

```json
{"ok":true,"api_version":1,"provider":"fake"}
```

**chat.request.json** · session_id y request_id son identificadores ASCII de 1 a 64 caracteres con letras, números, guion o guion bajo. message es texto de 1 a 4000 caracteres Unicode tras recortar espacios externos. Rechazar campos extra.

```json
{"session_id":"panel-1","request_id":"turn-1","message":"Hola, Kore"}
```

**chat.ok.json** · 200, respuesta determinista de fake para ese mensaje. provider admite fake u ollama. En la primera versión mode vale natural y emotion admite neutral o happy.

```json
{"ok":true,"session_id":"panel-1","request_id":"turn-1","reply":"¡Hola! ¿En qué trabajamos hoy?","provider":"fake","mode":"natural","emotion":"happy"}
```

**clear.request.json** y **clear.ok.json** · Limpiar es idempotente, incluso si no hay historial.

```json
{"session_id":"panel-1"}
```
```json
{"ok":true,"session_id":"panel-1","cleared":true}
```

**chat.error.json** · 503 de ejemplo. request_id es null si se desconoce.

```json
{"ok":false,"request_id":"turn-1","error":{"code":"provider_unavailable","message":"Ollama no está disponible.","retryable":true}}
```

| HTTP | code | Comportamiento |
|---|---|---|
| 422 | invalid_request | Corregir entrada |
| 409 | busy | Esperar a que termine la operación |
| 409 | request_conflict | Generar otro ID si cambió el mensaje |
| 503 | model_missing | Configurar un modelo instalado |
| 503 | provider_unavailable | Reintento manual |
| 504 | timeout | Reintento manual |
| 502 | invalid_response | Descartar respuesta mal formada |
| 500 | internal_error | Diagnóstico local sin datos privados |
| Solo puente | service_unavailable | Comprobar kored y el socket |
| Solo vista | transport_error | Proceso ausente, salida inválida o respuesta incompatible |

Reintentar el mismo turno con el mismo ID. Para respuestas exitosas aún en historial, devolver el resultado almacenado sin duplicarlo. Al limpiar, borrar historial y claves de esa sesión. Si el texto cambia utilizar un ID nuevo. La interfaz espera como máximo 70 s, el puente 65 s y el proveedor 60 s.

## Flujo de integración

1. Backend materializa los seis ejemplos y publica cómo ejecutar fake. Frontend avanza con los ejemplos incrustados y su transporte sustituible.
2. Probar el puente real con fake antes de conectar Ollama. Confirmar que una respuesta tardía no se muestra en otra sesión.
3. Integración verifica los tres comandos y repite las pruebas sin servicio. Registrar versiones, entorno, fallos y límites en el README. Nunca fusionar un cambio incompatible silenciosamente.
