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
    EMISSIVE_COLOR = linear(texture(shineMap, UV0).rgb) * shineFactor * level;
}

void DIRECTIONAL_LIGHT()
{
    float facing = dot(normalize(NORMAL), TO_LIGHT_DIR) + shift;
    float lit = smoothstep(toony - 1.0, 1.0 - toony, facing);
    lit = min(lit, smoothstep(0.35, 0.65, SHADOW_CONTRIB));
    DIFFUSE += BASE_COLOR.rgb * mix(shadeFactor, baseFactor, lit) * level;
}

void AMBIENT_LIGHT()
{
}

void SPECULAR_LIGHT()
{
}
