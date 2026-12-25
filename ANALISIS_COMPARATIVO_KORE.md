# Análisis comparativo de Kore

Fecha del análisis: 2026-12-25  
Referencia del código: rama `feat/configuracion-voz-api`, commit `fecb1b0`  
Especificación comparada: [`Kore_Agentes_v0.1/`](./Kore_Agentes_v0.1/)

## Conclusión ejecutiva

No recomiendo comenzar otra versión desde cero. Kore ya construyó y superó el núcleo previsto para 0.1, pero el alcance creció antes de cerrar formalmente las primeras metas. La base actual es aprovechable; necesita una pausa de expansión, una versión de estabilización y una hoja de ruta más estricta.

El proyecto actual es principalmente un **asistente local de escritorio seguro**, mientras que la idea original era una **compañera virtual con identidad, avatar, memoria, presencia y evolución hacia Android**.

## Qué cambió respecto a la idea original

| Área | Idea original | Estado actual |
|---|---|---|
| Chat local | Fake/Ollama, conversación temporal | Implementado; también existen proveedores externos |
| Panel | Panel QML aislado | Implementado y ampliado |
| Voz | Meta 0.2: voz mexicana | Dictado local, híbrido, API externa y activación |
| Acciones de escritorio | Previstas para fases posteriores | Apertura de aplicaciones, Hyprland y rutinas autorizadas |
| Archivos | Futuro | Propuestas con autorización para enviar y aplicar |
| Web | Futuro | Búsqueda web con autorización independiente |
| Historial | Temporal en RAM para 0.1 | Chats guardados en SQLite |
| End-4 | Integración desde 0.3 | Solo staging reversible; no integración activa |
| Avatar | Meta central futura | No implementado |
| Memoria semántica | Meta 0.5 | No implementada; solo historial conversacional |
| Codex/Copilot | Meta 0.6 | No implementado |
| Visión y presencia | Meta 0.7 | No implementadas |
| Habitación y tienda | Meta 0.8 | No implementadas |
| Android | Meta 0.9 | No implementado |
| Distribución | Meta 1.0 | No implementada |

La visión completa está descrita en [`00_Contexto_completo.md`](./Kore_Agentes_v0.1/00_Contexto_completo.md). El plan de versiones original aparece en [`03_Versiones.md`](./Kore_Agentes_v0.1/03_Versiones.md).

## Progreso estimado por meta

Las cifras son aproximadas y representan cumplimiento funcional, no cantidad de código.

| Meta | Progreso estimado | Evidencia principal |
|---|---:|---|
| 0.1 Chat y panel | 90–95% | [`src/kore/`](./src/kore/), [`ui/quickshell/`](./ui/quickshell/), contratos y pruebas |
| 0.2 Voz | 75–85% | [`voice.py`](./src/kore/voice.py), [`stt.py`](./src/kore/stt.py), pruebas de voz |
| 0.3 End-4 | 40–50% | [`integrations/end4/`](./integrations/end4/) solo prepara staging |
| 0.4 Avatar | 0–5% | No existe renderer, modelo, animación ni medición |
| 0.5 Memoria/personality | 15–20% | Hay historial en [`history.py`](./src/kore/history.py), no memoria semántica |
| 0.6 Herramientas de desarrollo | 0–10% | No hay adaptador real de Codex/Copilot |
| 0.7 Visión/presencia | 0–5% | No hay captura ni permisos de visión por aplicación |
| 0.8 Habitación/tienda | 0% | No implementado |
| 0.9 Android | 0% | No implementado |
| 1.0 Distribución | 0–10% | Hay documentación de ejecución, no instalación multiplataforma reproducible |

Respecto a toda la visión original, el avance razonable es aproximadamente **25–35%**. Respecto al primer producto funcional previsto, el avance es mucho mayor: el núcleo 0.1 ya fue superado.

## Lo que conviene conservar

- Separación entre servicio, puente CLI, proveedores y QML.
- Contrato compartido en [`contracts/v1/`](./contracts/v1/).
- Servicio local mediante socket Unix en [`kored.py`](./src/kore/kored.py).
- Proveedores fake, Ollama y externos.
- Autorizaciones explícitas para acciones, archivos, búsqueda y rutinas.
- Validación de rutas, lanzadores, sockets y cambios antes de ejecutar.
- Pruebas de backend y frontend, con 203 pruebas recopiladas en el estado analizado.
- Staging reversible para end-4.

La seguridad y los permisos son una de las partes más valiosas aprendidas. No conviene perderlos en una reescritura.

## Diferencias importantes de alcance

### Expansión prematura

La especificación de 0.1 pedía cerrar chat, panel, fake, Ollama y recuperación ante desconexión. El código avanzó además hacia voz, web, archivos, Hyprland, rutinas, múltiples APIs y chats persistentes.

Esto no es necesariamente una desviación incorrecta, pero sí aumentó la superficie de mantenimiento antes de validar la identidad principal de Kore.

### La idea diferencial todavía falta

El sistema actual puede comportarse como un asistente de escritorio avanzado, pero todavía no tiene los elementos que lo diferencian de un asistente CLI/QML:

- avatar o presencia visual;
- identidad persistente;
- memoria semántica controlable;
- personalidad separada de los proveedores;
- habitación o espacio virtual;
- integración real con end-4;
- flujo verificable con Codex/Copilot.

### End-4 no está integrado activamente

El propio README reconoce que la integración activa continúa pendiente. El staging copia el panel y genera un informe, pero no reemplaza todavía el contenido de Inteligencia ni demuestra convivencia completa con end-4.

## Calidad y verificación observada

El repositorio tiene CI configurado para Python 3.11 y 3.14 en [`checks.yml`](./.github/workflows/checks.yml), ejecutando Ruff y pytest.

En la revisión local:

- Ruff detectó dos problemas de estilo/importación en [`core.py`](./src/kore/core.py) y [`desktop.py`](./src/kore/desktop.py).
- Se recopilaron 203 pruebas.
- La ejecución completa de pytest no terminó dentro del entorno de análisis y una ejecución enfocada terminó por timeout; por ello no debe considerarse la suite completamente verde sin repetirla en el entorno normal del proyecto.

Esto debe corregirse antes de aumentar más el alcance.

## Recomendación

### Continuar el repositorio actual

No conviene reescribir desde cero. La arquitectura, los contratos y las pruebas ya contienen conocimiento que una nueva versión tendría que reconstruir.

### Crear una fase de estabilización

La siguiente fase debería ser una versión de producto enfocada, por ejemplo `0.3.0`, con estos objetivos:

1. Hacer que Ruff y pytest sean reproducibles y verdes.
2. Documentar y congelar el contrato v1.
3. Separar claramente núcleo conversacional, escritorio, voz, interfaz e identidad.
4. Completar la integración end-4 en una copia de prueba, con reversión.
5. Crear una primera abstracción de identidad/avatar aunque el avatar inicial sea un marcador.
6. Evitar nuevas capacidades grandes hasta cerrar esos puntos.

### No empezar todavía

No recomiendo comenzar todavía con Android, tienda, habitación, visión o agentes de desarrollo. Esas metas dependen de resolver antes identidad, permisos, memoria, distribución y ciclo de vida.

## Decisión final

**Seguir con el proyecto actual, pero cambiar la estrategia.**

Kore no está fallido ni necesita una reescritura completa. Está en una situación de **prototipo técnico avanzado con la visión de producto incompleta**. La prioridad ya no debe ser agregar capacidades, sino consolidar la base y volver a conectar el desarrollo con la idea original de una compañera virtual.

