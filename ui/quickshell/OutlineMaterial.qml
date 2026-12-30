import QtQuick
import QtQuick3D

// Draws the inside of a slightly larger copy of the model, which shows as an outline.
CustomMaterial {
    property vector3d lineColor: Qt.vector3d(0, 0, 0)
    property real thickness: 0  // Meters. Zero hides the part.

    shadingMode: CustomMaterial.Shaded  // Unshaded would leave the skeleton to the shader.
    cullMode: Material.FrontFaceCulling
    vertexShader: "outline.vert"
    fragmentShader: "outline.frag"
}
