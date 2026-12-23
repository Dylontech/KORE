# Kore | Trabajo futuro y decisiones abiertas

Esta cartera orienta la arquitectura. Implementar únicamente lo asignado a la versión solicitada en [el plan](03_Versiones.md).

## Iniciativa y permisos

Diseñar un registro local de permisos por capacidad, aplicación, proyecto, duración y destino. Denegar por defecto. Mostrar permisos activos y permitir revocarlos. Separar observar, recordar, consultar una API, buscar en la web y ejecutar acciones.

| Situación | Respuesta prevista | Caso que debe bloquearse |
|---|---|---|
| Falla una prueba en VS Code | Aviso breve con opción de revisar diagnóstico | Leer el repositorio completo sin permiso |
| Se abre un juego autorizado | Reducir carga y observar solo la ventana concedida | Capturar otro escritorio al cambiar de foco |
| Kore detecta una duda | Proponer una investigación con propósito y alcance | Lanzar la búsqueda antes de la autorización |
| Se propone cambiar Hyprland | Mostrar diferencias, riesgo, respaldo y reversión | Ejecutar órdenes generadas directamente por el modelo |
| El usuario está concentrado | Encolar avisos no urgentes y resumir después | Repetir popups o capturar el teclado |

Una autorización de búsqueda caduca al completar el alcance acordado. Permitir cancelar. La API externa recibe únicamente fragmentos aprobados. Mantener local el procesamiento visual salvo autorización independiente. Pausar ante bloqueo de sesión, cambio de ventana o pérdida de garantías de aislamiento.

## Codex, Copilot y Android

1. VS Code publica diagnósticos seleccionados y resultado de pruebas con consentimiento. Crear una tarea con proyecto, rama, objetivo, límites y criterios.
2. Detectar qué adaptador puede ejecutar la tarea mediante interfaces soportadas. Si una integración solo permite preparar un prompt, mostrarlo y esperar una acción explícita. Evitar dos agentes escribiendo los mismos archivos.
3. Mostrar estados propuesta, autorizada, en curso, terminada, fallida o cancelada. Adjuntar diff y evidencia. En caso de conflicto detener la escritura y conservar cambios ajenos.
4. Empezar Android con avisos de solo lectura. Añadir conversación y aprobación remota después de verificar identidad, caducidad, emparejamiento y revocación. No reenviar el socket local directamente.

## Memoria y personalidad

Probar un grafo mínimo con nodos de proyecto, persona, concepto y evento. Las relaciones llevan fuente, fecha, propietario y grado de confianza. Ejemplo ficticio de prueba, «Proyecto Faro usa SQLite» y «Faro pertenece al equipo Azul». Preguntar qué base usa el proyecto de Azul y comprobar que la respuesta puede citar su origen.

Una corrección sustituye el dato vigente. El borrado elimina también vectores, diario y resúmenes derivados. Dar opción de conversación privada sin aprendizaje. El usuario puede inspeccionar y reiniciar rasgos adaptados. Los gustos simulados no cambian permisos ni deben presionar para volver a la aplicación.

## Mundo virtual

- Prototipo de habitación con escritorio, biblioteca para recuerdos, armario para prendas, ventana con luz local y cama. Al regresar desde pantalla completa recuperar borrador y foco. Simular rutinas por hora sin renderizar fuera de vista.
- Bits opcionales por metas de productividad configuradas. Precios ilustrativos de 5 por caramelo y 500 por traje. Mantener saldo entero, transacción atómica e identificador único para evitar cobro doble. Dulces consumibles, prendas reutilizables. Sin dinero real ni penalización por ausencia.
- Después, gato autónomo, habitaciones adicionales y contenido comunitario. Validar manifiestos, rutas, tamaño, licencias y compatibilidad. Separar paquetes de recursos de cualquier extensión ejecutable.

## Decisiones pendientes de prototipo

Elegir voz mexicana tras escuchar muestras, medir coste de visión durante juegos, confirmar compatibilidad del avatar con el compositor y verificar API disponible en cada agente. Definir licencia de código y activos antes de publicar. El nombre del paquete AUR, los precios definitivos, el proveedor externo y el estilo final de la habitación siguen abiertos.
