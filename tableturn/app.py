"""The application: settings read once, the schema created and seeded before the first request, routers mounted,
one error handler, request ids on every request, security headers, Prometheus metrics, and structured JSON logs."""

import copy
import json
import logging
import re
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .db import init_db, make_engine, make_sessionmaker
from .handlers import INTERNAL_RESPONSE, VALIDATION_RESPONSE, install_handlers
from .logging_config import configure_logging, request_id_var
from .routers import analytics, auth, events, guest, parties, seatings, stream, tables, waitlist
from .routers import settings as settings_router
from .security import require_jwt_secret
from .services.seed import seed
from .settings import Settings

STATIC = Path(__file__).parent / "static"
TAGS = [
    {"name": "auth", "description": "JWT authentication and manager user management"},
    {"name": "tables", "description": "The floor — 22 tables and their derived state"},
    {"name": "waitlist", "description": "A party joins the list and is quoted a wait"},
    {"name": "seatings", "description": "Assign, seat, leave, clear — the table turns"},
    {"name": "parties", "description": "Parties on tonight's list, edits, queue removals, and history"},
    {"name": "guest", "description": "Guest self-service wait lookup by party code"},
    {"name": "events", "description": "Filterable, paginated append-only audit log"},
    {"name": "analytics", "description": "Manager dashboard metrics and busiest hours"},
    {"name": "settings", "description": "The rules in force, and health"},
    {"name": "stream", "description": "Server-Sent Events live updates for team and guests"},
]

DESCRIPTION = "A restaurant waitlist: parties quoted a wait, seated by size, tables turning over all evening."
log = logging.getLogger("tableturn")
_SAFE_RID = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


def honest_openapi(app: FastAPI):
    """Every endpoint declares its error responses: the spec lists what each operation can really answer."""

    def openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=app.openapi_tags,
        )
        for ops in schema["paths"].values():
            for op in ops.values():
                answers = op.setdefault("responses", {})
                if "requestBody" in op:
                    answers["422"] = copy.deepcopy(VALIDATION_RESPONSE[422])
                else:
                    answers.pop("422", None)
                answers["500"] = copy.deepcopy(INTERNAL_RESPONSE[500])
        components = schema.get("components", {}).get("schemas", {})
        for name in ("HTTPValidationError", "ValidationError"):
            others = {k: v for k, v in components.items() if k != name}
            if f"#/components/schemas/{name}" not in json.dumps([schema["paths"], others]):
                components.pop(name, None)
        app.openapi_schema = schema
        return schema

    return openapi


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level)
    engine = make_engine(settings.database_url)
    metrics_counter: Counter[str] = Counter()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        require_jwt_secret(settings)
        init_db(engine)
        with app.state.sessionmaker() as session:
            seed(session, settings.seed_dir, settings)
        log.info(
            "ready host=%s port=%s database=%s default_quote_minutes=%s small_party_upgrade=%s",
            settings.host,
            settings.port,
            settings.database_url,
            settings.default_quote_minutes,
            settings.small_party_upgrade,
        )
        yield
        engine.dispose()

    app = FastAPI(title="TableTurn", version="0.3.0", lifespan=lifespan, openapi_tags=TAGS, description=DESCRIPTION)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.metrics = metrics_counter

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["Location", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_id_security_and_log(request: Request, call_next):
        incoming = request.headers.get("X-Request-ID", "").strip()
        rid = incoming if _SAFE_RID.match(incoming) else uuid.uuid4().hex[:12]
        request.state.request_id = rid
        token = request_id_var.set(rid)
        try:
            response: Response = await call_next(request)
            response.headers["X-Request-ID"] = rid
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            if request.url.path.startswith("/auth"):
                response.headers["Cache-Control"] = "no-store"
            metrics_counter["requests_total"] += 1
            if response.status_code >= 500:
                metrics_counter["errors_5xx_total"] += 1
            elif response.status_code >= 400:
                metrics_counter["errors_4xx_total"] += 1
            log.info(
                "request method=%s path=%s status=%s request_id=%s",
                request.method,
                request.url.path,
                response.status_code,
                rid,
            )
            return response
        finally:
            request_id_var.reset(token)

    install_handlers(app)
    for r in (
        auth.router,
        tables.router,
        waitlist.router,
        seatings.router,
        parties.router,
        guest.router,
        events.router,
        analytics.router,
        settings_router.router,
        stream.router,
    ):
        app.include_router(r)

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        lines = [
            "# HELP tableturn_http_requests_total Total HTTP requests handled",
            "# TYPE tableturn_http_requests_total counter",
            f"tableturn_http_requests_total {metrics_counter['requests_total']}",
            "# HELP tableturn_http_errors_4xx_total Total 4xx HTTP responses",
            "# TYPE tableturn_http_errors_4xx_total counter",
            f"tableturn_http_errors_4xx_total {metrics_counter['errors_4xx_total']}",
            "# HELP tableturn_http_errors_5xx_total Total 5xx HTTP responses",
            "# TYPE tableturn_http_errors_5xx_total counter",
            f"tableturn_http_errors_5xx_total {metrics_counter['errors_5xx_total']}",
        ]
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    app.openapi = honest_openapi(app)  # type: ignore[method-assign]
    return app


app = create_app()
