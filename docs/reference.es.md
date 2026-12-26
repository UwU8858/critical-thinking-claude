# Referencia técnica

La versión corta está en el [README](../README.es.md). Aquí están los detalles: cómo funciona, detección de la tarea,
confianza, orden de resultados, la prueba medida, privacidad y límites. Las palabras se explican en el [glosario](glossary.es.md).

[![tests](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml/badge.svg)](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml)
[![licencia: MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](../LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

> **Piensa antes de construir.** Un plugin de Claude Code que revisa si ya existe una skill, un plugin o un
> repositorio que resuelva tu tarea, si es seguro y si encaja con tu forma de trabajar.

[Read in English](reference.md)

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
3. **Comparar** (opcional): probar un candidato contra no usar nada, con una prueba pequeña medida y estadística honesta.
4. **Recomendar** hasta tres opciones con la fuerza de la señal y el riesgo, o proponer una skill nueva si
   nada sirve.
5. **Aprender**: una bitácora local anota los tipos de tarea y las skills que de verdad usas, para que la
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
| `scripts/journal.py` | Escribe y resume la bitácora: `log-prompt`, `log-skill`, `log-recommendation`, `summary`, `classify`, `export`. |
| `scripts/classify.py` | Detecta la categoría de una tarea (español, inglés o mezcla) y da sus términos de búsqueda en inglés. |
| `scripts/eval_categorize.py` | Mide el clasificador con `tests/data/prompts_eval.jsonl` (precisión, exhaustividad, F1). |
| `scripts/index.py` | El índice de candidatos sin red `data/index.jsonl.gz` (unas 20 000 skills, plugins y repositorios, solo metadatos) y su búsqueda BM25. `scripts/build_index.py` lo regenera desde fuentes públicas; un flujo mensual abre un pull request con la actualización. |
| `scripts/search_github.py` | Busca en el índice de candidatos, en el catálogo curado y en GitHub con las búsquedas en inglés de Claude (o frases sacadas de la petición), ordena primero por relevancia, etiqueta la confianza y guarda las respuestas 24 h. |
| `scripts/reputation.py` | Estrellas, último push, licencia y dueño de un repositorio, y un nivel de confianza: official, established, emerging, unknown, stale. |
| `scripts/scan_skill.py` | Escáner estático de riesgo para una carpeta de skill o plugin. |
| `scripts/report.py` | Un solo JSON con el perfil, las últimas recomendaciones, los últimos escaneos y las últimas comparaciones. |
| `scripts/compare.py` | Corre una prueba baseline contra candidato en copias aisladas y guarda los resultados, incluido lo que produjo cada opción (diff, archivos, pruebas, páginas de diseño). |
| `scripts/offer.py` | Ofertas «encontré esto, ¿quieres ver la diferencia?»: crea una prueba lista para correr, la lista, la descarta o la corre (solo con `--yes`). |
| `scripts/stats.py` | Estadística de Wilson, bootstrap y Fisher, y los veredictos. |
| `scripts/report_html.py` | El reporte HTML autocontenido. |
| `commands/ct.md` | `/critical-thinking:ct <tarea>`: todo el flujo de una vez, preguntando antes de gastar. |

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
1. example-org/pdf-tables (plugin)   señal: 1.2k estrellas, último cambio hace 3 días, MIT, organización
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
python3 scripts/journal.py classify "arréglame la página y despliega el servicio"
python3 scripts/search_github.py --task "necesito extraer tablas de un PDF" --limit 5
python3 scripts/reputation.py anthropics/claude-code
python3 scripts/scan_skill.py ruta/a/una-skill
python3 scripts/report.py
```

### Detección de la tarea

`journal.categorize` (el motor es `scripts/classify.py`, sin dependencias) pasa la petición a minúsculas, quita los
acentos y puntúa cada categoría con reglas con peso: raíces de palabra (`prueb*`, `despleg*`), frases de dos palabras
(`base de datos`, `pull request`) y listas de exclusión para las trampas (`prueba esta idea` no es testing, `la
página 3 del PDF` no es frontend). Basta una palabra fuerte o dos débiles; si no sale nada, es `other`. Las categorías
son testing, debugging, frontend, backend-api, data, devops, docs, refactor, security, git, research, documents,
email, marketing-copy, scraping, mobile (Expo, React Native, iOS, Android), ai-llm (bots, agentes, RAG, prompts), media
(video, audio, imágenes), translation (traducción y localización) y user-research (pruebas de usabilidad, personas,
usuarios simulados). El texto que guarda la bitácora ya está tachado de secretos, así que marcas como `[EMAIL]` se ignoran. Cada una trae términos de búsqueda en inglés, porque los repositorios están en
inglés aunque escribas en español: `search_github.py --task "<tu petición>"` los usa.

Se mide con `python3 scripts/eval_categorize.py` sobre 878 pedidos (español, inglés, spanglish, faltas de ortografía,
muy cortos y muy largos, con trampas) en tres partes: `dev` para ajustar, `test` escrita por quien escribió las reglas
y `external` (120 pedidos), escrita y etiquetada por alguien que nunca vio las reglas y nunca usada para ajustar. F1
macro en la 0.6.0: dev 0.968, test **0.943**, external **0.685**. La diferencia es real: otras personas lo dicen de
formas que las reglas no conocen, así que con pedidos reales espera cerca de 0.7; agrega tus fallos al conjunto.

Desde la 0.7.0 la skill le pide a **Claude** que nombre la categoría (paso 2) y se la pasa a la búsqueda con
`--category`; en la misma parte `external` la elección de Claude da F1 macro **0.941** (grabada en
`tests/data/claude_categories_external.jsonl`, calificada con `eval_categorize.py --predictions`). Las reglas se quedan
para el hook de la bitácora, que no puede preguntarle al modelo, y para `search_github.py --task` sin `--category`.

### Confianza: estrellas y reputación

Por omisión no se te ofrece nada desconocido, abandonado o inestable. `reputation.py` lee estrellas, forks, último
push, si está archivado, licencia, tipo de dueño (organización o persona), fecha de creación e issues abiertos de un
repositorio (con `gh api` si la CLI de GitHub tiene sesión; si no, la API pública sin token; límite de 5 s; caché de
24 h en `~/.critical-thinking/cache/`; sin internet da `unknown`) y asigna un nivel:

| `trust` | Regla (los números son constantes al inicio de `scripts/reputation.py`) |
| --- | --- |
| `official` | el marketplace oficial de Anthropic (`claude-plugins-official`) o un repositorio de `anthropics/*` |
| `established` | 100 estrellas o más, push en los últimos 12 meses, no archivado y con licencia |
| `emerging` | de 20 a 99 estrellas y activo (también 100+ sin licencia) |
| `unknown` | menos de 20 estrellas, sin datos, o inactivo de 12 a 18 meses |
| `stale` | archivado, o sin push en más de 18 meses |

Las ofertas (`offer.py create`) dejan fuera a los `unknown` y `stale` (van a `excluded`, con su razón), salvo que ya
estén instalados en tu máquina. Cambia el mínimo con `--min-trust emerging|established`, la variable `CT_MIN_TRUST` o
`{"min_trust": "established"}` en `~/.critical-thinking/config.json`. Cada candidato de una oferta, y el mensaje que
lees, muestra las estrellas: «Found X (★ 1.2k, updated 2 weeks ago, MIT) for this.» Las estrellas miden popularidad,
no seguridad: primero van el escáner y leer los archivos.

### Cómo se buscan y se ordenan los resultados

**Frases de búsqueda.** La skill le pide a Claude 2 o 3 búsquedas cortas en inglés (tecnología más tarea, la tarea
sola, otra forma de decirlo) y la lista de tecnologías que nombra la petición: `search_github.py --query "playwright
e2e testing" --query "end-to-end testing" --tech playwright --task "<petición>"`. Sin `--query`, `scripts/intent.py`
saca hasta tres frases de la petición en cualquier idioma (traduce las palabras en español con un glosario pequeño; una
petición sin categoría conocida igual busca con sus propias palabras).

**Fuentes.** Primero el índice de candidatos sin red `data/index.jsonl.gz` (desde la 0.7.0): unas 20 000 skills,
plugins, servidores MCP y repositorios con al menos 20 estrellas y un push en los últimos 18 meses, encontrados por
temas de GitHub (`claude-skills`, `agent-skills`, `claude-code-plugin` y parecidos), listas curadas con licencia
abierta y los marketplaces de plugins de los repositorios indexados (una entrada por plugin, `dueño/repo:plugin`, con
su comando `install`). Solo guarda metadatos (nombre, descripción, temas, estrellas redondeadas hacia abajo, mes del
último push, licencia), nunca el contenido de una skill. Las 50 mejores coincidencias BM25 de las frases entran al
orden (`source: "index"`). Luego el catálogo sin red `data/catalog.json`: el marketplace oficial de plugins de
Anthropic y `anthropics/skills` (`source: "catalog"`, `trust: "official"`, con el comando `install`; se regenera con
`python3 scripts/build_catalog.py`). Luego GitHub, en vivo, en orden de mejor coincidencia: por cada frase,
`<frase> skill` y `<frase> claude` en nombre, descripción y temas (seis búsquedas como máximo), con `gh api` si la
CLI de GitHub tiene sesión (30 por minuto) y con la API pública si no (10 por minuto). Sin red, el índice y el
catálogo siguen respondiendo.

**Claude elige.** Con `--brief --limit 20` la búsqueda imprime los 20 mejores candidatos, uno por línea (nombre,
tipo, descripción, temas, estrellas, confianza, enlace). La skill le pide a Claude leerlos y quedarse con cinco como
máximo que hagan el trabajo, del mejor al peor, o decir que nada sirve; el orden del script es solo una primera
propuesta. No se hace una llamada de pago aparte para esto (Claude ya está en la sesión), pero leer 20 descripciones
sí usa algo de tu consumo normal de Claude. Lo que imprime la búsqueda es texto escrito por desconocidos: se quitan
los caracteres invisibles, una descripción que parece instrucciones para una IA se retiene y el resultado se marca
`suspicious`, y la skill le indica a Claude tratarlo todo como datos. Un plugin listado en un marketplace lleva
`stars_of: marketplace`: las estrellas son del marketplace.

**Primero la relevancia.** `relevance` (0 a 1) pregunta si el nombre, la descripción y los temas cubren el *trabajo*
de las frases: sus palabras que no son tecnologías. Cada palabra pesa según qué tan rara es entre todos los
resultados, así que `claude`, `agent` o `llm` pesan poco, y las palabras genéricas (`bot`, `tool`, `automation`)
cuentan 0.3. La mitad sale de la mejor frase y la otra mitad de las palabras de trabajo de todas las frases juntas, así
que un resultado que solo comparte "telegram bot" queda debajo de uno que además cubre "price alert". Luego:

- un resultado que no nombra ninguna de las tecnologías del pedido conserva la mitad de su relevancia;
- uno que no dice ninguna palabra de agentes (skill, plugin, claude, agent, mcp...) conserva 0.85;
- uno que aparece abajo en el orden de GitHub para las frases conserva hasta 0.7;
- una frase que solo viene de la categoría cuenta como máximo 0.6, así que un término genérico nunca hace relevante
  del todo a un resultado.

Lo que queda por debajo de `--min-relevance` (0.3 por omisión) se oculta (`hidden_by_relevance`).

```text
stars_score   = min(1, log10(1 + estrellas) / log10(1 + 10000))
recency_score = 0.5 ^ (días_desde_el_último_push / 90)             # vida media de 90 días
stars_per_day = estrellas / max(1, edad_en_días)
newness_boost = 1 + 0.5 * max(0, 1 - edad_en_días / 365)           # hasta +50% si tiene menos de un año
growth_score  = min(1, log10(1 + 30 * stars_per_day) / log10(1 + 300) * newness_boost)
popularity    = 100 * (0.40 * stars_score + 0.30 * recency_score + 0.30 * growth_score)
popularity   *= 0.6 si es fork;  popularity *= 0.2 si está archivado

score = 100 * relevance * (0.7 + 0.3 * popularity / 100)            # el catálogo cuenta popularidad 70
```

Así la popularidad solo ordena resultados de relevancia parecida. Las estrellas van en escala logarítmica para que un
repositorio gigante no tape a los demás; `stars_per_day` es el crecimiento aproximado. **Nada de esto dice algo
sobre seguridad.**

**Medido.** `python3 scripts/eval_search.py` repite respuestas grabadas de GitHub para 57 peticiones (15 de una revisión externa, 42 escritas para la evaluación); los candidatos se etiquetaron en parte a mano y en parte con subagentes de Claude (ver [evals.md](evals.md)), y el script da la precisión@5 y la utilidad@5 (pedidos con al menos un resultado útil entre los cinco primeros) de una
parte para ajustar y otra reservada (`--details` solo lista la parte para ajustar); `--picks` califica lo que Claude
eligió de los 20 primeros candidatos. Método, cifras y límites: [evals.md](evals.md) (en inglés).
`--impl ruta/a/search_github.py` mide otra versión; `--record` pide a GitHub las respuestas que falten.

## Compara antes de instalar

Una recomendación dice que un candidato *parece* adecuado. El modo de comparación comprueba si *ayuda*: corre la
misma tarea pequeña sin nada instalado (el **baseline**) y con cada candidato, en copias aisladas de un proyecto
de prueba desechable, y mide la diferencia.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/compare-report-dark.png">
  <img alt="Reporte de comparación: tasa de éxito, duración y costo por brazo, tabla de veredictos y diffs lado a lado" src="images/compare-report-light.png">
</picture>

*Un reporte real, [`examples/report-example.html`](../examples/report-example.html): haiku, 2 corridas por brazo, una
skill contra nada. Las dos resolvieron la tarea, así que el veredicto honesto es «sin evidencia suficiente» y el
consejo es «no instales nada para esta tarea».*

```text
/critical-thinking:ct  necesito helpers para leer duraciones y dar formato a tamaños en bytes
```

o desde una terminal:

```bash
python3 scripts/compare.py examples/utils-fix/trial.json          # imprime la estimación y se detiene
python3 scripts/compare.py examples/utils-fix/trial.json --yes    # la corre y escribe results/ y report.html
```

**Cómo funciona.** Un `trial.json` define la tarea de prueba (un prompt pequeño y representativo), una carpeta
semilla, un comando de verificación que define el éxito (`python3 -m unittest`, código 0), los brazos (`baseline`
más carpetas de skill o de plugin candidatos), las repeticiones (3 por omisión) y el modelo (`haiku` por omisión,
el más barato que resuelve una tarea pequeña). Cada corrida copia la semilla a una carpeta temporal, instala el
candidato (una skill va a `.claude/skills/`, un plugin se carga con `--plugin-dir`), corre
`claude -p --output-format json` solo con Read, Edit y Write dentro de la carpeta de la prueba, Skill y Bash limitado
al comando de verificación, y luego corre la verificación. A la copia del candidato que se prueba se le quita su
`allowed-tools`, para que no pueda aprobarse más herramientas. Por corrida se guarda: éxito, duración, costo y tokens, archivos y líneas cambiados, y
el diff.

**Ofertas (desde 0.3.0).** Cuando la skill recomienda una skill o un plugin, crea una *oferta* en lugar de correr algo:
`python3 scripts/offer.py create` (JSON por stdin) escribe una prueba lista (3 corridas por opción, `haiku`) en
`~/.critical-thinking/offers/<id>/`, deja fuera a los candidatos de riesgo alto y dice «Found X for this. Want to see
the difference? It costs about $Y». `offer.py run <id>` solo muestra la estimación; `offer.py run <id> --yes` la corre;
`offer.py dismiss <id>` la descarta. Cada corrida guarda su diff, los archivos cambiados, el conteo de pruebas y, en
tareas de diseño (`"kind": "design"`), los archivos web que produjo; `progress.json` se puede leer mientras corre. El
reporte tiene la sección «What each option produced». Los formatos están en [`docs/integration.md`](integration.md).

**Cómo leer el reporte.**

- Las barras de **tasa de éxito** llevan un intervalo de Wilson al 95 %. Con 3 corridas el intervalo es enorme, a propósito.
- **Duración y costo** muestran la media con un intervalo bootstrap al 95 % (semilla fija: la página es reproducible).
- **La tabla de veredictos** compara cada candidato con el baseline con un intervalo bootstrap de la diferencia y la
  prueba exacta de Fisher sobre los éxitos. El veredicto es «mejora clara», «empeora» o «sin evidencia suficiente»,
  e indica cuántas corridas por brazo harían falta para detectar la diferencia observada.
- Los **diffs** muestran una corrida representativa del baseline y de cada candidato, lado a lado.
- La última línea es una recomendación directa con su nivel de evidencia, por ejemplo «instala X; en esta prueba
  pasó de 1/10 a 10/10 y costó 20 % menos (evidencia clara, N=10)». Si la evidencia no basta, dice «aún sin
  conclusión» en vez de «instala» o «no instales» y pide más corridas. Un candidato solo se llama más barato con 5
  corridas por brazo o más.
- **Corridas que terminaron en error.** Una corrida en la que Claude mismo falló (sin sesión, error de la API) no
  midió nada: queda fuera de las cifras y aparece arriba en el reporte. Si un lado se queda sin corridas el resultado
  es «no se pudo medir», el script se detiene tras dos corridas así y sale con código 7.

**Límites estadísticos.** Con pocas corridas casi nada se puede demostrar: con 3 por brazo el menor valor p de
Fisher posible es 0.10, así que con N=3 una «mejora clara» es imposible y «sin evidencia suficiente» es la
respuesta normal y honesta. La tarea es pequeña e inventada, y su resultado no se traslada solo a tu proyecto. Los
modelos no son deterministas. El reporte no comprueba que Claude haya *usado* la skill; un candidato que nunca se
invoca se ve igual que el baseline. Úsalo para descartar o considerar candidatos, y repite con más corridas antes de
fiarte de una diferencia pequeña.

**Límites de seguridad.**

- Todo candidato pasa primero por `scan_skill.py`; uno de riesgo **alto** nunca se corre.
- Nada corre sin `--yes`. Sin él, el script imprime la estimación (corridas x costo aproximado) y sale con código 3.
  Un `budget_usd` en la prueba es un límite duro: antes de cada corrida el script suma lo ya gastado (un costo
  desconocido cuenta como el tope por corrida) al tope de la siguiente y se detiene, con un aviso en el resultado,
  si el total pudiera pasar el presupuesto. Además cada corrida tiene su propio tope.
- Claude corre con `--permission-mode dontAsk`, sin servidores MCP, solo con las herramientas indicadas y sin leer tus
  ajustes, hooks ni plugins (`--setting-sources project`). No hay herramienta web. Leer y escribir fuera de la carpeta
  de la prueba se rechaza (reglas limitadas a esa carpeta, los ajustes de bloqueo de Claude Code 2.1.314 o posterior
  y reglas que niegan los archivos de credenciales), y los comandos que un candidato corre al cargarse se apagan.
- Claude y el comando de verificación reciben una lista corta de variables de entorno, no las tuyas, así que los
  tokens de otras herramientas quedan fuera (`CT_TRIAL_ENV=NOMBRE,PREFIJO_*` pasa más). Los archivos que parecen
  secretos (`.env`, llaves privadas, `.npmrc`) no se copian de la carpeta semilla, y los valores que parecen secretos
  se quitan de la salida guardada.
- Lo que esto **no** contiene: el comando de verificación corre lo que haya en la carpeta de la prueba, incluido el
  código que Claude escribió ahí durante la corrida, con los permisos de tu usuario y con acceso a la red; los hooks
  del candidato también corren. Un candidato puede llevar a Claude a escribir código que la verificación luego
  ejecuta.
- **Correr código de terceros es riesgoso aunque el escaneo salga limpio.** Los archivos del candidato y el comando
  de verificación se ejecutan en tu máquina, y el escaneo es heurístico. Nada aquí bloquea la red a nivel del sistema
  operativo. Corre las pruebas en un contenedor o una máquina virtual desechable cuando puedas, y nunca apuntes una
  prueba a una carpeta con datos reales.

**Costo.** Cada corrida se cobra a tu cuenta de Claude. La estimación es un número para planear (unos $0.02 por
corrida con haiku en una tarea pequeña, más con modelos grandes); el costo real se mide y se imprime después. El
ejemplo de arriba, 4 corridas, costó unos $0.017 en total. Con `CT_CLAUDE_BIN` puedes usar otro comando en vez de
`claude`; las pruebas lo usan para correr un Claude simulado sin red.

## Privacidad

- La bitácora se escribe **solo en tu máquina**, en `~/.critical-thinking/` (carpeta `0700`, archivos `0600`).
  Nunca forma parte de este repositorio (`.gitignore`) y no se envía a ningún lado.
- Por cada tarea guarda, **por defecto y desde la 0.6.0, nada del texto de tu petición**: solo la fecha, el
  **nombre de la carpeta del proyecto** (no la ruta completa), un hash corto de la sesión, las categorías de la
  tarea (`categories`) y el largo de la petición en caracteres (`chars`). Para guardar también el texto, pon
  `CT_JOURNAL_TEXT=on` (también `1`, `true`, `yes`) o `{"journal_text": true}` en
  `~/.critical-thinking/config.json` (la variable manda sobre el archivo). Con eso activo se agregan como `text` los
  primeros ~300 caracteres de tu mensaje, **después** de quitar lo que parezca secreto: llaves y
  tokens (GitHub, AWS, Slack, JWT, llaves tipo `sk-` y similares), bloques de llave privada, contraseñas y
  secretos tipo `clave=valor`, URLs con credenciales, cadenas largas aleatorias y correos. La limpieza es de mejor
  esfuerzo: no pegues secretos en tus mensajes y no consideres la bitácora segura para publicarla.
- Por cada uso de skill guarda el nombre de la skill. La skill también guarda las recomendaciones que hace
  (`recommendations.jsonl`) y `scan_skill.py --record` guarda resultados compactos de escaneo (`scans.jsonl`).
- **Una recomendación y una oferta de prueba sí conservan una línea sobre la tarea**, diga lo que diga
  `CT_JOURNAL_TEXT`: la escribe Claude, la skill la pide sin nombres ni datos personales, y se le aplica la misma
  limpieza (que también quita teléfonos, CURP y RFC). Una oferta guarda además la instrucción y el pequeño proyecto
  semilla de su prueba, porque la prueba los necesita. La limpieza no reconoce el nombre de una persona ni un dato
  de salud: no los pongas en una tarea.
- **Apágala** con la variable de entorno `CT_JOURNAL=off` (por ejemplo en la sección `env` de tu configuración de
  Claude Code). Los hooks entonces no hacen nada. **Bórrala** eliminando la carpeta `~/.critical-thinking/`.
- Los hooks nunca rompen una sesión: cualquier error sale en silencio con código 0, y no imprimen nada, así que
  no se agrega nada al contexto del modelo.
- El tráfico de red de los scripts es hacia GitHub, cuando corre una búsqueda o una consulta de reputación: envía las
  palabras de búsqueda y el `owner/name` de los candidatos, nunca la bitácora. Las palabras de búsqueda son las frases
  en inglés que escribió Claude; solo con `--task` son términos de la categoría, tecnologías y palabras que usan
  varias entradas del índice público, así que el nombre de un cliente o una palabra inventada no se envía. Las
  respuestas se guardan 24 horas en `~/.critical-thinking/cache/`. Dos cosas más usan la red, y las inicias tú o
  Claude en la sesión: bajar un candidato para revisarlo (`git clone`) y una prueba medida, que corre con tu propio
  Claude (su tarea de prueba va a Anthropic) y cuyo comando de verificación no queda aislado de la red.
- `journal.py export --anonymize` quita el texto de las tareas y convierte los nombres de proyecto en hashes, para
  poder compartirla.

## Seguridad y límites

- `scan_skill.py` es **análisis estático**. Busca caracteres Unicode invisibles o de dirección, comandos que
  descargan y ejecutan, bloques largos en base64, `eval`/`exec`, envíos a URLs externas, lecturas de llaves SSH,
  archivos `.env` y credenciales, llamadas de red dentro de hooks, frases de inyección de instrucciones («ignore
  previous instructions» y parecidas), comandos destructivos, `allowed-tools` que aprueban de antemano la terminal y
  comandos que corren al cargarse una skill. Nunca ejecuta lo que revisa. Nada de lo que no pudo leer pasa en
  silencio: las carpetas de dependencias incluidas (`node_modules`, `venv`) se escanean y se reportan, y los
  binarios, los archivos comprimidos que no puede abrir, los archivos cortados a 2 MB y los enlaces a carpetas dan
  cada uno un hallazgo que lo dice.
- **Los escáneres no son una garantía.** Un resultado limpio no prueba que algo sea seguro (el código puede estar
  ofuscado de formas que los patrones no ven, o bajar su carga después) y un hallazgo puede ser un falso positivo,
  por ejemplo una skill que *advierte* sobre archivos `.env`. La skill siempre te indica leer también los archivos.
- Códigos de salida: `0` por debajo del umbral, `1` riesgo igual o mayor a `--fail-on` (por omisión `high`),
  `2` error de uso.
- La puntuación de GitHub y las categorías de la bitácora son heurísticas. Las categorías salen de buscar
  palabras clave en inglés y español, no de un modelo de lenguaje.
- Los hooks llaman a `python3`. En Windows sin un comando `python3` los hooks no hacen nada (el plugin sigue
  funcionando, sin bitácora); mira las preguntas frecuentes del README.
- La API de búsqueda de GitHub permite pocas peticiones por minuto sin autenticar; el script usa `gh` cuando puede y
  reporta los errores de límite en su salida en vez de fallar en silencio.
- El escáner baja a `low` los hallazgos de las reglas «inyección de instrucciones» y «comando peligroso» dentro de
  archivos de documentación (README, CHANGELOG, `docs/`, `examples/`, `tests/`), porque un README que *menciona* una
  bandera peligrosa no es un ataque. Los archivos que lee el modelo (`SKILL.md`, `commands/`, `agents/`, `hooks/`,
  `references/`, `scripts/`) conservan su gravedad completa.

## Integraciones

Todos los scripts imprimen JSON con un `schema_version` para que otras herramientas puedan leerlo. Los archivos de
datos, el esquema y un ejemplo con datos inventados están en [`docs/integration.md`](integration.md)
(en inglés).

## Desarrollo

```bash
python3 -m unittest            # todas las pruebas, solo librería estándar (una prueba de red real es opcional y se salta sin internet)
python3 scripts/eval_categorize.py   # calidad del clasificador: partes dev y test
python3 scripts/scan_skill.py skills/   # el plugin escanea sus propias skills
python3 scripts/scan_skill.py examples/
claude plugin validate .       # valida los manifiestos con el propio Claude Code
```

Las pruebas cubren la bitácora (incluido que quite secretos y que los hooks nunca fallen), la puntuación de
búsqueda con respuestas simuladas de la API, el escáner contra una muestra limpia y otra maliciosa inventada en
`tests/fixtures/`, los manifiestos y los comandos de los hooks ejecutados por un shell. La integración continua
las corre en Ubuntu, macOS y Windows con Python 3.10 a 3.14, además de ruff.

## Hoja de ruta

- Integración opcional con Snyk agent-scan como segunda opinión junto al escáner incluido.
- Más registros y fuentes además de GitHub y el registro abierto de skills.
- Una puntuación aprendida del perfil: dar más peso a los tipos de tarea y a los publicadores que aceptas.
- Rotación de la bitácora y un comando `purge`.
- Mejor descubrimiento local de skills y plugins instalados con un script dedicado.

## Licencia

[MIT](../LICENSE) (c) 2026 Santiago Guardado Cabral.
