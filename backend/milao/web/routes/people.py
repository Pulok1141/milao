"""For owners: who has an account, and what customers may ask of you."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ... import accounts, history, privacy
from ...say import Say
from ..deps import Config, Db, Owner, Viewer

router = APIRouter()


class NewPerson(BaseModel):
    email: str = Field(max_length=200)
    name: str = Field(max_length=100)
    role: str = Field(max_length=20)


class Change(BaseModel):
    role: str | None = Field(None, max_length=20)
    active: bool | None = None


class Customer(BaseModel):
    phone: str = Field(max_length=30)


@router.get("/people", tags=["people"])
def people(db: Db, owner: Owner):
    return accounts.people(db)


@router.post("/people", tags=["people"])
def add_person(body: NewPerson, db: Db, settings: Config, owner: Owner):
    accounts.not_shared(settings)
    _, password = accounts.add_person(db, body.email, body.name, body.role, owner.email)
    db.commit()
    return {"starting_password": password}


@router.patch("/people/{person_id}", tags=["people"])
def change_person(person_id: int, body: Change, db: Db, settings: Config, owner: Owner):
    accounts.not_shared(settings)
    accounts.change_person(db, person_id, owner.user, body.role, body.active)
    db.commit()
    return accounts.people(db)


@router.post("/people/{person_id}/reset", tags=["people"])
def reset_person(person_id: int, db: Db, settings: Config, owner: Owner):
    accounts.not_shared(settings)
    password = accounts.reset_person(db, person_id, owner.user)
    db.commit()
    return {"starting_password": password}


@router.post("/customers/find", tags=["privacy"])
def find_customer(body: Customer, db: Db, owner: Owner):
    """What do we hold about this number? A POST, so the number stays out of logs."""
    found = privacy.find(db, _phone(body))
    history.record(db, owner.email, "customer_found", orders=len(found["orders"]))
    db.commit()
    return found


@router.post("/customers/forget", tags=["privacy"])
def forget_customer(body: Customer, db: Db, owner: Owner):
    counts = privacy.forget(db, _phone(body))
    history.record(db, owner.email, "customer_forgotten", **counts)
    db.commit()
    return counts


def _phone(body: Customer) -> str:
    phone = privacy.clean_phone(body.phone)
    if len(phone) < 7:
        raise HTTPException(422, Say("Type the whole phone number.", "পুরো ফোন নম্বরটি লিখুন।"))
    return phone


@router.get("/history", tags=["history"])
def list_history(db: Db, person: Viewer, action: str = "", before: int = 0):
    """Approvers see everyone's actions. Everyone else sees their own."""
    all_of_it = person.role in ("approver", "owner")
    rows = history.latest(db, "" if all_of_it else person.email, action, before)
    return {
        "everyone": all_of_it,
        "actions": history.ACTIONS,
        "rows": [
            {
                "seq": r.seq,
                "at": r.at,
                "who": r.who,
                "action": r.action,
                "subject": r.subject,
                "detail": r.detail,
            }
            for r in rows
        ],
    }


@router.get("/history/verify", tags=["history"])
def verify_history(db: Db, person: Viewer):
    return history.verify(db)
