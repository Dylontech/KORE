vec3 linear(vec3 c)
{
    return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
}

void MAIN()
{
    vec4 texel = textured ? texture(baseMap, UV0) : vec4(1.0);
    if (texel.a < cutoff)
        discard;
    BASE_COLOR = vec4(linear(texel.rgb), 1.0);
    METALNESS = 0.0;
    ROUGHNESS = 1.0;
    // The shade color is always there and the light adds the rest. None of it is diffuse: the ambient
    // occlusion of the room would leave grey stains on the face.
    EMISSIVE_COLOR = (linear(texture(shineMap, UV0).rgb) * shineFactor + BASE_COLOR.rgb * shadeFactor) * level;
}

void DIRECTIONAL_LIGHT()
{
}

void AMBIENT_LIGHT()
{
}

void SPECULAR_LIGHT()
{
    float facing = dot(normalize(NORMAL), TO_LIGHT_DIR) + shift;
    float lit = smoothstep(toony - 1.0, 1.0 - toony, facing);
    lit = min(lit, smoothstep(0.35, 0.65, SHADOW_CONTRIB));
    SPECULAR += BASE_COLOR.rgb * max(baseFactor - shadeFactor, vec3(0.0)) * lit * level;
}
