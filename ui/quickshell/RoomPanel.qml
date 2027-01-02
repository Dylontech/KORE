import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The spots of Kore's room: a bar to move between them and a card with what each one does.
// It works the same without the 3D scene.
Item {
    id: panel
    required property Theme colors
    property string spot: "room"
    property bool open: false
    property bool working: false
    property bool closetOpen: false
    property bool simulated: false
    property var info: ({reminders: [], routines: [], modes: [], mode: "", projects: [], achievements: [], resting: false})
    property string failure: ""
    property string game: ""  // Id of the chosen game.
    property bool starting: false
    property var outfits: []  // {id, name}; empty without the 3D avatar.
    property string worn: ""

    signal went(string spot)
    signal closed()
    signal closetToggled()
    signal exited()
    signal memoriesRequested(string project)
    signal asked(string text)
    signal actionsRequested()
    signal restRequested(bool resting)
    signal gameChosen(string id)
    signal gameStarted(string id)
    signal outfitChosen(string id)

    readonly property var spots: [["room", "Habitación"], ["closet", "Clóset"], ["shelf", "Librero"],
                                  ["desk", "Escritorio"], ["bed", "Cama"]]
    readonly property var figures: [
        ["memory", "Libro", "Guarda un recuerdo"], ["reminder", "Reloj", "Crea un recordatorio o una alarma"],
        ["routine", "Engrane", "Guarda una rutina"], ["chat", "Burbuja", "Guarda un chat"],
        ["mail", "Sobre", "Conecta tu correo"], ["whatsapp", "Teléfono", "Vincula WhatsApp"]
    ]
    readonly property var games: info.games ?? []  // An older kored does not send them.
    readonly property var chosen: games.find(item => item.id === game) ?? null
    readonly property var alarms: info.reminders.filter(item => item.kind === "alarm")

    function when(due) {
        const date = new Date(due * 1000), days = Math.round((new Date(due * 1000).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000)
        const hour = Qt.formatDateTime(date, "HH:mm")
        return days === 0 ? hour : days === 1 ? "mañana " + hour : date.toLocaleDateString(Qt.locale("es_MX"), "ddd d MMM") + " " + hour
    }
    function describe(item) { return when(item.due) + " · " + (item.text || "Alarma") }
    function move(step) {
        const at = spots.findIndex(([name]) => name === spot)
        went(spots[(at + step + spots.length) % spots.length][0])
    }
    function alarmText(hour, minute) {
        return "pon una alarma a las " + (hour % 12 || 12) + ":" + String(minute).padStart(2, "0") + (hour >= 12 ? " pm" : " am")
    }

    component Note: Label {
        Layout.fillWidth: true
        color: panel.colors.muted
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
    }
    component Heading: Label { color: panel.colors.accent; font.family: panel.colors.mono; font.bold: true }

    NeonPanel {
        objectName: "roomCard"
        visible: panel.open && panel.spot !== "room"
        anchors { right: parent.right; bottom: bar.top; margins: 18 }
        width: Math.min(350, parent.width - 36)
        height: Math.min(content.implicitHeight + 28, parent.height - bar.height - 72)
        cut: 14
        color: panel.colors.dialog
        borderColor: panel.colors.accent
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: wheel => wheel.accepted = true }  // Not for the room behind.

        ScrollView {
            id: scroll
            anchors.fill: parent
            anchors.margins: 14
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                id: content
                width: scroll.availableWidth
                spacing: 8
                RowLayout {
                    Heading { Layout.fillWidth: true; font.pixelSize: 16; text: panel.spots.find(([name]) => name === panel.spot)[1] }
                    NeonButton { text: "✕"; Accessible.name: "Cerrar"; onClicked: panel.closed() }
                }
                Note { visible: panel.failure !== ""; text: panel.failure; color: panel.colors.danger }

                ColumnLayout {
                    visible: panel.spot === "closet"
                    Heading { text: "Ropa" }
                    Note {
                        text: panel.outfits.length ? "Elige un atuendo de esta lista o del clóset abierto."
                                                   : "La ropa necesita el avatar 3D y un modelo que la incluya."
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: panel.outfits
                            NeonButton {
                                required property var modelData
                                width: Math.min(implicitWidth, content.width)
                                highlighted: modelData.id === panel.worn
                                text: (highlighted ? "✓ " : "") + modelData.name
                                Accessible.name: (highlighted ? "Atuendo puesto: " : "Poner el atuendo ") + modelData.name
                                onClicked: panel.outfitChosen(modelData.id)
                            }
                        }
                    }
                    RowLayout {
                        NeonButton { text: panel.closetOpen ? "Cerrar clóset" : "Abrir clóset"; onClicked: panel.closetToggled() }
                        NeonButton { text: "Salir al panel"; onClicked: panel.exited() }
                    }
                }
                ColumnLayout {
                    visible: panel.spot === "shelf"
                    Heading { text: "Juegos" }
                    Note { visible: !panel.chosen && panel.games.length > 0; text: "Elige uno del estante o de esta lista." }
                    Note { visible: !panel.games.length; text: "No encontré juegos instalados de Steam, de Epic Games ni del sistema." }
                    Note {
                        visible: !!panel.chosen
                        text: panel.chosen ? panel.chosen.name + " · " + panel.chosen.store : ""
                        color: panel.colors.text
                        font.bold: true
                    }
                    NeonButton {
                        objectName: "playButton"
                        visible: !!panel.chosen
                        enabled: !panel.starting
                        highlighted: true
                        text: panel.starting ? "Abriendo…" : "▶ Jugar"
                        Accessible.name: "Jugar " + (panel.chosen?.name ?? "")
                        onClicked: panel.gameStarted(panel.game)
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: panel.games
                            NeonButton {
                                required property var modelData
                                width: Math.min(implicitWidth, content.width)
                                highlighted: modelData.id === panel.game
                                enabled: !panel.starting
                                text: modelData.name
                                onClicked: panel.gameChosen(modelData.id)
                            }
                        }
                    }
                    Heading { Layout.topMargin: 6; text: "Recuerdos" }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: panel.info.projects
                            NeonButton {
                                required property string modelData
                                width: Math.min(implicitWidth, content.width)
                                enabled: !panel.working
                                text: modelData
                                Accessible.name: "Recuerdos del proyecto " + modelData
                                onClicked: panel.memoriesRequested(modelData)
                            }
                        }
                        NeonButton { text: "Todos los recuerdos"; enabled: !panel.working; onClicked: panel.memoriesRequested("") }
                    }
                    Heading { Layout.topMargin: 6; text: "Figuras " + panel.info.achievements.length + " de " + panel.figures.length }
                    Repeater {
                        model: panel.figures
                        Note {
                            required property var modelData
                            readonly property bool own: panel.info.achievements.includes(modelData[0])
                            text: (own ? "★ " : "☆ ") + modelData[1] + (own ? "" : ": " + modelData[2].toLowerCase().replace("whatsapp", "WhatsApp"))
                            color: own ? panel.colors.text : panel.colors.muted
                        }
                    }
                }
                ColumnLayout {
                    visible: panel.spot === "desk"
                    Heading { text: "Pendientes" }
                    Repeater {
                        model: panel.info.reminders.slice(0, 5)
                        Note { required property var modelData; text: panel.describe(modelData); color: panel.colors.text }
                    }
                    Note { visible: !panel.info.reminders.length; text: "No tienes recordatorios ni alarmas." }
                    Heading { Layout.topMargin: 6; text: "Modos" }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: panel.info.modes || []
                            NeonButton {
                                required property string modelData
                                readonly property bool on: modelData === panel.info.mode
                                width: Math.min(implicitWidth, content.width)
                                enabled: !panel.working
                                highlighted: on
                                text: (on ? "■ " : "▶ ") + modelData
                                Accessible.name: (on ? "Salir del modo " : "Activar el modo ") + modelData
                                onClicked: panel.asked((on ? "sal del modo " : "activa el modo ") + modelData)
                            }
                        }
                    }
                    Note { visible: !panel.info.modes?.length; text: "Crea uno en + → Modos." }
                    Heading { Layout.topMargin: 6; text: "Rutinas" }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: panel.info.routines
                            NeonButton {
                                required property string modelData
                                width: Math.min(implicitWidth, content.width)
                                enabled: !panel.working
                                text: "▶ " + modelData
                                Accessible.name: "Ejecutar la rutina " + modelData
                                onClicked: panel.asked("ejecuta rutina " + modelData)
                            }
                        }
                    }
                    Note { visible: !panel.info.routines.length; text: "Guarda una con «guarda rutina trabajo: abre la terminal»." }
                    NeonButton { visible: !panel.simulated; enabled: !panel.working; text: "Más acciones"; onClicked: panel.actionsRequested() }
                }
                ColumnLayout {
                    visible: panel.spot === "bed"
                    Heading { text: "Descanso" }
                    Note { text: panel.info.resting ? "Kore descansa: micrófono apagado y sin sugerencias. Tus alarmas y recordatorios suenan igual."
                                                    : "Apaga el micrófono y las sugerencias hasta 8 horas. Tus alarmas y recordatorios suenan igual." }
                    NeonButton {
                        objectName: "restButton"
                        text: panel.info.resting ? "Despertar" : "Descansar"
                        onClicked: panel.restRequested(!panel.info.resting)
                    }
                    Heading { Layout.topMargin: 6; text: "Alarmas" }
                    Repeater {
                        model: panel.alarms.slice(0, 5)
                        Note { required property var modelData; text: panel.describe(modelData); color: panel.colors.text }
                    }
                    Note { visible: !panel.alarms.length; text: "No hay alarmas." }
                    RowLayout {
                        SpinBox {
                            id: hour
                            objectName: "alarmHour"
                            Layout.preferredWidth: 84
                            to: 23; value: 7; wrap: true; editable: true
                            textFromValue: value => String(value).padStart(2, "0")
                            Accessible.name: "Hora, de 0 a 23"
                        }
                        Label { text: ":"; color: panel.colors.text }
                        SpinBox {
                            id: minute
                            Layout.preferredWidth: 84
                            to: 59; stepSize: 5; wrap: true; editable: true
                            textFromValue: value => String(value).padStart(2, "0")
                            Accessible.name: "Minutos"
                        }
                        NeonButton {
                            objectName: "alarmButton"
                            enabled: !panel.working
                            text: "Crear alarma"
                            onClicked: panel.asked(panel.alarmText(hour.value, minute.value))
                        }
                    }
                }
            }
        }
    }

    NeonPanel {
        id: bar
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 18 }
        width: buttons.implicitWidth + 20
        height: buttons.implicitHeight + 16
        color: panel.colors.dialog
        borderColor: panel.colors.border
        Row {
            id: buttons
            anchors.centerIn: parent
            spacing: 6
            Repeater {
                model: panel.spots
                NeonButton {
                    required property var modelData
                    focusPolicy: Qt.TabFocus  // A click keeps the cursor in the message.
                    highlighted: panel.spot === modelData[0]
                    text: modelData[1]
                    onClicked: panel.went(modelData[0])
                }
            }
        }
    }
}
