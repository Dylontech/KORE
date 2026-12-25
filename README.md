# Kore 0.1.0

Asistente local para Linux con panel Quickshell, dictado, chat, aplicaciones y rutinas
de escritorio. El contrato v1 admite fake, Ollama, DeepSeek, Gemini, GPT y Grok.
No modifica end-4 ni escribe en la configuración activa de Hyprland.

## Desarrollo

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements-dev.lock -e '.[dev]'
.venv/bin/ruff check src/kore tests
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

## Micrófono y «Oye Kore»

El micrófono empieza apagado. En el panel real pulsa **Activar mic.**. Puedes
ocultar la ventana: mientras Quickshell siga en ejecución, Kore seguirá escuchando
la frase de activación. **Apagar mic.** detiene la captura. No hay escucha en Simulación.

1. Di **«Oye Kore»** y haz una pausa. El panel se muestra sin cerrarse si ya
   estaba abierto. Espera **Te escucho** antes de hablar.
2. Dicta una pregunta o una petición, por ejemplo **«abre la terminal»**.
   Kore agrupa los fragmentos separados por pausas breves. Si el editor está vacío,
   **envía el dictado automáticamente**; si ya tenías un borrador, lo conserva y agrega
   la transcripción al final para que la revises. Tienes 15 segundos; para otro dictado, repite «Oye Kore». Ocultar el
   panel durante el dictado lo cancela.
   También puedes pulsar el icono de micrófono junto a **Enviar** para dictar
   directamente, sin decir «Oye Kore». Es una captura de una frase; si el micrófono
   estaba apagado, se apaga después del dictado o al cancelar. Si ya estaba activo,
   vuelve a esperar «Oye Kore».
   En un dictado sin editar, Kore admite variantes de reconocimiento exactas como
   «stim», «es tim», «ting» o «sean» para Steam; «clon jiro» para Clone Hero; y
   «crom» para Chrome. Las aperturas directas requieren autorización.
   Si dictas «abre» y un nombre que no reconoce, Kore pregunta a qué aplicación te
   refieres. Responde con su nombre o di «cancelar»; cualquier otro mensaje sigue como
   chat normal. La corrección se guarda solo si autorizas la apertura, en
   `$XDG_DATA_HOME/kore/app_aliases.json` (por defecto `~/.local/share/kore/`, modo
   `0600`). Borra ese archivo para olvidar las correcciones.
3. Si aparece un permiso, revisa el alcance y mantén el panel enfocado. Di
   **«rechazo»** o la frase que muestre el aviso, por ejemplo **«apruebo cinco tres»**.
   No repitas «Oye Kore» para decidir. Cada paso (enviar, aplicar, abrir o buscar)
   necesita su propia autorización fuera de las rutinas guardadas. Para guardar o
   revocar permisos persistentes utiliza los botones del panel, no la voz.
   La voz no identifica al hablante: otra persona o un altavoz cercano pueden activar
   el chat. Apaga el micrófono si no controlas el entorno.

### Dictado local, híbrido o 100 % API

En el panel real abre **⚙ → Voz y audio**. La pestaña **Chat y tareas** se guarda
por separado: puedes usar un chat local y un modelo remoto para el audio o al revés.

| Modo | Cómo se transcribe | Si falla la API de audio |
| --- | --- | --- |
| Local (predeterminado) | Vosk en español. No se envía audio. | No se usa. |
| Híbrido | Vosk primero. Solo si hay texto y alguna palabra tiene confianza inferior a 0,80 se envía el dictado. | Se conserva el resultado local. |
| 100 % API | Se envía cada dictado con actividad de sonido, sin pasar por Vosk. | Se muestra el error y se conserva el borrador previo, sin transcripción alternativa. |

1. Para usar una API indica el **ID del modelo de audio**, la **URL completa de
   transcripción** (por ejemplo, `https://voz.example.invalid/v1/audio/transcriptions`,
   sustituye este ejemplo por tu servicio) y, si la requiere, su **clave**.
   El servicio debe aceptar `POST multipart/form-data` con `file` WAV mono PCM de
   16 kHz, `language=es` y `model`, y devolver JSON `{"text":"..."}`. No basta
   con una URL de chat ni con un modelo que solo admite texto.
2. Selecciona el modo y pulsa **Guardar voz**. Se aplica al próximo dictado sin
   reiniciar. También puedes guardar el modelo en **Local** sin activar envíos.
3. Pulsa **🎙** junto a **Enviar**, espera **Te escucho**, habla y haz una pausa.
   En **100 % API**, el final se detecta por nivel de sonido y unos 1,2 s de silencio.
   Hay un máximo de 15 s de captura y 8 s de espera de la API. El dictado manual en
   este modo no requiere instalar Vosk. **Activar mic.** para «Oye Kore» y los
   permisos por voz sí usan Vosk y se procesan localmente en todos los modos.

**Privacidad:** el envío a la API de audio ocurre antes de pulsar **Enviar**, sin
historial ni clave del chat. Con el editor vacío, el texto resultante se envía también
al chat; con un borrador, se agrega para revisarlo. Nunca autoriza acciones. Kore no guarda el audio en disco. Ocultar
el panel cancela el dictado, pero no retira datos que ya se enviaron. Tu servicio
puede cobrar y aplicar su propia política de retención.

En **Chat y tareas**, **Corregir texto de Vosk con la API** permite enviar al
proveedor del chat solo el texto local antes de pulsar **Enviar**. Es un permiso
independiente y no se hace esta corrección si ya se intentó transcribir el audio por API.

La voz se guarda por separado en `$XDG_CONFIG_HOME/kore/speech.toml` (por defecto
`~/.config/kore/speech.toml`, permisos `0600`, clave en texto plano). Dejar la clave
vacía conserva la anterior solo para el mismo modelo y URL. Para quitar el modelo y
la clave guardada, elige **Local**, vacía ambos campos y guarda. Para desactivar
solo el envío de audio, basta con guardar en **Local**.

Las instalaciones anteriores con `KORE_STT_FALLBACK=1`, `KORE_STT_URL` y
`KORE_STT_MODEL` conservan el modo híbrido hasta el primer guardado de voz en el
panel. `KORE_STT_API_KEY` se puede seguir usando para ese mismo modelo y URL sin
copiar la clave de entorno al archivo.

### Preparar la voz en una instalación nueva

Para dictado manual **100 % API** necesitas PipeWire con `pw-record`, una sesión
activa verificable con `loginctl` y el servicio `kored`, pero puedes omitir los pasos
de Vosk. Para los demás modos y la activación de voz instala también Vosk
con `curl` y `unzip` desde la raíz del proyecto:

```bash
.venv/bin/python -m pip install -e '.[voice]'
mkdir -p .venv/share/kore
curl -fL https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip -o .venv/kore-es.zip
echo '09b239888f633ef2f0b4e09736e3d9936acfd810bc65d53fad45261762c6511f  .venv/kore-es.zip' | sha256sum -c - &&
  unzip -qn .venv/kore-es.zip -d .venv/share/kore
```

Para usar otra ubicación, define `KORE_VOICE_MODEL` con la ruta del directorio
descomprimido. No se descargan modelos al abrir el panel. Para iniciar directamente
el panel **real, oculto y con escucha activa** sin modificar Hyprland:

```bash
./integrations/hyprland/kore-toggle.sh --voice
```

Si ya hay una instancia real, el comando activa ahí el micrófono en vez de
duplicarla. Si es Simulación, sal de esa instancia antes de
iniciar la real. Sin un proceso de Kore en ejecución no se puede detectar la frase.
También puedes consultar el estado o apagar el micrófono sin abrir la ventana:

```bash
qs ipc --path ui/quickshell/shell.qml call kore voiceStatus
qs ipc --path ui/quickshell/shell.qml call kore stopVoice
```

El modelo ligero sigue siendo el predeterminado. Vosk también publica
[`vosk-model-es-0.42`](https://alphacephei.com/vosk/models/vosk-model-es-0.42.zip),
de 1,4 GB, frente a los 39 MB comprimidos del modelo ligero. En sus pruebas
publicadas en el [catálogo oficial de Vosk](https://alphacephei.com/vosk/models),
el modelo grande reporta menor tasa de error: 7,50 frente a 16,02
en Common Voice, 10,05 frente a 16,72 en mTEDx y 5,84 frente a 11,21 en MLS.
Vosk advierte que los modelos grandes pueden necesitar hasta 16 GB de memoria.
Esas cifras no garantizan reconocer nombres propios como Steam o Clone Hero ni el
rendimiento con tu micrófono. Si ya lo descargaste y tienes recursos suficientes,
apunta `KORE_VOICE_MODEL` al directorio extraído para probarlo; Kore no lo descarga
ni lo activa automáticamente.

## Chats temporales y guardados

Cada vez que abres el panel, Kore empieza en un **Chat temporal** vacío. Puedes
cambiar de conversación y volver al temporal mientras el panel esté abierto.
Al ocultarlo o cerrarlo se descartan el temporal, los borradores y las solicitudes
de autorización pendientes. Esto no deshace acciones que ya autorizaste.

En **Chats** escribe un nombre y pulsa **Guardar conversación** o Enter. Si
el temporal tiene mensajes con respuesta, se incluyen de forma predeterminada.
Para empezar de cero, desmarca **Incluir los mensajes del temporal** y pulsa
**Crear chat vacío**. Puedes volver al temporal mientras el panel siga abierto.
La lista muestra cuántos mensajes hay en cada chat. Pulsa su nombre para abrirlo
o volver a cargar el actual. **Limpiar** vacía solo el chat abierto;
**Eliminar** quita el chat guardado completo. Ambas acciones piden confirmación.

Cuando el historial no quepa en el panel, usa la barra derecha para subir y
**↓ Al final** para volver al mensaje más reciente. Si Kore incluye código o
texto en bloques, **Copiar bloque** copia solo el contenido de ese bloque y
**Copiar todo** conserva la respuesta completa con su formato Markdown.

Solo los chats con nombre se guardan en disco, en una base SQLite local sin cifrar
con permisos `0600`: `$XDG_DATA_HOME/kore/chats.sqlite3` (por defecto
`~/.local/share/kore/chats.sqlite3`). No se guardan borradores, mensajes fallidos
ni tokens de autorización. El modo temporal evita el guardado local del historial;
no cambia el proveedor ni las políticas de retención de una API externa.

## Proveedores y privacidad

Selecciona el proveedor en el panel. Con Ollama el chat es local; al elegir una API
externa, **también las conversaciones normales** se envían a esa API. Si Kore detecta
una solicitud de archivos o una tarea compleja, pide autorización antes de consultar el
modelo avanzado. No ejecuta texto del chat como comandos de shell.

### Buscar en internet

En el panel real pulsa **Web**, escribe tu consulta y pulsa **Enviar**. También puedes
escribir `/web últimas noticias de Arch Linux` o «Kore, busca en internet las últimas
noticias de Arch Linux». Una pregunta normal no activa la búsqueda automáticamente.

1. Kore usa la API para tareas avanzadas de ⚙ o, si no hay una separada, la del chat.
   Con Ollama puedes conservar el chat local y configurar, por ejemplo,
   [DeepSeek con búsqueda web](https://api-docs.deepseek.com/guides/web_tools/) y
   el modelo `deepseek-flash`. El modelo y el servidor deben admitir búsquedas nativas.
2. Revisa la consulta, la dirección de la API y si cambiará el modelo. Pulsa
   **Buscar en internet** o **Ctrl+Enter** para autorizar solo esa consulta. Un clic
   fuera del aviso no lo cierra. **Cancelar** o **Esc** evita el envío y recupera la
   consulta en el editor si está vacío. Reenviarla requiere una autorización nueva.
   No se adjuntan archivos ni historial. El proveedor puede realizar varias búsquedas
   y cobrar por ellas. Tu proveedor habitual no cambia.
3. Pulsa una cita como **[1]** o un enlace en **Fuentes web** para revisar la dirección
   antes de abrir el navegador. Si faltan fuentes o la API no admite la herramienta,
   Kore informa del error en lugar de presentar una respuesta normal como búsqueda.
   Los resultados no ejecutan acciones ni se envían como contexto de mensajes posteriores.

### Abrir programas localmente

Prueba «Kore, ¿puedes abrir Steam?», «abre otra terminal», «abre una nueva instancia
de VS Code» o «abre Chrome en otra ventana». Kore busca por nombre o identificador en
los lanzadores de aplicaciones del sistema y muestra **Abrir** y **Cancelar**. También
puedes pedir varias, por ejemplo **«abre Steam, Clone Hero y Chrome»**; Kore resuelve
todos los lanzadores con una sola lectura del catálogo antes de mostrar una autorización
para la lista completa (hasta ocho aplicaciones distintas). Tienen prioridad el ID y el
nombre del menú, luego los alias de aplicación y al final las correcciones de voz.
Editar o mezclar el dictado con texto escrito desactiva esas correcciones.
No consulta modelos ni añade el mensaje al contexto. Si falla el inicio de una app,
las anteriores podrían haberse abierto. Los programas abiertos pueden conectarse a
internet por su cuenta.

Se admiten entradas visibles de `/usr/share/applications` y `/usr/local/share/applications`,
no rutas ni argumentos del chat. Se requiere una sesión gráfica con systemd de usuario
y GIO. Para programas compatibles como VS Code, Chrome, Kitty y Dolphin se puede
pedir una ventana nueva. Si la aplicación controla sus propias instancias, como Steam,
el aviso indica que podría reutilizar la existente. Si se indica `WAYLAND_DISPLAY`,
Kore comprueba el socket antes de abrir; si falta, reinicia el servicio en la sesión actual.

### Hyprland y rutinas con permiso persistente

En el panel real puedes enviar, por ejemplo:

- `ve al escritorio 2` o `enfoca el monitor DP-1`.
- `mueve el workspace 2 al monitor DP-1`.
- `mueve la ventana de kitty al escritorio 2` o `mueve la ventana de kitty al monitor DP-1`.

Cada orden directa pide confirmación. Se necesita `hyprctl` con
[dispatchers Lua](https://wiki.hypr.land/configuring/core/dispatchers/),
`HYPRLAND_INSTANCE_SIGNATURE` y el socket de la sesión. Usa números del 1 al 999,
el nombre de un monitor conectado y la clase exacta de una única ventana mapeada
(sin distinguir mayúsculas). Puedes consultarlos con `hyprctl -j monitors` y
`hyprctl -j clients`. No se aceptan comandos de shell o Lua del chat.

1. Envía `guarda rutina trabajo: ve al escritorio 2; abre la terminal y VS Code`.
   Separa pasos con `;` o «y luego». También puedes dictar «guarda rutina trabajo
   para abrir terminal y luego mueve la ventana de kitty al escritorio dos».
   Admite hasta ocho acciones, contando cada aplicación.
2. Revisa el plan y confirma el permiso persistente **con el botón del panel**.
   Guardar no ejecuta nada. Solo admite aperturas normales sin duplicados y las
   acciones de escritorio anteriores. No autoriza web, archivos, correo ni otras rutinas.
3. Al escribir y enviar `ejecuta rutina trabajo` se ejecutan esos pasos **sin pedir otro permiso**,
   también después de reiniciar. Si la dictas, Kore muestra los pasos y pide confirmación
   cada vez, porque la voz no identifica a quien habla. Si un lanzador
   cambió, se bloquea la rutina. Si falla un paso, los anteriores no se revierten.
   Para colocar una ventana recién abierta añade, por ejemplo,
   `; mueve la ventana de kitty al escritorio 2`. Se espera brevemente a que aparezca;
   no se puede asegurar la posición final si la app reutiliza ventanas o aplica sus reglas.
4. Consulta `mis rutinas`. Para revocar, envía `olvida rutina trabajo` y confirma.
   Para sustituir una rutina, revócala primero. Limpiar un chat no revoca permisos.

Las rutinas son locales a la cuenta, no a una conversación. Se guardan en
`$XDG_CONFIG_HOME/kore/routines.json` (por defecto `~/.config/kore/routines.json`,
modo `0600`). Una huella por plan permite detectar cambios accidentales. Es un
registro de confianza de tu usuario, no protege frente a otros
procesos con acceso a esa cuenta. La enseñanza es explícita: no se graban hábitos.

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
Se rechazan componentes ocultos como `.ssh`, `.config` y `.env` y las rutas privadas
de Kore tanto para el origen como para el destino, después de expandir los alias XDG.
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
a `approval_kind` (`send`, `apply`, `launch`, `search`, `desktop` o `routine`) o `cancel`.
No se admite `external_approved: true`. El origen `source` es `text` por defecto y
`voice` para un dictado intacto; no concede permisos. Las búsquedas usan
`search` y la apertura local usa `launch`. Las operaciones de archivos piden `send` y
después `apply` con otro identificador.

El servicio mantiene en RAM hasta 32 sesiones con 10 pares de mensajes cada una.
Al cambiar de configuración se vacía esa caché. En un chat guardado, el historial
sigue visible, pero solo se recuperan como contexto los turnos normales recientes
del mismo chat, proveedor, modelo y dirección. Los reintentos usan el identificador
original. El límite del chat es de 180 s para Ollama y 120 s para la API.
El puente espera 185 s y el panel 187 s para permitir que el servicio informe el error.

Elige el modelo antes de pegar la clave. Se guarda en texto plano con permisos 0600 en
`$XDG_CONFIG_HOME/kore/config.toml` (por defecto `~/.config/kore/config.toml`).
La tabla `api_keys` separa proveedor y modelo, por ejemplo
`"deepseek:deepseek-chat" = "tu-clave"`. Las direcciones personalizadas guardan claves
independientes: si usabas una antes de esta versión, vuelve a introducir su clave.
Cambiar de modelo limpia el campo sin borrar claves guardadas. Ollama no usa claves.
Las variables de entorno del proceso pueden sustituir la configuración al reiniciar.
Usa HTTPS o HTTP en localhost, 127.0.0.1 o [::1], sin credenciales, parámetros ni
fragmentos en la URL. El servicio emite metadatos JSON de ejecución a stderr
(identificador, tipo, duración, estado y código de error), no el mensaje ni los tokens.

Para reapertura en Hyprland, usa [kore-toggle.sh](integrations/hyprland/kore-toggle.sh) en
el atajo `Ctrl+Super+Alt+K`; apunta a la copia de prueba de este repositorio, reutiliza la
instancia existente mediante Quickshell IPC y arranca con `KORE_UI_MOCK=1` por defecto.

## Estado de verificación

- La suite de pytest incluye pruebas del socket Unix y, si hay Quickshell, del panel
  sin pantalla con el puente real y configuración temporal. Requiere poder crear sockets Unix.
- El flujo de CI ejecuta Ruff y pytest en Python 3.11 y 3.14; el panel requiere Quickshell para no omitirse.
- Ollama: disponible mediante `KORE_PROVIDER=ollama` y `KORE_MODEL`; las consultas avanzadas no cambian el proveedor habitual.
- Panel Quickshell aislado: cargado correctamente con el smoke test frontend.
- El panel incluye copiar respuestas, confirmación de limpieza, scroll, nombres accesibles y reintento de mensajes/servicio.
- La fase de integración end-4 tiene un staging opcional, informe de compatibilidad y reversión protegida; no modifica la configuración activa.
- Siguen pendientes la integración activa con end-4, síntesis de voz, aprendizaje automático de hábitos y un posible conector de correo de solo lectura con permiso propio.
- Las pruebas de acciones usan carpetas temporales, API simulada y dobles de Hyprland. No prueban el micrófono ni reorganizan el escritorio real.

