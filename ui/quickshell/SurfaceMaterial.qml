import QtQuick
import QtQuick3D

// Physically based material of the furniture. "finish" adds color, relief, roughness and occlusion;
// without it the surface is smooth, like painted metal or plastic.
CustomMaterial {
    property color tint: "white"
    property var finish: null  // {color, normal, detail, tile (cm), depth}
    property vector3d extent: Qt.vector3d(10, 10, 10)  // Size of the object in cm.
    property bool curved: false
    property real smoothness: 0.55  // Roughness without a finish.
    readonly property bool textured: !!finish
    readonly property real tile: finish?.tile ?? 1
    readonly property real depth: finish?.depth ?? 1
    property TextureInput colorMap: TextureInput { texture: finish?.color ?? null }
    property TextureInput normalMap: TextureInput { texture: finish?.normal ?? null }
    property TextureInput detailMap: TextureInput { texture: finish?.detail ?? null }

    shadingMode: CustomMaterial.Shaded
    vertexShader: "surface.vert"
    fragmentShader: "surface.frag"
}
