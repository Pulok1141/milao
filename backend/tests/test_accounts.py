import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from conftest import KEY, PASSWORD
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update

from milao import history
from milao.config import Settings, SettingsError
from milao.db import HistoryRow, SessionRow, ThrottleRow, UserRow
from milao.security import (
    check_password,
    hash_password,
    is_outdated,
    totp,
    totp_step,
    unusable_hash,
    weakness,
)
from milao.web import create_app

GOOD = "a short sentence about rain"


def try_sign_in(client, email="analyst@shop.test", password=PASSWORD, code="", **headers):
    body = {"email": email, "password": password, "code": code}
    reply = client.post("/api/sign-in", json=body, headers=headers)
    client.cookies.clear()
    return reply


def test_the_session_cookie_is_hidden_from_scripts_and_other_sites(client):
    cookie = try_sign_in(client).headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert "token" not in try_sign_in(client).text


def test_the_cookie_is_secure_behind_an_https_proxy(settings, sessions, model):
    behind = Settings(**(vars_of(settings) | {"proxy_hops": 1}))
    with TestClient(create_app(behind, model), headers={"X-Milao": "1"}) as client:
        reply = try_sign_in(client, **{"X-Forwarded-Proto": "https"})
        assert "Secure" in reply.headers["set-cookie"]
        assert "max-age" in reply.headers["strict-transport-security"]


def vars_of(settings) -> dict:
    return {name: getattr(settings, name) for name in settings.__dataclass_fields__}


def test_guessing_a_password_is_stopped(client, sessions):
    for _ in range(5):
        assert try_sign_in(client, password="wrong").status_code == 401
    # Now even the right password has to wait, and the owner of the account can see why.
    assert try_sign_in(client).status_code == 429
    assert try_sign_in(client, "viewer@shop.test").status_code == 200
    with sessions() as session:
        actions = session.scalars(select(HistoryRow.action).where(HistoryRow.who.like("anal%")))
        assert list(actions) == ["sign_in_blocked"]
    with sessions.begin() as session:
        session.execute(update(ThrottleRow).values(resets_at=datetime.now(UTC)))
    assert try_sign_in(client).status_code == 200


def test_an_invented_address_does_not_get_around_the_limit(settings, sessions, model):
    behind = Settings(**(vars_of(settings) | {"proxy_hops": 1}))
    with TestClient(create_app(behind, model), headers={"X-Milao": "1"}) as client:
        # The caller writes the left part. Only the last entry comes from our proxy.
        codes = [
            try_sign_in(client, password="x", **{"X-Forwarded-For": f"10.0.0.{i}, 8.8.8.8"})
            for i in range(6)
        ]
        assert [r.status_code for r in codes] == [401] * 5 + [429]


def test_requests_from_other_sites_are_refused(client, sign_in):
    analyst = sign_in("analyst")
    assert client.post("/api/runs", headers=analyst).status_code == 200
    del client.headers["X-Milao"]
    assert client.post("/api/runs", headers=analyst).status_code == 403


def test_signing_out_ends_the_session_at_once(client, sign_in):
    phone, laptop = sign_in("analyst"), sign_in("analyst")
    assert client.post("/api/sign-out", headers=phone).status_code == 200
    assert client.get("/api/me", headers=phone).status_code == 401
    assert client.get("/api/me", headers=laptop).status_code == 200


def test_a_person_can_sign_out_their_other_devices_but_nobody_elses(client, sign_in):
    here, there, other = sign_in("analyst"), sign_in("analyst"), sign_in("viewer")
    listed = client.get("/api/account/devices", headers=here).json()
    assert [d["here"] for d in listed].count(True) == 1
    lost = next(d["id"] for d in listed if not d["here"])
    client.delete(f"/api/account/devices/{lost}", headers=other)
    assert client.get("/api/me", headers=there).status_code == 200
    client.delete(f"/api/account/devices/{lost}", headers=here)
    assert client.get("/api/me", headers=there).status_code == 401


def test_an_idle_session_ends(client, sign_in, sessions):
    analyst = sign_in("analyst")
    with sessions.begin() as session:
        session.execute(update(SessionRow).values(seen_at=datetime.now(UTC) - timedelta(hours=13)))
    assert client.get("/api/me", headers=analyst).status_code == 401


def test_a_copy_of_the_database_signs_nobody_in(client, sign_in, sessions):
    token = sign_in("analyst")["Cookie"].split("=")[1]
    with sessions() as session:
        stored = session.scalars(select(SessionRow)).one()
        hashed, public = stored.token_hash, stored.id
    assert token not in (hashed, public)
    for stolen in (hashed, public):
        reply = client.get("/api/me", headers={"Cookie": f"milao_session={stolen}"})
        assert reply.status_code == 401


def test_changing_a_password(client, sign_in):
    here, there = sign_in("analyst"), sign_in("analyst")

    def change(old, new):
        return client.post("/api/account/password", json={"old": old, "new": new}, headers=here)

    assert change("wrong", GOOD).status_code == 409
    assert change(PASSWORD, "short").status_code == 422
    assert change(PASSWORD, "password2026").status_code == 422
    assert change(PASSWORD, GOOD).status_code == 200
    assert client.get("/api/me", headers=here).status_code == 200
    assert client.get("/api/me", headers=there).status_code == 401
    assert try_sign_in(client).status_code == 401
    assert try_sign_in(client, password=GOOD).status_code == 200


def test_two_step_sign_in(client, sign_in, sessions, monkeypatch):
    analyst = sign_in("analyst")
    offer = client.post("/api/account/two-step/offer", headers=analyst).json()
    assert offer["qr"]["path"].startswith("M")
    clock = [1_800_000_000.0]
    monkeypatch.setattr("milao.security.time.time", lambda: clock[0])

    def code(at=0):
        return totp(offer["secret"], int(clock[0] // 30) + at)

    wrong = {"secret": offer["secret"], "code": "000000"}
    assert client.post("/api/account/two-step/on", json=wrong, headers=analyst).status_code == 422
    right = {"secret": offer["secret"], "code": code()}
    codes = client.post("/api/account/two-step/on", json=right, headers=analyst).json()
    assert len(codes["recovery_codes"]) == 8

    assert try_sign_in(client).json() == {"needs_code": True}
    assert "set-cookie" not in try_sign_in(client).headers
    assert try_sign_in(client, code=code()).status_code == 401  # already used to switch it on
    clock[0] += 30
    assert try_sign_in(client, code=code()).json() == {"needs_code": False}
    assert try_sign_in(client, code=code()).status_code == 401  # a seen code is worth nothing

    recovery = codes["recovery_codes"][0]
    assert try_sign_in(client, code=recovery.lower()).json() == {"needs_code": False}
    assert try_sign_in(client, code=recovery).status_code == 401
    assert client.get("/api/me", headers=analyst).json()["recovery_left"] == 7
    with sessions() as session:
        raw = session.execute(text("SELECT totp_secret FROM users WHERE name='analyst'")).scalar()
        assert offer["secret"] not in raw

    off = "/api/account/two-step/off"
    assert client.post(off, json={"password": "wrong"}, headers=analyst).status_code == 409
    assert (
        client.post(off, json={"password": PASSWORD}, headers=analyst).json()["two_step"] is False
    )


def test_guessing_a_one_time_code_is_stopped(client, sign_in, sessions):
    with sessions.begin() as session:
        user = session.scalars(select(UserRow).where(UserRow.name == "analyst")).one()
        user.totp_secret = "JBSWY3DPEHPK3PXP"
    refused = 0
    for _ in range(40):
        try_sign_in(client)  # asking again must not buy more guesses
        refused += try_sign_in(client, code="123456").status_code == 429
    assert refused >= 20


def test_codes_match_the_published_examples():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238, appendix B
    for now, code in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
        assert totp(secret, now // 30) == code
        assert totp_step(secret, code, 0, now) == now // 30
    assert totp_step(secret, "287082", 0, 59 + 90) is None


def test_owners_see_when_a_person_was_last_in_even_after_they_sign_out(client, sign_in):
    owner, analyst = sign_in("owner"), sign_in("analyst")
    client.post("/api/sign-out", headers=analyst)
    seen = {p["role"]: p["seen_at"] for p in client.get("/api/people", headers=owner).json()}
    assert seen["owner"] and seen["analyst"]
    assert seen["approver"] is None


def test_owners_look_after_people(client, sign_in):
    owner = sign_in("owner")
    new = {"email": " Mina@Shop.test ", "name": "Mina", "role": "analyst"}
    password = client.post("/api/people", json=new, headers=owner).json()["starting_password"]
    assert client.post("/api/people", json=new, headers=owner).status_code == 409

    mina = sign_in("mina", password)
    assert client.get("/api/me", headers=mina).json()["must_change"]
    assert client.get("/api/summary", headers=mina).status_code == 403
    body = {"old": password, "new": GOOD}
    assert client.post("/api/account/password", json=body, headers=mina).status_code == 200
    assert client.get("/api/summary", headers=mina).status_code == 200

    people = client.get("/api/people", headers=owner).json()
    ids = {p["name"]: p["id"] for p in people}
    url = f"/api/people/{ids['Mina']}"
    client.patch(url, json={"role": "viewer"}, headers=owner)
    assert client.post("/api/runs", headers=mina).status_code == 403
    client.patch(url, json={"active": False}, headers=owner)
    assert client.get("/api/me", headers=mina).status_code == 401
    assert try_sign_in(client, "mina@shop.test", GOOD).status_code == 401
    client.patch(url, json={"active": True}, headers=owner)
    assert try_sign_in(client, "mina@shop.test", GOOD).status_code == 200
    fresh = client.post(f"{url}/reset", headers=owner).json()["starting_password"]
    assert try_sign_in(client, "mina@shop.test", GOOD).status_code == 401
    assert try_sign_in(client, "mina@shop.test", fresh).status_code == 200

    myself = f"/api/people/{ids['owner']}"
    assert client.patch(myself, json={"role": "viewer"}, headers=owner).status_code == 409
    for role in ("viewer", "analyst", "approver"):
        assert client.get("/api/people", headers=sign_in(role)).status_code == 403


def test_owners_still_cannot_approve_their_own_decisions(client, sign_in):
    from test_api import upload

    from milao.intake import LAYOUTS

    owner = sign_in("owner")
    order = "\nORD-7,nodipay,manual,9000,paid,2026-12-01T10:00:00,01700000000,FAKE00000X,\n"
    upload(client, "orders", ",".join(LAYOUTS["orders"][1]) + order, owner)
    client.post("/api/runs", headers=owner)
    case = client.get("/api/cases", headers=owner).json()["cases"][0]["id"]
    body = {"action": "hold_order"}
    client.post(f"/api/cases/{case}/decide", json=body, headers=owner)
    assert client.post(f"/api/cases/{case}/approve", headers=owner).status_code == 409
    assert client.post(f"/api/cases/{case}/approve", headers=sign_in("approver")).status_code == 200


def test_history_shows_who_did_what(client, sign_in):
    analyst, approver = sign_in("analyst"), sign_in("approver")
    client.post("/api/runs", headers=analyst)
    own = client.get("/api/history", headers=analyst).json()
    assert not own["everyone"] and {r["who"] for r in own["rows"]} == {"analyst@shop.test"}
    assert own["rows"][0]["action"] == "reconciled"
    everything = client.get("/api/history", headers=approver).json()
    assert everything["everyone"] and len({r["who"] for r in everything["rows"]}) == 2
    older = client.get(
        f"/api/history?before={everything['rows'][0]['seq']}", headers=approver
    ).json()
    assert len(older["rows"]) == len(everything["rows"]) - 1


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE history SET who='someone@else' WHERE seq=2",
        "DELETE FROM history WHERE seq=2",
        "UPDATE history SET detail='{}' WHERE seq=2",
    ],
)
def test_editing_history_is_noticed(sessions, damage):
    with sessions.begin() as session:
        for name in ("a", "b", "c"):
            history.record(session, name, "signed_in", "Chrome on Windows", left=1)
        assert history.verify(session)["ok"]
        session.execute(text(damage))
        session.expire_all()
        found = history.verify(session)
        assert (found["ok"], found["broken_at"]) == (False, 2)


def test_passwords_are_slow_to_guess(monkeypatch):
    from conftest import REAL_ARGON

    # At or above every setting OWASP lists for Argon2id with this much memory.
    assert REAL_ARGON["memory_cost"] >= 19 * 1024 and REAL_ARGON["iterations"] >= 2
    monkeypatch.setattr("milao.security.ARGON", REAL_ARGON)
    stored = hash_password(GOOD)
    assert stored.startswith("$argon2id$v=19$m=19456,t=3,p=1$")
    assert check_password(GOOD, stored) and not check_password("x", stored)


def test_older_password_records_are_renewed(client, sessions):
    old = "00112233445566778899aabbccddeeff$"
    import hashlib

    digest = hashlib.scrypt(PASSWORD.encode(), salt=bytes.fromhex(old[:-1]), n=2**14, r=8, p=1)
    with sessions.begin() as session:
        user = session.scalars(select(UserRow).where(UserRow.name == "analyst")).one()
        user.password_hash = old + digest.hex()
    assert try_sign_in(client).status_code == 200
    with sessions() as session:
        user = session.scalars(select(UserRow).where(UserRow.name == "analyst")).one()
        assert not is_outdated(user.password_hash) and check_password(PASSWORD, user.password_hash)
    assert hash_password("x") != hash_password("x")
    assert weakness("aaaaaaaaaaaa", "x@y.z") == "easy"
    assert weakness("nadia-loves-tea", "nadia@shop.test") == "easy"
    assert weakness(GOOD, "nadia@shop.test") is None


def test_every_reply_carries_the_security_headers(client):
    for path in ("/api/health", "/", "/api/nothing"):
        headers = client.get(path).headers
        assert "script-src 'self'" in headers["content-security-policy"]
        assert "unsafe" not in headers["content-security-policy"]
        assert headers["x-frame-options"] == "DENY"
        assert headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_only_known_addresses_are_answered(settings, sessions, model):
    named = Settings(**(vars_of(settings) | {"hosts": ("milao.example",)}))
    with TestClient(create_app(named, model)) as client:
        assert client.get("/api/health").status_code == 400
        assert client.get("/api/health", headers={"Host": "milao.example"}).status_code == 200


def test_oversized_requests_are_cut_off(client, sign_in):
    big = {"question": "x" * 100_000}
    assert client.post("/api/ask", json=big, headers=sign_in("viewer")).status_code == 413

    def pieces():
        for _ in range(100):
            yield b"x" * 1000

    assert client.post("/api/webhooks/nodipay", content=pieces()).status_code == 413


def test_logs_do_not_hold_what_people_searched_for(client, sign_in, caplog):
    logging.getLogger("milao").propagate = True
    with caplog.at_level(logging.INFO, "milao.web"):
        client.get("/api/cases?q=01712345678", headers=sign_in("viewer"))
    lines = [r.fields for r in caplog.records if hasattr(r, "fields")]
    assert lines[-1]["path"] == "/api/cases" and lines[-1]["status"] == 200
    assert "01712345678" not in str(lines)


def test_metrics_need_their_own_token(settings, sessions, model):
    watched = Settings(**(vars_of(settings) | {"metrics_token": "look"}))
    with TestClient(create_app(watched, model)) as client:
        client.get("/api/health")
        assert client.get("/api/metrics").status_code == 404
        reply = client.get("/api/metrics", headers={"Authorization": "Bearer look"})
        assert 'milao_requests_total{method="GET",route="/health",status="200"}' in reply.text
        assert 'milao_cases{status="open"} 0.0' in reply.text


def test_real_use_needs_a_real_key(tmp_path):
    with pytest.raises(SettingsError, match="milao keys"):
        create_app(Settings(database_url=f"sqlite:///{tmp_path}/x.db"))
    assert KEY not in repr(Settings(encryption_keys=(KEY,)))


def test_shared_demo_accounts_cannot_be_changed(database_url, model):
    from milao.demo import DEMO_PASSWORD

    settings = Settings(database_url=database_url, demo=True, public_demo=True)
    with TestClient(create_app(settings, model), headers={"X-Milao": "1"}) as client:
        client.post("/api/sign-in", json={"email": "rahima@demo.milao", "password": DEMO_PASSWORD})
        body = {"old": DEMO_PASSWORD, "new": GOOD}
        assert client.post("/api/account/password", json=body).status_code == 403
        assert client.post("/api/account/two-step/offer").status_code == 403
        assert client.patch("/api/people/1", json={"active": False}).status_code == 403


def test_refusals_come_in_the_readers_language(client, sign_in):
    bangla = {"X-Milao-Lang": "bn"}
    assert "পাসওয়ার্ড" in try_sign_in(client, password="wrong", **bangla).json()["detail"]
    viewer = sign_in("viewer") | bangla
    assert "বদলানো যায় না" in client.post("/api/runs", headers=viewer).json()["detail"]


def test_the_stand_in_for_unknown_people_looks_real_and_matches_nothing():
    real, fake = hash_password("nobody"), unusable_hash()
    assert [len(part) for part in fake.split("$")] == [len(part) for part in real.split("$")]
    assert not is_outdated(fake) and not check_password("nobody", fake)


def test_a_demo_and_a_real_shop_never_share_a_database(settings, model):
    demo_shop = replace(settings, demo=True)
    with TestClient(create_app(demo_shop, model)):
        pass
    create_app(demo_shop, model)  # starting the demo again is fine
    with pytest.raises(SettingsError, match="made by the demo"):
        create_app(settings, model)


def test_the_demo_will_not_open_a_real_shop(settings, sessions, model):
    create_app(settings, model)
    with pytest.raises(SettingsError, match="belongs to a real shop"):
        create_app(replace(settings, demo=True), model)


def test_a_server_answers_only_to_its_own_name(settings, sessions, model):
    app = create_app(replace(settings, hosts=("shop.example",)), model)
    with TestClient(app) as client:
        for host, status in (("shop.example", 200), ("127.0.0.1:8000", 200), ("evil.example", 400)):
            assert client.get("/api/ready", headers={"Host": host}).status_code == status
