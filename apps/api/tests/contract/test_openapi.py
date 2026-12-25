"""Contract: the OpenAPI document is valid 3.1 and documented; Schemathesis loads it.

Schemathesis also fuzzes the running stack in CI (the e2e job).
"""

from typing import Any

import pytest
from fastapi import FastAPI

pytestmark = pytest.mark.contract


@pytest.fixture(scope="module")
def app() -> FastAPI:
    from fori_api.main import create_app

    return create_app()


@pytest.fixture
def schema(app: FastAPI) -> dict[str, Any]:
    document: dict[str, Any] = app.openapi()
    return document


def test_openapi_is_3_1_with_versioned_paths(schema: dict[str, Any]) -> None:
    assert schema["openapi"].startswith("3.1")
    assert all(path.startswith("/v1/") for path in schema["paths"])
    assert "/mcp" not in schema["paths"]


def test_every_operation_has_a_tag_and_summary_or_description(schema: dict[str, Any]) -> None:
    for path, ops in schema["paths"].items():
        for method, op in ops.items():
            assert op.get("tags"), f"{method.upper()} {path} has no tag"
            assert op.get("summary") or op.get("description"), (
                f"{method.upper()} {path} is undocumented"
            )


def test_schemathesis_validates_the_schema(app: FastAPI) -> None:
    import schemathesis

    loaded = schemathesis.openapi.from_dict(app.openapi())
    assert len(list(loaded.get_all_operations())) >= 1


def test_errors_are_documented_as_problems(schema: dict[str, Any]) -> None:
    ids = [op["operationId"] for path in schema["paths"].values() for op in path.values()]
    assert len(ids) == len(set(ids)), "operationIds must be unique (function names)"
    for path in schema["paths"].values():
        for operation in path.values():
            for status, response in operation["responses"].items():
                if status.startswith(("4", "5")):
                    assert list(response["content"]) == ["application/problem+json"], status
    assert "HTTPValidationError" not in schema["components"]["schemas"]


def test_statuses_routes_answer_with_are_documented(schema: dict[str, Any]) -> None:
    paths = schema["paths"]
    gone = [  # 410: a link or seat hold ran out, or the opening closed, before the person acted
        ("get", "/v1/public/tracking/{code}"),
        ("post", "/v1/public/applications"),
        ("post", "/v1/public/applications/{token}/bookings"),
        ("post", "/v1/public/applications/{token}/transfer"),
        ("post", "/v1/public/bookings/{token}/reschedule"),
        ("post", "/v1/public/bookings/{token}/move"),
        ("post", "/v1/public/waitlist/{token}/accept"),
        ("post", "/v1/public/waitlist/{token}/decline"),
        ("post", "/v1/public/offers/{token}/accept"),
        ("post", "/v1/applications/send-link"),
        ("post", "/v1/applications/{application_id}/transfer"),
        ("post", "/v1/applications/{application_id}/call"),
        ("post", "/v1/referrals"),
    ]
    plan = [  # 402: beyond the plan's active branches, open requisitions, SMS or features
        ("post", "/v1/applications"),
        ("post", "/v1/applications/send-link"),
        ("post", "/v1/regions"),
        ("put", "/v1/branches/{branch_id}/settings"),
        ("put", "/v1/branches/{branch_id}/capacity-templates"),
        ("delete", "/v1/branches/{branch_id}/closures/{closure_id}"),
        ("patch", "/v1/openings/{opening_id}"),
        ("post", "/v1/openings/{opening_id}/reopen"),
        ("post", "/v1/requisitions/{requisition_id}/open"),
        ("post", "/v1/requisitions/{requisition_id}/resume"),
        ("put", "/v1/requisitions/{requisition_id}/allocations"),
        ("post", "/v1/slots"),
        ("post", "/v1/slots/generate"),
        ("post", "/v1/webhooks"),
        ("put", "/v1/settings/templates"),
    ]
    for status, routes in (("410", gone), ("402", plan)):
        for method, path in routes:
            assert status in paths[path][method]["responses"], f"{method.upper()} {path}"


def test_answers_that_are_not_json_are_documented_as_sent(schema: dict[str, Any]) -> None:
    paths = schema["paths"]
    # the beacon reads nothing back, and the import template is the CSV file itself
    assert "content" not in paths["/v1/public/events"]["post"]["responses"]["202"]
    template = paths["/v1/branches/import-template"]["get"]["responses"]["200"]
    assert list(template["content"]) == ["text/csv"]
