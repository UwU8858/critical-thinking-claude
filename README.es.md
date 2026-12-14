# critical-thinking-claude

[![tests](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml/badge.svg)](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml)
[![licencia: MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

> **Piensa antes de construir.** Un plugin de Claude Code que revisa si ya existe una skill, un plugin o un
> repositorio que resuelva tu tarea, si es seguro y si encaja con tu forma de trabajar.

[Read in English](README.md)

## El problema

Los agentes de código son muy buenos construyendo desde cero, y ahí está la trampa. Antes de escribir una
línea, lo que necesitas muchas veces ya existe: una skill que instalaste hace meses, un plugin en algún
marketplace o un repositorio bien mantenido. Rehacerlo es perder tiempo. Y adoptar el primero que aparezca
tiene riesgo, porque las skills y los plugins pueden traer hooks, scripts e instrucciones que corren con tus
permisos.

`critical-thinking` agrega la pausa que faltaba:

1. **Buscar** primero en lo instalado y después en el registro abierto de skills, los marketplaces de plugins
   y GitHub.
2. **Revisar** la seguridad de cada candidato con un escáner estático, sin ejecutar nada de él.
3. **Recomendar** hasta tres opciones con la fuerza de la señal y el riesgo, o proponer una skill nueva si
   nada sirve.
4. **Aprender**: una bitácora local anota los tipos de tarea y las skills que de verdad usas, para que la
   siguiente recomendación encaje mejor contigo.

## Cómo funciona

```mermaid
flowchart LR
    A[Tarea] --> B[Bitácora local<br/>hooks, en tu máquina]
    A --> C[Buscar<br/>instalado, registro,<br/>marketplaces, GitHub]
    C --> D[Revisión de seguridad<br/>scan_skill.py + leer los archivos]
    D --> E{¿Hay algo<br/>adecuado?}
    E -- sí --> F[Recomendar hasta 3<br/>con señal y riesgo]
    E -- no --> G[Proponer una skill nueva<br/>y crearla]
    F --> H[Perfil<br/>ct-profile]
    G --> H
    B --> H
    H -. encaje para la próxima tarea .-> C
```

| Pieza | Qué hace |
| --- | --- |
| `skills/critical-thinking` | El flujo principal, para cuando vas a construir algo no trivial. |
| `skills/ct-profile` | Lee la bitácora y muestra tipos de tarea frecuentes, skills más usadas, huecos y sugerencias. |
| `hooks/hooks.json` | `UserPromptSubmit` anota la tarea; `PostToolUse` (matcher `Skill`) anota qué skill se usó. |
| `scripts/journal.py` | Escribe y resume la bitácora: `log-prompt`, `log-skill`, `log-recommendation`, `summary`, `export`. |
| `scripts/search_github.py` | Busca repositorios en GitHub y los ordena con una puntuación transparente. |
| `scripts/scan_skill.py` | Escáner estático de riesgo para una carpeta de skill o plugin. |
| `scripts/report.py` | Un solo JSON con el perfil, las últimas recomendaciones y los últimos escaneos. |

## Instalación

Necesitas Claude Code y Python 3.10 o más nuevo (solo librería estándar, no hay nada que instalar con `pip`).

```text
/plugin marketplace add UwU8858/critical-thinking-claude
/plugin install critical-thinking@critical-thinking-claude
```

Reinicia la sesión o corre `/reload-plugins`. Opcional: exporta `GITHUB_TOKEN` para tener más cupo en la API
de GitHub (la búsqueda funciona sin él).

Para probarlo desde un clon local sin instalar:

```bash
claude --plugin-dir ./critical-thinking-claude
```

## Uso

Cuenta qué vas a construir, o invoca la skill directamente:

```text
/critical-thinking:critical-thinking  quiero extraer tablas de reportes PDF escaneados a CSV
```

Ejemplo del tipo de respuesta (datos inventados):

```text
Tarea: extraer tablas de reportes PDF a CSV.
Capacidades clave: leer PDF, detectar tablas, escribir CSV.

Instalado: nada cubre tablas de PDF.

Opciones
1. example-org/pdf-tables (plugin)   señal: 1.2k estrellas, +40 por semana, último cambio hace 3 días, organización
   riesgo: bajo (escaneo limpio; solo lee archivos de la carpeta actual)   encaje: coincide con tus tareas de datos
2. someone/pdf-to-csv (repositorio)   señal: 90 estrellas, último cambio hace 8 meses, persona
   riesgo: medio (shell=True en un script)   encaje: parcial
3. Crear una skill nueva              esqueleto abajo, unos 30 minutos

Recomendación: instalar la opción 1. Los escáneres son heurísticos, no una garantía: leí su archivo de hooks
y sus scripts y no vi nada inesperado.
```

Para ver qué aprendió la bitácora de ti:

```text
/critical-thinking:ct-profile
```

o desde una terminal:

```bash
python3 scripts/journal.py summary --days 30
python3 scripts/search_github.py "pdf table extraction" --limit 5
python3 scripts/scan_skill.py ruta/a/una-skill
python3 scripts/report.py
```

### Cómo se ordenan los resultados de GitHub

`search_github.py` hace varias búsquedas (`<consulta> topic:claude-skills`, `topic:claude-code-plugin`,
`topic:agent-skills`, `topic:claude-code` y una de texto libre), quita repetidos y ordena por `score` (0 a 100):

```text
stars_score   = min(1, log10(1 + estrellas) / log10(1 + 10000))
recency_score = 0.5 ^ (días_desde_el_último_push / 90)             # vida media de 90 días
stars_per_day = estrellas / max(1, edad_en_días)
newness_boost = 1 + 0.5 * max(0, 1 - edad_en_días / 365)           # hasta +50% si tiene menos de un año
growth_score  = min(1, log10(1 + 30 * stars_per_day) / log10(1 + 300) * newness_boost)

score = 100 * (0.40 * stars_score + 0.30 * recency_score + 0.30 * growth_score)
score *= 0.6 si es fork;  score *= 0.2 si está archivado
```

Las estrellas van en escala logarítmica para que un repositorio gigante no tape a los demás. `stars_per_day` es
el crecimiento aproximado (la API de búsqueda no da el historial de estrellas). Los repositorios nuevos con muchas
estrellas pesan más en el crecimiento. La puntuación mide popularidad y actividad. **No dice nada sobre
seguridad.**

## Privacidad

- La bitácora se escribe **solo en tu máquina**, en `~/.critical-thinking/` (carpeta `0700`, archivos `0600`).
  Nunca forma parte de este repositorio (`.gitignore`) y no se envía a ningún lado.
- Por cada tarea guarda: fecha, **nombre de la carpeta del proyecto** (no la ruta completa), un hash corto de la
  sesión y los primeros ~300 caracteres de tu mensaje, **después** de quitar lo que parezca secreto: llaves y
  tokens (GitHub, AWS, Slack, JWT, llaves tipo `sk-` y similares), bloques de llave privada, contraseñas y
  secretos tipo `clave=valor`, URLs con credenciales, cadenas largas aleatorias y correos. La limpieza es de mejor
  esfuerzo: no pegues secretos en tus mensajes y no consideres la bitácora segura para publicarla.
- Por cada uso de skill guarda el nombre de la skill. La skill también guarda las recomendaciones que hace
  (`recommendations.jsonl`) y `scan_skill.py --record` guarda resultados compactos de escaneo (`scans.jsonl`).
- **Apágala** con la variable de entorno `CT_JOURNAL=off` (por ejemplo en la sección `env` de tu configuración de
  Claude Code). Los hooks entonces no hacen nada. **Bórrala** eliminando la carpeta `~/.critical-thinking/`.
- Los hooks nunca rompen una sesión: cualquier error sale en silencio con código 0, y no imprimen nada, así que
  no se agrega nada al contexto del modelo.
- `journal.py export --anonymize` quita el texto de las tareas y convierte los nombres de proyecto en hashes, para
  poder compartirla.

## Seguridad y límites

- `scan_skill.py` es **análisis estático**. Busca caracteres Unicode invisibles o de dirección, comandos que
  descargan y ejecutan, bloques largos en base64, `eval`/`exec`, envíos a URLs externas, lecturas de llaves SSH,
  archivos `.env` y credenciales, llamadas de red dentro de hooks, frases de inyección de instrucciones («ignore
  previous instructions» y parecidas) y algunos comandos destructivos. Nunca ejecuta lo que revisa.
- **Los escáneres no son una garantía.** Un resultado limpio no prueba que algo sea seguro (el código puede estar
  ofuscado de formas que los patrones no ven, o bajar su carga después) y un hallazgo puede ser un falso positivo,
  por ejemplo una skill que *advierte* sobre archivos `.env`. La skill siempre te indica leer también los archivos.
- Códigos de salida: `0` por debajo del umbral, `1` riesgo igual o mayor a `--fail-on` (por omisión `high`),
  `2` error de uso.
- La puntuación de GitHub y las categorías de la bitácora son heurísticas. Las categorías salen de buscar
  palabras clave en inglés y español, no de un modelo de lenguaje.
- Los hooks llaman a `python3`. En Windows sin un comando `python3` los hooks no hacen nada (el plugin sigue
  funcionando, sin bitácora).
- La API de búsqueda de GitHub permite pocas peticiones por minuto sin autenticar. El script reporta los errores
  de límite en su salida en vez de fallar en silencio.

## Integraciones

Todos los scripts imprimen JSON con un `schema_version` para que otras herramientas puedan leerlo. Los archivos de
datos, el esquema y un ejemplo con datos inventados están en [`docs/integration.md`](docs/integration.md)
(en inglés).

## Desarrollo

```bash
python3 -m unittest            # todas las pruebas, solo librería estándar, sin red
python3 scripts/scan_skill.py skills/   # el plugin escanea sus propias skills
claude plugin validate .       # valida los manifiestos con el propio Claude Code
```

Las pruebas cubren la bitácora (incluido que quite secretos y que los hooks nunca fallen), la puntuación de
búsqueda con respuestas simuladas de la API, el escáner contra una muestra limpia y otra maliciosa inventada en
`tests/fixtures/`, los manifiestos y los comandos de los hooks ejecutados por un shell. La integración continua
las corre en Python 3.10, 3.11 y 3.12.

## Hoja de ruta

- Integración opcional con Snyk agent-scan como segunda opinión junto al escáner incluido.
- Más registros y fuentes además de GitHub y el registro abierto de skills.
- Una puntuación aprendida del perfil: dar más peso a los tipos de tarea y a los publicadores que aceptas.
- Rotación de la bitácora y un comando `purge`.
- Mejor descubrimiento local de skills y plugins instalados con un script dedicado.

## Licencia

[MIT](LICENSE) (c) 2026 Santiago Guardado Cabral.
