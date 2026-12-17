from functools import lru_cache
from typing import Literal, Self

from pydantic import (
    AnyHttpUrl,
    Field,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from fori_api.domain.money import LIMITS
from fori_api.secrets import in_production, weak_database, weak_secret


class Settings(BaseSettings):
    """Every setting is an env var with the ``FORI_`` prefix.

    The README "Configuration" table is generated from this class (``scripts/config_table.py``).
    """

    model_config = SettingsConfigDict(
        env_prefix="FORI_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )

    env: Literal["dev", "test", "staging", "prod"] = "dev"  # stricter checks in staging and prod
    root_path: str = "/api"  # HTTPRoute rewrites /api → /
    public_url: AnyHttpUrl = AnyHttpUrl("https://fori.resana.ai")  # links in messages and events
    # public ad pages and candidate links (/j, /b, /a, /me, /c, /w, /d, /o) served by fori-apply
    apply_url: AnyHttpUrl = AnyHttpUrl("https://fori.resana.ai")
    # branch app and HQ console (fori-manager); used in staff notifications and MCP review links
    manager_url: AnyHttpUrl = AnyHttpUrl("https://manager.fori.resana.ai")
    database_url: PostgresDsn  # postgresql+asyncpg://…
    # of one process: (pool + overflow) x processes stays below the database's max_connections
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=5, ge=0, le=100)
    redis_url: RedisDsn | None = None  # Valkey; idempotency keys, caches, short-lived state
    kafka_bootstrap: str | None = None  # None disables the outbox relay and consumers (local runs)
    oidc_issuer: AnyHttpUrl  # Resana identity ("Sign in with Resana")
    oidc_jwks_url: AnyHttpUrl  # signing keys of the identity provider
    oidc_audience: str = "fori"  # expected `aud` of access tokens
    # Core Platform API
    platform_api_url: AnyHttpUrl = AnyHttpUrl("https://api.resana.ai/platform/v1")
    platform_token_url: AnyHttpUrl | None = None  # client-credentials token endpoint of identity
    platform_client_id: str = "fori-api"  # service client in deploy/resana/product.yaml
    platform_client_secret: SecretStr = SecretStr("")  # from Vault
    platform_timeout_seconds: float = 5.0  # per call to Core
    # Core renders a PDF while Fori waits (the first one warms its fonts): a longer bound
    platform_render_timeout_seconds: float = 30.0
    platform_ai_timeout_seconds: float = 60.0  # model calls through Core's AI layer
    # usage units Core meters itself when it delivers (SMS per segment); never reported again
    core_metered_units: list[str] = ["sms"]
    # staging and prod refuse it: there an unscanned document waits for the scan
    # dev and test only: files Core stored unscanned (no scanner configured) count as clean
    accept_unscanned_files: bool = False
    secret_key: SecretStr  # HMAC contact keys and field encryption (Vault in staging/prod)
    otel_endpoint: str | None = None  # OTLP/HTTP, e.g. http://otel-collector:4318
    log_level: str = "INFO"  # DEBUG, INFO, WARNING, ERROR
    cors_origins: list[str] = []  # browsers call the API through the web BFF, so usually empty
    # Host headers the MCP endpoint accepts (DNS-rebinding protection)
    mcp_allowed_hosts: list[str] = [
        "fori.resana.ai",
        "fori-api.fori.svc",
        "fori-api.fori.svc:8000",
        "localhost",
        "localhost:8000",
        "api:8000",
        "test",
    ]
    # RFC 8707 resource of /mcp: the ``mcp.url`` of deploy/resana/product.yaml; tokens Core binds
    # to it carry it in ``aud`` (as Core's exchanged tokens carry ``oidc_audience``)
    mcp_resource_url: AnyHttpUrl = AnyHttpUrl("https://fori.resana.ai/api/mcp")
    # how long an agent's outward/critical request waits for a person before it lapses
    agent_action_hours: int = 72
    # Baseline local reviews. High-impact requests always require two independent reviewers.
    agent_approvals_required: int = Field(default=1, ge=1, le=2)
    # Kadr's intake (POST {kadr_api_url}/v1/transfers, contracts/kadr/transfers.openapi.yaml);
    # unset: handing an applicant to Kadr is not offered
    kadr_api_url: AnyHttpUrl | None = None
    # requires a legacy dispatcher and FORI_LEGACY_CORE_INTEGRATIONS
    voice_screening: bool = False
    # Board ads posted by the browser the company paired in the old Core (``kadr_platform``) and the
    # company's bot connected in its integrations hub: Resana Core v2 has neither
    # (docs/adr/0021-board-ads-on-core-v2.md)
    legacy_core_integrations: bool = (
        False  # old Core's browser companion and bot hub; off on Core v2
    )
    # purpose of the grant under which onboarding (Pazira) reads a hire Fori recorded with Core
    hire_handover_purpose: str = "pazira.onboarding"
    # least and most toman an assistant may send per month, day, hour, trial shift or ad
    pay_limits_toman: dict[str, tuple[int, int]] = Field(default_factory=lambda: dict(LIMITS))
    authz_cache_seconds: int = 60  # cache of Core authorisation answers
    # false: no per-user, token or IP rate limits (CI's contract fuzzing); refused in staging/prod
    rate_limits: bool = True

    @field_validator("pay_limits_toman")
    @classmethod
    def _complete_pay_limits(cls, given: dict[str, tuple[int, int]]) -> dict[str, tuple[int, int]]:
        if unknown := sorted(set(given) - set(LIMITS)):
            raise ValueError(f"unknown kind of pay: {', '.join(unknown)}")
        if any(not 0 <= least < most for least, most in given.values()):
            raise ValueError("each limit is [least, most] in toman")
        return {**LIMITS, **given}

    @field_validator("kadr_api_url", mode="before")
    @classmethod
    def _optional_kadr_url(cls, value: object) -> object:
        # Compose hosts may pass an unset optional variable through as an empty string.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _production_guards(self) -> Self:
        if in_production(self.env):
            if self.accept_unscanned_files:
                raise ValueError("accept_unscanned_files is for dev and test only")
            if self.redis_url is None or self.kafka_bootstrap is None:
                raise ValueError("redis_url and kafka_bootstrap are required in staging and prod")
            if weak_database(str(self.database_url)):
                raise ValueError("database_url has a development password")
            if weak_secret(self.secret_key.get_secret_value(), 32):
                raise ValueError("secret_key must be a real secret of at least 32 characters")
            if not self.rate_limits:
                raise ValueError("rate_limits cannot be switched off in staging and prod")
            if weak_secret(self.platform_client_secret.get_secret_value()):
                raise ValueError("platform_client_secret is missing, short or a development value")
        return self

    @property
    def voice_available(self) -> bool:
        """Core v2 supplies transcripts, not the structured answers this adapter consumes."""
        return self.voice_screening and self.legacy_core_integrations

    @property
    def secret_bytes(self) -> bytes:
        return self.secret_key.get_secret_value().encode()


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
