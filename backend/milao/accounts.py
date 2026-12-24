"""People: signing in, devices, two-step codes, passwords and roles."""

import hashlib
from datetime import UTC, datetime, timedelta

import segno
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from . import history
from .config import Settings
from .crypto import vault
from .db import HistoryRow, SessionRow, ThrottleRow, UserRow
from .say import Say
from .security import (
    check_password,
    hash_password,
    is_outdated,
    new_token,
    new_totp_secret,
    random_code,
    token_hash,
    totp_step,
    unusable_hash,
    weakness,
)

ROLES = ("viewer", "analyst", "approver", "owner")
IDLE = timedelta(hours=12)
LONGEST = timedelta(days=7)
WINDOW = timedelta(minutes=15)
RECOVERY_CODES = 8
_NOBODY = unusable_hash()  # keeps sign-in equally slow for unknown addresses


class AccountError(Exception):
    def __init__(self, message: Say, status: int = 409, code: str = ""):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


WRONG = Say(
    "That email and password do not match an account.",
    "এই ইমেইল আর পাসওয়ার্ড কোনো অ্যাকাউন্টের সাথে মেলে না।",
)
TOO_MANY = Say(
    "Too many tries. Wait 15 minutes, then try again.",
    "অনেকবার চেষ্টা হয়েছে। ১৫ মিনিট পরে আবার চেষ্টা করুন।",
)
WRONG_CODE = Say(
    "That code is wrong or was already used. Wait for the next one.",
    "কোডটি ভুল, অথবা আগেই ব্যবহার হয়েছে। পরের কোডের জন্য অপেক্ষা করুন।",
)
SHARED = Say(
    "These demo accounts are shared with other visitors, so this is switched off.",
    "এই ডেমো অ্যাকাউন্টগুলো অন্য দর্শকরাও ব্যবহার করেন, তাই এটি বন্ধ রাখা আছে।",
)
_WEAK = {
    "short": Say(
        "Use at least 10 characters. A short sentence works well.",
        "কমপক্ষে ১০টি অক্ষর দিন। ছোট একটি বাক্য ভালো কাজ করে।",
    ),
    "easy": Say(
        "That password is too easy to guess. Try a short sentence.",
        "এই পাসওয়ার্ড সহজেই অনুমান করা যায়। ছোট একটি বাক্য দিয়ে দেখুন।",
    ),
}


def allow(session: Session, name: str, who: str, limit: int, window: timedelta = WINDOW) -> bool:
    """Count one attempt and say whether it is within the limit. One statement, so
    two servers counting at the same moment cannot both let the last one through."""
    now = datetime.now(UTC)
    key = vault().fingerprint(who, f"throttle/{name}")[0]
    dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
    expired = ThrottleRow.resets_at <= now
    statement = (
        dialect.insert(ThrottleRow)
        .values(key=key, count=1, resets_at=now + window)
        .on_conflict_do_update(
            index_elements=["key"],
            set_={
                "count": case((expired, 1), else_=ThrottleRow.count + 1),
                "resets_at": case((expired, now + window), else_=ThrottleRow.resets_at),
            },
        )
        .returning(ThrottleRow.count)
    )
    return session.execute(statement).scalar_one() <= limit


def _forgive(session: Session, name: str, who: str) -> None:
    key = vault().fingerprint(who, f"throttle/{name}")[0]
    session.execute(delete(ThrottleRow).where(ThrottleRow.key == key))


def sign_in(
    session: Session, email: str, password: str, code: str, ip: str, device: str
) -> tuple[UserRow, str] | None:
    """The person and their session token, or None if a one-time code is needed too.

    Commits as it goes, so a refused attempt is still counted and no database lock
    is held during the slow password check.
    """
    email = email.strip().lower()
    pair = f"{email}|{ip}"
    limits = (("sign-in", pair, 5), ("sign-in-ip", ip, 50), ("sign-in-email", email, 30))
    within = all([allow(session, name, who, limit) for name, who, limit in limits])
    user = session.scalars(select(UserRow).where(UserRow.email == email)).first()
    if not within:
        if user:
            _note_block(session, user)
        session.commit()
        raise AccountError(TOO_MANY, 429)
    session.commit()

    correct = check_password(password, user.password_hash if user else _NOBODY)
    if not user or not correct or not user.active:
        raise AccountError(WRONG, 401)
    if user.totp_secret:
        if not code:
            _forgive(session, "sign-in", pair)  # the password was right
            session.commit()
            if not allow(session, "code", email, 10):
                session.commit()
                raise AccountError(TOO_MANY, 429)
            session.commit()
            return None
        user = session.get(UserRow, user.id, with_for_update=True, populate_existing=True)
        if not _use_code(session, user, code):
            session.rollback()
            raise AccountError(WRONG_CODE, 401, "wrong_code")
    if is_outdated(user.password_hash):
        user.password_hash = hash_password(password)
    for name, who, _ in limits:
        if name != "sign-in-ip":
            _forgive(session, name, who)
    _forgive(session, "code", email)

    now = datetime.now(UTC)
    session.execute(delete(SessionRow).where(SessionRow.seen_at < now - LONGEST))
    session.execute(delete(ThrottleRow).where(ThrottleRow.resets_at < now))
    token = new_token()
    hashed = token_hash(token)
    session.add(
        SessionRow(
            token_hash=hashed,
            id=hashlib.sha256(hashed.encode()).hexdigest()[:16],
            user_id=user.id,
            device=device,
            created_at=now,
            seen_at=now,
        )
    )
    history.record(session, user.email, "signed_in", device)
    session.commit()
    return user, token


def _note_block(session: Session, user: UserRow) -> None:
    """Once per window is enough to be noticed; more would let a stranger fill the table."""
    if allow(session, "block-noted", user.email, 1):
        history.record(session, user.email, "sign_in_blocked")


def _use_code(session: Session, user: UserRow, code: str) -> bool:
    code = code.strip().upper().replace(" ", "")
    if step := totp_step(user.totp_secret, code, user.totp_step):
        user.totp_step = step
        return True
    hashed = token_hash(code)
    if hashed in user.recovery:
        user.recovery = [c for c in user.recovery if c != hashed]
        history.record(session, user.email, "recovery_used", left=len(user.recovery))
        return True
    return False


def who_is(session: Session, token: str) -> tuple[UserRow, SessionRow] | None:
    if not token:
        return None
    found = session.execute(
        select(UserRow, SessionRow)
        .join(SessionRow, SessionRow.user_id == UserRow.id)
        .where(SessionRow.token_hash == token_hash(token))
    ).first()
    now = datetime.now(UTC)
    if not found or not found[0].active:
        return None
    user, device = found
    if now - device.seen_at > IDLE or now - device.created_at > LONGEST:
        session.delete(device)
        session.commit()
        return None
    if now - device.seen_at > timedelta(minutes=5):
        device.seen_at = now
        session.commit()
    return user, device


def sign_out(session: Session, user: UserRow, device: SessionRow) -> None:
    session.delete(device)
    history.record(session, user.email, "signed_out", device.device)


def sign_out_device(session: Session, user: UserRow, public_id: str) -> None:
    device = session.scalars(
        select(SessionRow).where(SessionRow.user_id == user.id, SessionRow.id == public_id)
    ).first()
    if device:
        session.delete(device)
        history.record(session, user.email, "device_signed_out", device.device)


def devices(session: Session, user: UserRow) -> list[SessionRow]:
    query = select(SessionRow).where(SessionRow.user_id == user.id)
    return list(session.scalars(query.order_by(SessionRow.seen_at.desc())))


def _sign_out_everywhere(session: Session, user: UserRow, keep: str = "") -> None:
    session.execute(
        delete(SessionRow).where(SessionRow.user_id == user.id, SessionRow.token_hash != keep),
        execution_options={"synchronize_session": False},
    )


def change_password(session: Session, user: UserRow, device: SessionRow, old: str, new: str):
    if not allow(session, "password", user.email, 10):
        session.commit()
        raise AccountError(TOO_MANY, 429)
    session.commit()
    if not check_password(old, user.password_hash):
        raise AccountError(
            Say("Your current password is not right.", "আপনার এখনকার পাসওয়ার্ড ঠিক হয়নি।")
        )
    if old == new:
        raise AccountError(
            Say("Choose a password you are not using now.", "এখনকার পাসওয়ার্ড বাদে অন্য একটি দিন।")
        )
    if weak := weakness(new, user.email):
        raise AccountError(_WEAK[weak], 422)
    user.password_hash, user.must_change = hash_password(new), False
    _sign_out_everywhere(session, user, keep=device.token_hash)
    history.record(session, user.email, "password_changed")


# --- two-step sign-in ----------------------------------------------------------


def two_step_offer(user: UserRow) -> dict:
    """A secret for the person's authenticator app. Nothing changes until they prove it works."""
    if user.totp_secret:
        raise AccountError(Say("Two-step sign-in is already on.", "দুই ধাপের সাইন ইন আগেই চালু আছে।"))
    secret = new_totp_secret()
    link = f"otpauth://totp/Milao:{user.email}?secret={secret}&issuer=Milao"
    code = segno.make(link, error="m")
    size = code.symbol_size(border=2)[0]
    path = "".join(
        f"M{x} {y}h1v1h-1z"
        for y, row in enumerate(code.matrix_iter(border=2))
        for x, dark in enumerate(row)
        if dark
    )
    return {"secret": secret, "qr": {"size": size, "path": path}}


def two_step_on(session: Session, user: UserRow, secret: str, code: str) -> list[str]:
    if user.totp_secret:
        raise AccountError(Say("Two-step sign-in is already on.", "দুই ধাপের সাইন ইন আগেই চালু আছে।"))
    try:
        step = totp_step(secret, code.replace(" ", ""), 0)
    except ValueError:
        step = None
    if step is None:
        raise AccountError(WRONG_CODE, 422)
    codes = [random_code() for _ in range(RECOVERY_CODES)]
    user.totp_secret, user.totp_step = secret, step
    user.recovery = [token_hash(c) for c in codes]
    history.record(session, user.email, "two_step_on")
    return codes


def two_step_off(session: Session, user: UserRow, password: str) -> None:
    if not allow(session, "password", user.email, 10):
        session.commit()
        raise AccountError(TOO_MANY, 429)
    session.commit()
    if not check_password(password, user.password_hash):
        raise AccountError(
            Say("Your current password is not right.", "আপনার এখনকার পাসওয়ার্ড ঠিক হয়নি।")
        )
    user.totp_secret, user.totp_step, user.recovery = "", 0, []
    history.record(session, user.email, "two_step_off")


# --- looking after other people's accounts (owners) ------------------------------


def people(session: Session) -> list[dict]:
    signed_in = dict(
        session.execute(
            select(SessionRow.user_id, func.max(SessionRow.seen_at)).group_by(SessionRow.user_id)
        ).all()
    )
    # Signing out deletes the session, so the history remembers people who are not in now.
    earlier = dict(
        session.execute(
            select(HistoryRow.who, func.max(HistoryRow.at))
            .where(HistoryRow.action.in_(("signed_in", "signed_out")))
            .group_by(HistoryRow.who)
        ).all()
    )
    return [
        {
            "id": u.id,
            "email": u.email,
            "name": u.name,
            "role": u.role,
            "active": u.active,
            "two_step": bool(u.totp_secret),
            "seen_at": max(filter(None, (signed_in.get(u.id), earlier.get(u.email))), default=None),
        }
        for u in session.scalars(select(UserRow).order_by(UserRow.name, UserRow.id))
    ]


def add_person(session: Session, email: str, name: str, role: str, who: str) -> tuple[UserRow, str]:
    """The new account and a starting password, shown once and changed at first sign-in."""
    email, name = email.strip().lower(), name.strip()
    if role not in ROLES or not name or "@" not in email.strip("@"):
        raise AccountError(
            Say("Give a name, an email address and a role.", "নাম, ইমেইল আর ভূমিকা দিন।"), 422
        )
    if session.scalars(select(UserRow.id).where(UserRow.email == email)).first():
        raise AccountError(
            Say("Someone already uses that email address.", "এই ইমেইল আগেই একজন ব্যবহার করছেন।")
        )
    password = random_code(4)
    user = UserRow(
        email=email, name=name, role=role, password_hash=hash_password(password), must_change=True
    )
    session.add(user)
    session.flush()
    history.record(session, who, "person_added", email, role=role)
    return user, password


def change_person(
    session: Session, person_id: int, who: UserRow, role: str | None, active: bool | None
) -> UserRow:
    user = _other(session, person_id, who)
    if role is not None and role != user.role:
        if role not in ROLES:
            raise AccountError(Say("There is no such role.", "এমন কোনো ভূমিকা নেই।"), 422)
        history.record(session, who.email, "role_changed", user.email, old=user.role, new=role)
        user.role = role
    if active is not None and active != user.active:
        user.active = active
        if not active:
            _sign_out_everywhere(session, user)
        history.record(
            session, who.email, "person_restored" if active else "person_stopped", user.email
        )
    return user


def reset_person(session: Session, person_id: int, who: UserRow) -> str:
    """For someone who lost their password or phone. Signs them out everywhere."""
    user = _other(session, person_id, who)
    password = random_code(4)
    user.password_hash, user.must_change = hash_password(password), True
    user.totp_secret, user.totp_step, user.recovery = "", 0, []
    _sign_out_everywhere(session, user)
    history.record(session, who.email, "password_reset", user.email)
    return password


def _other(session: Session, person_id: int, who: UserRow) -> UserRow:
    user = session.get(UserRow, person_id)
    if not user:
        raise AccountError(Say("There is no such person.", "এমন কেউ নেই।"), 404)
    if user.id == who.id:
        # Owners cannot demote or stop themselves, so there is always one left.
        raise AccountError(
            Say(
                "You cannot change your own role. Ask another owner.",
                "নিজের ভূমিকা নিজে বদলানো যায় না। অন্য একজন মালিককে বলুন।",
            )
        )
    return user


def not_shared(settings: Settings) -> None:
    if settings.public_demo:
        raise AccountError(SHARED, 403)


def device_name(agent: str) -> str:
    """'Chrome on Windows': enough to recognise your own phone, and nothing more."""
    browsers = (("Edg", "Edge"), ("OPR", "Opera"), ("SamsungBrowser", "Samsung Internet"),
                ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari"))  # fmt: skip
    systems = (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
               ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux"))  # fmt: skip
    browser = next((name for mark, name in browsers if mark in agent), "")
    system = next((name for mark, name in systems if mark in agent), "")
    return " on ".join(part for part in (browser, system) if part) or "Unknown device"
