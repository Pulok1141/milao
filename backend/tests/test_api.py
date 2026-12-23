import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import SECRET
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from milao.config import Settings
from milao.db import PaymentRow
from milao.demo import DEMO_PASSWORD, DEMO_USERS
from milao.intake import LAYOUTS, sample_csv
from milao.security import sign_webhook
from milao.web import create_app

EVENT = {
    "event_id": "evt-1",
    "payment": {
        "trx_id": "8N7QK2LM4X",
        "kind": "payment",
        "amount": "1310.00",
        "occurred_at": "2026-12-18T20:12:00+06:00",
        "payer_phone": "+880 1712-345678",
    },
}


def send(client, event, secret=SECRET, at=None, provider="nodipay", tamper=b""):
    body = json.dumps(event).encode()
    at = int(time.time()) if at is None else at
    headers = {
        "X-Milao-Timestamp": str(at),
        "X-Milao-Signature": sign_webhook(body, at, secret),
    }
    return client.post(f"/api/webhooks/{provider}", content=body + tamper, headers=headers)


def count(sessions) -> int:
    with sessions() as session:
        return session.scalar(select(func.count()).select_from(PaymentRow))


def upload(client, kind, text, headers):
    return client.post(
        f"/api/import/{kind}", files={"file": (f"{kind}.csv", text)}, headers=headers
    )


def test_a_webhook_is_stored_once(client, sessions):
    assert send(client, EVENT).json() == {"result": "stored"}
    assert send(client, EVENT).json() == {"result": "duplicate"}
    # The same payment announced again under a new event ID.
    assert send(client, EVENT | {"event_id": "evt-2"}).json() == {"result": "duplicate"}
    assert count(sessions) == 1
    with sessions() as session:
        payment = session.scalars(select(PaymentRow)).one()
        assert (payment.amount, payment.payer_phone) == (131000, "01712345678")


def test_simultaneous_deliveries_are_stored_once(client, sessions):
    with ThreadPoolExecutor(8) as pool:
        replies = list(pool.map(lambda _: send(client, EVENT).json()["result"], range(8)))
    assert sorted(replies) == ["duplicate"] * 7 + ["stored"]
    assert count(sessions) == 1


def test_forged_and_old_webhooks_are_refused(client, sessions):
    assert send(client, EVENT, secret="wrong").status_code == 401
    assert send(client, EVENT, tamper=b" ").status_code == 401
    assert send(client, EVENT, at=int(time.time()) - 3600).status_code == 401
    assert client.post("/api/webhooks/nodipay", json=EVENT).status_code == 401
    assert send(client, EVENT, provider="shapla").status_code == 404
    assert count(sessions) == 0


def test_a_webhook_cannot_rewrite_history(client, sessions):
    send(client, EVENT)
    changed = {"event_id": "evt-9", "payment": EVENT["payment"] | {"amount": "1.00"}}
    assert send(client, changed).status_code == 409
    assert send(client, EVENT | {"payment": changed["payment"]}).status_code == 409
    assert send(client, changed).status_code == 409  # the refusal was not remembered as done
    assert send(client, {"event_id": "evt-3"}).status_code == 422
    assert count(sessions) == 1


def test_sign_in_is_required(client, sign_in):
    assert client.get("/api/summary").status_code == 401
    assert client.get("/api/summary", headers={"Cookie": "milao_session=x"}).status_code == 401
    wrong = {"email": "analyst@shop.test", "password": "wrong"}
    assert client.post("/api/sign-in", json=wrong).status_code == 401
    assert client.get("/api/summary", headers=sign_in("viewer")).status_code == 200


def test_roles_limit_what_people_can_do(client, sign_in):
    viewer, analyst = sign_in("viewer"), sign_in("analyst")
    assert client.post("/api/runs", headers=viewer).status_code == 403
    assert upload(client, "orders", sample_csv("orders"), viewer).status_code == 403
    assert client.post("/api/cases/1/approve", headers=analyst).status_code == 403
    assert client.post("/api/runs", headers=analyst).status_code == 200
    assert client.post("/api/demo/reset", headers=analyst).status_code == 404


def test_the_sample_files_work_and_can_be_sent_twice(client, sign_in):
    analyst = sign_in("analyst")
    for kind in LAYOUTS:
        text = client.get(f"/api/import/{kind}/sample.csv").text
        rows = len(text.strip().splitlines()) - 1
        assert upload(client, kind, text, analyst).json()["added"] == rows
        assert upload(client, kind, text, analyst).json() == {
            "added": 0,
            "updated": 0,
            "unchanged": rows,
        }
    assert client.post("/api/runs", headers=analyst).json()["new_matches"] == 2


def test_one_bad_row_stops_the_whole_file(client, sign_in, sessions):
    text = sample_csv("payments") + "nodipay,,payment,12.345,yesterday,,,\n"
    reply = upload(client, "payments", text, sign_in("analyst"))
    assert reply.status_code == 422
    assert len(reply.json()["rows"]) == 3
    assert reply.json()["rows"][0].startswith("Row 4")
    assert count(sessions) == 0


def test_imports_may_update_status_but_not_amounts(client, sign_in):
    analyst = sign_in("analyst")
    text = sample_csv("orders")
    upload(client, "orders", text, analyst)
    paid = text.replace("unpaid", "paid")
    assert upload(client, "orders", paid, analyst).json()["updated"] == 1
    reply = upload(client, "orders", text.replace("610.00", "10.00"), analyst)
    assert reply.status_code == 409
    assert "amount" in reply.json()["rows"][0]


@pytest.mark.parametrize(
    ("content", "message"),
    [(b"\xff\xfe\x00", "UTF-8"), (b"", "missing"), (b"ref,provider\nx,y\n", "amount")],
)
def test_unreadable_files_say_what_is_wrong(client, sign_in, content, message):
    reply = upload(client, "orders", content, sign_in("analyst"))
    assert reply.status_code == 422 and message in reply.json()["detail"]


def test_a_case_from_start_to_finish(client, sign_in):
    analyst, approver = sign_in("analyst"), sign_in("approver")
    header = ",".join(LAYOUTS["orders"][1])
    order = "\n=ORD-7,nodipay,manual,9000,paid,2026-12-01T10:00:00,01700000000,FAKE00000X,\n"
    upload(client, "orders", header + order, analyst)
    client.post("/api/runs", headers=analyst)
    found = client.get("/api/cases?q=ord-7", headers=analyst).json()
    assert (found["total"], found["amount"]) == (1, 900000)
    url = f"/api/cases/{found['cases'][0]['id']}"

    body = {"action": "hold_order", "note": "Asked for a screenshot"}
    assert client.post(f"{url}/decide", json=body, headers=analyst).json()["status"] == "pending"
    assert client.post(f"{url}/decide", json=body, headers=analyst).status_code == 409
    assert client.get("/api/summary", headers=analyst).json()["pending"] == 1
    done = client.post(f"{url}/approve", headers=approver).json()
    assert (done["status"], done["decided_by"]) == ("resolved", "approver@shop.test")

    export = client.get("/api/cases/export.csv?status=closed", headers=analyst).text
    assert "'=ORD-7" in export  # a spreadsheet will not run it as a formula
    assert client.get("/api/books/verify", headers=analyst).json()["ok"]


def test_the_demo_starts_with_something_to_look_at(database_url, model):
    settings = Settings(database_url=database_url, demo=True)
    with TestClient(create_app(settings, model), headers={"X-Milao": "1"}) as client:
        login = {"email": DEMO_USERS[0][0], "password": DEMO_PASSWORD}
        assert client.post("/api/sign-in", json=login).json() == {"needs_code": False}
        summary = client.get("/api/summary").json()
        assert summary["kinds"]["needs_review"]["count"] > 0
        assert summary["pending"] > 0
        assert client.post("/api/demo/reset").status_code == 200
        assert client.get("/api/me").status_code == 200  # starting over signs nobody out
