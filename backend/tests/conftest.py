"""Every test gets an empty database.

By default that is a temporary SQLite file. Set TEST_DATABASE_URL to a PostgreSQL
server's address to run the same tests there; each worker makes its own database.
"""

import os
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, text

from milao import security

# Checking a password is slow on purpose. Tests sign in hundreds of times, so they use a
# light setting; test_passwords_are_slow_to_guess checks the real one.
REAL_ARGON, security.ARGON = security.ARGON, {"iterations": 1, "lanes": 1, "memory_cost": 8}

from milao.config import Settings  # noqa: E402
from milao.crypto import new_key  # noqa: E402
from milao.db import (  # noqa: E402
    DepositRow,
    OrderRow,
    PaymentRow,
    SettlementRow,
    UserRow,
    connect,
    make_engine,
)
from milao.matching.matcher import Model  # noqa: E402
from milao.security import hash_password  # noqa: E402
from milao.web import create_app  # noqa: E402

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
PASSWORD = "correct horse"
PASSWORD_HASH = hash_password(PASSWORD)
SECRET = "webhook-secret"
KEY = new_key()
ROLES = ("viewer", "analyst", "approver", "approver2", "owner")


@pytest.fixture(scope="session")
def model():
    return Model.load()


@pytest.fixture(scope="session")
def server():
    """A PostgreSQL database for this worker, or None to use SQLite files."""
    address = os.environ.get("TEST_DATABASE_URL")
    if not address:
        return None
    name = f"milao_test_{os.environ.get('PYTEST_XDIST_WORKER', 'alone')}"
    admin = create_engine(f"{address}/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {name}"))
    admin.dispose()
    return f"{address}/{name}"


@pytest.fixture
def database_url(server, tmp_path):
    if server:
        engine = make_engine(server)
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        engine.dispose()
    return server or f"sqlite:///{tmp_path}/test.db"


@pytest.fixture
def settings(database_url):
    return Settings(
        database_url=database_url, webhook_secrets={"nodipay": SECRET}, encryption_keys=(KEY,)
    )


@pytest.fixture
def sessions(settings):
    engine, factory = connect(settings)
    with factory.begin() as session:
        for role in ROLES:
            session.add(
                UserRow(
                    email=f"{role}@shop.test",
                    name=role,
                    role=role.rstrip("2"),
                    password_hash=PASSWORD_HASH,
                )
            )
    yield factory
    engine.dispose()


@pytest.fixture
def client(settings, sessions, model):
    with TestClient(create_app(settings, model), headers={"X-Milao": "1"}) as test_client:
        yield test_client


@pytest.fixture
def sign_in(client):
    """Headers for a person. Cookies are handed over by hand so one test can be several people."""

    def _sign_in(role: str, password: str = PASSWORD, code: str = "") -> dict:
        body = {"email": f"{role}@shop.test", "password": password, "code": code}
        reply = client.post("/api/sign-in", json=body)
        token = reply.cookies.get("milao_session")
        client.cookies.clear()
        return {"Cookie": f"milao_session={token}"}

    return _sign_in


def store(session, snap) -> None:
    for table, records in (
        (OrderRow, snap.orders),
        (PaymentRow, snap.payments),
        (SettlementRow, snap.settlements),
        (DepositRow, snap.deposits),
    ):
        if records:
            names = list(records[0].__dataclass_fields__)
            session.execute(insert(table), [{n: getattr(r, n) for n in names} for r in records])
