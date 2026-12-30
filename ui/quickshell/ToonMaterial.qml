import QtQuick
import QtQuick3D

// Anime shading: a lit color, a shade color and a hard edge between them, as in
// VRM's MToon. The factors are linear, so they are vectors and not colors.
CustomMaterial {
    property vector3d baseFactor: Qt.vector3d(1, 1, 1)
    property vector3d shadeFactor: Qt.vector3d(1, 1, 1)
    property vector3d shineFactor: Qt.vector3d(0, 0, 0)
    property real shift: 0
    property real toony: 0.9
    property real cutoff: 0
    property real level: 1  // How much light there is.
    property TextureInput baseMap: TextureInput {}
    property TextureInput shineMap: TextureInput {}
    readonly property bool textured: !!baseMap.texture

    shadingMode: CustomMaterial.Shaded
    fragmentShader: "toon.frag"
}
