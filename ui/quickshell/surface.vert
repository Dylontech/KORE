VARYING vec3 at;
VARYING vec3 side;
VARYING vec3 axisX;
VARYING vec3 axisY;
VARYING vec3 axisZ;
VARYING vec2 moved;

void MAIN()
{
    // Qt's basic shapes measure 100. The position of each object moves its texture, so equal pieces differ.
    at = VERTEX * 0.01 * extent;
    moved = fract((MODEL_MATRIX[3].xy + MODEL_MATRIX[3].z) * vec2(0.0137, 0.0311));
    side = NORMAL;
    axisX = normalize((MODEL_MATRIX * vec4(1.0, 0.0, 0.0, 0.0)).xyz);
    axisY = normalize((MODEL_MATRIX * vec4(0.0, 1.0, 0.0, 0.0)).xyz);
    axisZ = normalize((MODEL_MATRIX * vec4(0.0, 0.0, 1.0, 0.0)).xyz);
}
