"""Signed-in devices, two-step sign-in, a history of actions, and sealed customer data."""

import json

import sqlalchemy as sa
from alembic import op

from milao import crypto

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NUMBER = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
MOMENT = sa.DateTime(timezone=True)
BATCH = 5000

# table, column, its key columns, and the type it had before
SEALED = (
    ("orders", "customer_phone", ("ref",), sa.String(20)),
    ("payments", "payer_phone", ("provider", "trx_id"), sa.String(20)),
    ("cases", "evidence", ("id",), sa.JSON()),
)


def upgrade() -> None:
    with op.batch_alter_table("users") as users:
        users.add_column(sa.Column("active", sa.Boolean(), nullable=False, server_default="1"))
        users.add_column(sa.Column("must_change", sa.Boolean(), nullable=False, server_default="0"))
        users.add_column(sa.Column("totp_secret", sa.Text(), nullable=False, server_default=""))
        users.add_column(
            sa.Column("totp_step", sa.BigInteger(), nullable=False, server_default="0")
        )
        users.add_column(sa.Column("recovery", sa.JSON(), nullable=False, server_default="[]"))

    op.create_table(
        "sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("id", sa.String(16), nullable=False, unique=True),
        sa.Column("user_id", NUMBER, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("device", sa.String(60), nullable=False),
        sa.Column("created_at", MOMENT, nullable=False),
        sa.Column("seen_at", MOMENT, nullable=False),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_table(
        "throttle",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("count", sa.BigInteger(), nullable=False),
        sa.Column("resets_at", MOMENT, nullable=False),
    )
    op.create_table(
        "history",
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("at", MOMENT, nullable=False),
        sa.Column("who", sa.String(200), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
    )
    op.create_index("ix_history_who", "history", ["who"])
    op.create_table(
        "forgotten",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("at", MOMENT, nullable=False),
    )

    for table, column, _, old in SEALED:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                column,
                existing_type=old,
                type_=sa.Text(),
                existing_nullable=False,
                postgresql_using=f"{column}::text",
            )
    _rewrite(lambda text, purpose: crypto.vault().seal(text, purpose))


def downgrade() -> None:
    _rewrite(lambda text, purpose: crypto.vault().open(text, purpose))
    for table, column, _, old in SEALED:
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                column,
                existing_type=sa.Text(),
                type_=old,
                existing_nullable=False,
                postgresql_using=f"{column}::{'json' if column == 'evidence' else 'varchar(20)'}",
            )
    for table in ("forgotten", "history", "throttle", "sessions"):
        op.drop_table(table)
    with op.batch_alter_table("users") as users:
        for column in ("recovery", "totp_step", "totp_secret", "must_change", "active"):
            users.drop_column(column)


def _rewrite(change) -> None:
    """Pass every stored value through `change`, a few thousand rows at a time."""
    connection = op.get_bind()
    for table, column, keys, _ in SEALED:
        t = sa.table(table, sa.column(column, sa.Text), *(sa.column(k) for k in keys))
        rows = connection.execute(
            sa.select(*(t.c[k] for k in keys), t.c[column]).where(t.c[column] != "")
        ).all()
        statement = (
            sa.update(t)
            .where(*(t.c[k] == sa.bindparam(f"key_{k}") for k in keys))
            .values({column: sa.bindparam("value")})
        )
        for start in range(0, len(rows), BATCH):
            connection.execute(
                statement,
                [
                    {f"key_{k}": v for k, v in zip(keys, row, strict=False)}
                    | {"value": change(_text(row[-1]), f"{table}.{column}")}
                    for row in rows[start : start + BATCH]
                ],
            )


def _text(value) -> str:
    return value if isinstance(value, str) else json.dumps(value)
