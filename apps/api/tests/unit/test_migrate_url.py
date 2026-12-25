import pytest
from sqlalchemy.engine import make_url

from fori_api.migrate import config


@pytest.mark.parametrize("from_env", [True, False])
def test_migration_preserves_uri_escapes(monkeypatch: pytest.MonkeyPatch, from_env: bool) -> None:
    url = "postgresql+asyncpg://fixture:one%40two%25%2F%3A@db.example.test/fori"
    monkeypatch.setenv("FORI_DATABASE_URL", url if from_env else "unused")
    cfg = config(None if from_env else url)
    assert cfg.get_main_option("sqlalchemy.url") == url
    section = cfg.get_section(cfg.config_ini_section)
    assert section is not None
    assert make_url(section["sqlalchemy.url"]).password == "one@two%/:"
