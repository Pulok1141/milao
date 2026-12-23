"""What a route may ask for: a database session, and a person with enough rights."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .. import accounts
from ..config import Settings
from ..db import SessionRow, UserRow
from ..matching.matcher import Model
from ..say import Say

COOKIE = "milao_session"
SAFE = ("GET", "HEAD", "OPTIONS")
_WHILE_CHANGING = ("/api/me", "/api/sign-out", "/api/account/password")
RANK = {role: rank for rank, role in enumerate(accounts.ROLES)}


def open_session(request: Request) -> Iterator[Session]:
    # Handlers commit themselves, so a failed commit is never reported as success.
    with request.app.state.sessions() as session:
        yield session


def settings_of(request: Request) -> Settings:
    return request.app.state.settings


def model_of(request: Request) -> Model:
    return request.app.state.model


Db = Annotated[Session, Depends(open_session)]
Config = Annotated[Settings, Depends(settings_of)]
Matcher = Annotated[Model, Depends(model_of)]


@dataclass(slots=True)
class Person:
    user: UserRow
    device: SessionRow

    @property
    def email(self) -> str:
        return self.user.email

    @property
    def role(self) -> str:
        return self.user.role


def signed_in(request: Request, db: Db) -> Person:
    found = accounts.who_is(db, request.cookies.get(COOKIE, ""))
    if not found:
        raise HTTPException(401, Say("Sign in again to continue.", "চালিয়ে যেতে আবার সাইন ইন করুন।"))
    if found[0].must_change and request.url.path not in _WHILE_CHANGING:
        raise HTTPException(
            403, Say("Choose your own password first.", "আগে নিজের পাসওয়ার্ড ঠিক করুন।")
        )
    return Person(*found)


def at_least(role: str, refusal: Say):
    def check(person: Annotated[Person, Depends(signed_in)]) -> Person:
        if RANK[person.role] < RANK[role]:
            raise HTTPException(403, refusal)
        return person

    return check


Viewer = Annotated[Person, Depends(signed_in)]
Analyst = Annotated[
    Person,
    Depends(
        at_least(
            "analyst",
            Say(
                "Your account can look but not change anything.",
                "আপনার অ্যাকাউন্ট দিয়ে দেখা যায়, কিছু বদলানো যায় না।",
            ),
        )
    ),
]
Approver = Annotated[
    Person,
    Depends(
        at_least(
            "approver",
            Say("Only an approver can do this.", "এটা শুধু অনুমোদনকারী করতে পারেন।"),
        )
    ),
]
Owner = Annotated[
    Person,
    Depends(at_least("owner", Say("Only an owner can do this.", "এটা শুধু মালিক করতে পারেন।"))),
]


def slow_down(db: Session, name: str, who: str, limit: int, window=accounts.WINDOW) -> None:
    """Refuse the request if this person has done this too often."""
    ok = accounts.allow(db, name, who, limit, window)
    db.commit()
    if not ok:
        raise HTTPException(
            429,
            Say(
                "That's a lot of requests. Wait a few minutes.",
                "অনেকগুলো অনুরোধ হয়ে গেছে। কয়েক মিনিট অপেক্ষা করুন।",
            ),
        )


def client_ip(request: Request, settings: Settings) -> str:
    """The caller's address. Behind our own proxies, count that many entries from the
    right: everything further left was written by the caller and cannot be believed."""
    if settings.proxy_hops:
        chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",")]
        if len(chain) >= settings.proxy_hops and chain[-settings.proxy_hops]:
            return chain[-settings.proxy_hops]
    return request.client.host if request.client else ""


def is_https(request: Request, settings: Settings) -> bool:
    if settings.proxy_hops:
        return request.headers.get("x-forwarded-proto", "").split(",")[-1].strip() == "https"
    return request.url.scheme == "https"
