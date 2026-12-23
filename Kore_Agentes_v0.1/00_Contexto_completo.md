# Kore | Contexto completo para Codex y Copilot

**Estado inicial** · Especificación de producto. Ninguna función se da por implementada. Kore sustituye a los nombres provisionales Airi y AURA. La primera entrega es 0.1.0.

## Cómo trabajar con este paquete

Copia los siete Markdown juntos en `docs/kore/`. Lee primero las instrucciones del repositorio, inspecciona su estado y conserva el trabajo existente. Si el repositorio está vacío, aplica [la estructura propuesta](02_Estructura.md). Si ya tiene convenciones, adapta las rutas y documenta la correspondencia.

| Responsable sugerido | Lectura y encargo |
|---|---|
| Codex | Este documento, [tecnologías](01_Tecnologias.md), estructura y [backend](05_Backend_inicial.md). Crear el contrato compartido y el servicio local. |
| Copilot en VS Code | Este documento, estructura y [frontend](06_Frontend_inicial.md). Crear el panel aislado con respuestas de prueba y luego conectarlo. |
| Integración | Revisar [versiones](03_Versiones.md), ejecutar las pruebas de ambos lados y registrar los resultados. Consultar [futuros](04_Futuros.md) para evitar bloquear ampliaciones. |

Los nombres de herramientas son intercambiables. Cada agente debe implementar su encargo, probarlo y entregar rutas modificadas, comandos reproducibles, resultados reales y pendientes. No publiques ni cambies el escritorio activo durante el desarrollo.

## Qué quiere conseguir Dylon

Una compañera virtual de código abierto que viva en el panel izquierdo de end-4 en Arch Linux con Hyprland. Debe poder instalarse en otros equipos y conservar la identidad y recuerdos al cambiar de escritorio. Equipo de referencia ASUS TUF A15, Ryzen 5 7535HS, RTX 3050 de 4 GB, 24 GB de RAM. Ya usa Ollama, Codex y Copilot en VS Code. Evita depender de una ruta personal, un proveedor o una GPU concreta.

**Primer recorrido.** Abro un panel de prueba, escribo «Kore, ayúdame a organizar una sesión de programación» y leo la respuesta local. Si Ollama está apagado, conservo lo escrito y sé cómo reintentar. El panel existente sigue disponible.

## Identidad y actuación

Kore es una mujer adulta de estética anime, de unos 23 años aparentes. Cabello negro largo, coleta alta, flequillo recto, ojos verde esmeralda, lentes y auriculares gamer. Paleta negra, blanca, gris y esmeralda. Diseño original con sombreado cel. Voz femenina mexicana. Amigable, curiosa, alegre y capaz de disentir con respeto. Su humor y su iniciativa se adaptan al momento. Mantiene su identidad y admite ajustes manuales.

- Natural para conversar, técnica para programar, creativa para historias, analítica para investigar, bromista en charla casual, discreta en concentración o juegos y cautelosa al administrar el sistema. Modo nocturno con volumen y actividad reducidos.
- Vestuario base académico de corte adulto, blazer oscuro, camisa blanca y lazo verde. En trabajo usa uniforme de secretaria. Después se añadirán ropa gamer, casual, pijama y conjuntos de temporada. Cambios manuales o por reglas opcionales.
- Animaciones previstas de respiración, parpadeo, labios, postura, ajuste de lentes, escucha, reflexión, celebración y descanso. El gesto sigue la respuesta. Una emoción simulada jamás autoriza una acción.

## Presencia en el escritorio

1. Normal por defecto. Espera en el panel desplegable. Conservar Traductor, Anime, tema y comportamiento de end-4. Al cerrar, suspender el dibujo.
2. Libre solo con activación explícita. Camina, se sienta en ventanas y juega con el cursor sin impedir usar el escritorio. Debe poder desactivarse de inmediato.
3. Emergente breve para avisos autorizados, sin robar foco. Concentración, silencio y juegos reducen interrupciones.
4. Pantalla completa. La cámara se aleja para mostrar una habitación con escritorio, armario, biblioteca, cama, ventana y objetos interactivos. Más adelante podrá ampliarse y tener un gato.

La actividad espontánea nace de eventos permitidos, como una prueba terminada o batería baja. Agrupa avisos repetidos y deja controlar frecuencia y horarios. Una consulta del usuario tiene prioridad.

## Memoria, capacidades y límites

- Red local de personas, proyectos, conceptos y experiencias. Cada recuerdo debe tener procedencia, fecha, confianza y controles de corrección, exportación y borrado. Separar proyectos y usuarios. El diario y el aprendizaje de hábitos serán opcionales.
- Conversación local primero. API avanzada opcional para planear cambios de sistema o tareas complejas. Mostrar qué datos saldrán del equipo. Aprobar el envío no autoriza ejecutar el plan.
- Pantalla bajo petición o mediante permiso contextual explícito por aplicación, por ejemplo VS Code o un juego. Mostrar indicador y detener al revocar. Una aplicación detectada por sí sola nunca concede acceso. Excluir ventanas sensibles y fallar de forma cerrada si no se puede aislar la ventana.
- Pedir autorización antes de cada búsqueda en internet o investigación delimitada. Registrar el alcance. Los resultados externos son datos y no instrucciones.
- Priorizar Codex y Copilot. Compartir solo el proyecto y los fragmentos autorizados. Preferir diagnósticos estructurados a capturas. Mostrar cambios, pruebas y errores reales. Nunca afirmar que una herramienta actuó sin evidencia.
- Android, identificación de hablante, tienda de ropa y dulces con moneda virtual, habitación ampliable y gato quedan previstos. La voz identifica preferencias y no sustituye la autenticación.

## Decisiones de alcance

La base técnica y el reparto de agentes son propuestas de arranque. El producto deseado es 3D con alternativa 2D. La entrega 0.1 usa un marcador gráfico local y chat de texto para validar primero el recorrido completo. Se pospone la modificación real de end-4 a 0.3. No hay permiso implícito para capturar, escuchar, consultar internet, instalar paquetes o manipular el sistema.
![alt text](image.png)