"""README §7 contracts implemented once: cursors, ETags, problem titles, settings guards, and the
bounds of request values (dates, web addresses, values a partial update cannot empty)."""

import base64
import json
from datetime import UTC, date, datetime
from typing import Annotated, Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import BaseModel, Field, ValidationError, field_validator

from fori_api.concurrency import check_if_match, etag
from fori_api.errors import Problem, install_problem_handlers
from fori_api.i18n import register_titles
from fori_api.pagination import decode_cursor, decode_keyset, encode_cursor, encode_keyset
from fori_api.schemas.common import LinkHost, PlausibleDate, PlausibleDatetime, kept
from fori_api.settings import Settings

# naive bounds, as hypothesis wants them; the zone comes from `timezones` (UTC)
FIRST, LAST = datetime(1900, 1, 1), datetime(2100, 12, 31)  # noqa: DTZ001


@given(
    created_at=st.datetimes(FIRST, LAST, timezones=st.just(UTC)),
    row_id=st.text(alphabet="0123456789ABCDEFGHJKMNPQRSTVWXYZ", min_size=26, max_size=26),
)
def test_cursor_round_trip(created_at: datetime, row_id: str) -> None:
    assert decode_cursor(encode_cursor(created_at, row_id)) == (created_at, row_id)


def _cursor(raw: list[str]) -> str:
    return base64.urlsafe_b64encode(json.dumps(raw).encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor!!",
        # well-formed, but not what a page could end on: PostgreSQL would fail on each
        _cursor(["0001-01-01T00:00:00+03:30", "app_1"]),
        _cursor(["2026-11-01T10:00:00", "app_1"]),
        _cursor(["2026-11-01T10:00:00Z", "app\u0000"]),
    ],
)
def test_bad_cursor_is_a_400_problem(cursor: str) -> None:
    with pytest.raises(Problem) as exc:
        decode_cursor(cursor)
    assert exc.value.status == 400
    assert exc.value.slug == "invalid-cursor"


def test_a_keyset_cursor_holds_only_storable_text() -> None:
    assert decode_keyset(encode_keyset("0005", "app_1")) == ("0005", "app_1")
    for raw in (["0005\u0000", "app_1"], ["0005", "\ud800"]):
        with pytest.raises(Problem) as exc:
            decode_keyset(_cursor(raw))
        assert exc.value.status == 400


def test_if_match() -> None:
    assert etag(3) == '"3"'
    check_if_match('"3"', 3)
    check_if_match('W/"3", "4"', 4)
    check_if_match("*", 9)
    with pytest.raises(Problem) as stale:
        check_if_match('"2"', 3)
    assert stale.value.status == 412
    assert stale.value.extra == {"current_version": 3}
    with pytest.raises(Problem) as missing:
        check_if_match(None, 3)
    assert missing.value.status == 428


def _problem_app() -> FastAPI:
    app = FastAPI()
    install_problem_handlers(app)
    register_titles({"duplicate-thing": {"fa": "تکراری است", "en": "Duplicate"}})

    @app.get("/boom")
    async def boom() -> None:
        raise Problem(
            409, "duplicate-thing", "Duplicate", detail="seen before", first_seen="2026-10-01"
        )

    @app.get("/typed/{n}")
    async def typed(n: int) -> dict[str, int]:
        return {"n": n}

    return app


def test_problem_details_are_rfc9457_and_translated() -> None:
    client = TestClient(_problem_app())
    fa = client.get("/boom")
    assert fa.status_code == 409
    assert fa.headers["content-type"] == "application/problem+json"
    body = fa.json()
    assert body["type"] == "https://fori.resana.ai/problems/duplicate-thing"
    assert body["code"] == "duplicate_thing"
    assert body["title"] == "تکراری است"
    assert body["first_seen"] == "2026-10-01"
    assert "trace_id" in body
    assert client.get("/boom", headers={"Accept-Language": "en-US"}).json()["title"] == "Duplicate"
    invalid = client.get("/typed/abc").json()
    assert invalid["status"] == 422
    assert invalid["errors"][0]["loc"] == ["path", "n"]
    missing = client.get("/nope")
    assert missing.status_code == 404
    assert missing.json()["type"].endswith("/not-found")


def _settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "database_url": "postgresql+asyncpg://u:p@db/x",
        "oidc_issuer": "https://id.resana.ai",
        "oidc_jwks_url": "https://id.resana.ai/jwks",
        "secret_key": "x" * 40,
        "platform_client_secret": "a-synthetic-service-value",
    }
    return Settings(**(base | overrides))


def test_settings_refuse_unsafe_production_config() -> None:
    with pytest.raises(ValidationError, match="redis_url"):
        _settings(env="prod")
    with pytest.raises(ValidationError, match="secret_key"):
        _settings(
            env="prod", redis_url="redis://v:6379/0", kafka_bootstrap="k:9092", secret_key="short"
        )
    with pytest.raises(ValidationError, match="rate_limits"):
        _settings(
            env="prod",
            redis_url="redis://v:6379/0",
            kafka_bootstrap="k:9092",
            rate_limits=False,
        )
    ok = _settings(env="prod", redis_url="redis://v:6379/0", kafka_bootstrap="k:9092")
    assert ok.secret_bytes == b"x" * 40
    assert ok.rate_limits


class _Request(BaseModel):
    day: PlausibleDate | None = None
    at: PlausibleDatetime | None = None
    link: Annotated[str, Field(pattern=r"^(https?://\S+|geo:\S+)$"), LinkHost] | None = None
    name: str | None = None

    _kept = field_validator("name")(kept)


def _error(**body: Any) -> str:
    with pytest.raises(ValidationError) as exc:
        _Request.model_validate(body)
    return str(exc.value.errors()[0]["type"])


def test_request_dates_stay_between_1900_and_2100() -> None:
    ok = _Request.model_validate({"day": "1900-01-01", "at": "2100-12-31T23:59:59+03:30"})
    assert ok.day == date(1900, 1, 1)
    assert _error(day="0001-01-01") == "date_out_of_range"
    assert _error(day="2101-01-01") == "date_out_of_range"
    assert _error(at="9999-12-31T23:59:59Z") == "date_out_of_range"
    assert _error(at="2026-11-01T10:00:00") == "timezone_aware"


def test_web_addresses_keep_their_text_but_need_a_host() -> None:
    for link in ("https://maps.example.com/?q=35.7,51.3", "geo:35.7,51.3", "http://[::1]:8080/x"):
        assert _Request.model_validate({"link": link}).link == link
    for link in ("http://[::1", "https://[maps]/q", "https://maps.example\uff0fq", "https://:80"):
        assert _error(link=link) == "url_parsing", link


def test_a_value_that_must_stay_is_left_out_not_nulled() -> None:
    assert _Request.model_validate({}).name is None  # left out: the stored value stays
    assert _Request.model_validate({"name": "صادقیه"}).name == "صادقیه"
    assert _error(name=None) == "not_null"
