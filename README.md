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

No descarga modelos. Configura un modelo instalado antes de iniciar:

```bash
KORE_PROVIDER=ollama KORE_MODEL=nombre-del-modelo PYTHONPATH=src .venv/bin/python -m kore.kored
```

Cada solicitud limita Ollama a 16 384 tokens de contexto y 2048 tokens de salida.
Si se agota la espera de Ollama y hay una API avanzada configurada, Kore ofrece
consultarla sin enviar el mensaje hasta que aceptes.

## Proveedores y privacidad

Selecciona el proveedor en el panel. Con Ollama el chat es local; al elegir una API
externa, **también las conversaciones normales** se envían a esa API. Si Kore detecta
una solicitud operativa o compleja, pide autorización antes de consultar el modelo avanzado.
No ejecuta comandos de shell. Sin API configurada, avisa y no realiza cambios.

### Cambios de archivos con autorización

1. Usa el panel real (`KORE_UI_MOCK=0`). En ⚙ configura el chat habitual, por ejemplo
   Ollama. Vuelve a ⚙, marca **Configurar API para tareas avanzadas**, elige proveedor,
   modelo, dirección y clave, y guarda. No sustituye al modelo del chat. Si no elegiste
   una API avanzada, se usa la API del chat o la que se conservó al volver a Ollama.
2. Prueba con «Crea notas.txt con el contenido Hola», «Añade mundo a notas.txt»,
   «Renombra notas.txt a prueba.txt» o «Borra prueba.txt». La detección usa palabras
   clave y longitud (1200 caracteres); empieza con `/api` para forzar la ruta avanzada.
   Incluye todos los datos en el mismo mensaje.
3. **Enviar a la API** muestra el cambio temporal de modelo, el destino y el mensaje.
   Solo se comparte ese mensaje, sin historial ni archivos del equipo. No incluyas secretos.
   Si ya usas el mismo modelo, se indica en vez de anunciar un cambio ficticio.
4. **Aplicar cambio** muestra la operación, las rutas y el texto propuesto cuando corresponde.
   Puedes cancelar en ambos pasos. No se ejecutan respuestas de texto libre. Cada permiso
   caduca en cinco minutos y se invalida al iniciar otro turno, limpiar la sesión o cambiar
   la configuración. Las solicitudes avanzadas no se agregan al contexto del chat normal.

Se permite una operación por propuesta: crear una carpeta o archivo, sobrescribir,
añadir texto, reemplazar una coincidencia literal (UTF-8 de hasta 8 MiB), copiar,
mover/renombrar o borrar un archivo. Las rutas relativas parten de tu carpeta personal;
para limitar el alcance, inicia `kored` con `KORE_FILES_ROOT` apuntando a una carpeta
existente. No se siguen enlaces simbólicos ni se admiten rutas fuera de esa raíz.
Por ejemplo, «Crea un archivo HTML con un login de ejemplo en documentos» reconoce
la carpeta Documentos configurada en el escritorio (XDG), incluso si escribes
`documentos` en minúsculas. Si la carpeta exacta ya existe, tiene prioridad.
Comprueba la ruta completa en **Aplicar cambio** antes de confirmar.
Las carpetas padre deben existir. Los destinos nuevos no se sobrescriben; si el archivo
cambió desde la propuesta, vuelve a solicitarla. Borrar mueve a `.kore-trash` dentro
de la raíz; para recuperar el archivo, muévelo desde la ruta indicada en la respuesta.
No hay borrado recursivo, elevación de privilegios ni ejecución de órdenes generadas.

El puente sigue usando `chat`. Si responde `requires_approval: true`, reenvía el mismo
`session_id`, `request_id` y `message` con el `approval_id` devuelto y `decision` igual
a `approval_kind` (`send` o `apply`) o `cancel`. La segunda aprobación tiene otro identificador.

El servicio mantiene en RAM hasta 32 sesiones con 10 pares de mensajes cada una.
Al cambiar de configuración se descarta el contexto del servicio; los mensajes ya
visibles en el panel siguen ahí. Los reintentos del mismo turno usan su identificador
original. El límite del chat es de 180 s para Ollama y 120 s para la API.
El puente espera 185 s y el panel 187 s para permitir que el servicio informe el error.

Elige el modelo antes de pegar la clave. Se guarda en texto plano con permisos 0600 en
`$XDG_CONFIG_HOME/kore/config.toml` (por defecto `~/.config/kore/config.toml`).
La tabla `api_keys` separa proveedor y modelo, por ejemplo
`"deepseek:deepseek-chat" = "tu-clave"`. Las direcciones personalizadas guardan claves
independientes: si usabas una antes de esta versión, vuelve a introducir su clave.
Cambiar de modelo limpia el campo sin borrar claves guardadas. Ollama no usa claves.
Las variables de entorno del proceso pueden sustituir la configuración al reiniciar.

Para reapertura en Hyprland, usa [kore-toggle.sh](integrations/hyprland/kore-toggle.sh) en
el atajo `Ctrl+Super+Alt+K`; apunta a la copia de prueba de este repositorio, reutiliza la
instancia existente mediante Quickshell IPC y arranca con `KORE_UI_MOCK=1` por defecto.

## Estado de verificación

- La suite de pytest incluye pruebas del socket Unix y, si hay Quickshell, del panel
  sin pantalla con el puente real y configuración temporal. Requiere poder crear sockets Unix.
- Compilación y pruebas backend: correctas en `.venv`.
- Ollama: disponible mediante `KORE_PROVIDER=ollama` y `KORE_MODEL`; las consultas avanzadas no cambian el proveedor habitual.
- Panel Quickshell aislado: cargado correctamente con el smoke test frontend.
- El panel incluye copiar respuestas, confirmación de limpieza, scroll, nombres accesibles y reintento de mensajes/servicio.
- La fase de integración end-4 tiene un staging opcional, informe de compatibilidad y reversión protegida; no modifica la configuración activa.
- La integración con end-4, persistencia, voz, memoria, captura de pantalla, internet y ejecución de comandos siguen fuera del alcance de 0.1.
- Las pruebas de acciones usan carpetas temporales y respuestas simuladas de API, sin credenciales reales.

