# Glossary / Glosario

Eight words are enough. The JSON files keep their original field names (for example `offer`, `trial`, `arm`), so
this table also tells you what each one means in plain words.

| Word | Plain meaning | En espanol |
| --- | --- | --- |
| **candidate** | a skill, plugin or repository that might solve your task | candidato |
| **test** (JSON: `trial`) | a small measured run: the same task with nothing installed and with each candidate | prueba |
| **offer** | a saved test that has not run yet; it only runs after you say yes | oferta |
| **baseline** (JSON: `arm` named `baseline`) | the "using nothing" side of a test | base: sin instalar nada |
| **risk** | what the static scanner found in a candidate: none, low, medium, high (`null` = not scanned) | riesgo |
| **trust** | how established a repository is: official, established, emerging, unknown, stale | confianza |
| **relevance** | how well a search result matches your request, 0 to 1 | relevancia |
| **journal** | the local notes of your tasks and skill use, on your machine only | bitacora |

A scanner result is a heuristic, not a guarantee. Trust and stars say how popular something is, not that it is safe.
