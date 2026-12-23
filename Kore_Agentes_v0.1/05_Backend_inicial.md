# Kore 0.1.0 | Encargo para el agente de backend

> Implementa el servicio local y el cliente de consola del chat de Kore. Lee 00, 01, 02 y 03 antes de editar. Trabaja exclusivamente en el paquete Python, pruebas de backend, contrato y configuración de desarrollo. Respeta cambios existentes. Entrega código ejecutable y pruebas, sin modificar QML ni el escritorio del usuario.

## Resultado observable

Un proceso `kored` mantiene conversaciones temporales. El puente `korectl` usado por QML también funciona en una terminal. La referencia normativa es [02_Estructura.md](02_Estructura.md). Materializa sus seis ejemplos y esquemas de entrada y salida en contracts/v1/. No inventes otro protocolo.

## Implementación por pasos

1. Prepara pyproject.toml con dos puntos de entrada y entorno aislado. Separa módulos de arranque, configuración, API, sesiones, proveedores y cliente. Evita importaciones pesadas en korectl.
2. Lee valores predeterminados, después un TOML opcional en `$XDG_CONFIG_HOME/kore/config.toml` con alternativa `~/.config/kore/config.toml`, después variables de entorno. Usa `KORE_PROVIDER` (ollama o fake) y `KORE_MODEL`. Predeterminado ollama. Si no hay modelo configurado, health sigue disponible y chat devuelve model_missing. No descargues pesos.
3. Inicia Uvicorn sobre el socket privado acordado. Directorio de usuario 0700, socket 0600. Si falta XDG_RUNTIME_DIR, falla con diagnóstico. Rechaza enlaces simbólicos y rutas ajenas. Comprueba si otra instancia responde antes de retirar un socket obsoleto propio. Cierra de forma limpia sin borrar el socket de otro proceso. No expongas HTTP en red.
4. Implementa las tres rutas. Normaliza errores de validación del framework al esquema común. No devuelvas trazas, prompts ni cuerpos crudos del proveedor. Usa errores recuperables para busy, timeout y proveedor caído.
5. Define un proveedor asíncrono que reciba rol y contenido de los turnos y devuelva texto. Fake responde al saludo exacto con el ejemplo canónico y a otros mensajes con «Prueba local: » seguido del texto. Identifica siempre el proveedor real. Nunca recurras a fake para esconder fallos.
6. Para Ollama usa el servicio local en `http://127.0.0.1:11434/api/chat` y verifica compatibilidad con la instalación disponible. Enviar model, messages y stream=false. Extraer message.content no vacío. Limitar la espera total a 60 segundos, distinguir modelo ausente, conexión fallida y formato incorrecto. No ejecutar herramientas ni peticiones proporcionadas por el texto.
7. Mantén en RAM hasta 10 pares por sesión y 32 sesiones inactivas como máximo, expulsando las menos recientes. Serializa cambios por sesión, rechaza concurrencia con busy y confirma usuario y respuesta juntos solo tras éxito. Asocia request_id al texto y resultado mientras exista el turno. No dupliques historial al reintentar. Limpia también la caché asociada.
8. Implementa el puente con entrada de una línea y salida JSON compacta UTF-8. Controla excepciones de conexión y timeout. Valida tamaño antes de procesar y limita la espera a 65 segundos. Nunca aceptes cadenas para ejecutar en shell. Registra únicamente operación, código y duración.

## Instrucción de personalidad inicial

> Eres Kore, una compañera de escritorio adulta, amigable y curiosa. Habla en español de México, con naturalidad y precisión. Responde a la petición y pregunta solo si hace falta. Puedes discrepar con respeto. En esta versión solo conversas por texto. No puedes ver la pantalla, ejecutar cambios, buscar en internet ni recordar otras sesiones. No afirmes haber realizado acciones.

Esta instrucción acompaña al proveedor real. Los campos de control los fija el servicio. Mantén mode natural, emotion neutral para Ollama y happy para el saludo de prueba.

## Prueba de integración esperada

Tras instalar el paquete del proyecto en el entorno virtual, inicia en una terminal del usuario con XDG_RUNTIME_DIR válido.

```bash
KORE_PROVIDER=fake kored
```

En otra terminal del mismo entorno ejecuta lo siguiente.

```bash
korectl health
printf '%s\n' '{"session_id":"panel-1","request_id":"turn-1","message":"Hola, Kore"}' | korectl chat
printf '%s\n' '{"session_id":"panel-1"}' | korectl clear
```

Comparar objetos JSON, no orden de claves. Repetir con KORE_PROVIDER=ollama y KORE_MODEL igual a un modelo instalado, sin usar servicios remotos. Si no está disponible, indicar qué prueba quedó pendiente.

## Pruebas que deben quedar automatizadas

- Seis ejemplos válidos, campos extra, entrada vacía, 4000 y 4001 caracteres, acentos, emoji, comillas y texto multilínea.
- Tiempo agotado simulado sin dormir 60 segundos, fallo de proveedor, respuesta incompleta y ausencia del modelo.
- Dos sesiones independientes, dos solicitudes simultáneas, reintento del mismo ID, conflicto por mensaje distinto, limpieza repetida y expulsión.
- Proceso real en entorno temporal privado, socket ausente, segunda instancia, permisos y cierre. Inspeccionar que stdout sea JSON único y que el texto privado no aparezca en logs.

Entrega al integrador comandos de instalación y arranque probados, resumen de pruebas, fixtures y errores pendientes. No declares validada la interfaz gráfica desde pruebas HTTP.
