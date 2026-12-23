"""Command line: milao serve | run | import | add-user | keys | backup | restore | ..."""

import argparse
import getpass
import os
import sys
import webbrowser
from datetime import UTC, datetime
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="milao", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="start the web app")
    serve.add_argument("--demo", action="store_true", help="start with an invented shop")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))

    serve.add_argument("--open", action="store_true", help="open it in your web browser")

    health = commands.add_parser("health", help="ask a running Milao whether it is well")
    health.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))

    commands.add_parser("run", help="reconcile once (for a scheduled job)")

    load = commands.add_parser("import", help="import a CSV file")
    load.add_argument("kind", choices=("orders", "payments", "settlements", "deposits"))
    load.add_argument("file", type=Path)

    user = commands.add_parser("add-user", help="create an account")
    user.add_argument("email")
    user.add_argument("name")
    user.add_argument("role", choices=("viewer", "analyst", "approver", "owner"))

    commands.add_parser("keys", help="make an encryption key")
    commands.add_parser("rotate-keys", help="seal everything again with the newest key")

    save = commands.add_parser("backup", help="save everything to one encrypted file")
    save.add_argument("folder", type=Path, nargs="?", default=Path("."))
    save.add_argument("--cloud", action="store_true", help="send it to your storage bucket")
    back = commands.add_parser("restore", help="fill an empty database from a backup")
    back.add_argument("file", type=Path)

    commands.add_parser("train", help="fit and calibrate the matching model again")
    commands.add_parser("benchmark", help="measure accuracy and speed on simulated shops")

    args = parser.parse_args(argv)
    if args.command == "serve" and args.demo:
        os.environ["MILAO_DEMO"] = "1"

    from .backup import BackupError
    from .config import SettingsError
    from .crypto import KeyProblem

    try:
        COMMANDS[args.command](args)
    except (SettingsError, KeyProblem, BackupError) as problem:
        raise SystemExit(str(problem)) from None


def _sessions():
    from .config import get_settings
    from .db import connect

    settings = get_settings()
    return settings, connect(settings)[1]


def _serve(args) -> None:
    import uvicorn

    from .web import create_app
    from .web.guard import set_up_logging

    set_up_logging()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None) -> None:
            await super().startup(sockets)
            if self.started:
                port = self.servers[0].sockets[0].getsockname()[1]  # --port 0 takes any free one
                print(f"Milao is ready at http://{args.host}:{port}", file=sys.stderr)
                if args.open:
                    webbrowser.open(f"http://{args.host}:{port}")

    print("Starting Milao...", file=sys.stderr)
    # The guard writes its own log lines and reads the proxy headers it was told to trust.
    config = uvicorn.Config(
        create_app(),
        host=args.host,
        port=args.port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        log_level="warning",
        timeout_graceful_shutdown=20,
    )
    Server(config).run()


def _health(args) -> None:
    from urllib.request import urlopen

    try:
        urlopen(f"http://127.0.0.1:{args.port}/api/ready", timeout=5).close()
    except OSError as problem:
        raise SystemExit(f"Milao does not answer: {problem}") from None


def _run(_) -> None:
    from .matching.matcher import Model
    from .service import run

    settings, sessions = _sessions()
    with sessions.begin() as session:
        r = run(session, settings, Model.load(), datetime.now(UTC), "command line")
        print(f"{r.new_matches} matched, {r.opened} cases opened, {r.cleared} cleared")


def _import(args) -> None:
    from . import history
    from .intake import IntakeError, import_csv

    settings, sessions = _sessions()
    try:
        with sessions.begin() as session:
            content = args.file.read_bytes()
            result = import_csv(session, args.kind, content, set(settings.contracts))
            history.record(session, "command line", "imported", args.kind, **result)
            print(result)
    except IntakeError as error:
        raise SystemExit("\n".join([str(error), *error.rows])) from None


def _add_user(args) -> None:
    from . import history
    from .db import UserRow
    from .security import hash_password, weakness

    password = getpass.getpass("Password (10 characters or more): ")
    if weakness(password, args.email):
        raise SystemExit("That password is too short or too easy to guess.")
    _, sessions = _sessions()
    email = args.email.strip().lower()
    with sessions.begin() as session:
        session.add(
            UserRow(
                email=email, name=args.name, role=args.role, password_hash=hash_password(password)
            )
        )
        history.record(session, "command line", "person_added", email, role=args.role)


def _keys(_) -> None:
    from .crypto import new_key

    print(f"MILAO_ENCRYPTION_KEY={new_key()}")
    print(
        "Keep a copy somewhere safe and apart from the database. Without it, customers' "
        "phone numbers and every backup are lost for good.",
        file=sys.stderr,
    )


def _rotate_keys(_) -> None:
    """Every sealed value is read with whichever key fits, and written with the first."""
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from .crypto import Sealed
    from .db import Base, exclusive

    _, sessions = _sessions()
    count = 0
    with sessions.begin() as session:
        exclusive(session, "run")
        for mapper in Base.registry.mappers:
            sealed = [c.key for c in mapper.columns if isinstance(c.type, Sealed)]
            if not sealed:
                continue
            for row in session.scalars(select(mapper.class_)):
                for column in sealed:
                    if getattr(row, column):
                        flag_modified(row, column)
                        count += 1
    print(f"{count} values sealed again. The old key can be removed now.")


def _backup(args) -> None:
    from . import backup

    _, sessions = _sessions()
    with sessions.begin() as session:
        data = backup.make(session)
    name = backup.file_name(datetime.now(UTC))
    if args.cloud:
        print(f"Saved to {backup.to_cloud(data, name)}")
    else:
        args.folder.mkdir(parents=True, exist_ok=True)
        backup.write(args.folder / name, data)
        print(f"Saved to {args.folder / name}")


def _restore(args) -> None:
    from . import backup, history, ledger

    _, sessions = _sessions()
    with sessions.begin() as session:
        counts = backup.restore(session, args.file.read_bytes())
        if not (ledger.verify(session)["ok"] and history.verify(session)["ok"]):
            raise backup.BackupError("The books in this backup were altered. Nothing was restored.")
    print(", ".join(f"{n:,} {table}" for table, n in counts.items() if n))


def _train(_) -> None:
    from .benchmark import train

    model = train()
    model.save()
    print(f"threshold {model.threshold:.4f}", model.meta)


def _benchmark(_) -> None:
    from .benchmark import run
    from .matching.matcher import Model

    report = run(Model.load())
    for scenario in ("normal", "live_sale", "messy"):
        print(f"\n{scenario}: {report[scenario]['hand_typed_payments']} hand-typed payments")
        for m in report[scenario]["methods"]:
            print(
                f"  {m['method']:<28} matched {m['matched_correctly']:.2%}"
                f"  wrong {m['wrong_share']:.2%} ({m['wrong_matches']})"
            )
    print("\nspeed:", report["speed"])


COMMANDS = {
    "serve": _serve,
    "health": _health,
    "run": _run,
    "import": _import,
    "add-user": _add_user,
    "keys": _keys,
    "rotate-keys": _rotate_keys,
    "backup": _backup,
    "restore": _restore,
    "train": _train,
    "benchmark": _benchmark,
}
