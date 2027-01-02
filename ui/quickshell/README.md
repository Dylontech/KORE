# Panel Quickshell aislado

Ejecutar desde la raíz del proyecto:

```bash
KORE_UI_MOCK=1 qs -p ui/quickshell/shell.qml
```

El mock es el modo predeterminado y muestra `Simulación`. Para usar `korectl` real:

```bash
KORE_UI_MOCK=0 qs -p ui/quickshell/shell.qml
```

La ventana es independiente y no modifica end-4 ni Hyprland. El transporte real requiere que
`korectl` y `kored` estén en `PATH`; el atajo intenta arrancar `kored` automáticamente si no
encuentra una instancia activa.

## Aspecto y transparencia

Los colores están en `Theme.qml`; `NeonPanel`, `NeonButton` y `NeonDialog` definen
las formas. La ventana es translúcida, pero el desenfoque lo aplica el compositor.
Si tu configuración de Hyprland lo desactiva para todas las ventanas, añade una
excepción después de esa regla:

```lua
hl.window_rule({ match = { title = "^Kore.*$" }, no_blur = false })
```

## Avatar

`AvatarStage.qml` dibuja el avatar detrás del chat y no recibe clics ni teclado. Elige 3D o 2D en
**⚙ → Estilo → Avatar**; se guarda en `~/.config/kore/panel.json`. Con 3D prueba estos en orden y usa
el primero que cargue, así que el chat funciona sin el modelo. Con 2D empieza por el segundo:

1. `Avatar3D.qml`: el modelo 3D con Qt Quick 3D.
2. `AsciiAvatar.qml`: Kore dibujada con caracteres.
3. `HologramCore.qml`: un núcleo 2D.

El modelo no permite su redistribución, por lo que no está en el repositorio. Con tu copia,
instala los paquetes, conviértelo desde la raíz y vuelve a abrir el panel:

```bash
sudo pacman -S --needed qt6-quick3d assimp
python tools/avatar3d.py 3D/kore_avatar.html  # También acepta .vrm, .glb y el visor comprimido.
```

El resultado queda en `ui/quickshell/avatar3d/`, fuera de git. `Avatar3D.qml` espera los nombres
de huesos y expresiones de VRoid Studio. Cada estado tiene su gesto: saluda al abrirse, se lleva
la mano al auricular al escuchar y al mentón al pensar, levanta el índice al pedir permiso y mueve
las manos al hablar. Se ajustan en `gestures`; `Arms.js` calcula hombro, codo y muñeca. El
pelo se mueve con la física del modelo (`HairPhysics.js`). La falda no, porque queda fuera del encuadre.

**Emociones:** la API empieza cada respuesta con una marca como `[emoción: alegría]`, que `kored` quita antes de mostrarla, leerla o
guardarla. Kore reacciona con cara y manos unos segundos y conserva una versión más suave mientras habla y hasta 7 s después. Sin marca,
o en las respuestas que Kore da sin la API, la cara es la normal. Se ajustan en `feelings`. El avatar 2D no las muestra.

`ToonMaterial.qml` y `OutlineMaterial.qml` pintan el brillo del pelo, las sombras y el contorno con
los valores MToon del modelo, que `balsam` descarta y el conversor guarda en `avatar3d/Toon.js`. Si
lo convertiste con una versión anterior, repite la conversión: sin ese archivo, o sin `avatar3d/Outfits.js`, se usa el avatar de texto.

El dibujo de caracteres está en `KoreArt.js`; para regenerarlo con otra imagen frontal
(necesita ImageMagick):

```bash
python tools/ascii_avatar.py "2D/kore frontal.png" ui/quickshell/KoreArt.js
```

El encuadre y los rasgos dibujados a mano, como ojos y boca, son constantes de ese script,
ajustadas a la imagen actual.

### Vista ancha y pantalla completa

En **⚙ → Estilo → Vista**, **Ancha** abre un panel de 840 px con el chat a la izquierda y Kore 3D a la derecha.
Con el avatar 2D se usa siempre la vista compacta. Si la ventana mide menos de 720 px, Kore vuelve detrás del chat.

**⛶** pasa a pantalla completa con cualquier avatar, y **Esc** o el mismo botón vuelven al panel. Se conservan los mensajes
y el borrador. Ocultar el panel también sale de pantalla completa.

Hyprland agranda la ventana desde su centro, así que Kore la recoloca con `hyprctl` si se sale por la izquierda.
Si usas una regla de tamaño para `^Kore.*$` y quieres evitar ese pequeño salto al abrir, cambia su ancho a `840`.

### Habitación

En pantalla completa Kore está en su habitación. Muévete con los botones de abajo, con **←** y **→** si no hay texto en el
mensaje, o haciendo clic en los muebles. **Esc** cierra primero la tarjeta de la zona.

| Zona | Qué hace |
|---|---|
| Clóset | Guarda la ropa de Kore: ábrelo y haz clic en una prenda, o elígela en la tarjeta. La puerta vuelve al panel. |
| Librero | Tiene tus juegos instalados, en cajas con su carátula. Abre los recuerdos, todos o por proyecto, y guarda seis figuras que se consiguen al usar Kore. |
| Escritorio | Muestra tus pendientes, cambia de modo, ejecuta rutinas y abre el menú de acciones. La ventana cambia de día a noche a las 7:00 y a las 19:00. |
| Cama | Activa el descanso, muestra tus alarmas y crea otras. |

**Descanso:** apaga el micrófono y detiene las sugerencias y las conversaciones por voz de WhatsApp. Termina con **Despertar**,
a las 8 horas o al reiniciar `kored`. Las alarmas, los recordatorios y los demás avisos siguen funcionando. El micrófono no se
vuelve a encender solo.

Las **figuras** se guardan en `assistant.sqlite3` solo con su nombre y fecha. No se pierden al borrar lo que las desbloqueó.

**Juegos:** haz clic en una caja para sacarla y otra vez, o en **▶ Jugar**, para abrir el juego. Kore vuelve al panel para no taparlo
y conserva el chat. Los últimos que jugaste en Steam van primero. Si no caben todas las carátulas, las demás cajas se ven de lomo,
y la tarjeta tiene siempre la lista completa.

| Origen | Qué aparece |
|---|---|
| Steam | Los juegos instalados en cualquiera de sus bibliotecas, sin Proton ni otros componentes. |
| Epic Games | Los instalados con su launcher para Linux (`epic-games-launcher`). |
| Sistema | Los programas de `/usr/share/applications` con la categoría de juego, sin tiendas ni emuladores. |

No aparecen los juegos de Heroic, Lutris o Flatpak, ni los que se abren dentro de un emulador. Las carátulas son las que Steam y Epic ya guardaron en tu equipo:
Kore no descarga nada. Sin carátula se ven el icono y el nombre. La lista está en `src/kore/games.py`; si aparece un programa de Steam que
no es un juego, añade su número a `_NOT_GAMES`, en `src/kore/activity.py`.

**Ropa:** los atuendos salen del modelo, de sus nodos `Outfit_*`, y el elegido se guarda en `~/.config/kore/panel.json`. Se ve también
en el panel. El gancho de la ropa puesta queda vacío. Con un bolso, esa mano no gesticula. Los colores de las prendas colgadas están en
`fabrics`, en `Room.qml`; un atuendo nuevo usa colores genéricos. Con el avatar 2D o un modelo sin atuendos no hay ropa que elegir.

Las paredes se eligen en **⚙ → Estilo**: verde pastel o blanco. Los muebles están en `Room.qml` y las cajas en `GameCase.qml`, hechos con las formas básicas de
Qt Quick 3D, y las tarjetas en `RoomPanel.qml`.

La madera, el piso, las paredes y las telas usan materiales PBR (`SurfaceMaterial.qml`): color, mapa de normales, rugosidad y
oclusión ambiental. Además, la escena calcula la oclusión donde se tocan los muebles. Kore conserva su sombreado de anime. Las
texturas de `room/` son propias: `python tools/room_textures.py` las vuelve a crear y necesita `numpy` y Pillow. Para usar Kore
no hacen falta.

Con el avatar 2D no se dibuja la habitación, pero sus tarjetas funcionan igual.

### Animación de entrada

Cada vez que se muestra el panel, `AsciiIntro.qml` lo cubre unos 2 segundos con una lluvia de caracteres que forma una K. Se salta con un
clic, con Esc o al escribir, y termina sola si se abre un diálogo o una autorización. La forma de la letra y los tiempos de la lluvia están en
`AsciiRain.js`.

### Saludo de inicio

`kore-panel --greet` llama a `greet` por IPC. El avatar pasa por los estados `asleep` y `greeting`, y la frase queda en el chat vacío
hasta el primer mensaje. Espera a `kored` hasta 10 segundos; sin respuesta, saluda sin voz y con el usuario del sistema. No saluda si
hay un chat con mensajes u otra cosa en curso.

### Menú de acciones

**+**, junto a **Enviar**, está en el modo real. Casi todas las acciones preparan el mensaje para que lo completes.
Solo se envían al elegirlas las consultas que no cambian nada: rutinas, recordatorios y correos nuevos. Las autorizaciones
son las mismas que al escribirlo. Las acciones están en `ActionsMenu.qml`.

### Modos

`ModesDialog.qml` muestra los [modos](../../README.md#modos), sus pasos y el activo. Se abre en **+ → Modos**. El editor añade, ordena
y quita pasos, y cambia su escritorio («Actual» es el que tengas delante). **Guardar** los autoriza. **Activar** y **Salir** envían la orden
al chat, donde queda el resultado. Los ajustes con nombre, como conectar a una red, se añaden por chat.

### Tareas para Claude Code

`TasksDialog.qml` muestra las tareas, su resumen y su diff. Se abre en **+ → Ver tareas de Claude** y se actualiza cada 3 s mientras haya una en marcha.

### Consumo: 3D o 2D

Medido el 29 de diciembre de 2026 con `python tools/measure_avatar.py`, 6 s por estado: panel en simulación y
en reposo, en una pantalla virtual a 60 Hz, con la gráfica integrada AMD Radeon 660M/680M. La CPU es de un solo núcleo.

| Avatar | Panel | CPU | GPU | RAM | Memoria de GPU |
|---|---|---|---|---|---|
| 3D | Compacto | 25,5 % | 11,1 % | 240 MiB | 219 MiB |
| 3D | Ancho | 25,1 % | 12,0 % | 243 MiB | 227 MiB |
| 3D | Habitación, pantalla completa (1920×1080) | 51 a 55 % | 29 a 33 % | 336 a 343 MiB | 320 a 333 MiB |
| 2D | Compacto | 1,8 % | 1,0 % | 147 MiB | 67 MiB |
| Cualquiera | Oculto | 0 % | 0 % | Igual | Igual |

El programa no incluye la habitación: se midió aparte, 5 s en cada zona, con el mismo método.

Se mantiene el 3D como predeterminado: gesticula, sincroniza las vocales y no gasta CPU ni GPU con el panel
oculto, aunque conserva su memoria. El 2D conviene con batería, durante un juego o si falta memoria. No se
ha medido junto a un juego.

### Otros avatares

Cualquier sustituto debe ser un `Item` con estas propiedades:

| Propiedad | Valor |
|---|---|
| `mood` | `idle`, `listening`, `thinking`, `speaking`, `approval` u `offline` |
| `emotion` | Opcional: `neutral`, `happy`, `surprised`, `sad` o `doubtful`, la de la última respuesta |
| `running` | `false` con el panel oculto: detén animaciones y dibujo |
| `mouth` | `{vowel, level}`: la vocal que suena (`""` si calla) y su apertura, de 0 a 1 |
| `colors` | El `Theme` del panel |

Para mostrar la habitación, declara también `room`, `spot` y la señal `used(string spot)`, como `Avatar3D.qml`.

`korectl chat` acepta `"stream": true`: imprime una línea JSON por cada trozo (`event`: `start`, `emotion` o `text`) y termina con la
respuesta de siempre, que es la que queda en el chat. `start` indica que empieza otro paso y que lo escrito antes no era la respuesta.

La boca sigue el audio: `korectl speak` analiza cada frase en tu equipo antes de reproducirla y
envía al panel la vocal aproximada y la apertura cada 40 ms.

## Voz opcional

Tras [preparar Vosk y PipeWire](../../README.md#micrófono-y-oye-kore), pulsa
**Activar mic.** en el panel real o inicia `./integrations/hyprland/kore-toggle.sh --voice`
desde la raíz para esperar con la ventana oculta. Di **«Oye Kore»**, espera
**Te escucho** y dicta un mensaje. Con el editor vacío se envía al terminar; si hay un
borrador, se conserva y la transcripción se agrega para revisarla.
También puedes pulsar el icono de micrófono junto a **Enviar** para dictar una
frase sin «Oye Kore». Si el micrófono estaba apagado, se apaga al terminar o
cancelar el dictado; si ya estaba activo, vuelve al modo de espera.

En **⚙ → Voz y audio** indica la URL completa de transcripción y la clave del servicio,
y el modelo si lo requiere. Pulsa **Guardar voz**: no cambia el modelo del chat. Cada
dictado se envía a esa API. El botón 🎙 funciona sin Vosk, pero «Oye Kore» y los permisos
por voz lo requieren. Consulta [formatos y privacidad](../../README.md#dictado-por-api).

Para que Kore conteste en voz alta a lo que dictas, [instala Piper](../../README.md#instalar-la-voz-de-kore)
y marca **Kore responde en voz alta** en esa pestaña. Mientras habla, el micrófono queda en
pausa; **Callar** la detiene.

Para permisos de un solo uso, enfoca el aviso y di la frase que muestra o **«rechazo»**.
Para [rutinas persistentes](../../README.md#hyprland-y-rutinas-con-permiso-persistente)
usa los botones del panel. Una rutina dictada pide confirmación cada vez que se ejecuta. Por ejemplo: `guarda rutina trabajo: ve al escritorio 2; abre la terminal`,
`ejecuta rutina trabajo`, `mis rutinas` y `olvida rutina trabajo`.
Ocultar la ventana cancela el dictado y los permisos, pero no la escucha de
activación. Usa **Apagar mic.** para detenerla.

## Configuración y reapertura

En **⚙ → Chat** se configura el proveedor de chat. Permite seleccionar `deepseek`,
`gemini`, `gpt` o `grok`, indicar modelo, endpoint y clave. La clave se guarda únicamente
en la configuración local de Kore con permisos privados.

Marca **Configurar API para tareas avanzadas** para usar otro modelo con archivos, código
y búsquedas. En el panel real, pide por ejemplo «Crea saludo.txt con el texto Hola» y
verifica la ruta y el contenido antes de **Aplicar cambio**.
Cancelar no modifica archivos. El modo Simulación no realiza operaciones.
Consulta el [alcance y la papelera](../../README.md#cambios-de-archivos-con-autorización).

En modo real, **+ → Buscar en la web** añade `/web` a tu borrador sin enviarlo. Prueba
`/web noticias de Linux` y pulsa **Enviar**: la búsqueda empieza sin otro aviso.
No se envían archivos ni historial. Pulsa
una cita o una URL en **Fuentes web** para ver la dirección y confirmar si quieres
abrirla. Consulta [configuración y privacidad](../../README.md#buscar-en-internet).

La ventana se oculta al cerrarla y expone el IPC `kore toggle`. Al reabrirla
siempre aparece un **Chat temporal** vacío, no el último chat guardado.

- En **Chats**, escribe un nombre y pulsa **Guardar conversación** o Enter para
  conservar los mensajes con respuesta del temporal. Para crear uno sin historial,
  desmarca la casilla de mensajes y pulsa **Crear chat vacío**.
- La lista muestra el número de mensajes o **Sin mensajes**. Pulsa el nombre
  para abrir el historial, incluso si ya es el chat actual. Si creaste uno vacío,
  puedes volver al temporal mientras el panel siga abierto. Cada chat conserva su
  propio borrador hasta que ocultas el panel. Al ocultarlo se descartan los
  borradores, el temporal y los permisos pendientes.
- **Limpiar** vacía solo la conversación actual. **Eliminar** quita un chat
  guardado y sus mensajes, previa confirmación.
- En Simulación, los chats con nombre solo existen mientras corre el proceso.
  En modo real, se guardan [localmente en SQLite](../../README.md#chats-temporales-y-guardados).

Para probar la copia aislada con `Ctrl+Super+Alt+K` en Hyprland, agrega a tu configuración activa:

```ini
bind = CTRL SUPER ALT, K, exec, /ruta/al/repositorio/integrations/hyprland/kore-toggle.sh
```

El script reutiliza la instancia existente y solo inicia Quickshell si todavía no existe.
Por defecto inicia la versión de prueba (`KORE_UI_MOCK=1`) desde este repositorio. Para
probar el backend real, inicia el atajo con `KORE_UI_MOCK=0`.

## Mejoras del panel 0.1

- **Copiar** copia la respuesta completa. Si hay bloques de código o texto,
  **Copiar bloque** copia solo su contenido, sin el nombre del lenguaje ni los
  delimitadores Markdown. **Copiar todo** conserva la respuesta original completa.
  Los bloques se muestran como texto literal, incluso si contienen HTML.
- «Abre Steam» o «abre otra ventana de VS Code» muestra una confirmación local
  **Abrir** / **Cancelar**. No hace falta configurar una API para lanzar programas.
- `Editar` permite corregir cualquier mensaje propio, incluso si falló. `Reenviar`
  (Ctrl+Enter) retoma la conversación desde ahí y sustituye los mensajes posteriores.
  Cancelar conserva el original y el borrador. Editar no revierte cambios en archivos
  ni reutiliza autorizaciones.
- `Limpiar` pide confirmación antes de borrar la conversación.
- La barra a la derecha permanece visible cuando el historial no cabe en el panel.
  Arrástrala o usa la rueda para revisar mensajes. Una respuesta nueva no te saca
  de lo que estás leyendo; pulsa **↓ Al final** para volver al último mensaje.
- Los controles tienen nombres accesibles y el editor permite seleccionar texto.
- Los errores de servicio muestran `Reintentar`; el botón distingue entre recuperar el servicio y repetir el último mensaje.
- El transporte CLI informa JSON inválido, errores del servicio y salidas no exitosas de `korectl`.

## Prueba frontend

Smoke test sin modificar la sesión gráfica:

```bash
bash tests/frontend/test_quickshell_smoke.sh
```

La prueba usa `QT_QPA_PLATFORM=offscreen`, espera `Configuration Loaded` y termina el proceso después de la carga. La prueba visual manual se realiza en una sesión Hyprland con el comando del panel real; se deben comprobar copiar, limpiar con cancelación/confirmación, scroll, error y reintento.

