import pytest
from pydantic import ValidationError

from fori_api.settings import Settings


def test_empty_partner_url_disables_only_the_optional_transfer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = {
        "FORI_ENV": "prod",
        "FORI_DATABASE_URL": "postgresql+asyncpg://db.example.test/fori",
        "FORI_REDIS_URL": "redis://redis.example.test/1",
        "FORI_KAFKA_BOOTSTRAP": "broker.example.test:9092",
        "FORI_SECRET_KEY": "synthetic-only-" * 3,
        "FORI_PLATFORM_CLIENT_SECRET": "synthetic-client-" * 3,
        "FORI_OIDC_ISSUER": "https://core.example.test",
        "FORI_OIDC_JWKS_URL": "http://core:8080/.well-known/jwks.json",
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("FORI_KADR_API_URL", "")
    assert Settings(_env_file=None).kadr_api_url is None
    monkeypatch.setenv("FORI_KADR_API_URL", "https://kadr.example.test/api")
    assert str(Settings(_env_file=None).kadr_api_url) == "https://kadr.example.test/api"
    monkeypatch.setenv("FORI_KADR_API_URL", "invalid-url")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
