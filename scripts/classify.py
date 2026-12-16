#!/usr/bin/env python3
"""Task classifier for the critical-thinking journal: which kind of work is a prompt about?

No dependencies and no model. The text is lower-cased and stripped of accents (``diseño`` -> ``diseno``), cut into
tokens, and matched against a weighted rule list per category:

* a rule is a word, a stem ending in ``*`` (``prueb*`` matches ``prueba``, ``pruebas``, ``probar`` is not covered on
  purpose) or a short phrase of several of those (``base de datos``, ``pull request``). ``<num>`` matches a number.
* ``STRONG`` rules (weight 1.0) are enough on their own; ``WEAK`` rules (weight 0.5) need a second distinct one.
  A negative weight lowers the score (``pdf`` makes ``pagina`` less likely to be a web page).
* ``EXCLUDE`` phrases hide the tokens they cover from that category: ``prueba esta idea`` is not about testing and
  ``pagina 3`` is not about front-end work.
* A category fires when its score reaches ``THRESHOLD`` (1.0). No category fires -> ``other``.

Each category also carries English search terms (``SEARCH_TERMS``): GitHub is in English even when the request is in
Spanish. ``CATEGORY_NAMES`` is the list of every category. The rules are tuned with ``scripts/eval_categorize.py``
against ``tests/data/prompts_eval.jsonl`` (dev split only).

Python 3.10+, standard library only.
"""

from __future__ import annotations

import re
import unicodedata

THRESHOLD = 1.0
STRONG_WEIGHT = 1.0
WEAK_WEIGHT = 0.5
MAX_CATEGORIES = 3
MAX_TEXT = 4000  # characters examined

SUGGESTIONS: dict[str, str] = {
    "testing": "a testing skill that knows your test runner, fixtures and conventions",
    "debugging": "a debugging skill with your usual triage steps (reproduce, isolate, add a regression test)",
    "frontend": "a front-end skill that encodes your design and component conventions",
    "backend-api": "a backend skill covering your API, database and migration conventions",
    "data": "a data-analysis skill with your preferred libraries and plotting style",
    "devops": "a deployment/CI skill with your release checklist",
    "docs": "a documentation skill that matches your tone and structure",
    "refactor": "a refactoring skill with your code-style rules",
    "security": "a security-review skill with your threat-model checklist",
    "git": "a git/PR skill that writes commits and descriptions the way you like",
    "research": "a research skill that returns comparisons in your preferred format",
    "documents": "a documents skill for PDF, Word, Excel and slide decks",
    "email": "an email-writing skill with your tone, signature and follow-up habits",
    "marketing-copy": "a marketing-copy skill with your brand voice and channel formats",
    "scraping": "a web-scraping skill with polite crawling rules and your preferred libraries",
    "mobile": "a mobile-app skill for Expo, React Native, iOS or Android with your build and release steps",
    "ai-llm": "an AI/LLM skill for agents, prompts, RAG and model evaluation with your preferred SDK",
    "media": "a media skill for video, audio and image work with your preferred tools",
    "translation": "a translation and localization skill that keeps your glossary and tone",
    "user-research": "a user-research skill that simulates users or personas to find usability problems",
}

# English terms used to search GitHub for this kind of task (first terms are the most useful).
SEARCH_TERMS: dict[str, tuple[str, ...]] = {
    "testing": ("testing", "unit tests", "test automation", "pytest jest"),
    "debugging": ("debugging", "bug fixing", "root cause analysis", "error diagnosis"),
    "frontend": ("frontend design", "frontend", "web design", "react components", "css ui"),
    "backend-api": ("backend api", "rest api", "database sql", "authentication"),
    "data": ("data analysis", "pandas", "data visualization", "csv excel"),
    "devops": ("devops", "ci cd deployment", "docker", "github actions"),
    "docs": ("documentation", "readme", "technical writing", "docstrings"),
    "refactor": ("refactoring", "code cleanup", "linting", "code quality"),
    "security": ("security audit", "security review", "vulnerability scan", "secrets detection", "owasp"),
    "git": ("git workflow", "pull request", "commit messages", "code review"),
    "research": ("research", "library comparison", "alternatives", "literature review"),
    "documents": ("documents", "pdf", "docx word", "pptx powerpoint", "xlsx spreadsheet"),
    "email": ("email", "email drafting", "gmail", "inbox"),
    "marketing-copy": ("marketing", "marketing copy", "copywriting", "social media", "seo content"),
    "scraping": ("web scraping", "crawler", "playwright", "beautifulsoup"),
    "mobile": ("mobile app", "ios android", "react native", "app store release"),
    "ai-llm": ("llm", "llm agents", "prompt engineering", "rag embeddings", "mcp server"),
    "media": ("ffmpeg", "video editing", "audio transcription", "image generation"),
    "translation": ("translation", "localization i18n", "subtitles translation", "multilingual"),
    "user-research": (
        "user research",
        "usability testing",
        "simulated users",
        "user personas",
        "focus group",
        "user simulation",
        "ux research",
    ),
}

CATEGORY_NAMES: tuple[str, ...] = tuple(SUGGESTIONS) + ("other",)

# --------------------------------------------------------------------------- rules
# Each entry: STRONG = {category: [rule, ...]}, WEAK likewise, NEGATIVE = {category: [(rule, weight), ...]}.
# Everything is written WITHOUT accents and in lower case.

STRONG: dict[str, str] = {
    "testing": """
        test tests testing testear testea tester unittest pytest jest vitest mocha cypress supertest tdd e2e
        mock mocks mockea mockear mocking fixture* pruebas pruev* pruevas prueba_unitaria unitari* unitaria*
        casos_de_prueba caso_de_prueba pruebas_unitarias pruebas_de_humo prueba_unitaria prueba_de_regresion
        unit_test* integration_test* specs
        test_cases eval_cases
        """,
    "debugging": """
        bug bugs error errores err crash* traceback stacktrace stack_trace exception* excepcion excepciones
        debug* depur* segfault segmentation_fault deadlock race_condition memory_leak fuga_de_memoria
        no_funciona no_funcionan no_jala no_corre no_compila no_arranca no_sirve se_cae se_cayo se_rompe se_rompio
        se_traba se_congela truena jala ya_funciona ya_jala sin_funcionar timeout undefined nullpointer*
        null_pointer permission_denied por_que_falla porque_falla por_que_regresa por_que_devuelve
        troubleshoot* root_cause causa_raiz intermittent* intermitente works_on_my_machine why_isnt why_doesnt
        why_wont why_did why_does_this no_hace_nada sale_en_blanco no_me_corre exit_code por_que_no
        no_envia no_guarda se_me_traba se_cierra
        typeerror keyerror valueerror attributeerror indexerror nameerror syntaxerror econnrefused enoent eaddrinuse segfault lento lenta lentisim* lentitud slow no_cierra no_abre no_carga no_responde stopped_working stopped_running dejo_de silently with_code_<num> codigo_de_salida
        jank* laggy lag returns_empty empty_list devuelve_vacio regresa_vacio
        """,
    "frontend": """
        frontend front_end react vue svelte angular next.js nextjs css scss sass tailwind bootstrap landing
        landing_page navbar responsive responsivo responsiva ui ux interfaz layout dark_mode modo_oscuro
        modal mockup mockups figma sitio_web pagina_web paginas_web pagina_de_inicio pagina pagina_principal
        web_app app_web div spinner hover carrusel tipografia
        useeffect usestate
        """,
    "backend-api": """
        endpoint* rest restful graphql backend back_end sql postgres* postgresql mysql sqlite mongodb database
        base_de_datos bases_de_datos orm prisma sqlalchemy sequelize drizzle django fastapi flask express jwt
        oauth webhook* stored_procedure crud query queries autenticacion authentication auth redis middleware
        nodejs api_rest rest_api una_api la_api_de disena_la_api diseno_de_la_api design_an_api design_the_api
        crea_una_api create_an_api build_an_api haz_una_api necesito_una_api
        supabase
        openapi swagger
        """,
    "data": """
        csv pandas dataframe* dataset* notebook jupyter matplotlib seaborn plotly numpy scikit sklearn etl
        estadistic* estadisticas correlacion desviacion outlier* atipic* valores_nulos imputa* imputar
        time_series series_de_tiempo forecast machine_learning aprendizaje_automatico entrena entrenar
        kmeans k_means cohort* cohorte* churn pivot tabla_dinamica grafica graficas grafico graficos chart
        charts plot plots plotea visualiza visualizar visualize visualizacion heatmap
        groupby accuracy t_test regresion_logistica logistic_regression
        """,
    "devops": """
        docker dockerfile dockeriza* dockerizar kubernetes k8s helm terraform ansible ci cicd ci_cd
        github_actions pipeline pipelines deploy* despliega* despliegue* desplegar redeploy nginx prometheus
        grafana vps staging rollback hosting cron contenedor* contenedores cluster respaldo respaldos backup*
        monitoring monitoreo variables_de_entorno
        github_action testflight
        """,
    "docs": """
        readme* docstring* docstrings changelog* documentacion documentation docs wiki contributing* documenta
        manual_de_usuario guia_de_instalacion user_guide document_the codigo_de_conducta
        contributing openapi swagger
        """,
    "refactor": """
        refactor* refactoriza* clean_up cleanup clean_this_up limpia_el_codigo dead_code codigo_muerto
        linter linting renombra* rename simplify simplifica* reestructura* restructure reorganiza* unused
        no_se_usa cleaner
        split_it_up same_behavior mismo_comportamiento sin_cambiar_el_comportamiento mantener_el_comportamiento hooks class_components dont_change_behavior
        haga_lo_mismo hace_lo_mismo a_typescript to_typescript
        """,
    "security": """
        security seguridad vulnerab* xss csrf sql_injection inyeccion injection cve cves secreto secretos secret
        secrets credential* credenciales hardening cifra cifrado encrypt* threat_model csp pentest owasp
        content_security_policy
        rls cors rate_limit harden* jwt bypass* saltar_el_login
        """,
    "git": """
        git commit commits pull_request pull_requests pr prs rebase merge merges cherry_pick squash rama ramas
        branch branches push revert stash fusiona fusionar
        committed
        """,
    "research": """
        investiga investigar investigate research alternativa alternativas alternative alternatives
        pros_and_cons pros_y_contras state_of_the_art estado_del_arte ya_existe existe_alguna which_one_should
        cual_conviene que_hay_en_el_mercado averigua find_the_best before_i_build existing_tools
        compara compare comparar comparativo comparalos
        whats_the_best cual_es_el_mejor
        """,
    "documents": """
        pdf pdfs docx pptx xlsx powerpoint presentacion presentaciones slide slides diapositiva diapositivas deck ocr
        hoja_de_calculo hojas_de_calculo formato_word documento_de_word plantilla_de_word
        archivo_de_word
        """,
    "email": """
        correo correos email emails e_mail mail mails mailing inbox bandeja_de_entrada gmail outlook asunto
        subject_line
        reply_to
        """,
    "marketing-copy": """
        copy copywriting slogan slogans eslogan eslogans hashtag* anuncio anuncios ad_copy google_ads marketing
        publicidad seo newsletter instagram linkedin tiktok tweet tweets thread redes_sociales social_media
        calendario_de_contenido persuasivo persuasiva catchy descripcion_de_producto product_description
        historia_de_marca meta_descriptions
        """,
    "scraping": """
        scraper scrapper scraping scrape scrapea scrapear scrapes raspa raspar raspe raspes crawler crawlers
        crawl beautifulsoup bs4 selenium web_scraping robots.txt sacar_los_precios saca_los_precios sacar_precios
        monitorear_precios monitorea_los_precios monitorear_los_precios vigilar_precios rastrear_precios
        extraer_de_la_pagina extrae_de_la_pagina extraer_de_paginas extraer_de_sitios price_tracker price_monitoring
        track_prices monitor_prices
        links_de_esta_pagina
        """,
    "mobile": """
        expo react_native reactnative swiftui kotlin flutter jetpack_compose android ios iphone ipad xcode
        testflight app_store play_store google_play apk ipa eas app_movil apps_moviles aplicacion_movil
        app_para_celular app_nativa aplicacion_nativa mobile_app push_notification* notificaciones_push
        deep_link* deep_links splash_screen
        """,
    "ai-llm": """
        llm llms chatbot chatbots rag embedding* embeddings gpt chatgpt openai anthropic langchain llamaindex
        fine_tun* fine_tuning afinar_un_modelo modelo_de_lenguaje language_model inteligencia_artificial
        function_calling tool_use mcp prompt_engineering system_prompt prompts agente_de_ia ai_agent ai_agents
        agentes_de_ia alucina* hallucinat* vector_database base_de_datos_vectorial multiagente multi_agent
        ia
        """,
    "media": """
        video videos audio audios ffmpeg subtitulos subtitles gif gifs miniatura miniaturas thumbnail*
        transcribir transcribe voiceover locucion text_to_speech png jpg jpeg webp retoca* musica_de_fondo
        storyboard logotipo
        remove_background
        quitar_fondo sin_fondo
        """,
    "translation": """
        traduce traducir traduccion traducciones traducido translate translating translation translations
        translator translators traductor traductores localizar localiza localizacion localization localize
        localise i18n l10n rtl right_to_left internacionalizacion multilingue multilingual idiomas ingles_tecnico
        traduc* como_se_dice
        de_espanol_a al_ingles a_ingles al_espanol to_english to_spanish
        """,
    "user-research": """
        usabilidad usability ux_research user_research investigacion_de_usuarios grupo_focal focus_group
        focus_groups personas_de_usuario user_persona* user_personas arquetipos buyer_persona* entrevistas_de_usuario
        user_interview* usuarios_simulados usuarios_ficticios usuarios_simulados gente_simulada simulated_users
        simulate_users simular_usuarios simula_usuarios user_simulation simulated_persona* personas_simuladas
        encuesta_a_usuarios survey_users
        personas interview_script encuesta survey
        """,
}

WEAK: dict[str, str] = {
    "testing": """
        prueba cobertura coverage flaky snapshot regresion locust playwright assert* verifica
        funcion modulo clase codigo servicio endpoint api unit
        """,
    "debugging": """
        arregl* fix corrig* resuelve resolver solucion* problema falla fallan fallando fallo failing fails failed
        sigue lento slow wrong equivocado incorrecto incorrecta log logs duplican se_ve_mal me_sale me_marca
        me_da ayuda diagnos* forever loop
        """,
    "frontend": """
        html componente componentes component components pantalla pantallas estilo estilos style styles color colores header
        footer menu card cards boton botones button buttons animat* scroll celular mobile tablet tablets safari
        navegador hero galeria sitio alinea alineal* alinear centrar center formulario dashboard rediseno redisena
        diseno disena disenia disenar redisena se_ve favicon tablas
        click clic
        hooks hook
        """,
    "backend-api": """
        api migracion migraciones migration migrations schema esquema consulta tabla indice servidor server ruta
        route token tokens tokens caching cache columna post downtime sqlalchemy usuarios
        servicio exponer
        cors headers
        """,
    "data": """
        excel columna columnas limpia limpiar limpi* une table datos data analisis analiza
        analiz* media promedio nulos modelo train indicadores dashboard tendencia ventas distribucion
        regresion mean median average
        accuracy regresion_logistica significativ* groupby merge
        """,
    "devops": """
        render produccion production dominio https cloudflare release servidor alertas configura configurar
        configure variables automatiza ci_cd monitor environment workflow workflows yml yaml
        dockerize multi_stage image
        """,
    "docs": """
        tutorial comentarios comentario comment comments document guia instalacion typo explica funcion clase
        escribe write documento
        """,
    "refactor": """
        lint javascript typescript divide dividir split legible readable mantenible async await migrate migra callbacks black formato
        imports duplicado duplicated duplicate repo codigo logic modulos module extract variables
        typescript horrible nightmare
        """,
    "security": """
        audit audita auditoria audit* llaves keys password passwords contrasena contrasenas expuesta expuestas
        expuesto expuestos exposed filtraron leaked permisos permission permissions puertos commit repo
        repositorio vulnerable dependencias
        ssh rotate rotar scrub login saltar
        """,
    "git": """
        github pull checkout tag etiqueta etiqueta conflictos deshaz origin main
        """,
    "research": """
        librerias libreria library libraries biblioteca bibliotecas benchmark evaluate evalua existe busca
        mejor opciones options open_source herramientas tools paquetes packages framework estudio mercado
        find encuentra
        herramientas existen que_herramientas
        """,
    "documents": """
        word excel spreadsheet documento adjunto adjuntos plantilla hoja formulas archivo ortografia carta imprimir
        paginas rotate pagina file
        """,
    "email": """
        responde respondele contesta contestame reply responder follow_up seguimiento mensaje message cliente
        clientes proveedor firma cordial formal amable polite redacta redactar escribele
        ortografia mandale manda enviar enviale
        """,
    "marketing-copy": """
        campana campanas promocion promociones promocional post posts facebook contenido titular titulares
        headline headlines blog atractivo atractiva atractivos descripcion marca brand guion texto tienda
        negocio clientes lanzamiento launch ventas clics clicks hero producto redacta slogan copy
        """,
    "scraping": """
        extrae extraer extract baja bajar descarga descargar download paginas sitio website portal html enlaces
        links precios automaticamente playwright puppeteer requests obten obtener fetch parse parsea script
        articulos blog titulos
        bajame resenas reviews google_maps
        """,
    "mobile": """
        app apps movil moviles celular nativa nativo native tienda push camara notificaciones
        """,
    "ai-llm": """
        modelo model agente agent agentes agents prompt token tokens contexto context inteligencia claude
        asistente assistant bot embeddings sdk juez judge respuestas
        eval langgraph
        """,
    "media": """
        imagen imagenes foto fotos fotografia logo podcast grabacion recording svg edita editar corta recorta recortar comprime comprimir convierte convert resize redimensiona youtube
        tiktok musica music sonido sound ruido noise calidad quality grabar record clip clips pelicula
        fondo
        """,
    "translation": """
        idioma idiomas ingles frances aleman portugues japones english french german portuguese japanese
        glosario glossary suene version
        """,
    "user-research": """
        usuarios users persona personas cliente clientes entrevista entrevistas interview interviews encuesta
        survey hallazgos findings confunden confused stuck onboarding simula simular simulate simulated
        simulados ficticios validar validate beginners principiantes
        """,
}

# Negative evidence: (rule, weight). The word makes the category less likely.
NEGATIVE: dict[str, list[tuple[str, float]]] = {
    "frontend": [
        ("scrap*", -1.0),
        ("raspa", -1.0),
        ("crawler", -1.0),
        ("extrae", -0.5),
        ("pdf", -1.0),
        ("docx", -1.0),
        ("libro", -1.0),
        ("book", -1.0),
        ("word", -1.0),
        ("powerpoint", -1.0),
        ("diapositiva*", -1.0),
        ("slide*", -1.0),
        ("links", -1.0),
        ("enlaces", -1.0),
        ("capitulo", -1.0),
        ("nativ*", -1.0),
        ("expo", -1.0),
    ],
    "email": [("unitari*", -1.0), ("e2e", -1.0), ("pandas", -1.0), ("dataframe*", -1.0), ("dfs", -1.0)],
    "security": [("mock*", -1.0)],
    "documents": [
        ("rag", -1.0),
        ("embedding*", -1.0),
        ("lib", -1.0),
        ("libreria", -1.0),
        ("library", -1.0),
        ("dataframe", -1.0),
        ("pandas", -1.0),
        ("csv", -0.5),
    ],
    "git": [("pdf", -1.0), ("pdfs", -1.0), ("docx", -1.0)],
    "marketing-copy": [("arquetipo*", -1.0)],
    "media": [("translate*", -1.0), ("traduc*", -1.0)],
    "data": [("lenguaje", -0.5), ("prompt*", -1.0), ("helm", -1.0), ("k8s", -1.0), ("docker*", -1.0)],
    "devops": [("llm", -1.0), ("rag", -1.0), ("agent*", -0.5)],
    "backend-api": [
        ("prompt*", -1.0),
        ("llm", -1.0),
        ("injection", -1.0),
        ("inyeccion", -1.0),
        ("vulnerab*", -1.0),
        ("csrf", -1.0),
        ("xss", -1.0),
        ("documentation", -1.0),
        ("docker*", -1.0),
    ],
    "research": [("trabajo", -0.5), ("dataset*", -1.0), ("csv", -1.0)],
}

# Clear non-software contexts: a distinct hit lowers EVERY category (jokes, chess, weather, pets, personal life).
NON_TECH = "chess ajedrez futbol soccer feelings sentimientos horoscopo my_life mi_vida my_cat my_dog mi_gato mi_perro"

# Phrases whose tokens do not count for the category (traps).
EXCLUDE: dict[str, list[str]] = {
    "testing": [
        "t test",
        "ttest",
        "test my",
        "test me",
        "test your",
        "test drive",
        "prueba esta",
        "prueba gratis",
        "prueba de concepto",
        "prueba de ingles",
        "prueba de sonido",
        "prueba de embarazo",
        "prueba de que",
        "a prueba",
        "ponme a prueba",
        "prueba de vida",
        "test de personalidad",
        "prueba esto",
        "prueba este",
        "prueba de nivel",
        "servidor de pruebas",
        "entorno de pruebas",
        "ambiente de pruebas",
    ],
    "frontend": [
        "ux research",
        "pagina <num>",
        "pagina num",
        "paginas <num>",
        "page <num>",
        "pag <num>",
        "pagina anterior",
        "pagina siguiente",
        "pagina del libro",
        "pagina del pdf",
        "pagina del documento",
    ],
    "debugging": ["fix typo", "fix the typo", "arregla la ortografia", "corrige la ortografia", "corrige el texto"],
    "documents": ["pagina web", "pagina de inicio"],
    "git": [
        "github action",
        "github actions",
        "push notification",
        "push notifications",
        "notificaciones push",
        "merge these",
        "merge the pdf",
        "merge two",
        "merge three",
        "merge those",
        "merge all",
    ],
    "refactor": ["simplifica este texto", "simplify this text", "limpia las columnas", "limpia los datos"],
    "research": ["investiga por que", "investiga porque"],
    "backend-api": [
        "sql injection",
        "inyeccion sql",
        "api de claude",
        "claude api",
        "anthropic api",
        "openai api",
        "api de openai",
    ],
    "marketing-copy": ["copy paste", "copy pasted", "copy pasta", "copy this", "copy the file", "copy and paste", "copia"],
    "docs": ["documento adjunto", "document the pdf"],
}

# When the left category fires, these categories are dropped: "simulate users to find errors" is user research,
# not debugging or testing, and "user research" is not the generic research category.
DOMINATES: dict[str, tuple[str, ...]] = {"user-research": ("testing", "debugging", "research")}

# --------------------------------------------------------------------------- matching


def normalize(text: str) -> str:
    """Lower-case and remove accents, keeping the letters themselves (``diseño`` -> ``diseno``)."""
    decomposed = unicodedata.normalize("NFKD", text[:MAX_TEXT].lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# The journal stores redacted prompts: "[EMAIL]" or "[REDACTED_KEY]" say nothing about the task, so they are dropped.
_REDACTION_MARK = re.compile(r"\[(?:EMAIL|REDACTED[A-Z_]*)\]")
_TOKEN = re.compile(r"[a-z0-9+#]+(?:\.[a-z0-9]+)*")


def tokens(text: str) -> list[str]:
    """Normalized tokens. ``front-end`` -> ``front``, ``end``; ``node.js`` stays one token; ``e-mail`` -> ``e``, ``mail``."""
    return _TOKEN.findall(normalize(_REDACTION_MARK.sub(" ", text[:MAX_TEXT])))


def _compile(rule: str) -> tuple[tuple[str, bool], ...]:
    """``base_de_datos`` / ``base de datos`` -> parts; a trailing ``*`` marks a prefix; ``<num>`` a number."""
    parts = []
    for part in rule.replace("_", " ").split():
        prefix = part.endswith("*")
        parts.append((part.rstrip("*"), prefix))
    return tuple(parts)


def _part_matches(token: str, part: str, prefix: bool) -> bool:
    if part == "<num>":
        return token.isdigit()
    return token.startswith(part) if prefix else token == part


def find_matches(words: list[str], rule: tuple[tuple[str, bool], ...]) -> list[tuple[int, int]]:
    spans = []
    size = len(rule)
    for start in range(len(words) - size + 1):
        if all(_part_matches(words[start + i], p, pre) for i, (p, pre) in enumerate(rule)):
            spans.append((start, start + size))
    return spans


def _build(table: dict[str, str]) -> dict[str, list[tuple[str, tuple]]]:
    """Whitespace-separated rule strings -> compiled rules (duplicates dropped)."""
    return {cat: [(r, _compile(r)) for r in dict.fromkeys(rules.split())] for cat, rules in table.items()}


_STRONG = _build(STRONG)
_WEAK = _build(WEAK)
_NEGATIVE = {cat: [(r, _compile(r), w) for r, w in rules] for cat, rules in NEGATIVE.items()}
_NON_TECH = [_compile(r) for r in NON_TECH.split()]
_EXCLUDE = {cat: [_compile(r) for r in rules] for cat, rules in EXCLUDE.items()}


def _masked(words: list[str], category: str) -> set[int]:
    hidden: set[int] = set()
    for rule in _EXCLUDE.get(category, ()):
        for start, end in find_matches(words, rule):
            hidden.update(range(start, end))
    return hidden


def scores(text: str) -> dict[str, float]:
    """Raw score per category (only categories that matched). A span of tokens counts once, with its highest weight."""
    words = tokens(text)
    result: dict[str, float] = {}
    for category in SUGGESTIONS:
        hidden = _masked(words, category)
        spans: dict[tuple[int, int], float] = {}
        for table, weight in ((_WEAK, WEAK_WEIGHT), (_STRONG, STRONG_WEIGHT)):  # strong overwrites weak
            for _, rule in table.get(category, ()):
                for span in find_matches(words, rule):
                    if not hidden.intersection(range(*span)):
                        spans[span] = max(spans.get(span, 0.0), weight)
        total = sum(spans.values())
        for _, rule, weight in _NEGATIVE.get(category, ()):
            if find_matches(words, rule):
                total += weight
        if total > 0 and any(find_matches(words, r) for r in _NON_TECH):
            total -= 1.0
        if total > 0:
            result[category] = round(total, 3)
    return result


def categorize(text: str) -> list[str]:
    """Categories of a prompt, strongest first (at most ``MAX_CATEGORIES``), or ``["other"]``."""
    if not isinstance(text, str) or not text.strip():
        return ["other"]
    found = sorted(((s, c) for c, s in scores(text).items() if s >= THRESHOLD), key=lambda item: (-item[0], item[1]))
    names = [c for _, c in found]
    for winner, losers in DOMINATES.items():
        if winner in names:
            names = [c for c in names if c not in losers]
    return names[:MAX_CATEGORIES] or ["other"]


def search_terms(categories: list[str], limit: int = 4) -> list[str]:
    """English GitHub search terms for the given categories (the strongest category first), without repeats."""
    terms: list[str] = []
    for category in categories:
        for term in SEARCH_TERMS.get(category, ())[:2]:
            if term not in terms:
                terms.append(term)
    return terms[:limit]
