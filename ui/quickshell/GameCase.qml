import QtQuick
import QtQuick3D

// A game of the shelf in its plastic case, in centimeters. It stands on its base, showing the cover or, turned, the spine.
Node {
    id: box
    property Theme colors
    property var game: ({id: "", name: "", store: "", cover: "", icon: ""})
    property bool front: true
    property bool chosen: false
    readonly property string spot: "game:" + game.id
    readonly property vector3d size: Qt.vector3d(18.6, 27, 3)
    readonly property color plastic: ({"Steam": "#1b2f4a", "Epic Games": "#26262b"})[game.store] ?? "#1f6b4a"

    component Print: PrincipledMaterial { roughness: 0.4; specularAmount: 0.4 }

    // The chosen one comes out and turns to show its cover.
    Node {
        y: box.size.y / 2 + (box.chosen ? 1 : 0)
        z: box.chosen ? 34 : 0
        scale: box.chosen ? Qt.vector3d(1.35, 1.35, 1.35) : Qt.vector3d(1, 1, 1)
        eulerRotation.y: box.chosen ? -6 : box.front ? 0 : 90
        Behavior on y { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
        Behavior on z { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
        Behavior on scale { Vector3dAnimation { duration: 260; easing.type: Easing.OutCubic } }
        Behavior on eulerRotation.y { NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }

        Model {
            source: "#Cube"
            pickable: true
            scale: box.size.times(0.01)
            materials: Print { baseColor: box.plastic }
        }
        Model {
            source: "#Rectangle"
            pickable: true
            castsShadows: false
            z: box.size.z / 2 + 0.05
            scale: Qt.vector3d((box.size.x - 0.8) / 100, (box.size.y - 0.8) / 100, 1)
            materials: Print { baseColorMap: Texture { sourceItem: cover } }
        }
        Model {
            source: "#Rectangle"
            pickable: true
            castsShadows: false
            x: -box.size.x / 2 - 0.05
            eulerRotation.y: -90
            scale: Qt.vector3d((box.size.z - 0.3) / 100, (box.size.y - 0.8) / 100, 1)
            materials: Print { baseColorMap: Texture { sourceItem: spine } }
        }
    }

    // Images that the case uses as textures. As items, they also accept the CMYK covers of Steam.
    Item {
        visible: false
        Rectangle {
            id: cover
            width: 220; height: 324
            color: Qt.lighter(box.plastic, 1.35)
            Image {
                id: picture
                anchors.fill: parent
                source: box.game.cover
                asynchronous: true
                fillMode: Image.PreserveAspectCrop
                sourceSize.width: 440
                mipmap: true
            }
            Column {  // Without a cover: the icon and the name. "visible" does not repaint inside a hidden item.
                opacity: picture.status === Image.Ready ? 0 : 1
                anchors.centerIn: parent
                width: parent.width - 28
                spacing: 22
                Image {
                    visible: box.game.icon !== ""
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 130; height: 130
                    source: box.game.icon
                    asynchronous: true
                    fillMode: Image.PreserveAspectFit
                    sourceSize: Qt.size(260, 260)
                    mipmap: true
                }
                Text {
                    width: parent.width
                    text: box.game.name
                    textFormat: Text.PlainText
                    color: "white"
                    font.pixelSize: 30
                    font.bold: true
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    maximumLineCount: 4
                    elide: Text.ElideRight
                }
            }
        }
        Rectangle {
            id: spine
            width: 34; height: 324
            color: box.plastic
            Rectangle { width: parent.width; height: 26; color: box.colors.accent }
            Text {
                anchors.centerIn: parent
                anchors.verticalCenterOffset: 13
                width: 280
                rotation: 90
                text: box.game.name
                textFormat: Text.PlainText
                color: "white"
                font.pixelSize: 22
                font.bold: true
                elide: Text.ElideRight
            }
        }
    }
}
