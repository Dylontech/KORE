pragma ComponentBehavior: Bound

import qs.modules.common
import qs.modules.common.functions
import qs.modules.common.widgets
import qs.services
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Services.Notifications
import "emojis.js" as EmojiRules

Item {
    id: root

    readonly property int compactWidth: 300
    readonly property int compactHeight: 44
    readonly property int expandedWidth: 440
    readonly property int maximumHeight: 380
    readonly property int maximumBodyHeight: 180

    readonly property var popups: Notifications.popupList
    property var current: null  // Kept while the card leaves, so that it does not go blank.
    property bool expanded: false
    readonly property int position: popups.indexOf(current)
    readonly property bool present: popups.length > 0
    readonly property bool leaving: !present && y > hiddenY
    readonly property bool urgent: current?.urgency == NotificationUrgency.Critical
    readonly property real hiddenY: -compactHeight - 10

    width: expanded ? expandedWidth : compactWidth
    height: expanded ? Math.min(maximumHeight, details.implicitHeight + 24) : compactHeight
    y: present ? 4 : hiddenY

    Behavior on width { animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this) }
    Behavior on height { animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this) }
    Behavior on y { animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this) }

    // Urgent notices have no timer, and a timer that already fired no longer exists.
    function holdTimers() { popups.forEach(notif => notif.timer?.stop()) }
    function resumeTimers() { popups.forEach(notif => notif.timer?.restart()) }

    function select(step) {
        current = popups[(position + step + popups.length) % popups.length]
    }

    onPopupsChanged: {
        // `present` and `position` may still hold their previous values here.
        if (popups.length === 0) {
            expanded = false
            return
        }
        // Reading one is not interrupted by the next: that one waits its turn.
        if (!expanded || !popups.includes(current)) current = popups[popups.length - 1]
        if (expanded) Qt.callLater(() => { if (root.expanded) root.holdTimers() })  // Its timer is set after the popup flag.
    }
    onExpandedChanged: expanded ? holdTimers() : resumeTimers()
    onCurrentChanged: bodyArea.contentY = 0

    HoverHandler {
        id: hover
        enabled: root.present
        onHoveredChanged: {
            if (hovered) {
                collapse.stop()
                root.expanded = true
            } else {
                collapse.restart()
            }
        }
    }

    Timer {
        id: collapse
        interval: 300
        onTriggered: {
            root.expanded = false
            if (root.present) root.current = root.popups[root.popups.length - 1]
        }
    }

    component Emoji: Item {
        id: emoji
        required property real size
        implicitWidth: size
        implicitHeight: size

        Image {
            id: picture
            anchors.fill: parent
            source: root.current ? EmojiRules.sourceFor(root.current.appName, root.current.summary, root.urgent) : ""
            sourceSize: Qt.size(192, 192)
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            mipmap: true
        }
        Loader {
            anchors.centerIn: parent
            active: picture.status === Image.Error || picture.status === Image.Null
            sourceComponent: NotificationAppIcon {
                implicitSize: emoji.size * 0.8
                appIcon: root.current?.appIcon ?? ""
                image: root.current?.image ?? ""
                summary: root.current?.summary ?? ""
                urgency: root.current?.urgency ?? NotificationUrgency.Normal
            }
        }
    }

    component IconButton: NotificationActionButton {
        id: iconButton
        required property string symbol
        urgency: root.current?.urgency ?? ""
        contentItem: MaterialSymbol {
            horizontalAlignment: Text.AlignHCenter
            iconSize: Appearance.font.pixelSize.larger
            color: Appearance.m3colors.m3onSurface
            text: iconButton.symbol
        }
    }

    StyledRectangularShadow { target: card }

    Rectangle {
        id: card
        anchors.fill: parent
        radius: root.expanded ? Appearance.rounding.normal : height / 2
        color: Appearance.m3colors.m3surfaceContainer
        border.width: root.urgent ? 2 : 1
        border.color: root.urgent ? Appearance.colors.colError : Appearance.colors.colLayer0Border
        clip: true

        RowLayout {
            id: compact
            anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 10; rightMargin: 16 }
            height: root.compactHeight
            spacing: 8
            opacity: root.expanded ? 0 : 1
            visible: opacity > 0
            Behavior on opacity { animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this) }

            Emoji { size: 36 }
            StyledText {
                Layout.fillWidth: true
                text: root.current?.summary ?? ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
                color: Appearance.colors.colOnLayer0
            }
            StyledText {
                visible: root.popups.length > 1
                text: `+${root.popups.length - 1}`
                color: Appearance.colors.colPrimary
            }
        }

        ColumnLayout {
            id: details
            x: 12
            y: 12
            width: root.expandedWidth - 24  // Fixed, so that the text does not reflow while the card grows.
            spacing: 10
            opacity: root.expanded ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this) }

            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                Emoji {
                    size: 96
                    Layout.alignment: Qt.AlignTop
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        StyledText {
                            Layout.fillWidth: true
                            text: {
                                const time = root.current ? Qt.formatTime(new Date(root.current.time), "hh:mm") : ""
                                return [root.current?.appName, time].filter(Boolean).join(" · ")
                            }
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            color: Appearance.colors.colSubtext
                        }
                        IconButton {
                            visible: root.popups.length > 1
                            implicitHeight: 24
                            leftPadding: 4
                            rightPadding: 4
                            symbol: "chevron_left"
                            onClicked: root.select(-1)
                        }
                        StyledText {
                            visible: root.popups.length > 1
                            text: `${root.position + 1} de ${root.popups.length}`
                            font.pixelSize: Appearance.font.pixelSize.smaller
                            color: Appearance.colors.colSubtext
                        }
                        IconButton {
                            visible: root.popups.length > 1
                            implicitHeight: 24
                            leftPadding: 4
                            rightPadding: 4
                            symbol: "chevron_right"
                            onClicked: root.select(1)
                        }
                    }
                    StyledText {
                        Layout.fillWidth: true
                        text: root.current?.summary ?? ""
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        elide: Text.ElideRight
                        maximumLineCount: 2
                        font.weight: Font.DemiBold
                        color: Appearance.colors.colOnLayer0
                    }
                    StyledFlickable {
                        id: bodyArea
                        Layout.fillWidth: true
                        implicitHeight: Math.min(root.maximumBodyHeight, body.implicitHeight)
                        contentHeight: body.implicitHeight
                        clip: true

                        StyledText {
                            id: body
                            width: bodyArea.width - 8
                            wrapMode: Text.Wrap
                            textFormat: Text.RichText
                            font.pixelSize: Appearance.font.pixelSize.small
                            color: Appearance.colors.colSubtext
                            text: {
                                const text = NotificationUtils.processNotificationBody(root.current?.body ?? "", root.current?.appName ?? "")
                                return `<style>img{max-width:${width}px;}</style>${text.replace(/\n/g, "<br/>")}`
                            }
                            onLinkActivated: link => Qt.openUrlExternally(link)
                            PointingHandLinkHover {}
                        }
                    }
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: 6

                Repeater {
                    model: root.current?.actions ?? []
                    NotificationActionButton {
                        required property var modelData
                        width: Math.min(implicitWidth, details.width)
                        buttonText: modelData.text
                        colBackground: Appearance.colors.colSecondaryContainer
                        colBackgroundHover: Appearance.colors.colSecondaryContainerHover
                        urgency: root.current?.urgency ?? ""
                        onClicked: Notifications.attemptInvokeAction(root.current.notificationId, modelData.identifier)
                    }
                }
                IconButton {
                    symbol: copied.running ? "inventory" : "content_copy"
                    onClicked: {
                        Quickshell.clipboardText = root.current.body
                        copied.restart()
                    }
                    Timer { id: copied; interval: 1500 }
                }
                IconButton {
                    symbol: "close"
                    onClicked: Notifications.discardNotification(root.current.notificationId)
                }
            }
        }
    }
}
