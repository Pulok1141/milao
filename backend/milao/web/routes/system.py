"""Health, settings the page needs, monitoring, webhooks, and the demo's restart."""

import hashlib
import hmac
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from ... import __version__, accounts, demo, history, intake, service
from ...domain import CASE_KINDS
from ...say import Say
from ...security import webhook_is_genuine
from ..deps import Analyst, Config, Db, Matcher, client_ip, slow_down

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    """The process is up."""
    return {"ok": True, "version": __version__}


@router.get("/ready")
def ready(db: Db):
    """The process is up and the database answers."""
    db.execute(select(1))
    return {"ok": True}


@router.get("/setup")
def setup(settings: Config):
    people = [{"email": e, "name": n, "role": r} for e, n, r in demo.DEMO_USERS]
    return {
        "demo": settings.demo,
        "public_demo": settings.public_demo,
        "demo_accounts": people if settings.demo else [],
        "demo_password": demo.DEMO_PASSWORD if settings.demo else "",
        "providers": {c.code: c.name for c in settings.contracts.values()},
        "kinds": CASE_KINDS,
        "actions": service.ACTIONS,
        "approval_limit": settings.approval_limit,
        "roles": accounts.ROLES,
        "ai": settings.ai,
    }


@router.get("/metrics", include_in_schema=False)
def metrics(
    request: Request, db: Db, settings: Config, authorization: Annotated[str, Header()] = ""
):
    given = authorization.removeprefix("Bearer ").encode()
    if not settings.metrics_token or not hmac.compare_digest(
        given, settings.metrics_token.encode()
    ):
        raise HTTPException(404, Say("Not found.", "পাওয়া যায়নি।"))
    return Response(request.app.state.metrics.text(db), media_type="text/plain; version=0.0.4")


@router.post("/webhooks/{provider}")
async def webhook(
    provider: str,
    request: Request,
    settings: Config,
    x_milao_timestamp: Annotated[str, Header()] = "",
    x_milao_signature: Annotated[str, Header()] = "",
):
    """A payment, announced by the provider and signed with the secret you share."""
    secret = settings.webhook_secrets.get(provider)
    if provider not in settings.contracts or not secret:
        raise HTTPException(404, "No webhook is set up for this provider.")
    body = await request.body()
    if not webhook_is_genuine(body, x_milao_timestamp, x_milao_signature, secret):
        raise HTTPException(401, "The signature is missing, wrong or too old.")

    def store() -> str:
        with request.app.state.sessions.begin() as session:
            digest = hashlib.sha256(body).hexdigest()
            return intake.receive_webhook(session, provider, body, digest)

    return {"result": await run_in_threadpool(store)}


@router.post("/demo/reset")
def reset_demo(request: Request, db: Db, settings: Config, model: Matcher, person: Analyst):
    if not settings.demo:
        raise HTTPException(404, Say("This is not a demo.", "এটি ডেমো নয়।"))
    slow_down(db, "reset", client_ip(request, settings), 6, timedelta(minutes=10))
    demo.reset(db, settings, model)
    history.record(db, person.email, "demo_restarted")
    db.commit()
    return {"ok": True}
