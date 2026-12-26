# critical-thinking-claude

[![tests](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml/badge.svg)](https://github.com/UwU8858/critical-thinking-claude/actions/workflows/tests.yml)
[![release](https://img.shields.io/github/v/release/UwU8858/critical-thinking-claude)](https://github.com/UwU8858/critical-thinking-claude/releases)
[![licencia: MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](LICENSE)
![python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)

**Piensa antes de construir.** Un plugin de Claude Code que, antes de que construyas algo, revisa si ya existe una
skill, un plugin o un repositorio que lo resuelva.
Escanea cada candidato en busca de patrones riesgosos y muestra sus estrellas y su nivel de confianza, así que no se
te ofrece nada desconocido. También puede probar un candidato contra no usar nada, con estadística honesta, antes de
que lo instales.

[Read in English](README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/compare-report-dark.png">
  <img alt="Reporte de la prueba: tasa de éxito, duración y costo con y sin el candidato, tabla de veredictos y diffs" src="docs/images/compare-report-light.png">
</picture>

*Un reporte real (descarga [`examples/report-example.html`](examples/report-example.html) y ábrelo en tu navegador;
GitHub lo muestra como código): la misma tarea sin nada y con una skill. Ambas la resolvieron, así que el veredicto
honesto es «sin evidencia suficiente».*

## Instalación

```text
/plugin marketplace add UwU8858/critical-thinking-claude
/plugin install critical-thinking@critical-thinking-claude
```

Necesita Python 3.10+ (ninguna otra dependencia) y Claude Code 2.0.20 o posterior, la primera versión con skills
dentro de plugins (probado con 2.1). Luego di qué quieres construir, o corre `/critical-thinking:ct <tu tarea>`.

Por defecto la bitácora guarda solo el tipo de tarea, la fecha y el largo de cada petición, nunca su texto; para
guardar también una copia del texto sin secretos pon `CT_JOURNAL_TEXT=on` (o `"journal_text": true` en
`~/.critical-thinking/config.json`), y con `CT_JOURNAL=off` apagas la bitácora por completo. Una recomendación que
guardas y una prueba que se te ofrece sí conservan una línea sobre la tarea, escrita por Claude y sin secretos,
correos ni teléfonos (la prueba la necesita para correr). Una línea de la bitácora se ve así:

```json
{"v":1,"ts":"2026-12-15T10:02:11Z","type":"prompt","project":"my-app","session":"e8bc163c82","categories":["testing"],"chars":45}
```

## Un ejemplo real

Petición: *«traduce los subtítulos de mi video al inglés»*. Claude escribe búsquedas cortas en inglés
(`subtitle translation`, `translate srt subtitles`, tecnología `srt`), el plugin busca primero en un catálogo de los marketplaces
oficiales de Anthropic y luego en GitHub, ordena por relevancia antes que por estrellas, y la respuesta se ve así
(estrellas al 2026-12-15; el orden combina relevancia con popularidad, así que uno muy relevante pero inactivo
puede quedar debajo de uno popular):

```text
1. caca2331/finesub                         142 estrellas, GPL-3.0, push hace 9 días     confianza: established  relevancia 0.90
   Audio o video largo a subtítulos precisos en tu propia máquina: separación de voz, VAD + faster-whisper ...
2. VjayC/SRT-Subtitle-Translator-Validator  113 estrellas, MIT, push hace 7 meses        confianza: established  relevancia 0.95
   App de escritorio y web para traducir y validar subtítulos SRT con el LLM que ya usas ...
3. skychenqianhang-hub/Subtitle-translator  128 estrellas, MIT, push hace 19 días        confianza: established  relevancia 0.44
4. saidsurucu/subtitle-translator-skill      37 estrellas, sin licencia, push hace 4 meses confianza: emerging   relevancia 0.48
   Skill de Claude Code para traducir subtítulos con Codex CLI
(59 ocultos: confianza menor a «emerging»; 12 ocultos: no tienen que ver con la petición)
Siguiente: escanear cada uno y ofrecer una prueba contra no usar nada (unos $0.18 con 3 corridas cada uno).
Nada corre y nada se gasta hasta que digas que sí.
```

El escáner es heurístico, no una garantía: el plugin también te indica leer los archivos.

## Preguntas frecuentes

**¿Gasta dinero?** Solo una prueba medida, y solo después de que digas que sí (`--yes`). Primero muestra la
estimación y se detiene antes de que la siguiente corrida pueda pasar el presupuesto. Buscar y elegir usan tu
consumo normal de Claude, como cualquier otra petición: Claude lee hasta 20 descripciones cortas y los archivos de
los candidatos que conserva.

**¿De quién son las estrellas?** Un repositorio muestra las suyas. Un plugin que aparece dentro de un marketplace
muestra las estrellas del marketplace que lo lista, y la respuesta lo dice (`stars_of: marketplace`).

**GitHub dice «rate limit».** La búsqueda sin sesión permite 10 peticiones por minuto. Entra con `gh auth login` (el
plugin usa entonces `gh`, 30 por minuto) o define `GITHUB_TOKEN`. Las respuestas se guardan 24 horas.

**Windows dice que no encuentra `python3`.** Los hooks y scripts llaman a `python3`; instala Python 3.10+ y haz que
`python3` exista (o usa `python` en los comandos). Sin eso el plugin funciona igual, solo que la bitácora queda
vacía. Las pruebas y el escáner corren en Windows en CI; ahí se saltan las pruebas de los hooks de shell y de
permisos de archivo POSIX (los hooks son Python y corren igual).

**La bitácora está vacía.** Los hooks la escriben solo después de usar Claude Code con el plugin activo, y no si
`CT_JOURNAL=off`. Corre `python3 scripts/journal.py summary` para comprobarlo.

**¿Por qué un plugin oficial sale «high»?** El escáner lee texto, no intención: un prompt de revisión de código que
dice «sin informar al usuario» puede parecer una inyección. Baja los hallazgos dentro de README y docs y te avisa
cuando una fuente oficial sale marcada. Lee el hallazgo antes de decidir, o
[reporta un falso positivo](https://github.com/UwU8858/critical-thinking-claude/issues/new?template=scanner_false_positive.yml).

**¿Manda mis prompts a algún lado?** No. La bitácora se queda en `~/.critical-thinking/` y por defecto ni siquiera
guarda el texto (ver Instalación). A GitHub solo van las palabras cortas de búsqueda en inglés y `owner/name`. Una
prueba medida corre con tu propio Claude, así que su pequeña tarea de prueba va a Anthropic como cualquier otra
corrida de Claude.

**¿Qué tan buena es la búsqueda?** Medida en 23 peticiones reservadas, nunca usadas para ajustar: **al menos un
resultado útil en el top 5: 100 %** (23 de 23) cuando Claude elige entre los 20 primeros candidatos, 96 % con el
orden del script solo; precisión@5 0.70. Es una muestra chica y la elección de Claude se midió una vez. Lo «útil»
se juzgó por la descripción de cada candidato, sin instalarlo, y en parte lo calificaron subagentes de Claude; las
elecciones de Claude se grabaron con los candidatos de la versión 0.7.0. Método y límites en
[docs/evals.md](docs/evals.md) (en inglés). CI falla si la cifra grabada baja.

## Enlaces

[Referencia técnica](docs/reference.es.md) | [Glosario](docs/glossary.es.md) |
[Formatos de datos](docs/integration.md) (en inglés) | [Changelog](CHANGELOG.md) (en inglés) |
[Seguridad](SECURITY.md) (en inglés) | [Contribuir](CONTRIBUTING.md) (en inglés) | [Licencia MIT](LICENSE)

Proyecto independiente: no está afiliado a Anthropic ni cuenta con su respaldo. «Claude» es una marca de Anthropic.
El nivel de confianza `official` solo significa «publicado por Anthropic o listado en uno de sus marketplaces».
