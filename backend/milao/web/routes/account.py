"""Signing in and looking after your own account."""

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from ... import accounts
from ..deps import COOKIE, Config, Db, Person, Viewer, client_ip, is_https

router = APIRouter(tags=["account"])


class SignIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    code: str = Field("", max_length=20)


class NewPassword(BaseModel):
    old: str = Field(max_length=200)
    new: str = Field(max_length=200)


class TwoStep(BaseModel):
    secret: str = Field(max_length=64)
    code: str = Field(max_length=20)


class Password(BaseModel):
    password: str = Field(max_length=200)


def me_json(person: Person) -> dict:
    user = person.user
    return {
        "email": user.email,
        "name": user.name,
        "role": user.role,
        "must_change": user.must_change,
        "two_step": bool(user.totp_secret),
        "recovery_left": len(user.recovery),
    }


@router.post("/sign-in")
def sign_in(body: SignIn, request: Request, response: Response, db: Db, settings: Config):
    device = accounts.device_name(request.headers.get("user-agent", ""))
    ip = client_ip(request, settings)
    done = accounts.sign_in(db, body.email, body.password, body.code, ip, device)
    if done is None:
        return {"needs_code": True}
    user, token = done
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(accounts.LONGEST.total_seconds()),
        httponly=True,  # scripts cannot read it
        samesite="strict",  # other sites cannot send it
        secure=is_https(request, settings),
    )
    return {"needs_code": False}


@router.post("/sign-out")
def sign_out(response: Response, db: Db, person: Viewer):
    accounts.sign_out(db, person.user, person.device)
    db.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/me")
def me(person: Viewer):
    return me_json(person)


@router.get("/account/devices")
def devices(db: Db, person: Viewer):
    return [
        {
            "id": d.id,
            "device": d.device,
            "created_at": d.created_at,
            "seen_at": d.seen_at,
            "here": d.id == person.device.id,
        }
        for d in accounts.devices(db, person.user)
    ]


@router.delete("/account/devices/{device_id}")
def sign_out_device(device_id: str, db: Db, person: Viewer):
    accounts.sign_out_device(db, person.user, device_id)
    db.commit()
    return {"ok": True}


@router.post("/account/password")
def change_password(body: NewPassword, db: Db, settings: Config, person: Viewer):
    accounts.not_shared(settings)
    accounts.change_password(db, person.user, person.device, body.old, body.new)
    db.commit()
    return me_json(person)


@router.post("/account/two-step/offer")
def two_step_offer(settings: Config, person: Viewer):
    accounts.not_shared(settings)
    return accounts.two_step_offer(person.user)


@router.post("/account/two-step/on")
def two_step_on(body: TwoStep, db: Db, settings: Config, person: Viewer):
    accounts.not_shared(settings)
    codes = accounts.two_step_on(db, person.user, body.secret, body.code)
    db.commit()
    return {"recovery_codes": codes}


@router.post("/account/two-step/off")
def two_step_off(body: Password, db: Db, settings: Config, person: Viewer):
    accounts.not_shared(settings)
    accounts.two_step_off(db, person.user, body.password)
    db.commit()
    return me_json(person)
