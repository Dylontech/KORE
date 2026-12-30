void MAIN()
{
    // Hidden parts shrink to a point: a discarded pixel would still fill the depth buffer.
    VERTEX = thickness > 0.0 ? VERTEX + normalize(NORMAL) * thickness : vec3(0.0);
}
