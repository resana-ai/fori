"""fori-bot settings (``FORI_BOT_*``). The bot runs outside Iran: it keeps 24 hours of chat
state and nothing else; every decision is made by fori-api."""

import os
from functools import cache
from typing import Self

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_CLIENT_SECRET = "fori-bot-dev-secret"  # noqa: S105 — Core's dev secret, refused in production
DEV_WEBHOOK_SECRET = "dev-webhook-secret"  # noqa: S105 — the same
PRODUCTION = frozenset({"prod", "production", "staging"})
SHORTEST = 16


class BotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FORI_BOT_", extra="ignore", populate_by_name=True, hide_input_in_errors=True
    )

    env: str = Field(default="dev", validation_alias=AliasChoices("FORI_BOT_ENV", "FORI_ENV"))

    api_url: str = "http://localhost:8200"
    # Resana Core's token endpoint; fori-bot is a client in deploy/resana/product.yaml
    token_url: str = "http://localhost:8080/oauth/token"  # noqa: S105 — a URL, not a secret
    client_id: str = "fori-bot"
    client_secret: SecretStr = SecretStr(DEV_CLIENT_SECRET)
    # Resana Core, which holds the bot tokens and posts the updates to /hooks/messenger
    core_url: str = "http://localhost:8080"
    core_issuer: str = "http://localhost:8080"
    core_jwks_url: str = "http://localhost:8080/.well-known/jwks.json"
    apply_url: str = "https://fori.resana.ai"
    redis_url: str | None = None
    bale_token: SecretStr | None = None
    telegram_token: SecretStr | None = None
    bale_api: str = "https://tapi.bale.ai"
    telegram_api: str = "https://api.telegram.org"
    webhook_secret: SecretStr = SecretStr(DEV_WEBHOOK_SECRET)
    rate_per_minute: int = 20
    log_level: str = "INFO"

    @model_validator(mode="after")
    def _production(self) -> Self:
        """The bot does not start in production with a secret from this file, or with none."""
        if not {self.env.lower(), os.environ.get("ENVIRONMENT", "").lower()} & PRODUCTION:
            return self
        if _weak(self.client_secret, DEV_CLIENT_SECRET):
            raise ValueError("FORI_BOT_CLIENT_SECRET is required in production")
        if (self.bale_token or self.telegram_token) and _weak(
            self.webhook_secret, DEV_WEBHOOK_SECRET
        ):
            raise ValueError("FORI_BOT_WEBHOOK_SECRET is required in production")
        if not self.redis_url:
            raise ValueError("FORI_BOT_REDIS_URL is required in production")
        return self


def _weak(secret: SecretStr, development: str) -> bool:
    value = secret.get_secret_value().strip()
    return len(value) < SHORTEST or value == development


@cache
def get_settings() -> BotSettings:
    return BotSettings()
