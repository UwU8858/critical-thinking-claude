# Glossary

[En español](glossary.es.md)

Eleven words are enough, and only one of them is about running things: **test**. The JSON files keep their original field names (for example `offer`, `trial`, `arm`), so
this table also tells you what each one means in plain words.

| Word | Plain meaning | En español |
| --- | --- | --- |
| **candidate** | a skill, plugin or repository that might solve your task | candidato |
| **test** (JSON: `trial`) | a small measured run: the same task with nothing installed and with each candidate | prueba |
| **offer** | a saved test that has not run yet; it only runs after you say yes | oferta |
| **side** (JSON: `arm`) | one of the things compared in a test: nothing installed, or one candidate | lado de la prueba |
| **baseline** (JSON: `arm` named `baseline`) | the "using nothing" side of a test | base: sin instalar nada |
| **result** (JSON: `verdict`) | what the test concluded: `clear_improvement`, `worse`, `insufficient` (shown as "not enough evidence") or `not_measured` (Claude itself failed, so nothing was measured) | resultado |
| **evidence** | how many runs back the result; few runs give "not enough evidence" instead of a guess | evidencia |
| **risk** | what the static scanner found in a candidate: none, low, medium, high (`null` = not scanned) | riesgo |
| **trust** | how established a repository is: official, established, emerging, unknown, stale | confianza |
| **relevance** | how well a search result matches your request, 0 to 1 | relevancia |
| **journal** | the local notes of your tasks and skill use, on your machine only | bitácora |

A scanner result is a heuristic, not a guarantee. Trust and stars say how popular something is, not that it is safe.
