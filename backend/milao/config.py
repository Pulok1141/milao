"""Settings, read once from environment variables."""

import os
import tomllib
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path

from .crypto import Vault
from .domain import Contract

# Public on purpose. It only ever protects the invented shop.
DEMO_KEY = "bWlsYW8tZGVtby1rZXktbm90LWZvci1yZWFsLXVzZSE="


class SettingsError(Exception):
    """Milao will not start like this. The message says how to fix it."""


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///milao.db"
    demo: bool = False
    public_demo: bool = False  # strangers share the accounts, so those cannot be changed
    encryption_keys: tuple[str, ...] = field(default=(), repr=False)
    webhook_secrets: dict[str, str] = field(default_factory=dict, repr=False)
    providers_file: Path = Path(__file__).with_name("providers.toml")
    approval_limit: int = 500_000  # paisa: decisions above ৳5,000 need a second person
    max_upload_bytes: int = 20_000_000
    hosts: tuple[str, ...] = ()  # web addresses this server answers to; empty means any
    proxy_hops: int = 0  # how many of our own proxies stand in front
    metrics_token: str = field(default="", repr=False)
    run_every_minutes: int = 0
    ai: bool = False
    ai_model: str = "claude-opus-5-6"

    @cached_property
    def contracts(self) -> dict[str, Contract]:
        data = tomllib.loads(self.providers_file.read_text(encoding="utf-8"))
        return {
            code: Contract(code, p["name"], p["fee_bps"], p["settle_days"])
            for code, p in data.items()
        }

    @cached_property
    def vault(self) -> Vault:
        if self.encryption_keys:
            return Vault(self.encryption_keys)
        if self.demo:
            return Vault((DEMO_KEY,))
        raise SettingsError(
            "MILAO_ENCRYPTION_KEY is not set, and customers' phone numbers cannot be stored "
            "without it. Run `milao keys` to make one. To look at the demo, use `--demo`."
        )


def _list(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip())


@lru_cache
def get_settings() -> Settings:
    env = os.environ
    values: dict = {}
    if url := env.get("DATABASE_URL"):
        # Hosting providers hand out postgres:// URLs; SQLAlchemy wants the driver named.
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+psycopg://" + url.removeprefix(prefix)
        values["database_url"] = url
    if path := env.get("MILAO_PROVIDERS"):
        values["providers_file"] = Path(path)
    if limit := env.get("MILAO_APPROVAL_LIMIT_TAKA"):
        values["approval_limit"] = int(limit) * 100
    if model := env.get("MILAO_AI_MODEL"):
        values["ai_model"] = model
    prefix = "MILAO_WEBHOOK_SECRET_"
    public = env.get("MILAO_PUBLIC_DEMO") == "1"
    return Settings(
        demo=public or env.get("MILAO_DEMO") == "1",
        public_demo=public,
        encryption_keys=_list(env.get("MILAO_ENCRYPTION_KEY", "")),
        webhook_secrets={
            k.removeprefix(prefix).lower(): v for k, v in env.items() if k.startswith(prefix) and v
        },
        hosts=_list(env.get("MILAO_HOSTS", "")),
        proxy_hops=int(env.get("MILAO_PROXY_HOPS") or 0),
        metrics_token=env.get("MILAO_METRICS_TOKEN", ""),
        run_every_minutes=int(env.get("MILAO_RUN_EVERY_MINUTES") or 0),
        # A key alone is not consent: the owner has to switch this on.
        ai=env.get("MILAO_AI", "").lower() == "claude",
        **values,
    )
