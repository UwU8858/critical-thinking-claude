#!/usr/bin/env python3
"""What is the user asking for, in the English words a repository would use? Search phrases from a request.

The best search phrases are written by Claude itself (the skill asks it for 2 or 3 short English queries and the
technologies the request names, and passes them as ``--query`` and ``--tech``). This module is the fallback when only
the request is available, in Spanish, English or both, and it never needs a model:

* **technologies** the request names: a general list of frameworks, services and formats (``TECH``) plus words that
  look technical (``next.js``, ``k8s``, upper-case acronyms such as ``RAG`` or ``WCAG``);
* **content words** in English: English words are kept as they are; Spanish words are translated with a small
  general dictionary of software and office work (``ES_EN``); anything else is dropped, because a word GitHub cannot
  match only empties the search;
* **phrases** of two or three of those words, most specific first: technology plus job, then the job alone.

Nothing here is tuned to particular requests: the word lists are general vocabulary, and the evaluation in
``scripts/eval_search.py`` keeps a held-out part that is never used to adjust them.

Python 3.10+, standard library only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import classify  # noqa: E402  (sibling module)

MAX_PHRASES = 3

# Frameworks, languages, services, platforms and file formats. One or two words, lower case, without accents.
TECH = frozenset(
    """
    python javascript typescript node node.js nodejs deno bun go golang rust java kotlin swift swiftui objective-c c++
    c# csharp dotnet .net php ruby rails elixir phoenix scala haskell clojure dart lua perl r julia matlab bash zsh
    powershell sql nosql graphql grpc rest websocket websockets html css scss sass tailwind tailwindcss bootstrap
    react react-native vue nuxt svelte sveltekit angular next next.js nextjs remix astro gatsby solid qwik htmx jquery
    vite webpack esbuild babel eslint prettier storybook redux zustand three.js threejs d3 chart.js recharts
    express fastapi flask django laravel symfony spring nestjs hono koa gin fiber actix axum sinatra
    postgres postgresql mysql mariadb sqlite mongodb redis cassandra dynamodb firestore firebase supabase pocketbase
    neon planetscale prisma drizzle typeorm sequelize sqlalchemy mongoose pgvector pinecone chroma chromadb weaviate
    qdrant milvus elasticsearch opensearch kafka rabbitmq celery airflow dbt spark hadoop snowflake bigquery duckdb
    clickhouse pandas numpy polars scipy matplotlib seaborn plotly jupyter notebook sklearn scikit-learn pytorch
    tensorflow keras huggingface transformers xgboost langchain langgraph llamaindex crewai autogen openai anthropic
    claude gpt chatgpt gemini ollama llama mistral whisper elevenlabs stable-diffusion midjourney comfyui mcp rag llm
    docker dockerfile compose kubernetes k8s helm terraform pulumi ansible vagrant nginx apache caddy traefik
    github gitlab bitbucket git jenkins circleci argo argocd prometheus grafana datadog sentry opentelemetry
    aws azure gcp lambda ec2 s3 eks ecs cloudflare vercel netlify render heroku fly.io railway digitalocean
    stripe paypal shopify woocommerce wordpress webflow wix squarespace magento mercadolibre amazon ebay etsy
    notion obsidian slack discord telegram whatsapp twilio sendgrid mailchimp gmail outlook calendar zoom teams
    jira confluence linear asana trello trello clickup airtable hubspot salesforce zendesk intercom figma canva
    sketch framer miro youtube tiktok instagram linkedin twitter facebook reddit spotify twitch
    expo flutter ionic capacitor electron tauri android ios xcode testflight jetpack unity godot unreal pygame
    playwright puppeteer selenium cypress jest vitest mocha pytest unittest junit rspec testcontainers k6 locust
    beautifulsoup scrapy crawlee firecrawl ffmpeg opencv imagemagick pillow obs blender
    pdf docx xlsx pptx csv json yaml xml markdown latex epub srt svg png jpg webp mp3 mp4 wav
    excel word powerpoint sheets google-sheets google-docs google-drive drive dropbox onedrive sharepoint
    oauth jwt saml sso ldap keycloak auth0 clerk okta owasp wcag a11y i18n l10n seo cfdi exif
    home-assistant homeassistant zigbee mqtt arduino raspberry esp32 chrome firefox safari webextension
    openapi swagger postman insomnia grafana loki vault consul nomad
    """.split()
)

# Two-word technologies, written as tokens after normalization. They become one search word with a space.
TECH_PAIRS = frozenset(
    {
        "github actions",
        "react native",
        "home assistant",
        "google sheets",
        "google docs",
        "google drive",
        "google calendar",
        "google maps",
        "google analytics",
        "google ads",
        "mercado libre",
        "next js",
        "node js",
        "vue js",
        "chrome extension",
        "browser extension",
        "app store",
        "play store",
        "hugging face",
        "stable diffusion",
        "ruby on",
        "spring boot",
        "unreal engine",
        "power bi",
        "visual studio",
        "vs code",
    }
)

# Spanish -> English for common words of software, office and online work. General vocabulary, not request-specific.
ES_EN: dict[str, str] = {
    # things
    "prueba": "test",
    "pruebas": "tests",
    "precio": "price",
    "precios": "prices",
    "producto": "product",
    "productos": "products",
    "factura": "invoice",
    "facturas": "invoices",
    "facturacion": "invoicing",
    "recibo": "receipt",
    "recibos": "receipts",
    "correo": "email",
    "correos": "email",
    "boletin": "newsletter",
    "pagina": "page",
    "paginas": "pages",
    "sitio": "website",
    "tienda": "store",
    "ventas": "sales",
    "venta": "sales",
    "cliente": "customer",
    "clientes": "customers",
    "usuario": "user",
    "usuarios": "users",
    "grafica": "chart",
    "graficas": "charts",
    "grafico": "chart",
    "graficos": "charts",
    "tabla": "table",
    "tablas": "tables",
    "hoja": "spreadsheet",
    "hojas": "spreadsheet",
    "calculo": "spreadsheet",
    "datos": "data",
    "base": "database",
    "documento": "document",
    "documentos": "documents",
    "documentacion": "documentation",
    "presentacion": "presentation",
    "presentaciones": "presentations",
    "diapositivas": "slides",
    "resumen": "summary",
    "resumenes": "summaries",
    "informe": "report",
    "reporte": "report",
    "reportes": "reports",
    "contrato": "contract",
    "contratos": "contracts",
    "contabilidad": "accounting",
    "contable": "accounting",
    "nomina": "payroll",
    "inventario": "inventory",
    "pago": "payment",
    "pagos": "payments",
    "cobro": "billing",
    "cobros": "billing",
    "suscripcion": "subscription",
    "suscripciones": "subscriptions",
    "calendario": "calendar",
    "agenda": "calendar",
    "cita": "appointment",
    "citas": "appointments",
    "juntas": "meetings",
    "junta": "meeting",
    "reunion": "meeting",
    "reuniones": "meetings",
    "grabacion": "recording",
    "grabaciones": "recordings",
    "audio": "audio",
    "audios": "audio",
    "sonido": "audio",
    "ruido": "noise",
    "volumen": "volume",
    "voz": "voice",
    "video": "video",
    "videos": "video",
    "imagen": "image",
    "imagenes": "images",
    "foto": "photo",
    "fotos": "photos",
    "subtitulos": "subtitles",
    "miniatura": "thumbnail",
    "miniaturas": "thumbnails",
    "silencios": "silence",
    "traduccion": "translation",
    "idioma": "language",
    "idiomas": "languages",
    "ingles": "english",
    "espanol": "spanish",
    "portugues": "portuguese",
    "frances": "french",
    "aleman": "german",
    "localizacion": "localization",
    "seguridad": "security",
    "vulnerabilidades": "vulnerabilities",
    "vulnerabilidad": "vulnerability",
    "contrasenas": "passwords",
    "contrasena": "password",
    "llaves": "keys",
    "secretos": "secrets",
    "inyeccion": "injection",
    "dependencias": "dependencies",
    "permisos": "permissions",
    "error": "error",
    "errores": "errors",
    "fallo": "failure",
    "falla": "failure",
    "rendimiento": "performance",
    "memoria": "memory",
    "servidor": "server",
    "servidores": "servers",
    "despliegue": "deployment",
    "contenedor": "container",
    "contenedores": "containers",
    "respaldo": "backup",
    "respaldos": "backups",
    "monitoreo": "monitoring",
    "alertas": "alerts",
    "alerta": "alert",
    "aviso": "notification",
    "avisos": "notifications",
    "notificaciones": "notifications",
    "notificacion": "notification",
    "rama": "branch",
    "ramas": "branches",
    "revision": "review",
    "cambios": "changes",
    "codigo": "code",
    "componentes": "components",
    "componente": "component",
    "pantalla": "screen",
    "pantallas": "screens",
    "diseno": "design",
    "estilos": "styles",
    "formulario": "form",
    "formularios": "forms",
    "tablero": "dashboard",
    "panel": "dashboard",
    "boton": "button",
    "botones": "buttons",
    "menu": "menu",
    "inicio": "home",
    "sesion": "session",
    "autenticacion": "authentication",
    "registro": "signup",
    "aplicacion": "app",
    "aplicaciones": "apps",
    "movil": "mobile",
    "moviles": "mobile",
    "celular": "mobile",
    "juego": "game",
    "juegos": "games",
    "bot": "bot",
    "agente": "agent",
    "agentes": "agents",
    "modelo": "model",
    "modelos": "models",
    "manuales": "manuals",
    "manual": "manual",
    "preguntas": "questions",
    "respuestas": "answers",
    "conocimiento": "knowledge",
    "busqueda": "search",
    "buscador": "search",
    "enlaces": "links",
    "noticias": "news",
    "articulos": "articles",
    "resenas": "reviews",
    "competidores": "competitors",
    "competencia": "competitors",
    "mercado": "market",
    "marca": "brand",
    "publicaciones": "posts",
    "anuncios": "ads",
    "anuncio": "ad",
    "campana": "campaign",
    "campanas": "campaigns",
    "redes": "social",
    "lanzamiento": "launch",
    "encuesta": "survey",
    "encuestas": "survey",
    "entrevista": "interview",
    "entrevistas": "interviews",
    "usabilidad": "usability",
    "accesibilidad": "accessibility",
    "casa": "home",
    "luces": "lights",
    "tareas": "tasks",
    "tarea": "task",
    "archivos": "files",
    "archivo": "file",
    "carpeta": "folder",
    "carpetas": "folders",
    "plantilla": "template",
    "plantillas": "templates",
    "firma": "signature",
    "borradores": "drafts",
    "borrador": "draft",
    "seguimiento": "follow-up",
    "comentarios": "comments",
    "migracion": "migration",
    "migraciones": "migrations",
    "esquema": "schema",
    "consulta": "query",
    "consultas": "queries",
    "dashboard": "dashboard",
    "tendencia": "trend",
    "tendencias": "trends",
    "estadisticas": "statistics",
    "pronostico": "forecast",
    "extension": "extension",
    "navegador": "browser",
    # actions
    "probar": "test",
    "depurar": "debug",
    "depura": "debug",
    "depuralo": "debug",
    "arreglar": "fix",
    "arregla": "fix",
    "corregir": "fix",
    "corrige": "fix",
    "traducir": "translate",
    "traduce": "translate",
    "traduceme": "translate",
    "transcribir": "transcribe",
    "transcribe": "transcribe",
    "resumir": "summarize",
    "resume": "summarize",
    "convertir": "convert",
    "convierte": "convert",
    "pasar": "convert",
    "extraer": "extract",
    "extrae": "extract",
    "sacar": "extract",
    "saca": "extract",
    "raspar": "scrape",
    "scrapear": "scrape",
    "monitorear": "monitor",
    "monitorea": "monitor",
    "vigilar": "monitor",
    "rastrear": "track",
    "descargar": "download",
    "descarga": "download",
    "bajar": "download",
    "baja": "download",
    "subir": "upload",
    "publicar": "publish",
    "desplegar": "deploy",
    "despliega": "deploy",
    "automatizar": "automate",
    "automatiza": "automate",
    "programar": "schedule",
    "generar": "generate",
    "genera": "generate",
    "redactar": "write",
    "redacta": "write",
    "escribir": "write",
    "escribe": "write",
    "comparar": "compare",
    "compara": "compare",
    "revisar": "review",
    "revisa": "review",
    "analizar": "analyze",
    "analiza": "analyze",
    "limpiar": "clean",
    "limpia": "clean",
    "normaliza": "normalize",
    "normalizar": "normalize",
    "quitar": "remove",
    "quita": "remove",
    "eliminar": "remove",
    "recortar": "trim",
    "recorta": "trim",
    "refactorizar": "refactor",
    "refactoriza": "refactor",
    "documentar": "document",
    "documenta": "document",
    "optimizar": "optimize",
    "optimiza": "optimize",
    "cobrar": "billing",
    "enviar": "send",
    "envia": "send",
    "mandar": "send",
    "manda": "send",
    "guardar": "save",
    "guarda": "save",
    "buscar": "search",
    "busca": "search",
    "investigar": "research",
    "investiga": "research",
    "conectar": "connect",
    "conecto": "connect",
    "integrar": "integrate",
    "integra": "integrate",
    "auditar": "audit",
    "audita": "audit",
    "simular": "simulate",
    "simula": "simulate",
    "localizar": "localize",
    "prender": "turn on",
    "prendan": "turn on",
}

# English words that say nothing about the job (on top of classify's request stop words).
EN_STOP = frozenset(
    """
    a an the and or but if then so of to in on at by for from with without into onto over under about as is are was
    were be been being am do does did done have has had having i me my mine we our us you your yours he she it its they
    them their this that these those there here what which who whom whose when where why how all any each every some
    no not only also just very too more most much many few lot lots can could should would will shall may might must
    want wants need needs needed please help helps make makes made build builds create creates get gets got let lets
    use uses using used add adds like such one two three ten new old good best better nice really thing things stuff
    way ways something anything everything someone time times day days week weeks month months year years
    ok okay hey hi hello thanks thank sure maybe still already again even ever never always now today tomorrow
    up down out off then than via per etc e.g i.e vs versus already let's i'm i've it's don't doesn't can't won't
    write give show tell find keep take put set run go goes going work works working start try tries
    """.split()
)

# Spanish words that carry no job (articles, pronouns, fillers). Unknown Spanish words are dropped anyway; this list
# only stops them from being mistaken for English or technical words.
ES_STOP = frozenset(
    """
    el la los las un una unos unas de del al a en con sin por para que y o u e ni pero si no mi mis tu tus su sus
    me te se le les lo nos este esta estos estas ese esa esos esas aqui alli todo todos toda todas cada otro otra
    muy mas menos ya aun tambien como cuando donde quien cual cuales porque pues entonces solo bien mal hay es son
    era fue ser estar esta estan tengo tiene tienen tenemos quiero quieres necesito necesita puedes podrias ayudame
    ayuda hazme haz hacer arma armar crea crear dame dime pon ponle algo nada nuestro nuestra nuestros nuestras
    favor gracias hola dia dias diario diaria semana semanal mes meses ano anos hoy manana siempre nunca paso
    unas unos tipo cosa cosas forma manera bonito bonita bueno buena mejor peor
    """.split()
)

# Verbs that say what to do but not what the thing is: kept for ranking, left out of search phrases.
GENERIC_ACTIONS = frozenset(
    """
    write generate convert review compare connect turn read update remove create apply track fix produce suggest
    recommend assign save send integrate search document analyze clean optimize publish upload download make build
    implement improve check explain show organize automate set setup configure handle support expose exposes
    tracks renames spin polite existing safely weekly daily internal local small simple quick aimed proper
    app apps project projects system code page pages script scripts tool tools file files fails data company
    thing things stuff work job jobs folder folders version
    """.split()
)

# English words of software and office work, besides the translations above: lets an English word inside a Spanish
# request through (``quiero hacer deploy``) while unknown Spanish words are dropped.
EN_JOB = frozenset(
    """
    deploy deployment build test tests testing debug debugging bug bugs crash scraper scraping crawler webhook webhooks
    highlights highlight clipper dashboard backend frontend login signup auth api apis endpoint endpoints pipeline
    pipelines workflow workflows bot bots chatbot agent agents prompt prompts embedding embeddings vector review
    reviews commit commits merge branch release changelog docs readme template templates theme themes plugin
    script scripts cli tool tools extension server serverless cache queue cron scheduler notifications push
    subscription subscriptions checkout payments invoice invoices receipt receipts tone voice brand copy copywriting
    posts post caption captions hashtags newsletter landing pricing table form forms modal layout responsive
    dark mode accessibility contrast keyboard e2e unit integration coverage mock mocks fixtures lint linter
    refactor refactoring legacy migration monorepo code reviewer summary summaries report reports tracker tracking
    monitor monitoring alerts alert logs logging metrics tracing upload uploads parser parsing ocr tables chart charts
    vault notes note highlights bookmarks clipping
    """.split()
) | frozenset(ES_EN.values())

_ACRONYM = re.compile(r"\b[A-Z][A-Z0-9]{1,6}s?\b")


def _english_like(word: str) -> bool:
    """A word kept as English: ASCII letters, not a Spanish filler and not ending like a Spanish verb or noun."""
    if word in ES_STOP:
        return False
    if not re.fullmatch(r"[a-z][a-z0-9-]*", word):
        return False
    # Only clearly Spanish endings: "-er", "-os" or "-ar" would also drop parser, server, photos and calendar.
    return not word.endswith(("cion", "ciones", "mente", "ndo", "amos", "emos", "imos", "ados", "idos", "aron", "ieron"))


def is_spanish(text: str) -> bool:
    """Rough: more Spanish fillers than English ones."""
    words = classify.tokens(text or "")
    es = sum(w in ES_STOP or w in ES_EN for w in words)
    en = sum(w in EN_STOP for w in words)
    return es > en


def technologies(text: str) -> list[str]:
    """Technologies, services and formats the request names, in order, lower case (``next.js`` -> ``nextjs``)."""
    words = classify.tokens(text or "")
    found: list[str] = []
    skip = 0
    for i, word in enumerate(words):
        if skip:
            skip -= 1
            continue
        pair = f"{word} {words[i + 1]}" if i + 1 < len(words) else ""
        if pair in TECH_PAIRS:
            found.append(pair.replace(" js", "js"))
            skip = 1
        elif word in TECH:
            found.append(word.replace(".js", "js") if word.endswith(".js") else word)
    for acronym in _ACRONYM.findall(text or ""):
        low = acronym.lower().rstrip("s") if acronym.endswith("s") and len(acronym) > 3 else acronym.lower()
        if low not in found and low not in EN_STOP and len(low) >= 2 and low not in ("ok", "ai", "ia", "id", "ui", "ux"):
            found.append(low)
    return list(dict.fromkeys(found))


def content_words(text: str) -> list[str]:
    """English words of the job, in order: English words as written, Spanish ones translated, the rest dropped."""
    tokens = classify.tokens(text or "")
    spanish = is_spanish(text)
    tech = set(technologies(text))
    out: list[str] = []
    for i, word in enumerate(tokens):
        if word in tech or (i + 1 < len(tokens) and f"{word} {tokens[i + 1]}" in TECH_PAIRS):
            continue
        if i > 0 and f"{tokens[i - 1]} {word}" in TECH_PAIRS:
            continue
        if word.isdigit() or len(word) < 3 or word in EN_STOP:
            continue
        if word in ES_EN:
            out.append(ES_EN[word])
        elif not spanish and word not in ES_STOP and _english_like(word):
            out.append(word)
        elif spanish and re.fullmatch(r"[a-z]+", word) and word not in ES_STOP and _looks_english(word):
            out.append(word)  # an English word inside a Spanish request ("deploy", "highlights")
    # "end to end" -> e2e, the usual repository spelling
    joined = " ".join(classify.tokens(text or ""))
    if "end to end" in joined:
        out = ["e2e" if w == "end" else w for w in out]
    return list(dict.fromkeys(out))


def _looks_english(word: str) -> bool:
    """For a Spanish request: an English word of the job written as is (``deploy``, ``highlights``, ``webhook``)."""
    return word in EN_JOB or (word.endswith("s") and word[:-1] in EN_JOB)


def phrases(text: str, categories: list[str] | None = None) -> list[str]:
    """Up to ``MAX_PHRASES`` short English search phrases for a request, most specific first."""
    tech = technologies(text)
    words = [w for w in content_words(text) if w not in tech and w not in GENERIC_ACTIONS]
    cats = [c for c in (categories if categories is not None else classify.categorize(text)) if c != "other"]
    category_term = classify.SEARCH_TERMS[cats[0]][0] if cats else ""
    found: list[str] = []
    if tech:
        found.append(" ".join([tech[0]] + words[:1]) if words else tech[0])
    if len(words) >= 2:
        found.append(" ".join(words[:2]))
    elif words and not tech:
        found.append(words[0])
    if category_term:
        found.append(f"{tech[0]} {category_term}" if tech and len(found) < 2 else category_term)
    return list(dict.fromkeys(p for p in found if p))[:MAX_PHRASES]


def describe(text: str) -> dict:
    """Everything above, for ``journal.py classify`` and the search."""
    cats = classify.categorize(text)
    return {
        "technologies": technologies(text),
        "words": content_words(text),
        "phrases": phrases(text, cats),
    }


if __name__ == "__main__":
    import textio  # a sibling file; imported here so the module also loads on its own

    textio.utf8_stdout()
    import json

    print(json.dumps(describe(" ".join(sys.argv[1:])), ensure_ascii=False, indent=2))
