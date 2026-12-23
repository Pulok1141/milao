import pytest
from conftest import KEY, NOW, store
from sqlalchemy import select, text

from milao import crypto, privacy
from milao.backup import BackupError, make, restore
from milao.config import Settings
from milao.crypto import KeyProblem, Vault, new_key
from milao.db import CaseRow, OrderRow, PaymentRow, connect, upgrade
from milao.domain import Order, Payment, Snapshot
from milao.intake import import_csv
from milao.ledger import verify
from milao.service import load_snapshot, run

PHONE = "01712345678"
OTHER = "01898765432"


def shop() -> Snapshot:
    at = NOW.replace(day=18)
    return Snapshot(
        [
            Order("ORD-1", "nodipay", "manual", 131000, "paid", at, PHONE, "8N7QK2LM4X"),
            Order("ORD-2", "nodipay", "manual", 99000, "paid", at, PHONE, "NOTHERE001"),
            Order("ORD-3", "nodipay", "manual", 70000, "paid", at, OTHER, ""),
        ],
        [
            Payment("nodipay", "8N7QK2LM4X", "payment", 131000, at, PHONE),
            Payment("nodipay", "AAAA111111", "payment", 70000, at, "01500000001"),
            Payment("nodipay", "BBBB222222", "payment", 70000, at, "01500000002"),
        ],
        [],
        [],
    )


@pytest.fixture
def filled(settings, sessions, model):
    with sessions.begin() as session:
        store(session, shop())
        run(session, settings, model, NOW, "test")
    return sessions


def dump(sessions) -> str:
    """Everything a thief would see."""
    with sessions() as session:
        tables = ("orders", "payments", "cases", "history", "journal", "forgotten", "throttle")
        return str([session.execute(text(f"SELECT * FROM {t}")).all() for t in tables])


def test_phone_numbers_are_unreadable_in_the_database(filled):
    seen = dump(filled)
    assert "ORD-1" in seen and "8N7QK2LM4X" in seen
    for phone in (PHONE, OTHER, "01500000001"):
        assert phone not in seen
    with filled() as session:
        assert load_snapshot(session).orders[0].customer_phone == PHONE


def test_a_sealed_value_cannot_be_read_changed_or_moved():
    vault = Vault((KEY,))
    sealed = vault.seal(PHONE, "orders.customer_phone")
    assert sealed != vault.seal(PHONE, "orders.customer_phone")  # equal numbers do not look equal
    assert vault.open(sealed, "orders.customer_phone") == PHONE
    with pytest.raises(KeyProblem):
        vault.open(sealed, "payments.payer_phone")
    with pytest.raises(KeyProblem):
        Vault((new_key(),)).open(sealed, "orders.customer_phone")
    flipped = sealed[:-6] + ("A" if sealed[-6] != "A" else "B") + sealed[-5:]
    with pytest.raises(KeyProblem):
        vault.open(flipped, "orders.customer_phone")
    for bad in ("", "short", "!" * 44):
        with pytest.raises(KeyProblem):
            Vault((bad,))


def test_phones_are_hidden_until_someone_asks_and_asking_is_remembered(client, sign_in, filled):
    analyst, viewer = sign_in("analyst"), sign_in("viewer")
    case = client.get("/api/cases?kind=needs_review", headers=viewer).json()["cases"][0]["id"]
    url = f"/api/cases/{case}"
    shown = client.get(url, headers=analyst).json()["evidence"]
    assert shown["order"]["phone"] == "018•••••432"
    assert not any(c["same_phone"] for c in shown["candidates"])
    assert OTHER not in client.get(url, headers=viewer).text
    assert client.post(f"{url}/reveal", headers=viewer).status_code == 403
    revealed = client.post(f"{url}/reveal", headers=analyst).json()["evidence"]
    assert revealed["order"]["phone"] == OTHER
    latest = client.get("/api/history", headers=analyst).json()["rows"][0]
    assert (latest["action"], latest["subject"]) == ("phone_seen", str(case))


def test_forgetting_a_customer(client, sign_in, filled, settings, model):
    owner = sign_in("owner")
    asked = {"phone": "+880 1712-345678"}
    assert (
        client.post("/api/customers/find", json=asked, headers=sign_in("approver")).status_code
        == 403
    )
    found = client.post("/api/customers/find", json=asked, headers=owner).json()
    assert ([o["ref"] for o in found["orders"]], len(found["payments"])) == (["ORD-1", "ORD-2"], 1)
    assert len(found["cases"]) == 1

    done = client.post("/api/customers/forget", json=asked, headers=owner).json()
    assert done == {"orders": 2, "payments": 1, "cases": 1}
    again = client.post("/api/customers/find", json=asked, headers=owner).json()
    assert again == {"orders": [], "payments": [], "cases": []}
    assert PHONE not in dump(filled) and PHONE not in client.get("/api/history", headers=owner).text

    with filled.begin() as session:
        snap = load_snapshot(session)
        assert PHONE not in str(snap) and OTHER in str(snap)
        assert verify(session)["ok"]  # the money is untouched
        # The same file comes in again. The number does not.
        text_ = (
            "ref,provider,channel,amount,status,created_at,customer_phone\n"
            f"ORD-1,nodipay,manual,1310,paid,2026-12-18T18:00:00+06:00,{PHONE}\n"
            f"ORD-9,nodipay,manual,500,unpaid,2026-12-18T18:00:00+06:00,{PHONE}\n"
        )
        import_csv(session, "orders", text_.encode(), {"nodipay"})
        assert session.get(OrderRow, "ORD-9").customer_phone == ""
        assert session.get(OrderRow, "ORD-1").customer_phone == ""
    assert (
        client.post("/api/customers/find", json={"phone": "12"}, headers=owner).status_code == 422
    )


@pytest.mark.parametrize(
    ("said", "sent"),
    [
        ("who is 01712345678", "who is [hidden]"),
        ("call +880 1712-345 678 now", "call [hidden] now"),
        ("০১৭১২৩৪৫৬৭৮ এর টাকা", "[hidden] এর টাকা"),
        ("where is 8N7QK2LM4X", "where is [hidden]"),
        ("mail a@b.com please", "mail [hidden] please"),
        ("what came in on 12 December", "what came in on 12 December"),
    ],
)
def test_private_words_are_taken_out(said, sent):
    assert privacy.scrub(said) == sent


def test_a_backup_brings_everything_back(filled, tmp_path, settings, model):
    with filled.begin() as session:
        data = make(session)
        before = load_snapshot(session)
        cases = {c.fingerprint: c.evidence for c in session.scalars(select(CaseRow))}
        with pytest.raises(BackupError, match="not empty"):
            restore(session, data)
    assert b"ORD-1" not in data and PHONE.encode() not in data

    elsewhere = Settings(database_url=f"sqlite:///{tmp_path}/new.db", encryption_keys=(KEY,))
    engine, new_sessions = connect(elsewhere)
    with new_sessions.begin() as session:
        restore(session, data)
        assert load_snapshot(session) == before
        assert {c.fingerprint: c.evidence for c in session.scalars(select(CaseRow))} == cases
        assert verify(session)["ok"]
    with new_sessions.begin() as session:
        again = run(session, elsewhere, model, NOW, "test")  # and work carries on
        assert (again.opened, again.new_matches) == (0, 0)
    engine.dispose()


def test_a_damaged_backup_is_refused(filled, tmp_path):
    with filled.begin() as session:
        data = make(session)
    engine, new_sessions = connect(
        Settings(database_url=f"sqlite:///{tmp_path}/new.db", encryption_keys=(KEY,))
    )
    with new_sessions() as session, pytest.raises(KeyProblem):
        restore(session, data[:-1] + bytes([data[-1] ^ 1]))
    with new_sessions() as session, pytest.raises(BackupError):
        restore(session, b"something else")
    engine.dispose()


def test_a_backup_can_go_to_any_s3_store(filled, monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from milao.backup import to_cloud

    got = {}

    class Store(BaseHTTPRequestHandler):
        def do_PUT(self):
            got["path"], got["signed"] = self.path, "AWS4-HMAC" in self.headers["Authorization"]
            got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Store)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name, value in {
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_DEFAULT_REGION": "auto",
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
        "MILAO_BACKUP_BUCKET": "shop",
        "MILAO_BACKUP_ENDPOINT": f"http://127.0.0.1:{server.server_port}",
    }.items():
        monkeypatch.setenv(name, value)
    assert to_cloud(b"sealed bytes", "a.backup") == "s3://shop/a.backup"
    server.shutdown()
    assert got == {"path": "/shop/a.backup", "signed": True, "body": b"sealed bytes"}


def test_replacing_the_key(filled, settings, monkeypatch, capsys):
    from milao import cli, config

    fresh = new_key()
    both = Settings(database_url=settings.database_url, encryption_keys=(fresh, KEY))
    monkeypatch.setattr(config, "get_settings", lambda: both)
    cli.main(["rotate-keys"])
    assert "sealed again" in capsys.readouterr().out
    crypto.use(Vault((fresh,)))  # the old key is gone for good
    with filled() as session:
        assert load_snapshot(session).orders[0].customer_phone == PHONE
        assert all(c.evidence for c in session.scalars(select(CaseRow)))


def test_a_milao_1_database_is_upgraded_in_place(database_url, model):
    """Made exactly as version 1.0 made it: no upgrade table, readable phone numbers."""
    from alembic import command
    from alembic.config import Config

    import milao.db as db

    crypto.use(Vault((KEY,)))
    config = Config()
    config.set_main_option("script_location", str(db.Path(db.__file__).with_name("migrations")))
    engine = db.make_engine(database_url, foreign_keys=False)
    with engine.begin() as c:
        config.attributes["connection"] = c
        command.upgrade(config, "0001")
        c.execute(text("DROP TABLE alembic_version"))
        c.execute(
            text(
                "INSERT INTO orders VALUES ('ORD-1','nodipay','manual',100,'paid',"
                f"'2026-12-18 10:00:00+00:00','{PHONE}','X',0)"
            )
        )
        c.execute(
            text(
                "INSERT INTO payments VALUES ('nodipay','T1','payment',100,"
                f"'2026-12-18 10:00:00+00:00','{PHONE}','','',:no)"
            ),
            {"no": False},
        )
        c.execute(text("INSERT INTO matches VALUES ('ORD-1','nodipay','T1','human',1,'x',:at)"),
                  {"at": "2026-12-18 10:00:00+00:00"})  # fmt: skip
        c.execute(
            text(
                "INSERT INTO cases VALUES (1,'f','trx_reused','ORD-1','nodipay',100,'open',"
                f"""'{{"order":{{"phone":"{PHONE}"}}}}','2026-12-18 10:00:00+00:00',"""
                "'','','','','',NULL)"
            )
        )
        c.execute(text("INSERT INTO users VALUES (1,'a@b.c','A','viewer','x$y')"))
    engine.dispose()

    settings = Settings(database_url=database_url, encryption_keys=(KEY,))
    engine, sessions = connect(settings)
    with sessions() as session:
        assert session.get(OrderRow, "ORD-1").customer_phone == PHONE
        assert session.get(PaymentRow, ("nodipay", "T1")).payer_phone == PHONE
        assert session.get(CaseRow, 1).evidence["order"]["phone"] == PHONE
        for table in ("orders", "payments", "cases"):
            assert PHONE not in str(session.execute(text(f"SELECT * FROM {table}")).all())
        assert session.scalar(text("SELECT count(*) FROM matches")) == 1
    engine.dispose()
    upgrade(database_url)  # running it again changes nothing

    engine = db.make_engine(database_url, foreign_keys=False)
    with engine.begin() as c:
        config.attributes["connection"] = c
        command.downgrade(config, "0001")
        assert PHONE in str(c.execute(text("SELECT * FROM orders")).all())
    engine.dispose()


def test_the_upgrades_build_exactly_the_tables_the_code_expects(sessions):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from milao.db import Base

    with sessions() as session:
        context = MigrationContext.configure(
            session.connection(), opts={"compare_type": True, "render_as_batch": True}
        )
        assert compare_metadata(context, Base.metadata) == []
