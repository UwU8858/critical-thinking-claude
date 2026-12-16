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

*Un reporte real ([ábrelo](examples/report-example.html)): la misma tarea sin nada y con una skill. Ambas la
resolvieron, así que el veredicto honesto es «sin evidencia suficiente».*

## Instalación

```text
/plugin marketplace add UwU8858/critical-thinking-claude
/plugin install critical-thinking@critical-thinking-claude
```

Necesita Python 3.10+ (ninguna otra dependencia). Luego di qué quieres construir, o corre
`/critical-thinking:ct <tu tarea>`.

## Un ejemplo real

Petición: *«traduce los subtítulos de mi video al inglés»*. Se detecta como `translation` + `media`, se busca en
inglés y la respuesta se ve así (estrellas al 2026-12-15):

```text
1. notivn/AIEVv2          151 estrellas, MIT, push hace 6 días, organización  confianza: established  relevancia 0.94
   Edición de video con IA: Claude dirige HyperFrames y Remotion ...
2. jianshuo/claude-skills 150 estrellas, MIT, push hace 3 días, persona       confianza: established  relevancia 0.88
   13 skills de Claude Code para producción de video (transcribir / traducir / doblar / subtítulos ...)
3. equalang/equalang-skill 84 estrellas, Apache-2.0, push hace 6 semanas, org confianza: emerging     relevancia 0.82
(16 ocultos: confianza menor a «emerging»; 14 ocultos: no tienen que ver con la petición)
Siguiente: escanear cada uno y ofrecer una prueba contra no usar nada (unos $0.18 con 3 corridas cada uno).
Nada corre y nada se gasta hasta que digas que sí.
```

El escáner es heurístico, no una garantía: el plugin también te indica leer los archivos.

## Preguntas frecuentes

**¿Gasta dinero?** Solo una prueba medida, y solo después de que digas que sí (`--yes`). Primero muestra la
estimación y se detiene antes de que la siguiente corrida pueda pasar el presupuesto.

**GitHub dice «rate limit».** La búsqueda sin sesión permite 10 peticiones por minuto. Entra con `gh auth login` (el
plugin usa entonces `gh`, 30 por minuto) o define `GITHUB_TOKEN`. Las respuestas se guardan 24 horas.

**Windows dice que no encuentra `python3`.** Los hooks y scripts llaman a `python3`; instala Python 3.10+ y haz que
`python3` exista (o usa `python` en los comandos). Sin eso el plugin funciona igual, solo que la bitácora queda
vacía. Las pruebas y el escáner corren en Windows en CI; ahí no se salta nada.

**La bitácora está vacía.** Los hooks la escriben solo después de usar Claude Code con el plugin activo, y no si
`CT_JOURNAL=off`. Corre `python3 scripts/journal.py summary` para comprobarlo.

**¿Por qué un plugin oficial sale «high»?** El escáner lee texto, no intención: un prompt de revisión de código que
dice «sin informar al usuario» puede parecer una inyección. Baja los hallazgos dentro de README y docs y te avisa
cuando una fuente oficial sale marcada. Lee el hallazgo antes de decidir, o
[reporta un falso positivo](https://github.com/UwU8858/critical-thinking-claude/issues/new?template=scanner_false_positive.yml).

**¿Manda mis prompts a algún lado?** No. La bitácora se queda en `~/.critical-thinking/` sin secretos. A GitHub solo
van palabras de búsqueda en inglés y `owner/name`.

## Enlaces

[Referencia técnica](docs/reference.es.md) | [Glosario](docs/glossary.md) | [Formatos de datos](docs/integration.md) |
[Changelog](CHANGELOG.md) | [Seguridad](SECURITY.md) | [Contribuir](CONTRIBUTING.md) | [Licencia MIT](LICENSE)
