"""Puts the application together."""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .. import __version__, demo, intake, service
from ..accounts import AccountError
from ..config import Settings, get_settings
from ..db import OrderRow, RunRow, connect
from ..matching.matcher import Model
from ..say import Say, told
from .guard import Guard
from .metrics import Metrics
from .routes import account, assistant, cases, files, money, people, system

STATIC = Path(__file__).parents[1] / "static"
log = logging.getLogger("milao")


def create_app(
    settings: Settings | None = None, model: Model | None = None, talk: Callable | None = None
) -> FastAPI:
    """`talk` stands in for Claude in tests."""
    settings = settings or get_settings()
    model = model or Model.load()
    engine, sessions = connect(settings)
    with sessions() as session:
        demo.refuse_to_mix(session, settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if settings.demo:
            with sessions.begin() as session:
                demo.add_demo_users(session)
                if not session.scalar(select(func.count()).select_from(OrderRow)):
                    demo.reset(session, settings, model)
        clock = None
        if settings.run_every_minutes:
            clock = asyncio.create_task(_keep_reconciling(app))
        yield
        if clock:
            clock.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await clock
        engine.dispose()

    app = FastAPI(
        title="Milao",
        version=__version__,
        summary="Payment reconciliation that asks a person when it is not sure.",
        contact={"name": "Mahmudul Hasan Pulok"},
        license_info={"name": "All rights reserved"},
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.settings, app.state.model, app.state.sessions = settings, model, sessions
    app.state.metrics, app.state.talk = Metrics(), talk

    for part in (system, account, people, cases, money, files, assistant):
        app.include_router(part.router, prefix="/api")
    _explain_refusals(app)
    _serve_pages(app)

    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(Guard, settings=settings, metrics=app.state.metrics)
    if settings.hosts:  # 127.0.0.1 is the health check, from inside the same machine
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=[*settings.hosts, "127.0.0.1"])
    return app


def _explain_refusals(app: FastAPI) -> None:
    """Every refusal reaches the person in the language their screen is in."""

    def lang(request: Request) -> str:
        return request.headers.get("x-milao-lang", "en")

    @app.exception_handler(HTTPException)
    async def _http(request: Request, error: HTTPException):
        body = {"detail": told(error.detail, lang(request))}
        return JSONResponse(body, error.status_code, headers=error.headers)

    @app.exception_handler(AccountError)
    async def _account(request: Request, error: AccountError):
        body = {"detail": told(error.message, lang(request)), "code": error.code}
        return JSONResponse(body, error.status)

    @app.exception_handler(service.DecisionError)
    async def _decision(request: Request, error: service.DecisionError):
        return JSONResponse({"detail": told(error.args[0], lang(request))}, 409)

    @app.exception_handler(intake.IntakeError)
    async def _intake(request: Request, error: intake.IntakeError):
        body = {
            "detail": told(error.args[0], lang(request)),
            "rows": [told(row, lang(request)) for row in error.rows],
        }
        return JSONResponse(body, 409 if error.conflict else 422)


def _serve_pages(app: FastAPI) -> None:
    if not (STATIC / "index.html").exists():
        return
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")
    # Listed once at the start, so a request can never name its own file.
    files = {p.name: p for p in STATIC.iterdir() if p.is_file()}

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, Say("Not found.", "পাওয়া যায়নি।"))
        return FileResponse(files.get(path, STATIC / "index.html"))


async def _keep_reconciling(app: FastAPI) -> None:
    """Reconcile every so often. With several servers running, only one does the work."""
    every = timedelta(minutes=app.state.settings.run_every_minutes)

    def once() -> None:
        with app.state.sessions.begin() as session:
            service.exclusive(session, "run")
            last = session.scalar(select(func.max(RunRow.as_of)))
            now = datetime.now(UTC)
            if last is None or now - last >= every:
                service.run(session, app.state.settings, app.state.model, now, service.ENGINE)

    while True:
        try:
            await asyncio.to_thread(once)
        except Exception:
            log.exception("the scheduled reconciliation failed")
        await asyncio.sleep(min(60.0, every.total_seconds()))
