import QtQuick
import QtQuick3D

// Kore's room, in centimeters, made of Qt's basic shapes. tools/room_textures.py draws its textures. The camera of each spot looks at one wall;
// the wall behind the general view does not exist.
Node {
    id: room
    required property Theme colors
    property bool white: false
    property bool night: false
    property bool resting: false
    property real daylight: 1
    property bool closetOpen: false
    property var unlocked: []  // Figures of the shelf.
    property var games: []  // {id, name, store, cover, icon} of each installed game.
    property string game: ""  // The chosen one.
    property var lines: []  // What the monitor shows.
    property string clock: ""
    property var outfits: []  // {id, name} of the clothes that hang in the closet.
    property string worn: ""  // Its hanger is empty.
    // Top and bottom of each outfit on its hanger.
    readonly property var fabrics: ({
        uniforme: ["#2f3437", "#1fa565"], chocolate: ["#6b3f2c", "#5f7896"], lolipop: ["#d9566a", "#a9c3dd"],
        marely: ["#f3f4f1", "#5b7391"], cupcake: ["#f0b3c2", "#6d88a8"], metal: ["#5a4a78", "#24212b"]
    })

    readonly property color wall: white ? "#eceeea" : "#b9dcc4"
    readonly property color trim: "#fbfbf7"
    readonly property color wood: "#d9b48a"
    readonly property color darkWood: "#a97f58"
    readonly property color led: colors.accent

    // Two boards of the shelf: as many covers as fit and the others by their spine.
    readonly property string gameList: JSON.stringify(games)  // Equal lists must not build the cases again.
    readonly property var cases: arrange(JSON.parse(gameList))
    function arrange(list) {
        const cover = 20.6, spine = 3.4, board = 125, boards = [170, 129]
        const place = covers => {
            const placed = []
            let row = 0, x = 0
            for (let i = 0; i < list.length; i++) {
                const width = i < covers ? cover : spine
                if (x + width > board) { row++; x = 0 }
                if (row === boards.length) break
                placed.push({game: list[i], front: i < covers, x: x + width / 2 - board / 2, y: boards[row]})
                x += width
            }
            return placed
        }
        let covers = list.length
        while (covers && place(covers).length < list.length) covers--
        return place(covers)  // The card has the ones that do not fit even like this.
    }

    // The parent looks for "spot" from the object that was clicked.
    component Spot: Node { property string spot: "" }
    component Picture: Texture {
        property string name
        source: Qt.resolvedUrl("room/" + name)
        generateMipmaps: true
        mipFilter: Texture.Linear
    }
    component Finish: Node {
        id: look
        property string name
        property real tile
        property real depth: 1
        readonly property Texture color: Picture { name: look.name + "_color.jpg" }
        readonly property Texture normal: Picture { name: look.name + "_normal.png" }
        readonly property Texture detail: Picture { name: look.name + "_detail.jpg" }
    }
    component Glow: PrincipledMaterial { lighting: PrincipledMaterial.NoLighting }
    component Box: Model {
        id: box
        property vector3d size: Qt.vector3d(10, 10, 10)
        property color tint: room.trim
        property var finish: null
        property bool curved: false
        source: "#Cube"
        pickable: true
        scale: size.times(0.01)
        materials: SurfaceMaterial { tint: box.tint; finish: box.finish; extent: box.size; curved: box.curved }
    }
    component Round: Box { source: "#Cylinder"; curved: true }
    component Ball: Box { source: "#Sphere"; curved: true }

    Finish { id: wooden; name: "wood"; tile: 90; depth: 2 }
    Finish { id: boards; name: "floor"; tile: 160 }
    Finish { id: plaster; name: "wall"; tile: 130 }
    Finish { id: woven; name: "cloth"; tile: 26 }
    Finish { id: wool; name: "cloth"; tile: 90; depth: 1.4 }

    // Shell
    Box { castsShadows: false; pickable: false; position: Qt.vector3d(0, -5, 145); size: Qt.vector3d(540, 10, 750); tint: "#e0bd92"; finish: boards }
    Box { castsShadows: false; pickable: false; position: Qt.vector3d(0, 130, -225); size: Qt.vector3d(540, 260, 10); tint: room.wall; finish: plaster }
    Box { castsShadows: false; pickable: false; position: Qt.vector3d(-265, 130, 145); size: Qt.vector3d(10, 260, 750); tint: room.wall; finish: plaster }
    Box { castsShadows: false; pickable: false; position: Qt.vector3d(265, 130, 145); size: Qt.vector3d(10, 260, 750); tint: room.wall; finish: plaster }
    Model {  // No light reaches the ceiling from above.
        source: "#Cube"
        castsShadows: false
        position: Qt.vector3d(0, 265, 145)
        scale: Qt.vector3d(5.4, 0.1, 7.5)
        materials: Glow { baseColor: Qt.darker("#e4ebe5", 1 / room.daylight) }
    }
    Box { castsShadows: false; pickable: false; position: Qt.vector3d(0, 5, -219); size: Qt.vector3d(520, 10, 2) }
    Box { castsShadows: false; pickable: false; position: Qt.vector3d(-259, 5, 145); size: Qt.vector3d(2, 10, 730) }
    Box { castsShadows: false; pickable: false; position: Qt.vector3d(259, 5, 145); size: Qt.vector3d(2, 10, 730) }
    // Lights on the ceiling: a strip behind a border.
    Repeater3D {
        model: [[0, -196, 460, 3], [-228, 145, 3, 680], [228, 145, 3, 680]]
        Node {
            Box {
                castsShadows: false
                pickable: false
                position: Qt.vector3d(modelData[0], 253, modelData[1])
                size: Qt.vector3d(modelData[2] + 9, 5, modelData[3] + 9)
            }
            Model {
                source: "#Cube"
                castsShadows: false
                position: Qt.vector3d(modelData[0], 249.5, modelData[1])
                scale: Qt.vector3d(modelData[2] / 100, 0.02, modelData[3] / 100)
                materials: Glow { baseColor: room.resting ? Qt.darker(room.led, 2.2) : Qt.lighter(room.led, 1.25) }
            }
        }
    }
    // Their light on the walls: center, turn and width.
    Repeater3D {
        model: [[0, -219.5, 0, 520], [-259.5, 145, 90, 730], [259.5, 145, -90, 730]]
        Model {
            source: "#Rectangle"
            castsShadows: false
            position: Qt.vector3d(modelData[0], 215, modelData[1])
            eulerRotation.y: modelData[2]
            scale: Qt.vector3d(modelData[3] / 100, 0.9, 1)
            opacity: room.night || room.resting ? 0.75 : 0.4
            materials: Glow { alphaMode: PrincipledMaterial.Blend; baseColorMap: Texture { sourceItem: shine; tilingModeVertical: Texture.ClampToEdge } }
        }
    }
    Round { castsShadows: false; pickable: false; position: Qt.vector3d(-10, 0.6, 30); size: Qt.vector3d(210, 1, 210); tint: "#f4efe4"; finish: wool }
    Round { castsShadows: false; pickable: false; position: Qt.vector3d(-10, 0.9, 30); size: Qt.vector3d(180, 1, 180); tint: room.white ? "#b9dcc4" : "#8fc3a2"; finish: wool }

    // Closet and door, on the left wall
    Spot {
        spot: "closet"
        position: Qt.vector3d(-230, 0, -90)
        Box { castsShadows: false; position: Qt.vector3d(-28, 118, 0); size: Qt.vector3d(4, 236, 230) }
        Box { castsShadows: false; position: Qt.vector3d(0, 238, 0); size: Qt.vector3d(62, 6, 236) }
        Box { castsShadows: false; position: Qt.vector3d(0, 5, 0); size: Qt.vector3d(62, 10, 236) }
        Repeater3D { model: [-115, 0, 115]; Box { castsShadows: false; position: Qt.vector3d(0, 120, modelData); size: Qt.vector3d(60, 230, 4) } }
        Repeater3D {
            model: 2
            Node {
                z: index * 115 - 57.5
                Round { castsShadows: false; position: Qt.vector3d(2, 200, 0); eulerRotation.x: 90; size: Qt.vector3d(3, 111, 3); tint: "#8b9692" }
                Box { castsShadows: false; position: Qt.vector3d(0, 215, 0); size: Qt.vector3d(54, 3, 111) }
                Box { castsShadows: false; position: Qt.vector3d(0, 46, 0); size: Qt.vector3d(54, 3, 111) }
                Repeater3D {  // The outfits, behind the door that opens
                    model: index === 1 ? room.outfits : []
                    Node {
                        id: garment
                        readonly property string spot: "outfit:" + modelData.id
                        readonly property bool own: room.worn !== modelData.id
                        readonly property var tints: room.fabrics[modelData.id] ?? ["#8f7cc9", "#34495e"]
                        position: Qt.vector3d(2, 0, (index - (room.outfits.length - 1) / 2) * Math.min(19, 100 / room.outfits.length))
                        eulerRotation.y: 38
                        Round { castsShadows: false; y: 194; size: Qt.vector3d(1, 12, 1); tint: "#8b9692" }
                        Box { castsShadows: false; y: 187; size: Qt.vector3d(36, 1.5, 2); tint: room.wood }
                        Box { visible: garment.own; castsShadows: false; y: 183; size: Qt.vector3d(40, 9, 6); tint: garment.tints[0]; finish: woven }
                        Box { visible: garment.own; castsShadows: false; y: 160; size: Qt.vector3d(33, 42, 7); tint: garment.tints[0]; finish: woven }
                        Box { visible: garment.own; castsShadows: false; y: 122; size: Qt.vector3d(35, 36, 7); tint: garment.tints[1]; finish: woven }
                    }
                }
                Repeater3D {  // Clothes on their hangers
                    model: index === 0 ? ["#2f3437", "#f3f4f1", "#1fa565", "#2f3437", "#8f7cc9"] : room.outfits.length ? [] : ["#c9d9e8", "#efb7c4", "#34495e", "#f3f4f1"]
                    Node {
                        position: Qt.vector3d(2, 0, -40 + index * 19)
                        eulerRotation.y: 38
                        Round { castsShadows: false; y: 194; size: Qt.vector3d(1, 12, 1); tint: "#8b9692" }
                        Box { castsShadows: false; y: 183; size: Qt.vector3d(40, 9, 6); tint: modelData; finish: woven }
                        Box { castsShadows: false; y: 146 - index % 2 * 8; size: Qt.vector3d(33, 70 + index % 2 * 16, 7); tint: modelData; finish: woven }
                    }
                }
                Repeater3D {  // Shoe boxes
                    model: 3
                    Box { castsShadows: false; position: Qt.vector3d(4, 57, -34 + index * 34); size: Qt.vector3d(36, 18, 28); tint: ["#8fc3a2", "#e9d8b8", "#b8a6df"][index] }
                }
                Repeater3D { model: 2; Box { castsShadows: false; position: Qt.vector3d(3, 21 + index * 17, 0); size: Qt.vector3d(58, 15, 106); tint: "#eee6d8" } }
            }
        }
        Repeater3D {  // Sliding doors
            model: 2
            Node {
                position: Qt.vector3d(33 + index * 4, 122, index * 115 - 57.5 + (room.closetOpen && index === 1 ? -108 : 0))
                Behavior on z { NumberAnimation { duration: 700; easing.type: Easing.InOutCubic } }
                Box { castsShadows: false; size: Qt.vector3d(3, 226, 116); tint: room.wood; finish: wooden }
                Box { castsShadows: false; x: 1.8; size: Qt.vector3d(1, 206, 96); tint: "#e6c8a3"; finish: wooden }
                Box { castsShadows: false; position: Qt.vector3d(3, 0, index ? -48 : 48); size: Qt.vector3d(2, 34, 3); tint: "#5d6b66" }
            }
        }
    }
    Spot {
        spot: "door"
        position: Qt.vector3d(-258, 0, 105)
        Box { y: 106; size: Qt.vector3d(6, 212, 104) }
        Box { position: Qt.vector3d(3, 102, 0); size: Qt.vector3d(5, 204, 90); tint: room.wood; finish: wooden }
        Repeater3D { model: [58, 150]; Box { position: Qt.vector3d(6, modelData, 0); size: Qt.vector3d(1, 74, 66); tint: "#e6c8a3"; finish: wooden } }
        Ball { position: Qt.vector3d(10, 100, -36); size: Qt.vector3d(7, 7, 7); tint: "#5d6b66" }
    }

    // Shelf with the games, the figures and the memories
    Spot {
        spot: "shelf"
        position: Qt.vector3d(-125, 0, -203)
        Box { position: Qt.vector3d(0, 105, -14); size: Qt.vector3d(130, 210, 3); tint: room.darkWood; finish: wooden }
        Repeater3D { model: [-65, 65]; Box { position: Qt.vector3d(modelData, 105, 0); size: Qt.vector3d(4, 210, 32); tint: room.wood; finish: wooden } }
        Repeater3D { model: 6; Box { position: Qt.vector3d(0, 4 + index * 41, 0); size: Qt.vector3d(130, 4, 32); tint: room.wood; finish: wooden } }
        Repeater3D {  // Books
            model: 36
            Box {
                readonly property int row: Math.floor(index / 18)
                readonly property real tall: 24 + (index * 7) % 9
                visible: index % 18 < 15 || row === 0
                position: Qt.vector3d(-57 + (index % 18) * 6.6, [6, 47][row] + tall / 2, 2)
                eulerRotation.z: index % 18 === 14 && row ? -9 : 0
                size: Qt.vector3d(5.6, tall, 21)
                finish: woven
                tint: ["#2e8b62", "#e8d9b5", "#7d6bbd", "#31453f", "#d98c7a", "#9fc7b0", "#c7a15a"][(index * 5 + row) % 7]
            }
        }
        Repeater3D {
            model: room.cases
            GameCase {
                colors: room.colors
                game: modelData.game
                front: modelData.front
                chosen: room.game === modelData.game.id
                position: Qt.vector3d(modelData.x, modelData.y, 3)
            }
        }
        Repeater3D {  // Figures, as grey shapes until they are unlocked
            model: ["memory", "reminder", "routine", "chat", "mail", "whatsapp"]
            Node {
                id: figure
                readonly property bool own: room.unlocked.includes(modelData)
                position: Qt.vector3d(-52 + index * 20.8, 88, 3)
                scale: Qt.vector3d(0.9, 0.9, 0.9)
                function paint(color) { return own ? color : "#6f665c" }
                Round { y: 2; size: Qt.vector3d(20, 4, 20); tint: figure.paint("#f7f4ea") }
                Loader3D { y: 5; sourceComponent: [book, bell, gear, bubble, letter, phone][index]; onLoaded: item.owner = figure }
            }
        }
    }
    Component {
        id: book
        Node {
            property var owner
            Box { position: Qt.vector3d(0, 11, 0); eulerRotation.z: 12; size: Qt.vector3d(15, 20, 5); tint: owner?.paint("#2bd091") ?? "grey" }
            Box { position: Qt.vector3d(0.7, 11, 0); eulerRotation.z: 12; size: Qt.vector3d(14.4, 18, 5.6); tint: owner?.paint("#fffdf4") ?? "grey" }
            Box { position: Qt.vector3d(0, 11, 2.7); eulerRotation.z: 12; size: Qt.vector3d(15, 20, 1); tint: owner?.paint("#2bd091") ?? "grey" }
        }
    }
    Component {
        id: bell
        Node {
            property var owner
            Round { y: 11; eulerRotation.x: 90; size: Qt.vector3d(18, 6, 18); tint: owner?.paint("#ff8f6b") ?? "grey" }
            Round { position: Qt.vector3d(0, 11, 1); eulerRotation.x: 90; size: Qt.vector3d(14, 6, 14); tint: owner?.paint("#fffdf4") ?? "grey" }
            Box { position: Qt.vector3d(0, 13.5, 4.3); size: Qt.vector3d(1.2, 6, 0.6); tint: owner?.paint("#31453f") ?? "grey" }
            Box { position: Qt.vector3d(2, 11, 4.3); size: Qt.vector3d(5, 1.2, 0.6); tint: owner?.paint("#31453f") ?? "grey" }
            Ball { position: Qt.vector3d(-6, 20, 0); size: Qt.vector3d(7, 6, 6); tint: owner?.paint("#ffc857") ?? "grey" }
            Ball { position: Qt.vector3d(6, 20, 0); size: Qt.vector3d(7, 6, 6); tint: owner?.paint("#ffc857") ?? "grey" }
        }
    }
    Component {
        id: gear
        Node {
            id: gearNode
            property var owner
            Repeater3D { model: 4; Box { y: 11; eulerRotation.z: index * 45; size: Qt.vector3d(21, 5, 5); tint: gearNode.owner?.paint("#8f7cc9") ?? "grey" } }
            Round { y: 11; eulerRotation.x: 90; size: Qt.vector3d(16, 6, 16); tint: owner?.paint("#8f7cc9") ?? "grey" }
            Round { y: 11; eulerRotation.x: 90; size: Qt.vector3d(7, 7, 7); tint: owner?.paint("#31453f") ?? "grey" }
        }
    }
    Component {
        id: bubble
        Node {
            property var owner
            Ball { y: 13; size: Qt.vector3d(22, 16, 9); tint: owner?.paint("#63b7e6") ?? "grey" }
            Box { position: Qt.vector3d(-5, 5, 0); eulerRotation.z: 35; size: Qt.vector3d(5, 7, 3); tint: owner?.paint("#63b7e6") ?? "grey" }
            Repeater3D { model: 3; Ball { position: Qt.vector3d(-5 + index * 5, 13, 4); size: Qt.vector3d(3, 3, 3); tint: "#fffdf4" } }
        }
    }
    Component {
        id: letter
        Node {
            property var owner
            Box { y: 10; size: Qt.vector3d(22, 15, 3); tint: owner?.paint("#fffdf4") ?? "grey" }
            Box { position: Qt.vector3d(-5, 12.5, 1.8); eulerRotation.z: -32; size: Qt.vector3d(12.5, 1.2, 0.8); tint: owner?.paint("#e0605e") ?? "grey" }
            Box { position: Qt.vector3d(5, 12.5, 1.8); eulerRotation.z: 32; size: Qt.vector3d(12.5, 1.2, 0.8); tint: owner?.paint("#e0605e") ?? "grey" }
        }
    }
    Component {
        id: phone
        Node {
            property var owner
            Box { y: 12; size: Qt.vector3d(12, 22, 2.4); tint: owner?.paint("#31453f") ?? "grey" }
            Box { position: Qt.vector3d(0, 12, 1.1); size: Qt.vector3d(10, 17, 0.6); tint: owner?.paint("#4fd67c") ?? "grey" }
        }
    }

    // Window and desk
    Spot {
        spot: "desk"
        position: Qt.vector3d(90, 0, -190)
        Model {
            position: Qt.vector3d(0, 165, -28.6)
            scale: Qt.vector3d(1.5, 1.05, 1)
            source: "#Rectangle"
            castsShadows: false
            pickable: true
            materials: Glow { baseColorMap: Texture { sourceItem: sky } }
        }
        Box { castsShadows: false; position: Qt.vector3d(0, 219, -28); size: Qt.vector3d(162, 6, 5) }
        Box { castsShadows: false; position: Qt.vector3d(0, 111, -26); size: Qt.vector3d(166, 5, 11) }
        Repeater3D { model: [-78, 0, 78]; Box { castsShadows: false; position: Qt.vector3d(modelData, 165, -28); size: Qt.vector3d(5, 106, 4) } }
        Round { position: Qt.vector3d(0, 228, -20); eulerRotation.z: 90; size: Qt.vector3d(3, 230, 3); tint: room.darkWood; finish: wooden }
        Repeater3D {  // Curtains
            model: 10
            Round {
                position: Qt.vector3d((index < 5 ? -108 : 72) + index % 5 * 9, 160, -20)
                size: Qt.vector3d(11, 134, 8)
                tint: room.white ? "#a9d3b8" : "#f6f3ea"
                finish: woven
            }
        }
        Box { y: 74; size: Qt.vector3d(170, 5, 62); tint: room.wood; finish: wooden }
        Repeater3D { model: [[-80, -26], [-80, 26], [80, -26]]; Box { position: Qt.vector3d(modelData[0], 36, modelData[1]); size: Qt.vector3d(5, 72, 5) } }
        Box { position: Qt.vector3d(62, 38, 0); size: Qt.vector3d(42, 66, 54) }
        Repeater3D { model: 3; Box { position: Qt.vector3d(62, 18 + index * 21, 28); size: Qt.vector3d(38, 18, 2); tint: "#eee6d8" } }
        // Monitor
        Box { position: Qt.vector3d(8, 78, -12); size: Qt.vector3d(26, 2, 18); tint: "#31453f" }
        Box { position: Qt.vector3d(8, 86, -15); size: Qt.vector3d(5, 16, 3); tint: "#31453f" }
        Box { position: Qt.vector3d(8, 111, -13); size: Qt.vector3d(76, 45, 3); tint: "#202b28" }
        Model {
            position: Qt.vector3d(8, 111, -11.3)
            scale: Qt.vector3d(0.72, 0.41, 1)
            source: "#Rectangle"
            pickable: true
            castsShadows: false
            materials: Glow { baseColorMap: Texture { sourceItem: screen } }
        }
        Box { position: Qt.vector3d(4, 77.4, 14); size: Qt.vector3d(44, 2, 14); tint: "#f3f4f1" }
        Box { position: Qt.vector3d(4, 78.5, 14); size: Qt.vector3d(41, 0.8, 11); tint: "#a9d3b8" }
        Ball { position: Qt.vector3d(36, 78, 14); size: Qt.vector3d(7, 4, 10); tint: "#f3f4f1" }
        Round { position: Qt.vector3d(-62, 82, 6); size: Qt.vector3d(8, 10, 8); tint: "#efb7c4" }
        Round { position: Qt.vector3d(64, 82, -8); size: Qt.vector3d(15, 13, 15); tint: "#f3f4f1" }
        Repeater3D {
            model: 6
            Ball {
                position: Qt.vector3d(64 + Math.cos(index * 1.05) * 7, 97 + index % 2 * 7, -8 + Math.sin(index * 1.05) * 7)
                eulerRotation: Qt.vector3d(Math.sin(index * 1.05) * 28, 0, -Math.cos(index * 1.05) * 28)
                size: Qt.vector3d(8, 24, 5)
                tint: index % 2 ? "#3fa06f" : "#2e8b62"
            }
        }
        // Chair
        Node {
            position: Qt.vector3d(14, 0, 62)
            eulerRotation.y: 24
            Round { y: 24; size: Qt.vector3d(5, 40, 5); tint: "#5d6b66" }
            Repeater3D { model: 5; Box { eulerRotation.y: index * 72; y: 5; size: Qt.vector3d(4, 4, 46); tint: "#5d6b66" } }
            Round { y: 46; size: Qt.vector3d(48, 8, 46); tint: "#f3f4f1"; finish: woven }
            Box { position: Qt.vector3d(0, 78, 21); size: Qt.vector3d(42, 46, 6); tint: "#f3f4f1" }
            Box { position: Qt.vector3d(0, 78, 24.5); size: Qt.vector3d(30, 34, 1); tint: "#2bd091"; finish: woven }
        }
    }

    // Bed and bedside table, against the right wall
    Spot {
        spot: "bed"
        position: Qt.vector3d(158, 0, 80)
        Box { position: Qt.vector3d(98, 58, 0); size: Qt.vector3d(7, 100, 134); tint: room.wood; finish: wooden }
        Repeater3D { model: 3; Box { position: Qt.vector3d(93, 76, -41 + index * 41); size: Qt.vector3d(5, 46, 38); tint: "#e9e2f5"; finish: woven } }
        Box { position: Qt.vector3d(0, 18, 0); size: Qt.vector3d(196, 20, 128); tint: room.wood; finish: wooden }
        Box { position: Qt.vector3d(-2, 37, 0); size: Qt.vector3d(188, 20, 122); finish: woven }
        Box { position: Qt.vector3d(-24, 43, 0); size: Qt.vector3d(148, 14, 127); tint: "#8fc3a2"; finish: woven }
        Box { position: Qt.vector3d(38, 46, 0); size: Qt.vector3d(28, 11, 128); tint: "#f6f3ea"; finish: woven }
        Repeater3D { model: [-30, 30]; Ball { position: Qt.vector3d(72, 54, modelData); eulerRotation.z: 22; size: Qt.vector3d(36, 19, 54); tint: "#fffdf7"; finish: woven } }
        Ball { position: Qt.vector3d(50, 57, 4); size: Qt.vector3d(18, 26, 30); tint: "#b8a6df"; finish: woven }
    }
    Spot {
        spot: "bed"
        position: Qt.vector3d(234, 0, -18)
        Box { y: 27; size: Qt.vector3d(44, 46, 46) }
        Box { y: 52; size: Qt.vector3d(48, 4, 50); tint: room.wood; finish: wooden }
        Repeater3D {
            model: 2
            Node {
                position: Qt.vector3d(-23, 17 + index * 21, 0)
                Box { size: Qt.vector3d(2, 18, 40); tint: "#eee6d8" }
                Ball { x: -2; size: Qt.vector3d(4, 4, 4); tint: "#5d6b66" }
            }
        }
        Spot {
            spot: "clock"
            position: Qt.vector3d(-12, 62, 11)
            Box { size: Qt.vector3d(10, 14, 24); tint: "#31453f" }
            Model {
                x: -5.2
                eulerRotation.y: -90
                scale: Qt.vector3d(0.21, 0.11, 1)
                source: "#Rectangle"
                pickable: true
                castsShadows: false
                materials: Glow { baseColorMap: Texture { sourceItem: face } }
            }
        }
        Spot {
            spot: "lamp"
            position: Qt.vector3d(4, 54, -11)
            Round { y: 1; size: Qt.vector3d(15, 3, 15); tint: "#5d6b66" }
            Round { y: 13; size: Qt.vector3d(3, 24, 3); tint: "#5d6b66" }
            Model {
                y: 32
                source: "#Cylinder"
                pickable: true
                castsShadows: false
                scale: Qt.vector3d(0.25, 0.2, 0.25)
                materials: Glow { baseColor: room.resting ? "#ffd596" : room.night ? "#fff0cf" : "#f4ead6" }
            }
        }
    }
    PointLight {
        position: Qt.vector3d(205, 105, -30)
        visible: room.resting || room.night
        color: "#ffc477"
        scope: room  // It would also color parts of Kore's clothes.
        brightness: room.resting ? 2.2 : 0.9
        constantFade: 1
        linearFade: 0.6
        quadraticFade: 0.8
    }
    // Pictures over the bed
    Repeater3D {
        model: ["#8fc3a2", "#efb7c4", "#8f7cc9"]
        Node {
            position: Qt.vector3d(258, 165 + index % 2 * 14, 36 + index * 44)
            Box { castsShadows: false; size: Qt.vector3d(3, 40, 32); tint: room.wood; finish: wooden }
            Box { castsShadows: false; x: -1.4; size: Qt.vector3d(1.4, 34, 26); tint: "#fffdf7" }
            Ball { castsShadows: false; position: Qt.vector3d(-2, -2, 0); size: Qt.vector3d(1, 17, 17); tint: modelData }
        }
    }

    // Images that the scene uses as textures
    Item {
        visible: false
        Rectangle {
            id: shine
            width: 8; height: 128
            gradient: Gradient {
                GradientStop { position: 0; color: Qt.alpha(room.led, 0.85) }
                GradientStop { position: 0.35; color: Qt.alpha(room.led, 0.25) }
                GradientStop { position: 1; color: "transparent" }
            }
        }
        Rectangle {
            id: sky
            width: 300; height: 210
            gradient: Gradient {
                GradientStop { position: 0; color: room.night ? "#0d1633" : "#6db9ee" }
                GradientStop { position: 0.75; color: room.night ? "#35406e" : "#d6f0fb" }
                GradientStop { position: 1; color: room.night ? "#4a4a78" : "#f7f3dc" }
            }
            Rectangle { x: 215; y: 25; width: 34; height: 34; radius: 17; color: room.night ? "#f6f1d5" : "#fff3b0" }
            Rectangle { visible: room.night; x: 206; y: 20; width: 32; height: 32; radius: 16; color: "#141e3d" }
            Repeater {
                model: 24
                Rectangle {
                    required property int index
                    visible: room.night
                    x: index * 97 % 300; y: index * 53 % 120
                    width: 1 + index % 3; height: width; radius: 2
                }
            }
            Repeater {
                model: room.night ? [] : [[30, 40, 70], [60, 30, 50], [120, 70, 80], [150, 62, 46]]
                Rectangle { required property var modelData; x: modelData[0]; y: modelData[1]; width: modelData[2]; height: 22; radius: 11; opacity: 0.85 }
            }
            Repeater {  // City
                model: 13
                Rectangle {
                    id: building
                    required property int index
                    x: index * 24 - 4; width: 25
                    height: 34 + index * 37 % 46
                    y: 210 - height
                    color: room.night ? "#10182f" : index % 2 ? "#8fb3a4" : "#a7c6b7"
                    Repeater {
                        model: 6
                        Rectangle {
                            required property int index
                            x: 5 + index % 2 * 9; y: 7 + Math.floor(index / 2) * 11
                            width: 5; height: 6
                            color: !room.night ? "#cfe2d8" : (index + building.index) % 3 ? "#ffdc8a" : "#26304f"
                        }
                    }
                }
            }
        }
        Rectangle {
            id: screen
            width: 432; height: 246
            color: "#081512"
            Column {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8
                Row {
                    spacing: 200
                    Text { text: "KORE"; color: room.colors.accent; font.family: room.colors.mono; font.pixelSize: 26; font.bold: true; font.letterSpacing: 4 }
                    Text { text: room.clock; color: room.colors.text; font.family: room.colors.mono; font.pixelSize: 26 }
                }
                Rectangle { width: 400; height: 2; color: room.colors.accent }
                Repeater {
                    model: room.lines.length ? room.lines.slice(0, 5) : ["Sin pendientes"]
                    Text { required property string modelData; width: 400; text: modelData; textFormat: Text.PlainText; elide: Text.ElideRight; color: room.colors.text; font.pixelSize: 21 }
                }
            }
        }
        Rectangle {
            id: face
            width: 210; height: 110
            color: "#0a1512"
            Text { anchors.centerIn: parent; text: room.clock; color: room.colors.accent; font.family: room.colors.mono; font.pixelSize: 60; font.bold: true }
        }
    }
}
