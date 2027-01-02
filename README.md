# KORE 0.1.1

***K**eyword, **O**S & **R**outine **E**xecutor*

Asistente personal para Linux y Hyprland, con un servicio local y un panel Quickshell. Por texto o
con «Oye Kore» puede:

- conversar mediante la API que elijas, [con el estilo que prefieras](#personalidad), y [recordar lo que le pidas](#memoria);
- [abrir programas](#abrir-programas-localmente), [mover ventanas y ejecutar rutinas](#hyprland-y-rutinas-con-permiso-persistente);
- [cambiar de modo](#modos): abrir y colocar tus programas y ajustar el sistema de una vez;
- [mirar tu pantalla](#mirar-tu-pantalla) cuando se lo pides y explicarte lo que ve;
- [controlar el volumen, la música, el brillo, las redes y end-4](#controlar-el-equipo-y-end-4);
- [abrir sitios web](#abrir-sitios-web) y [controlar las páginas](#controlar-las-páginas) de Chrome;
- [cambiar archivos](#cambios-de-archivos-con-autorización) y [ejecutar comandos](#comandos-del-sistema), con tu autorización, y encadenar [varios pasos](#tareas-de-varios-pasos);
- crear [recordatorios y alarmas](#recordatorios-y-alarmas), consultar [Gmail](#gmail-en-solo-lectura) y usar [WhatsApp](#whatsapp).

El servicio, tus datos y la voz de Kore están en tu equipo. El chat y el dictado usan API externas: consulta
[Proveedores y privacidad](#proveedores-y-privacidad). El contrato v1 admite fake, DeepSeek, Gemini, GPT y Grok.
Solo escribe en la configuración de Hyprland al usar el modo juego de end-4, que cambia el mismo archivo que su botón, y solo modifica end-4 si instalas el
[dock de notificaciones](integrations/end4/README.md#dock-de-notificaciones), que se puede revertir.

## Instalar

Necesitas Linux con systemd de usuario, Python 3.11 o posterior y [Quickshell](https://quickshell.org/) para el panel.

```bash
git clone https://github.com/Dylontech/KORE.git
cd KORE
./install.sh
```

Después abre el panel con `~/.local/bin/kore-panel` y configura tu API en **⚙ → Chat**.

| Opción | Añade | Requiere |
|---|---|---|
| `--voice` | «Oye Kore» y permisos por voz | PipeWire, `curl` y `unzip` |
| `--tts` | [Respuestas en voz alta](#kore-responde-en-voz-alta) | PipeWire y `curl` |
| `--whatsapp` | Puente de [WhatsApp](#whatsapp); lee antes su riesgo | Node 22.13 o posterior, `npm` y `qrencode` |
| `--chrome` | [Controlar las páginas](#controlar-las-páginas) de Chrome | Google Chrome 121 o posterior; la extensión se carga a mano |
| `--vscode` | [Encargar a Claude los problemas de VS Code](#problemas-de-vs-code) | VS Code 1.90 o posterior y Claude Code |
| `--all` | Todo lo anterior; lo de VS Code, solo si está instalado | |

Puedes repetir el instalador para añadir opciones. Fuera de la carpeta del proyecto solo crea el servicio
`kored`, el lanzador `kore-panel` y un enlace al panel en `~/.config/quickshell/kore`; si ya tenías un servicio o
lanzador con ese nombre, guarda una copia. No cambia Hyprland: al terminar muestra las líneas para el atajo y para el [saludo de inicio](#saludo-al-iniciar-sesión).

- **Actualizar:** `git pull` y `./install.sh` con las mismas opciones. Reinicia el servicio; si el panel está abierto, ciérralo y ábrelo.
- **Desinstalar:** `./uninstall.sh`. Conserva tus ajustes, claves, chats y modelos, y muestra dónde están.
- Kore se ejecuta desde la carpeta clonada: desinstala antes de moverla o borrarla.

### Saludo al iniciar sesión

Kore puede abrirse al entrar en Hyprland: aparece dormida, despierta, te saluda por tu nombre y pregunta qué van a hacer hoy.
Añade una de estas líneas a tu configuración, y bórrala para quitarlo:

```text
Lua:   hl.on("hyprland.start", function () hl.exec_cmd("~/.local/bin/kore-panel --greet") end)
.conf: exec-once = ~/.local/bin/kore-panel --greet
```

Usa el nombre de **⚙ → Estilo** o, si está vacío, tu usuario del sistema. Dice «Buenos días», «Buenas tardes» o «Buenas noches»
según la hora, en voz alta solo si la activaste en **⚙ → Voz y audio**. No se envía nada a tu API. Para verlo sin reiniciar,
ejecuta `~/.local/bin/kore-panel --greet` con el chat vacío. Si instalaste Kore antes, repite `./install.sh`.

## Novedades

### Sin publicar

- **Avatar 3D:** Kore respira, gesticula con las manos y mueve los labios con su voz, también en el avatar 2D. Elige entre
  3D y 2D en **⚙ → Estilo**. El modelo no se distribuye con el proyecto: sin él verás el 2D.
  [Cómo añadirlo y cuánto consume](ui/quickshell/README.md#avatar).
- **Respuestas al momento:** el texto aparece mientras la API lo escribe, y si contestas por voz Kore empieza a hablar con la primera frase, sin
  esperar el resto.
- **Emociones:** la API elige con qué cara dice Kore cada respuesta: alegría, sorpresa, pena o duda. El avatar 3D la muestra en la cara, la cabeza y
  las manos, también mientras habla.
- **Vista ancha:** en **⚙ → Estilo → Vista** puedes poner a Kore a la derecha y el chat a la izquierda.
- **Habitación:** el botón **⛶** abre la habitación de Kore en pantalla completa, con clóset, librero, escritorio y cama.
  Cada zona [hace algo distinto](ui/quickshell/README.md#habitación): tus juegos instalados en el librero, recuerdos, figuras por conseguir, pendientes, rutinas, alarmas
  y un modo de descanso. Los muebles tienen texturas con relieve y sombras de contacto. Sal con **Esc**.
- **Ropa:** elige el atuendo de Kore en el clóset de su habitación. Se guarda y se ve también en el panel. Necesita el avatar 3D y
  [un modelo con atuendos](ui/quickshell/README.md#habitación).
- **[Consultas al responder](#consultas-al-responder):** Kore puede mirar tus recordatorios, recuerdos, rutinas y ventanas para contestar, y combinar
  varias consultas. Viene desactivado y eliges cada fuente en **⚙ → Permisos**.
- **[Tareas de varios pasos](#tareas-de-varios-pasos):** Kore encadena programas, ventanas, rutinas, archivos y comandos en una sola petición, y usa
  el resultado de cada paso para el siguiente. Viene desactivado y mantiene los permisos.
- **[Mirar tu pantalla](#mirar-tu-pantalla):** «¿qué error es este?» o «mira esta ventana». Ves la imagen antes de enviarla y puedes dar permiso por programa.
- **Más permisos tras leer datos ajenos:** si la conversación usó correo, WhatsApp, ventanas, internet o la pantalla, Kore pregunta antes de un comando o un
  cambio de archivo también con «solo para sudo» y sin las tareas de varios pasos.
- **Todo en una petición:** Kore puede combinar tu correo, WhatsApp, internet y recordatorios en una sola respuesta o tarea. Cada fuente tiene su
  permiso en **⚙ → Permisos** y viene desactivada.
- **[Control del equipo](#controlar-el-equipo-y-end-4):** volumen, música, brillo, luz nocturna, wifi, Bluetooth y paneles de end-4, por texto
  o voz, sin usar la API. También sirven como pasos de una rutina.
- **[Baja el audio mientras te escucha](#baja-el-audio-mientras-te-escucha):** la música, los videos y los juegos bajan mientras hablas y después
  recuperan su volumen.
- **[Controlar las páginas](#controlar-las-páginas):** con la extensión de Chrome, «pon Dark en Netflix» lo reproduce, y puedes pausar, adelantar,
  pulsar botones, escribir, desplazarte y manejar pestañas.
- **[Sitios web y cuentas de Chrome](#abrir-sitios-web):** «abre Netflix», «busca lofi en YouTube» o «abre Gmail con la cuenta farmacia»,
  sin extensión y sin pasar por «¿Quién usa Chrome?».
- **Chat de WhatsApp al lado de Kore:** **Abrir** ya no crea otra ventana: el chat se despliega a la derecha de Kore, en su panel.
- **Detener:** mientras Kore piensa, el botón **Detener** corta la espera. No interrumpe una acción que ya autorizaste.
- **Menú de acciones:** el botón **+** sustituye a **Web**. Reúne búsquedas, programas, comandos, recordatorios, recuerdos,
  WhatsApp, correo y archivos. Los permisos no cambian.
- **Animación de entrada:** al abrir el panel, una lluvia de caracteres forma una K. Se salta con un clic, con **Esc** o al escribir.
- **Saludo al iniciar sesión:** Kore puede abrirse, despertar y saludarte por tu nombre. [Cómo activarlo](#saludo-al-iniciar-sesión).
- **[Tareas para Claude Code](#tareas-para-claude-code):** Kore le encarga una tarea en segundo plano, en una copia de tu proyecto, avisa al terminar y te deja ver el diff, probarlo, y aceptarlo o descartarlo.
- **[Problemas de VS Code](#problemas-de-vs-code):** elige errores o avisos en el editor y Kore prepara la tarea para Claude.
- **Corrección:** si el servicio arranca después del panel o se reinicia, el panel vuelve a conectarse solo.

### 0.1.1

- **Corrección:** al detener o reiniciar el servicio, Kore espera a que se cierren los avisos y el puente de WhatsApp.
  Antes podía interrumpir ese cierre.

### 0.1.0

Es la primera versión. Estos son sus cambios por fecha.

**29 de diciembre de 2026**

- **[Instalador y desinstalador](#instalar)**, con la voz y WhatsApp como opciones.

**26 de diciembre de 2026**

- **[Personalidad](#personalidad):** elige un personaje (tsundere, pirata, mayordomo…), su tono, la extensión de sus respuestas, su humor y cómo te llama, en ⚙ → Estilo o
  diciendo «sé más breve». Es la misma con cualquier API y puedes verla y reiniciarla.
- **[Memoria](#memoria):** guarda lo que le pides, también por proyecto. Puedes verlo, corregirlo y borrarlo por chat, por voz o en
  la ventana **Memoria**. Tu API de chat recibe solo los recuerdos relacionados con cada mensaje, y puedes desactivarlo.
- **[WhatsApp](#whatsapp) por voz:** lee los mensajes, reproduce audios y toma una respuesta dictada. «Manda mensaje a Ana»
  confirma el destinatario y solo envía con «envíalo». Con la memoria también entiende «manda mensaje a mi hermana».
- **Ventana de respuesta de WhatsApp:** muestra fotos, stickers, audios y videos.
- **Avisos agrupados:** uno con el primer mensaje y otro con el total cuando la persona termina de escribir.

**25 de diciembre de 2026**

- **WhatsApp:** vinculación como dispositivo, lectura, resúmenes, borradores y envío con permiso.
- **[Iniciativa](#iniciativa):** sugerencias al abrir Steam o VS Code, trabajo sin guardar en git, vencimientos del correo, pausas y
  resumen del día. Viene desactivada.
- **[Recordatorios y alarmas](#recordatorios-y-alarmas)** locales y **[Gmail](#gmail-en-solo-lectura)** en solo lectura.
- **[Respuestas en voz alta](#kore-responde-en-voz-alta)** con Piper, sin enviar el texto a internet para hablar.
- **[Comandos del sistema](#comandos-del-sistema)**, cerrar y mover ventanas, y el modo que pide autorización solo para sudo.
- **Panel:** avatar animado de texto y nuevo estilo. Reconoce más variantes de los nombres de programas.
- **Cambio incompatible:** Kore usa solo API para el chat y el dictado. Se retiraron Ollama y el dictado local e híbrido; Vosk queda para
  «Oye Kore» y las respuestas cortas.

**Del 22 al 24 de diciembre de 2026**

- Servicio `kored`, puente `korectl` y panel Quickshell, con varios proveedores de API y chats guardados.
- «Oye Kore», dictado, apertura de programas, búsqueda web, cambios de archivos con autorización y rutinas de escritorio.

## Desarrollo

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -c requirements-dev.lock -e '.[dev]'
.venv/bin/ruff check src tests
.venv/bin/python -m pytest -q tests/backend
.venv/bin/python -m pytest -q tests/frontend  # Requiere Quickshell.
(cd integrations/whatsapp && node --test)
node --test integrations/vscode/extension.test.mjs
.venv/bin/python -m pytest -q tests/chrome  # Requiere Chrome for Testing; indica otro con KORE_TEST_CHROME.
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

## Conectar una API

Kore no ejecuta modelos de lenguaje en tu equipo. Configura el proveedor, el modelo y la
clave en **⚙ → Chat**, o inicia el servicio y guarda los datos desde el panel:

```bash
PYTHONPATH=src .venv/bin/python -m kore.kored
```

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
   refieres y muestra dentro del mensaje las opciones más parecidas y un buscador de las
   instaladas. Elige una, responde con su nombre o pulsa **Ninguna**; cualquier otro
   mensaje sigue como chat normal. La corrección se guarda solo si autorizas la apertura, en
   `$XDG_DATA_HOME/kore/app_aliases.json` (por defecto `~/.local/share/kore/`, modo
   `0600`). Borra ese archivo para olvidar las correcciones.
3. Si aparece un permiso, revisa el alcance y mantén el panel enfocado. Di
   **«rechazo»** o la frase que muestre el aviso, por ejemplo **«apruebo cinco tres»**.
   No repitas «Oye Kore» para decidir. Cada paso (aplicar o abrir)
   necesita su propia autorización fuera de las rutinas guardadas. Para guardar o
   revocar permisos persistentes utiliza los botones del panel, no la voz.
   La voz no identifica al hablante: otra persona o un altavoz cercano pueden activar
   el chat. Apaga el micrófono si no controlas el entorno.

### Dictado por API

Todo el dictado se transcribe con una API de audio, que se configura en
**⚙ → Voz y audio** por separado del chat. Vosk solo reconoce en tu equipo la frase
«Oye Kore» y las respuestas a permisos, para no enviar a internet lo que el micrófono
oye mientras espera.

1. Indica la **URL completa de transcripción** y su **clave**. Para DeepSeek usa
   `https://api.deepseek.com/v1/tools/asr`, que no necesita modelo y detecta el idioma
   automáticamente. Para otro servicio indica también el **ID del modelo de audio**:
   debe aceptar `POST multipart/form-data` con `file` WAV mono PCM de 16 kHz,
   `language=es` y `model`, y devolver JSON `{"text":"..."}`. No basta con una URL de
   chat ni con un modelo que solo admite texto.
2. Pulsa **Guardar voz**. Se aplica al próximo dictado sin reiniciar.
3. Pulsa **🎙** junto a **Enviar**, espera **Te escucho**, habla y haz una pausa.
   El final se detecta por nivel de sonido y unos 1,2 s de silencio. Hay un máximo de
   15 s de captura y 8 s de espera de la API. Si falla, se muestra el error y se
   conserva tu borrador.

**Privacidad:** el audio se envía a la API al terminar de hablar, sin historial ni clave
del chat. Con el editor vacío, el texto resultante se envía también al chat; con un
borrador, se agrega para revisarlo. Nunca autoriza acciones. Kore no guarda el audio en
disco. Ocultar el panel cancela el dictado, pero no retira datos que ya se enviaron. Tu
servicio puede cobrar y aplicar su propia política de retención.

La voz se guarda por separado en `$XDG_CONFIG_HOME/kore/speech.toml` (por defecto
`~/.config/kore/speech.toml`, permisos `0600`, clave en texto plano). Dejar la clave
vacía conserva la anterior solo para el mismo modelo y URL. Para desactivar el dictado
y borrar la clave, vacía los campos y guarda. También se admiten `KORE_STT_URL`,
`KORE_STT_MODEL` y `KORE_STT_API_KEY` hasta el primer guardado de voz en el panel.

### Baja el audio mientras te escucha

Al decir «Oye Kore» o pulsar **🎙**, Kore baja la música, los videos y los juegos al 30 % de su volumen para oírte mejor. Lo devuelve cuando
terminas de hablar, cancelas o apagas el micrófono. Cambia el volumen de cada programa y no el general, y respeta el que muevas tú mientras
tanto. Necesita `pw-dump` y `wpctl`; si faltan, el dictado funciona igual.

### Kore responde en voz alta

Kore puede leer sus respuestas con [Piper](https://github.com/OHF-Voice/piper1-gpl), que
genera la voz en tu equipo: ni el texto ni el audio salen a internet para hablar.
[Instala la voz](#instalar-la-voz-de-kore) y marca
**⚙ → Voz y audio → Kore responde en voz alta**. Está desactivado por defecto.

- Solo contesta en voz alta a lo que dictas. Lo escrito se responde por escrito.
- Lee el principio de la respuesta, hasta unos 400 caracteres, sin código, tablas ni enlaces.
  El texto completo queda en el chat.
- Empieza con la primera frase completa, mientras la API escribe las demás. Si la respuesta se interrumpe o pulsas **Detener**, se calla.
  Antes de consultar tus datos puede decir algo como «déjame ver»; lo que venga después sigue la regla de los datos privados.
- Mientras habla, el micrófono queda en pausa para que no se active ni apruebe permisos con su
  propia voz. No puedes interrumpirla hablando: pulsa **Callar**, envía otro mensaje u oculta el panel.
- No lee correos, recordatorios ni resultados de comandos, salvo que marques esa opción.
  Tampoco lee los avisos de permisos ni habla con la sesión bloqueada.

### Preparar la voz en una instalación nueva

`./install.sh --voice` hace estos pasos por ti. Para hacerlos a mano:

Para dictar con **🎙** necesitas PipeWire con `pw-record`, una sesión
activa verificable con `loginctl` y el servicio `kored`, pero puedes omitir los pasos
de Vosk. Para «Oye Kore» y los permisos por voz instala también Vosk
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

### Instalar la voz de Kore

`./install.sh --tts` hace estos pasos por ti. Requiere `pw-play`, de PipeWire. Piper tiene licencia GPL-3.0 y es una dependencia opcional.

```bash
.venv/bin/python -m pip install -c requirements-dev.lock -e '.[tts]'
mkdir -p .venv/share/kore
base=https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_AR/daniela/high
curl -fL --output-dir .venv/share/kore -O "$base/es_AR-daniela-high.onnx" -O "$base/es_AR-daniela-high.onnx.json"
```

Para usar otra [voz de Piper](https://huggingface.co/rhasspy/piper-voices/tree/main/es), descarga
sus dos archivos e indica la ruta del `.onnx` en `KORE_TTS_MODEL` al iniciar el panel.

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

Selecciona el proveedor en el panel. **Todas las conversaciones** se envían a esa API sin
pedir permiso cada vez, y las solicitudes de archivos, código, cambios del sistema o tareas complejas van a la
API avanzada si configuraste una. Con el mensaje van los recuerdos relacionados, si no lo
desactivas en [Memoria](#memoria), y lo que Kore consulte si activas las [consultas al responder](#consultas-al-responder) o las [tareas de varios pasos](#tareas-de-varios-pasos). No incluyas secretos. Kore sí pide autorización antes
de cambiar archivos, abrir aplicaciones, cerrar o mover ventanas, ejecutar comandos o guardar
rutinas, salvo que actives el modo siguiente.

### Consultas al responder

En **⚙ → Permisos** eliges qué puede consultar Kore por su cuenta para contestar en el chat. Todo viene desactivado.

| Fuente | Qué recibe tu API de chat si la consulta |
|---|---|
| Recordatorios y alarmas | Los pendientes, con su fecha y repetición. |
| Recuerdos | Los que coinciden con lo que busca, o los más recientes. Necesita también **Enviar a la API los relacionados**, en [Memoria](#memoria). |
| Rutinas | Sus nombres y pasos. |
| Ventanas abiertas | Programa, título y escritorio. **Los títulos pueden incluir datos privados**, como el asunto de un correo o el nombre de un archivo. |
| Correo | Remitente, asunto y fecha de hasta 10 correos por consulta, y hasta 1500 caracteres del texto de tres. Nunca los adjuntos. |
| WhatsApp | Los nombres de hasta 10 chats por consulta, o los últimos 20 mensajes de uno. **También son datos de otras personas.** |
| Internet | Nada de tu equipo: la consulta que escribe el modelo va a la API que [busca en la web](#buscar-en-internet), hasta tres veces por mensaje. Puede tener costo. |

- **Combínalas:** «mira si Ana me escribió y, si la cita es mañana, recuérdamelo una hora antes». Crear el recordatorio necesita además las
  [tareas de varios pasos](#tareas-de-varios-pasos).
- **Búsquedas con datos privados:** si Kore ya leyó correo, WhatsApp, ventanas o la salida de un comando, te muestra la consulta y pide permiso antes de
  buscar en internet.
- **Solo lee.** No abre, cambia ni envía nada. Para actuar están las [tareas de varios pasos](#tareas-de-varios-pasos).
- **Tiene límites:** cuatro peticiones a la API (diez en una tarea) y ocho consultas por mensaje, con 6000 caracteres por consulta.
- **Lo ves:** debajo de la respuesta aparece qué consultó. Esas respuestas solo se leen en voz alta si permites leer datos privados.
- **Al desactivar una fuente**, las respuestas que la usaron dejan de enviarse como contexto, también en los chats guardados. Lo que la API
  ya recibió no se puede retirar.

El modelo debe admitir herramientas (*function calling*). Si la API rechaza la petición, Kore repite el mensaje sin ellas. No se
usan en las órdenes que Kore reconoce por sí misma, en las búsquedas web ni en lo que va a una API avanzada distinta de la del chat. El correo y
WhatsApp necesitan su cuenta conectada; al desconectarla, las respuestas que los usaron dejan de enviarse como contexto. Los ajustes se guardan en `$XDG_CONFIG_HOME/kore/tools.toml`; si no se puede leer, no se consulta nada.

### Mirar tu pantalla

Kore mira la pantalla solo cuando se lo pides, por texto o voz, y nunca por su cuenta.

- **Todo el monitor** que estás usando: `mira mi pantalla`, `¿qué ves?`, `mira esto` o `¿qué error es este?`. También está en **+ → Mirar mi pantalla**.
- **Una ventana:** `mira esta ventana` o `lee la ventana de Firefox y dime qué falta`. Es lo mejor para no enviar lo demás.

Antes de enviarla ves la imagen, los programas que aparecen y la API que la recibe:

- **Solo esta vez** la envía y vuelve a preguntar la próxima.
- **Siempre en estos programas** la recuerda. Kore deja de preguntar cuando todos los programas del escritorio visible están permitidos. Se elige con el
  botón, no por voz, y se quita en **⚙ → Permisos**. Los gestores de contraseñas que Kore reconoce preguntan siempre.
- **Solo para sudo** no evita esta pregunta.

Ten en cuenta:

- **El permiso es por programa, no por contenido.** Permitir Chrome incluye cualquier pestaña, también las privadas.
- **El panel de Kore no sale en la captura del monitor.** Se vuelve transparente alrededor de medio segundo para no tapar lo demás. Si Hyprland no lo
  permite, sale en la imagen.
- **La barra y las notificaciones sí salen.** No cuentan como programas, y con todo permitido no hay vista previa.
- **Qué sale de tu equipo:** la imagen y la conversación van a tu API de chat, que aplica su propia política de retención. Kore no guarda la imagen: queda en memoria
  hasta que decides, cinco minutos como máximo. En el chat solo queda el texto, que sí se guarda si el chat tiene nombre.
- **Lo que se lee en la pantalla no ejecuta nada.** Después de mirarla, Kore pide permiso para comandos y archivos en esa conversación.
- **En voz alta** solo lee la respuesta si permites leer datos privados.
- **Requisitos:** Hyprland, `grim` y un modelo que admita imágenes, como `deepseek-flash`. Si Kore está a pantalla completa, mira la última ventana que usaste.

Los permisos se guardan en `$XDG_CONFIG_HOME/kore/screen.json`; si no se puede leer, Kore pregunta siempre.

### Tareas de varios pasos

Marca **Hacer tareas de varios pasos** en **⚙ → Permisos** para pedir cosas como «abre kitty, pásala al escritorio 2 y baja el volumen».
Kore puede abrir programas y [sitios conocidos](#abrir-sitios-web), cerrar y mover ventanas, [controlar el equipo](#controlar-el-equipo-y-end-4), ejecutar tus rutinas, crear recordatorios y alarmas, cambiar archivos y ejecutar comandos, hasta seis acciones por
petición. Si permites consultar WhatsApp, también prepara mensajes. No puede guardar rutinas ni enviar correos.

- **Permisos:** cada paso pide autorización por separado e indica qué se hizo antes. Si cancelas uno, la tarea termina ahí.
- **Recordatorios:** se crean sin preguntar, como cuando los pides tú. Si el modelo ya leyó texto de otras personas, Kore te muestra el aviso antes.
- **WhatsApp:** siempre ves el destinatario y el texto, y decides si se envía, también con «solo para sudo».
- **Con «solo para sudo»**, los pasos se ejecutan sin preguntar. Pero si el modelo ya leyó correo, WhatsApp, páginas web, títulos de ventanas o la salida de un comando, Kore
  vuelve a pedir permiso para comandos y archivos: ese texto puede ser de otra persona y contener órdenes.
- **Qué sale de tu equipo:** el resultado de cada paso y **la salida de los comandos**, hasta 4000 caracteres, van a la API que hace la tarea.
  Es la avanzada para archivos, código y sistema, si configuraste una, y la del chat para lo demás.
- **Al terminar**, la respuesta incluye la lista de pasos realizados, tomada de su resultado y no de lo que diga el modelo.
- **Si algo falla o pulsas Detener**, los pasos hechos no se deshacen ni se repiten al reintentar.

Las órdenes sencillas, como «abre Steam», se siguen resolviendo en tu equipo sin usar la API. Por voz, una frase que empiece por «abre» y
combine otra cosa todavía puede hacer que Kore pregunte a qué aplicación te refieres.

### Pedir autorización solo para sudo

En **⚙ → Permisos** marca **Pedir autorización solo para sudo** y pulsa **Guardar permisos**.
Viene desactivado. Al activarlo, Kore abre, cierra y mueve programas, cambia archivos y ejecuta
comandos **sin preguntar, también por voz**, aunque la voz no identifica a quien habla. Solo
pregunta antes de un comando con `sudo` (o `pkexec`, `doas`, `su`, `run0`) y al guardar o borrar rutinas y modos,
al enviar un WhatsApp, al [mirar tu pantalla](#mirar-tu-pantalla) y en los casos que indican las [tareas de varios pasos](#tareas-de-varios-pasos).

Un comando sin sudo puede borrar tus archivos personales: el modelo tiene la instrucción de
preguntar antes de algo difícil de revertir que no pediste, pero eso no es una garantía.
Se guarda en `$XDG_CONFIG_HOME/kore/permissions.toml`; si no se puede leer, Kore vuelve a preguntar siempre.

### Tareas para Claude Code

Kore puede encargar una tarea a [Claude Code](https://claude.com/claude-code), que trabaja en segundo plano mientras sigues con lo tuyo. Necesitas tenerlo
instalado y con la sesión iniciada.

- **Encargar:** `encárgale a Claude que corrija las pruebas en MiProyecto. Límites: no toques la CI. Criterios: pasan las pruebas`. Los límites y
  los criterios son opcionales.
- **Seguir:** en **+ → Ver tareas de Claude** están su estado, el resumen, el diff y los botones **Detener**, **Probar**, **Aceptar** y **Descartar**.
- **Por chat:** `mis tareas de Claude`, `muestra la tarea 1 de Claude`, `detén la tarea 1 de Claude`, `prueba la tarea 1 de Claude con pytest -q`, `acepta la tarea 1 de Claude`, `empieza la
  tarea 2 de Claude` y `borra la tarea 1 de Claude`.

El proyecto debe ser una carpeta que hayas abierto en VS Code. Si no lo nombras, Kore te pide repetir la petición con el proyecto; con «en este
proyecto» usa el último que abriste.

- **Permiso:** antes de empezar muestra el proyecto, el objetivo, los límites y los criterios. Se confirma con el botón, no por voz, también en el modo solo sudo.
- **Tus archivos no cambian.** En un repositorio git trabaja en una copia del último commit, con la rama nueva `kore/tarea-N`; lo que no tenga commit no entra. En una
  carpeta sin git, la lee y escribe solo en otra nueva. Esas copias están en `$XDG_DATA_HOME/kore/claude/` y ocupan espacio hasta que aceptas o descartas la tarea.
- **Claude solo lee y escribe archivos.** No ejecuta comandos, pruebas ni los hooks del proyecto, y no navega. Por eso no puede comprobar su trabajo ni generar un video.
- **Skills:** si nombras una instalada, como «usa kore-iceberg», puede leer tu carpeta de skills y seguir sus instrucciones, sin ejecutar sus programas.
- **Una a la vez,** con un máximo de 30 minutos. Kore avisa al terminar. Si se cierra el servicio, la tarea se interrumpe.
- **Probar** ejecuta el comando que escribas sobre una copia desechable de los cambios y muestra el resultado junto al diff. Kore recuerda el último comando
  de cada proyecto. Ese código lo escribió Claude, así que corre aislado con [bubblewrap](https://github.com/containers/bubblewrap), que debes tener instalado: sin internet, sin acceso a tu
  sesión y sin poder cambiar tus archivos, aunque **sí puede leerlos**. Lo que escriba se descarta, y se detiene a los 10 minutos.
- **Lo que git ignora no está en la copia,** como `.venv` o `node_modules`. Usa `$PROYECTO` para llegar a tu carpeta original, por ejemplo
  `PYTHONPATH=src $PROYECTO/.venv/bin/python -m pytest -q`. Comprueba que se pruebe la copia: un paquete instalado en modo editable apunta a tu carpeta original.
- **Aceptar** pasa los cambios a tu proyecto, sin commit: entran todos o ninguno. Kore se detiene sin tocar nada si estás en otra rama, si tienes cambios
  sin commit en los mismos archivos, si chocan con lo que hay ahora o si la copia cambió desde que la revisaste. En una carpeta sin git solo añade archivos:
  nunca sobrescribe. Guarda antes lo que tengas abierto en el editor, porque Kore no ve lo que no está en el disco.
- **Descartar** borra la tarea y su copia, sin papelera. Si hiciste commits en su rama, la rama se conserva.
- **Revisa el diff aunque pasen las pruebas:** Kore te deja aceptar sin probar o con pruebas fallidas; la decisión es tuya.

**Privacidad:** Claude Code envía a Anthropic lo que lee y gasta el uso de tu cuenta. En una carpeta sin git puede leer todo su contenido, también
archivos ocultos como `.env`. El encargo no pasa por tu API de chat, salvo la voz, que se transcribe con la API de dictado. Las tareas y sus resúmenes se guardan sin
cifrar en `$XDG_DATA_HOME/kore/tasks.sqlite3` (modo `0600`).

### Problemas de VS Code

Con la extensión de Kore puedes encargar a Claude los errores y avisos que señala VS Code. Instálala con `./install.sh --vscode` y recarga la ventana del editor.

- **Uno:** abre el menú de la bombilla sobre el error (Ctrl+.) y elige **Encargar a Claude con Kore**.
- **Varios:** abre la paleta (Ctrl+Mayús+P), ejecuta **Kore: Encargar problemas a Claude** y marca hasta 20. Los errores del archivo abierto ya vienen marcados.

Kore guarda una [tarea](#tareas-para-claude-code) y te avisa. **Claude no empieza** hasta que la revisas y la autorizas en **+ → Ver tareas de Claude**.

- **Haz commit antes.** Claude trabaja desde el último commit, así que Kore rechaza problemas de archivos con cambios sin commit, sin guardar o que git ignora.
  El proyecto debe ser la raíz de un repositorio git.
- **Qué se envía a Kore:** solo lo que marcas, con su archivo, número y texto de la línea. Va por el socket local, sin salir del equipo; llega a Anthropic si inicias la tarea.
- **Resultados de las pruebas:** VS Code no permite que una extensión normal lea los de su panel de pruebas. Usa el botón **Probar** de la tarea.
- La extensión no funciona en modo restringido ni con carpetas remotas.

### Controlar el equipo y end-4

Kore reconoce estas órdenes en tu equipo, por texto o por voz, sin usar la API. También funcionan sin internet.

| Qué | Ejemplos | Usa |
|---|---|---|
| Volumen | «sube el volumen», «bájale un poco», «volumen al 40», «silencia», «silencia el micrófono», «¿cuánto volumen hay?» | `wpctl` |
| Música | «pausa la música», «pon música», «cambia la canción», «canción anterior», «¿qué canción está sonando?» | `playerctl` |
| Brillo y luz | «sube el brillo», «brillo al 60», «activa la luz nocturna» | `brightnessctl`, `hyprsunset` |
| Wifi | «apaga el wifi», «¿qué redes hay?», «¿a qué red estoy conectado?», «conéctate a la red Casa» | `nmcli` |
| Bluetooth | «enciende el bluetooth», «conecta WH-1000XM4 por bluetooth», «desconecta WH-1000XM4 del bluetooth» | `bluetoothctl` |
| end-4 | «abre el panel derecho», «abre el buscador», «cierra la barra», «abre el menú de sesión», «pon el modo oscuro», «haz una captura», «bloquea la pantalla» | `qs -c ii ipc` |
| Juego, energía e IA local | «activa el modo juego de end-4», «modo rendimiento», «activa el ahorro de batería», «para la IA local» | script de end-4, `powerprofilesctl`, `systemctl` |

- **Permisos:** cada cambio pide autorización, salvo con [solo para sudo](#pedir-autorización-solo-para-sudo). Las preguntas solo leen y no la piden.
- **Rutinas:** sirven como pasos: «guarda rutina estudio: volumen al 20; activa la luz nocturna; abre la terminal».
- **Redes nuevas:** Kore solo se conecta a redes guardadas y a dispositivos ya emparejados. La primera vez usa el panel derecho de end-4: así
  la contraseña del wifi no pasa por el chat.
- **Música:** actúa sobre el reproductor que está sonando. No busca ni elige canciones por su nombre.
- **Brillo:** cambia la pantalla integrada, no los monitores externos. La barra de end-4 no se entera del cambio, así que sus teclas de brillo
  parten del último valor que ella puso.

### Comandos del sistema

Para lo demás, pide el cambio con tus palabras: «ejecuta el comando df -h» o
«actualiza el sistema». La API avanzada propone un comando de bash.

- Los comandos sin sudo se ejecutan con `no_new_privs`: aunque Kore no detecte un `sudo`
  oculto, el kernel impide que obtenga permisos de administrador por esa vía. Algunos servicios
  del sistema pueden mostrar además su propio diálogo de polkit.
- Con sudo, tras aprobar el comando, `pkexec` pide la contraseña en el diálogo del escritorio.
  Kore no la recibe. Necesitas un agente polkit activo (end-4 incluye uno).
- No hay terminal interactiva. La respuesta muestra el código de salida y el final de la salida,
  que no se envía a la API salvo en una [tarea de varios pasos](#tareas-de-varios-pasos). Si tarda más de 45 s, sigue en segundo plano y Kore indica dónde queda su registro.

### Buscar en internet

En el panel real pulsa **+ → Buscar en la web**, escribe tu consulta y pulsa **Enviar**. También puedes
escribir `/web últimas noticias de Arch Linux` o «Kore, busca en internet las últimas
noticias de Arch Linux». Una pregunta normal no activa la búsqueda, salvo que permitas **Internet** en las
[consultas al responder](#consultas-al-responder); lo que sigue describe la búsqueda que pides tú.

1. Kore usa la API para tareas avanzadas de ⚙ o, si no hay una separada, la del chat.
   Por ejemplo, [DeepSeek con búsqueda web](https://api-docs.deepseek.com/guides/web_tools/)
   y el modelo `deepseek-flash`. El modelo y el servidor deben admitir búsquedas nativas.
2. La búsqueda empieza al enviar o dictar la petición, sin otro aviso.
   No se adjuntan archivos ni historial. El proveedor puede realizar varias búsquedas
   y cobrar por ellas. Tu proveedor habitual no cambia.
3. Pulsa una cita como **[1]** o un enlace en **Fuentes web** para revisar la dirección
   antes de abrir el navegador. Si faltan fuentes o la API no admite la herramienta,
   Kore informa del error en lugar de presentar una respuesta normal como búsqueda.
   Los resultados no ejecutan acciones ni se envían como contexto de mensajes posteriores.

### Recordatorios y alarmas

Se crean y guardan en este equipo, escritos o dictados, sin pedir autorización:

- `recuérdame mañana a las 5 pm pagar la luz` o `recuérdame en 20 minutos sacar el pan`.
- `pon una alarma a las 7 am`, `despiértame de lunes a viernes a las 6:30` o `pon un temporizador de 10 minutos`.
- `mis recordatorios`, `mis alarmas`, `borra el recordatorio 2`.
- `detén la alarma` y `pospón 10 minutos`.

Un recordatorio muestra una notificación con un sonido breve. Una alarma suena hasta que la
detienes o la pospones, con un máximo de cinco minutos. Kore responde siempre con la fecha y hora
exactas. Sin a. m. o p. m. usa la próxima ocurrencia; para otro día, de 1 a 6 se entiende la tarde en un
recordatorio y la mañana en una alarma. Solo si no entiende la fecha envía esa frase a la API configurada.

**Con el equipo apagado o suspendido no suena ninguna alarma.** Kore avisa una vez al volver, como
«pendiente». No sustituye al despertador del teléfono. Se necesitan `kored` activo, `notify-send`
y `pw-play`. Los datos están en `$XDG_DATA_HOME/kore/assistant.sqlite3`, sin cifrar y con permisos `0600`.

### Memoria

Kore recuerda solo lo que le pides. No deduce nada de tus conversaciones, correos ni WhatsApp.

- **Guardar:** «recuerda que Ana es mi hermana» o «recuerda en el proyecto Faro que usa SQLite».
- **Ver:** «¿qué recuerdas?», «¿qué recuerdas de Ana?», «recuerdos del proyecto Faro» o «¿quién es mi hermana?».
- **Corregir y borrar:** «corrige el recuerdo 2: Ana es mi prima», «olvida el recuerdo 2» u «olvida que Ana es mi hermana».
  «Borra los recuerdos del proyecto Faro» y «borra todos mis recuerdos» piden confirmación y no se aceptan
  por voz, porque la voz no identifica a quien habla.

Con el botón **Memoria** del panel puedes hacer lo mismo desde una lista. Para recibir un aviso a una hora usa
«recuérdame…», que crea un recordatorio.

También sirve para WhatsApp: «manda mensaje a mi hermana que ya llegué» busca a Ana en tus contactos. Un contacto que
se llame «Mi hermana» tiene prioridad, y si hay varias personas posibles Kore pregunta. La confirmación
muestra siempre el nombre.

**Qué sale de tu equipo.** Con cada mensaje, tu API de chat recibe como máximo ocho recuerdos, sin contar los que [consulte por su cuenta](#consultas-al-responder) si lo activas: los que comparten palabras
con él y los de las personas o proyectos a los que llevan. Si preguntas con otras palabras, puede que Kore no los encuentre.
El panel indica cuáles se enviaron. Desmarca **Enviar a la API los relacionados** para no enviar ninguno. No se añaden
a las búsquedas web, a los resúmenes de correo y WhatsApp ni a los mensajes que van a la API avanzada. Si esa API es la misma del
chat, recibe también la conversación y, con ella, las respuestas que usaron recuerdos. En voz alta, esas respuestas
solo se leen si permites leer datos privados.

**Al corregir o borrar**, las respuestas que usaron ese recuerdo dejan de enviarse como contexto, también en los chats
guardados. Su texto sigue visible en esos chats, y lo que la API ya recibió no se puede retirar.

Se guarda sin cifrar en `$XDG_DATA_HOME/kore/memory.sqlite3` (por defecto `~/.local/share/kore/`, modo `0600`). Kore rechaza
lo que reconoce como contraseña o clave, pero no lo detecta todo: no guardes secretos. Para exportar los recuerdos en JSON:

```bash
echo '{"action":"list"}' | korectl memories
```

### Personalidad

Kore usa la misma identidad con cualquier API. Puedes ajustar cómo habla en **⚙ → Estilo** o por chat y voz:

- `sé más breve`, `responde con más detalle`, `háblame de usted`, `sé más directa` o `no hagas bromas`.
- `llámame Ana`, `¿cómo me llamo?` u `olvida mi nombre`.
- `sé tsundere`, `actúa como pirata`, `sé menos tsundere` o `deja el personaje`. Con `¿qué personajes tienes?` los lista.
- `¿cuál es tu personalidad?` para verla y `reinicia tu personalidad` para volver al inicio, también sin nombre.

**Personajes:**

- Anime: tsundere, kuudere, genki, dandere, chuunibyou, ojou-sama, senpai y yandere (en comedia).
- Cine y series: mayordomo, IA de nave, detective noir, maestra sabia y villana teatral.
- Fantasía e internet: pirata, bardo, gremlin de internet y hacker cyberpunk.

Cada uno puede ser sutil, normal o intenso. Kore sigue siendo Kore: solo cambia su forma de hablar, y se le pide dejar el
personaje en temas serios. El tono, la extensión y el humor que elijas mandan sobre él: con «formal» y «sin bromas» se
notará menos. El resultado depende del modelo que uses.

El cambio se mantiene hasta que lo modifiques. Kore no aprende rasgos por su cuenta.

- El estilo cambia cómo habla, **no sus permisos**. Se aplica al chat, las tareas avanzadas, las búsquedas y los resúmenes de
  correo y WhatsApp. No cambia los borradores de WhatsApp, que imitan tu tono, ni los mensajes fijos de Kore.
- Tu nombre se envía solo a la API de chat, con cada mensaje. Si lo borras, puede seguir en las respuestas anteriores de una
  conversación abierta: empieza otra para que la API no lo reciba.
- Se guarda en `$XDG_CONFIG_HOME/kore/personality.toml`. Lo que no se pueda leer vuelve a su valor inicial.

### Iniciativa

En **⚙ → Iniciativa** marca **Dejar que Kore tome la iniciativa**. Viene desactivado; al activarlo
puedes elegir qué sugiere. Aparece como notificación con botones y, si la voz está activa en
**Voz y audio**, lee la pregunta en voz alta.

- **Steam:** al abrirlo pregunta a qué vas a jugar y ofrece tus tres juegos más recientes.
- **VS Code:** al abrirlo pregunta en qué proyecto seguir. Al cerrarlo avisa si quedan cambios sin
  commit o commits sin subir.
- **Vencimientos:** busca en tu correo pruebas gratis, renovaciones y pagos con fecha, en español e
  inglés. Avisa dos días antes y el último día, entre las 9:00 y las 21:00.
- **Pausa** tras unas dos horas seguidas de uso y **resumen** la primera vez que usas el equipo cada día.

Steam y VS Code preguntan solo con su primera ventana y como máximo cada tres horas. Los demás avisos
dejan diez minutos entre sí y esperan si hay algo a pantalla completa. Kore no abre nada hasta que
pulsas un botón, y nunca hace commit, cancela suscripciones ni abre enlaces de un correo.

También puedes decir `mis vencimientos`, `borra el vencimiento 2`, `no me sugieras nada hoy` o
`desactiva las sugerencias`.

**Privacidad y límites:** las ventanas, los juegos, los proyectos y el correo se revisan en este equipo.
La primera vez se leen hasta 50 correos de los últimos 30 días, sin marcarlos. Si uno parece un vencimiento
pero su fecha no está clara, ese correo se envía a la API del chat, con un máximo de cinco al día; desmarca
**Consultar a la API los correos dudosos** para evitarlo. Las reglas pueden no reconocer algún aviso, así
que no dependas solo de Kore para cancelar una suscripción. Se necesita Hyprland. Las pausas son
aproximadas: escribir cinco minutos sin mover el ratón ni cambiar de ventana cuenta como descanso.

### Gmail en solo lectura

1. Activa la verificación en dos pasos de Google y crea una
   [contraseña de aplicación](https://myaccount.google.com/apppasswords).
2. En **⚙ → Correo** escribe tu dirección y esa contraseña, y pulsa **Guardar correo**. Kore
   comprueba la conexión y guarda la contraseña en el llavero del escritorio mediante `secret-tool`.
   Si el llavero no está disponible, no conecta: no hay alternativa en texto plano.
3. Kore revisa la bandeja cada cinco minutos y avisa con remitente y asunto. Los correos
   anteriores a la conexión no se anuncian.

- Sin IA: `¿tengo correos nuevos?`, `mis correos`, `busca correos de Ana`, `lee el correo 2`,
  `recuérdame el correo 2 mañana a las 9`.
- Con la API para tareas avanzadas o, si no hay, la del chat: `resume mis correos nuevos`, `analiza el correo 2`,
  `¿qué correos son importantes?`. Se envían remitente, asunto, fecha y texto de hasta diez
  correos, nunca los adjuntos.

Kore no envía, borra ni marca correos. Ese límite lo impone Kore, no Google: quien obtenga la
contraseña de aplicación tendría un acceso amplio al correo. Puedes revocarla en tu cuenta de Google.
**Desconectar** la borra del llavero. Con estas órdenes, el contenido de un correo no ejecuta acciones, no pasa a mensajes
posteriores y se muestra sin enlaces. Si permites **Correo** en las [consultas al responder](#consultas-al-responder), sí forma parte de la conversación. Un recordatorio sugerido solo se crea si envías `crea el recordatorio 1`.
Si consultas correos en un chat guardado, la respuesta queda en el historial local sin cifrar.

### WhatsApp

Kore se vincula a tu cuenta como un dispositivo más, igual que WhatsApp Web.

> **Riesgo:** WhatsApp no ofrece una API para cuentas personales. Kore usa
> [Baileys](https://github.com/WhiskeySockets/Baileys), una biblioteca no oficial contraria a sus términos.
> WhatsApp podría bloquear tu número y no hay forma de garantizar lo contrario.

1. Instala el puente con `./install.sh --whatsapp`. Necesitas Node 22.13 o posterior y `qrencode`.

2. En **⚙ → WhatsApp** pulsa **Vincular** y escanea el código desde **WhatsApp → Dispositivos vinculados**.
   El historial reciente llega una sola vez, durante los primeros minutos.

- Sin IA: `mis whatsapps`, `¿tengo whatsapps nuevos?`, `lee el whatsapp de Ana`, `lee el whatsapp 2`.
- Enviar tu texto exacto: `responde a Ana: voy en camino`, `dile a Ana por whatsapp que ya llegué`,
  `responde al whatsapp 2: gracias`. Si Kore [recuerda](#memoria) quién es, también `manda mensaje a mi hermana que ya llegué`.
- Con la API para tareas avanzadas o, si no hay, la del chat: `resume el whatsapp de Ana` envía hasta 50 mensajes de
  ese chat; `redacta una respuesta para Ana diciendo que no puedo`, hasta 20.

**Kore pide permiso antes de cada envío**, también en el modo solo sudo. Revisa el destinatario y el texto. Si el
nombre coincide con varias personas, pregunta. Si no puede confirmar un envío, lo dice y no lo repite. No contesta por
su cuenta, no envía archivos y no escribe a números que no estén en tus chats o contactos.

**Avisos:** Kore avisa con el primer mensaje de una persona y calla mientras sigue escribiendo. Cuando pasan 40 s sin
mensajes, o 1 minuto desde el primero, muestra el total. Si ya leíste o contestaste el chat en otro dispositivo, no avisa
o retira la notificación. WhatsApp solo informa de mensajes leídos, no de chats abiertos, así que un aviso puede adelantarse
si esa señal tarda más de 5 s.

**Chat al lado de Kore:** pulsa **Abrir** en la notificación. Se despliega a la derecha de Kore, también en pantalla completa,
y se cierra con **✕**, **Esc** o al ocultar el panel; lo que no enviaste queda como borrador. Si la ventana no puede crecer, tapa a Kore mientras está abierto. Muestra los últimos 30 mensajes de esa persona, con fotos,
stickers, audios y videos, y un cuadro para responder. Ahí **Enviar** o Enter envían sin otro permiso, solo a ese chat;
Mayús+Enter salta de línea. Necesita el panel de Kore en ejecución. Lo que llegó antes de esta versión puede verse solo como
«[foto]». Los documentos, los stickers de tipo Lottie y lo que se ve una sola vez se abren en el teléfono.

**Escribir por voz:** di «Oye Kore» y «manda mensaje a Ana». Kore confirma siempre a quién: contesta «sí», «cambiar» para
decir otro nombre o «cancelar»; si hay varias personas, di «primero», «segundo»… Luego dicta el mensaje: lo repite y lo envía **solo si dices
«envíalo»**. También puedes decirlo junto: «manda mensaje a Ana que ya voy». Si no entiende bien el nombre, propone los más
parecidos. Funciona aunque no anuncie los mensajes en voz alta; el nombre y el mensaje se envían a la API de dictado. Sin
Piper o Vosk, o si lo escribes, pide el texto en el panel y el permiso de siempre.

**Conversar por voz:** marca **⚙ → WhatsApp → Anunciarlos en voz alta y dejarme responder** (desactivado por defecto).
Cuando la persona termina de escribir, Kore pregunta si te lee los mensajes o los abre: di «leer», «abrir» o «nada». Tras
leerlos puedes decir «responder», «abrir» o «nada». Para responder, di tu mensaje: Kore te lo repite con su destinatario y lo envía **solo si dices «envíalo»**; «repetir» vuelve a dictar y
cualquier otra cosa, o el silencio, lo cancela. **Callar** termina la conversación.

- Necesita [Piper](#instalar-la-voz-de-kore) y [Vosk](#preparar-la-voz-en-una-instalación-nueva); para responder, también
  la API de dictado. Usa el volumen de **Voz y audio**.
- Abre el micrófono solo para cada respuesta, aunque esté apagado. «Sí», «no» y «envíalo» se reconocen en tu equipo; el
  mensaje dictado se envía a la API de dictado.
- **La voz no identifica a quien habla:** alguien cercano puede oír tus mensajes, contestar y confirmar un envío.
- No habla con la sesión bloqueada, con algo a pantalla completa ni si dijiste «no me molestes». La notificación aparece igual.
- No anuncia grupos ni chats silenciados. Los audios de una sola escucha se oyen en el teléfono.

**Privacidad y límites:** avisa solo de mensajes de personas en chats no silenciados. Leer en Kore no marca el chat
como leído. Los mensajes se guardan sin cifrar en `~/.local/share/kore/whatsapp.sqlite3` (modo `0600`), hasta 30 días y
200 por chat; las credenciales, en `~/.local/share/kore/whatsapp/`. Quien copie esa carpeta puede usar tu cuenta: no la
incluyas en copias de seguridad compartidas. El contenido de un mensaje no ejecuta acciones ni pasa a mensajes
posteriores. Si consultas WhatsApp en un chat guardado, la respuesta queda en su historial local. Las fotos
y los stickers se descargan solo al verlos en el chat; los audios y videos, al pulsarlos o pedirlos. Se guardan en
`$XDG_RUNTIME_DIR/kore/` y se borran al cerrarlo. **Desvincular** cierra la sesión y borra las credenciales y los mensajes de este equipo.

El puente se ejecuta con el modelo de permisos de Node: solo accede a su código y a sus credenciales, no puede
iniciar programas y no recibe tus claves. Al actualizar Baileys, revisa sus avisos de seguridad y comprueba que
`relayMessage` siga admitiendo `awaitServerAck`, una opción no documentada de la que depende la confirmación de envío.

### Abrir programas localmente

Prueba «Kore, ¿puedes abrir Steam?», «abre otra terminal», «abre una nueva instancia
de VS Code» o «abre Chrome en otra ventana». Kore busca por nombre o identificador en
los lanzadores de aplicaciones del sistema y muestra **Abrir** y **Cancelar**. También
puedes pedir varias, por ejemplo **«abre Steam, Clone Hero y Chrome»**; Kore resuelve
todos los lanzadores con una sola lectura del catálogo antes de mostrar una autorización
para la lista completa (hasta ocho aplicaciones distintas). Tienen prioridad el ID y el
nombre del menú, luego los alias de aplicación y al final las correcciones de voz.
Varios nombres pueden llevar a una misma aplicación: «visual code», «visual studio» y
«code» abren VS Code, y «heroic» abre Heroic Games Launcher. Basta con varias palabras
del nombre o la primera. Si coinciden varias aplicaciones, Kore no elige por ti.
Si nombras la misma dos veces, se abre una sola vez. En un dictado también se admiten
diferencias pequeñas («visual estudio code») y frases seguidas («Abre Steam. Abre Chrome.»).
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

### Abrir sitios web

Para abrir y buscar no hace falta ninguna extensión. Kore abre el navegador con la dirección y, en Chrome, con la cuenta que corresponda:

- `abre Netflix`, `abre YouTube y Gmail`, `abre github.com` o `abre Netflix en el escritorio 4`.
- `busca lofi en YouTube`, `pon Dark en Netflix` o `busca gatos en el navegador`: abre los resultados. Con [la extensión](#controlar-las-páginas), «pon» reproduce el primero en YouTube y Netflix.
- `abre Netflix con la cuenta farmacia`: basta una palabra del nombre de la cuenta o de su correo.
- `usa la cuenta farmacia para Netflix`, `usa la cuenta farmacia por defecto` o `mis cuentas de Chrome`.

Si no dices otra, usa la cuenta principal de Chrome, también con `abre Chrome`. Si hay un programa instalado con ese nombre, como
Spotify, abre el programa; para la web añade «en el navegador». «Busca … en Google» y «busca … en internet» siguen
respondiéndose en el chat. Los sitios conocidos están en `src/kore/browser.py`; para los demás, di su dirección.
Las cuentas solo se pueden elegir en Chrome. Sin Chrome se usa otro navegador instalado: Chromium, Brave o Firefox.

Piden el mismo permiso que abrir un programa y sirven como pasos de una rutina. Kore lee de Chrome solo los nombres y correos de
las cuentas, sin enviarlos a ninguna API, y guarda tu elección en `~/.config/kore/browser.json`.

### Controlar las páginas

Necesita la extensión de Kore, que está en esta carpeta y no en la tienda de Chrome:

1. Ejecuta `./install.sh --chrome`.
2. En Chrome abre `chrome://extensions` y activa **Modo de desarrollador**.
3. Pulsa **Cargar descomprimida** y elige `integrations/chrome/extension`. Repite los pasos 2 y 3 en cada cuenta de Chrome donde la quieras.

| Para | Ejemplos |
|---|---|
| Ver algo | «pon Dark en Netflix», «pon lofi en YouTube», «abre el segundo video» |
| Video | «pausa el video», «continúa la película», «adelanta 30 segundos», «regresa 2 minutos», «salta la intro», «siguiente capítulo» |
| Página | «haz clic en Iniciar sesión», «pulsa el botón Aceptar», «elige el perfil Ana», «baja en la página», «ve al final», «vuelve atrás», «recarga la página» |
| Escribir | «busca zapatos en esta página», «escribe hola en la página» |
| Pestañas | «cierra Netflix», «cierra la pestaña», «cambia a la pestaña de GitHub», «siguiente pestaña», «abre una pestaña nueva», «reabre la pestaña», «silencia la pestaña» |

Kore actúa en la última ventana de Chrome que usaste. Busca los videos y las pestañas que nombras también en las demás cuentas con la extensión.

- **Permisos:** piden el mismo permiso que los demás cambios. Con «solo para sudo» no preguntan, salvo los botones que parecen comprar, pagar,
  enviar, publicar, borrar o aceptar algo: esos muestran siempre el texto real del botón y la página. La lista de palabras no cubre todos los casos.
- **Escribir** no envía nada, salvo en un buscador, y nunca usa campos de contraseña ni de tarjeta.
- **Privacidad:** la extensión puede leer y cambiar las páginas `http` y `https`, pero solo actúa cuando se lo pides y no guarda ni envía su contenido.
  Habla con Kore por un programa local que solo ella puede iniciar, sin abrir puertos. Los títulos y textos de botones no llegan a ninguna API.
- **Límites:** no funciona en páginas internas de Chrome, su tienda ni los visores de PDF, y no pone los videos en pantalla completa. Netflix y YouTube
  cambian a menudo y algo puede dejar de funcionar. Si Chrome bloquea la reproducción automática, haz clic una vez en la página.
- **Al actualizar Kore,** pulsa ↻ en su tarjeta de `chrome://extensions`.


### Hyprland y rutinas con permiso persistente

En el panel real puedes enviar, por ejemplo:

- `ve al escritorio 2` o `enfoca el monitor DP-1`.
- `abre kitty en el escritorio 4` o `abre kitty y Chrome en el monitor DP-1`: va ahí y luego los abre.
- `mueve el workspace 2 al monitor DP-1`.
- `mueve la ventana de kitty al escritorio 2` o `mueve la ventana de kitty al monitor DP-1`.
- `mueve Chrome y kitty al escritorio 3` o `manda esta ventana al escritorio 4`.
- `cierra Steam`, `cierra la ventana de kitty` o `cierra esta ventana`.

«Cierra Steam» y «mueve Steam» afectan a todas sus ventanas; «la ventana de», a una sola. «Esta
ventana» es la última que usaste fuera de Kore. Cerrar equivale al botón de cerrar: la aplicación
puede preguntar por cambios sin guardar o seguir en la bandeja, como Steam.
Las aplicaciones se reconocen por el nombre del menú, sus alias o la clase de ventana.

Cada orden directa pide confirmación, salvo en el modo solo sudo. Se necesita `hyprctl` con
[dispatchers Lua](https://wiki.hypr.land/configuring/core/dispatchers/),
`HYPRLAND_INSTANCE_SIGNATURE` y el socket de la sesión. Usa números del 1 al 999,
el nombre de un monitor conectado y una aplicación con ventanas abiertas. Puedes consultarlos con `hyprctl -j monitors` y
`hyprctl -j clients`.

1. Envía `guarda rutina trabajo: ve al escritorio 2; abre la terminal y VS Code`.
   Separa pasos con `;` o «y luego». También puedes dictar «guarda rutina trabajo
   para abrir terminal y luego mueve la ventana de kitty al escritorio dos».
   Admite hasta ocho acciones, contando cada aplicación.
2. Revisa el plan y confirma el permiso persistente **con el botón del panel**.
   Guardar no ejecuta nada. Admite aperturas normales sin duplicados, las acciones de
   escritorio anteriores, [sitios web](#abrir-sitios-web) y [controles del equipo](#controlar-el-equipo-y-end-4).
   No autoriza búsquedas en internet, control de páginas, archivos, comandos, correo ni otras rutinas.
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

### Modos

Un modo encadena varios pasos bajo un nombre. Créalo en **+ → Modos** o por chat:

```
crea modo programador: abre vscode en los escritorios 1 y 2; abre chrome en el escritorio 3; abre dolphin y spotify en el escritorio 4
crea modo juego: cierra chrome y vscode; para la ia local; activa el modo juego; modo rendimiento; abre steam y epic games en el escritorio 1
```

Después usa `activa el modo juego`, `sal del modo juego`, `mis modos`, `edita el modo juego: …` y `borra el modo juego`.

- **Pasos:** hasta 24, separados con `;`, «y luego» o líneas. Abren programas y [sitios](#abrir-sitios-web), cierran programas y usan
  [controles del equipo](#controlar-el-equipo-y-end-4). No admiten comandos, archivos ni mensajes.
- **Orden:** primero cierra programas, después ajusta el sistema y al final abre y coloca las ventanas.
- **Ventanas:** reutiliza las que ya tienes y abre solo las que faltan. Los sitios se abren siempre en una ventana nueva.
  Kore contesta en unos 20 segundos y sigue hasta 90 colocando las que tarden, como Steam.
- **Fallos:** un paso que falla no detiene el resto; la respuesta dice cuál fue.
- **Salir** repone el modo juego de end-4, la energía y la IA local. No cierra programas ni repone volumen, brillo o tema.
- **Permisos:** se confirma al guardar. Al escribir «activa el modo…» no vuelve a preguntar; al dictarlo, sí. Con las
  [tareas de varios pasos](#tareas-de-varios-pasos), la API puede activar un modo o salir de él, pero no crearlo.
- **Si un programa se actualiza,** su lanzador cambia y ese paso se omite. Edita el modo y guárdalo para autorizarlo de nuevo.
- **Energía:** necesita `power-profiles-daemon`. **IA local:** detiene el servicio `ollama`, y el sistema pide tu contraseña.

Se guardan en `~/.config/kore/modes.json`, y los valores por reponer, en `~/.local/share/kore/mode_state.json` (ambos `0600`).
«Modo oscuro», «modo nocturno» y «modo rendimiento» ya son controles, así que no sirven como nombre.

### Cambios de archivos con autorización

1. Usa el panel real (`KORE_UI_MOCK=0`) con el chat configurado en ⚙. Si quieres otro
   modelo para estas tareas, marca **Configurar API para tareas avanzadas**, elige
   proveedor, modelo, dirección y clave, y guarda. No sustituye al modelo del chat.
2. Prueba con «Crea notas.txt con el contenido Hola», «Añade mundo a notas.txt»,
   «Renombra notas.txt a prueba.txt» o «Borra prueba.txt». La detección usa palabras
   clave y longitud (1200 caracteres); empieza con `/api` para forzar la ruta avanzada.
   Si la API avanzada es la misma del chat, recibe también la conversación; si es otra,
   solo ese mensaje. No se envían archivos del equipo.
3. **Aplicar cambio** muestra la operación, las rutas y el texto propuesto cuando corresponde.
   Puedes cancelar. No se ejecutan respuestas de texto libre. Cada permiso
   caduca en cinco minutos y se invalida al iniciar otro turno, limpiar la sesión o cambiar
   la configuración.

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
Estas operaciones no incluyen borrado recursivo ni elevación de privilegios.

El puente sigue usando `chat`. Si responde `requires_approval: true`, reenvía el mismo
`session_id`, `request_id` y `message` con el `approval_id` devuelto y `decision` igual
a `approval_kind` (`apply`, `launch`, `desktop`, `command`, `routine`, `message`, `agent`, `reminder`, `search` o `view`) o `cancel`. Con `view`, `approval_image` trae la imagen y, si
`approval_lasting` es `true`, también se admite `view_always`.
No se admite `external_approved: true`. El origen `source` es `text` por defecto y
`voice` para un dictado; no concede permisos. Las operaciones de archivos usan `apply`,
la apertura de aplicaciones `launch`, los comandos `command`, los envíos de WhatsApp `message`, y los cambios de escritorio y las rutinas dictadas
`desktop`. En una respuesta normal, `memories` contiene los números de los recuerdos enviados a la API con ese mensaje.

El servicio mantiene en RAM hasta 32 sesiones con 10 pares de mensajes cada una.
Al cambiar de configuración se vacía esa caché. En un chat guardado, el historial
sigue visible, pero solo se recuperan como contexto los turnos normales recientes
del mismo chat, proveedor, modelo y dirección. Los reintentos usan el identificador
original. El límite del chat es de 120 s.
El puente espera 125 s y el panel 127 s para permitir que el servicio informe el error.

Elige el modelo antes de pegar la clave. Se guarda en texto plano con permisos 0600 en
`$XDG_CONFIG_HOME/kore/config.toml` (por defecto `~/.config/kore/config.toml`).
La tabla `api_keys` separa proveedor y modelo, por ejemplo
`"deepseek:deepseek-chat" = "tu-clave"`. Las direcciones personalizadas guardan claves
independientes: si usabas una antes de esta versión, vuelve a introducir su clave.
Cambiar de modelo limpia el campo sin borrar claves guardadas.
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
- El flujo de CI ejecuta Ruff y pytest en Python 3.11 y 3.14, y las pruebas del puente de WhatsApp y de la extensión de VS Code. No tiene Quickshell: las del panel
  se omiten allí y hay que ejecutarlas en local.
- Panel Quickshell aislado: cargado correctamente con el smoke test frontend.
- El panel incluye copiar respuestas, confirmación de limpieza, scroll, nombres accesibles y reintento de mensajes/servicio.
- La fase de integración end-4 tiene un staging opcional, informe de compatibilidad y reversión protegida; no modifica la configuración activa.
- El dock de notificaciones es opcional y sí cambia la configuración activa de end-4: sustituye su popup y guarda el original.
- Las pruebas de acciones usan carpetas temporales, API simulada y dobles de Hyprland, del llavero, de Gmail y de WhatsApp. No prueban el micrófono ni reorganizan el escritorio real.

## Hoja de ruta

La meta en curso es la **0.6.0, desarrollo y herramientas**. Las [tareas para Claude Code](#tareas-para-claude-code) ya se ejecutan, se revisan y prueban en el panel y se
aceptan o descartan. También reciben [problemas de VS Code](#problemas-de-vs-code). Falta documentar Copilot.

También siguen pendientes una voz mexicana, integrar el panel en la configuración activa de end-4, la tienda de la habitación, y la copia de
seguridad y migración de los datos. El estado de cada meta y sus condiciones están en
[Versiones y criterios de aceptación](Kore_Agentes_v0.1/03_Versiones.md).

## Licencia

Kore se distribuye bajo la [GNU GPL versión 3](LICENSE) (`GPL-3.0-only`), sin garantía. Las dependencias y los modelos de voz
conservan sus propias licencias.
