"""One encrypted file that holds everything, and a way to get it back.

The file is the same whether it came from SQLite or PostgreSQL, so it is also how
a shop moves from its own computer to the cloud.
"""

import gzip
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import Date, func, insert, select
from sqlalchemy.orm import Session

from . import __version__
from .crypto import vault
from .db import Base, UTCDateTime, exclusive

MAGIC = b"MILAO-BACKUP-1\n"
SKIP = {"sessions", "throttle"}  # nobody should be signed in by a restored file


class BackupError(Exception):
    pass


def _tables():
    return [t for t in Base.metadata.sorted_tables if t.name not in SKIP]


def make(session: Session) -> bytes:
    exclusive(session, "run")
    tables = {}
    for table in _tables():
        rows = session.execute(select(table)).mappings()
        tables[table.name] = [{k: _plain(v) for k, v in row.items()} for row in rows]
    body = {"version": __version__, "made_at": datetime.now(UTC).isoformat(), "tables": tables}
    packed = gzip.compress(json.dumps(body, separators=(",", ":")).encode())
    key_id, sealed = vault().seal_bytes(packed, "backup")
    return MAGIC + key_id.encode() + b"\n" + sealed


def restore(session: Session, data: bytes) -> dict[str, int]:
    """Only into an empty database, so a slip cannot write over a working shop."""
    if not data.startswith(MAGIC):
        raise BackupError("This is not a Milao backup.")
    key_id, sealed = data[len(MAGIC) :].split(b"\n", 1)
    for table in _tables():
        if session.scalar(select(func.count()).select_from(table)):
            raise BackupError(f"The database is not empty: it has {table.name}. Use a new one.")
    body = json.loads(gzip.decompress(vault().open_bytes(key_id.decode(), sealed, "backup")))
    counts = {}
    for table in _tables():
        rows = [
            {k: _typed(table.c[k], v) for k, v in row.items() if k in table.c}
            for row in body["tables"].get(table.name, [])
        ]
        for start in range(0, len(rows), 5000):
            session.execute(insert(table), rows[start : start + 5000])
        counts[table.name] = len(rows)
    _renumber(session)
    return counts


def _plain(value):
    return value.isoformat() if isinstance(value, date) else value


def _typed(column, value):
    if value is None:
        return None
    if isinstance(column.type, UTCDateTime):
        return datetime.fromisoformat(value)
    if isinstance(column.type, Date):
        return date.fromisoformat(value)
    return value


def _renumber(session: Session) -> None:
    """PostgreSQL counts new rows separately from the rows we just put in."""
    if session.get_bind().dialect.name != "postgresql":
        return
    for table in _tables():
        if "id" in table.c:
            top = select(func.coalesce(func.max(table.c.id), 0) + 1).scalar_subquery()
            session.execute(
                select(func.setval(func.pg_get_serial_sequence(table.name, "id"), top, False))
            )


def to_cloud(data: bytes, name: str) -> str:
    """Send a backup to any S3-compatible store: AWS S3, Cloudflare R2, Backblaze B2, MinIO.

    The file is already encrypted, so whoever runs the store cannot read it.
    Credentials come from the usual AWS environment variables.
    """
    try:
        import boto3
    except ImportError:
        raise BackupError(
            "Cloud backups need one more package: pip install 'milao[cloud]'"
        ) from None
    bucket = os.environ.get("MILAO_BACKUP_BUCKET")
    if not bucket:
        raise BackupError("Set MILAO_BACKUP_BUCKET to the name of your bucket.")
    store = boto3.client("s3", endpoint_url=os.environ.get("MILAO_BACKUP_ENDPOINT") or None)
    store.put_object(Bucket=bucket, Key=name, Body=data)
    return f"s3://{bucket}/{name}"


def file_name(now: datetime) -> str:
    return f"milao-{now:%Y-%m-%d-%H%M}.backup"


def write(path: Path, data: bytes) -> None:
    """Write beside the target first, so a full disk never leaves half a backup."""
    part = path.with_suffix(path.suffix + ".part")
    part.write_bytes(data)
    part.replace(path)
