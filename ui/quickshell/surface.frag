VARYING vec3 at;
VARYING vec3 side;
VARYING vec3 axisX;
VARYING vec3 axisY;
VARYING vec3 axisZ;
VARYING vec2 moved;

vec3 linear(vec3 c)
{
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
}

void MAIN()
{
    BASE_COLOR = vec4(tint.rgb, 1.0);
    METALNESS = 0.0;
    ROUGHNESS = smoothness;
    SPECULAR_AMOUNT = 0.5;
    if (textured) {
        // Real size on every face, with the fibers along the longest side.
        vec3 facing = abs(side);
        vec2 uv;
        vec3 right, up;
        bool turned;
        if (curved && facing.y < 0.9) {
            uv = vec2(UV0.x * 3.1416 * extent.x, UV0.y * extent.y);
            right = TANGENT;
            up = BINORMAL;
            turned = extent.y > extent.x;
        } else if (facing.x > facing.y && facing.x > facing.z) {
            uv = at.zy;
            right = axisZ;
            up = axisY;
            turned = extent.y > extent.z;
        } else if (facing.y > facing.z) {
            uv = at.xz;
            right = axisX;
            up = axisZ;
            turned = extent.z > extent.x;
        } else {
            uv = at.xy;
            right = axisX;
            up = axisY;
            turned = extent.y > extent.x;
        }
        if (turned) {
            uv = uv.yx;
            vec3 other = right;
            right = up;
            up = other;
        }
        uv = uv / tile + moved;
        vec3 relief = texture(normalMap, uv).xyz * 2.0 - 1.0;
        vec2 detail = texture(detailMap, uv).rg;
        BASE_COLOR.rgb *= linear(texture(colorMap, uv).rgb);
        NORMAL = normalize(right * relief.x * depth + up * relief.y * depth + NORMAL * relief.z);
        OCCLUSION_AMOUNT = detail.r;
        ROUGHNESS = detail.g;
    }
}
