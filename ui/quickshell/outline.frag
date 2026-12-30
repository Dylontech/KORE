void MAIN()
{
    if (masked && texture(baseMap, UV0).a < cutoff)
        discard;
    if (thickness <= 0.0)
        discard;
    BASE_COLOR = vec4(0.0, 0.0, 0.0, 1.0);
    EMISSIVE_COLOR = lineColor;
}

void DIRECTIONAL_LIGHT()
{
}

void AMBIENT_LIGHT()
{
}

void SPECULAR_LIGHT()
{
}
