"""The bot refuses to start in production with a development secret or without its own settings."""

from typing import Any

import pytest
from pydantic import ValidationError

from fori_bot.settings import DEV_CLIENT_SECRET, BotSettings

GOOD: dict[str, Any] = {
    "env": "prod",
    "client_secret": "k" * 40,
    "redis_url": "redis://cache:6379/2",
}


def test_production_starts_with_its_own_secrets() -> None:
    assert BotSettings(**GOOD).env == "prod"


@pytest.mark.parametrize(
    "change",
    [
        {"client_secret": ""},
        {"client_secret": DEV_CLIENT_SECRET},
        {"client_secret": "short"},
        {"redis_url": None},
        {"bale_token": "123:abc"},
    ],
)
def test_production_refuses(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as refused:
        BotSettings(**{**GOOD, **change})
    assert "123:abc" not in str(refused.value)


def test_the_shared_environment_name_switches_the_guard_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ValidationError):
        BotSettings(env="dev")


def test_the_environment_comes_from_the_shared_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORI_ENV", "prod")
    monkeypatch.setenv("FORI_BOT_CLIENT_SECRET", "")
    with pytest.raises(ValidationError):
        BotSettings()
