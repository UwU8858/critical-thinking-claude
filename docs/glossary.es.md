# Glosario

[In English](glossary.md)

Con once palabras basta, y solo una trata de correr cosas: **prueba**. Los archivos JSON conservan sus nombres de
campo originales en inglés (por ejemplo `offer`, `trial`, `arm`), así que esta tabla también dice qué significa
cada uno en palabras sencillas. Antes, cuatro palabras de Claude Code que el plugin usa todo el tiempo:

- **skill**: una carpeta con instrucciones (un archivo `SKILL.md`) que Claude lee cuando una tarea lo pide.
- **plugin**: un paquete que se instala en Claude Code y puede traer skills, comandos y hooks.
- **hook**: un programa pequeño que Claude Code corre solo en ciertos momentos (aquí, para anotar en la bitácora).
- **marketplace**: una lista pública de plugins desde la que se instalan.

| Palabra | Significado sencillo | En inglés |
| --- | --- | --- |
| **candidato** | una skill, un plugin o un repositorio que podría resolver tu tarea | candidate |
| **prueba** (JSON: `trial`) | una corrida pequeña y medida: la misma tarea sin instalar nada y con cada candidato | test |
| **oferta** | una prueba guardada que todavía no corre; solo corre después de que digas que sí | offer |
| **lado de la prueba** (JSON: `arm`) | una de las cosas que se comparan en una prueba: nada instalado, o un candidato | side |
| **base** (JSON: `arm` llamado `baseline`) | el lado de la prueba que no usa nada | baseline |
| **resultado** (JSON: `verdict`) | lo que concluyó la prueba: `clear_improvement` (mejora clara), `worse` (peor), `insufficient` (se muestra como «sin evidencia suficiente») o `not_measured` (Claude mismo falló, así que no se midió nada) | result |
| **evidencia** | cuántas corridas respaldan el resultado; con pocas corridas sale «sin evidencia suficiente» en vez de una adivinanza | evidence |
| **riesgo** | lo que el escáner encontró en un candidato sin ejecutarlo: `none` (nada), `low` (bajo), `medium` (medio), `high` (alto); `null` significa que no se escaneó | risk |
| **confianza** | qué tan establecido está un repositorio: `official`, `established`, `emerging`, `unknown`, `stale` | trust |
| **relevancia** | qué tan bien responde un resultado de búsqueda a lo que pediste, de 0 a 1 | relevance |
| **bitácora** | las notas locales de tus tareas y de las skills que usas; solo en tu equipo | journal |

El resultado del escáner es una heurística, no una garantía. La confianza y las estrellas dicen qué tan popular es
algo, no que sea seguro.
