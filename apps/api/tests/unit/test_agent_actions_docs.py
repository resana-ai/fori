"""Every action of the console has a tool or a written reason, and the lists are up to date."""

import asyncio
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from fori_api.errors import Problem
from fori_api.main import create_app
from fori_api.mcp import build_mcp
from fori_api.mcp.catalog import ACTIONS
from fori_api.mcp.coverage import NO_TOOL, OTHER_TOOLS, covered, document
from fori_api.mcp.page_actions import fill, reviewed, shown
from fori_api.mcp.rows import Rows
from fori_api.mcp.tools import CATALOG
from fori_api.settings import get_settings

ROOT = Path(__file__).parents[4]
MANIFEST = yaml.safe_load((ROOT / "deploy" / "resana" / "product.yaml").read_text("utf-8"))


def test_every_action_of_the_console_has_a_tool_or_a_reason() -> None:
    routes = {
        f"{method.upper()} {path}"
        for full, methods in create_app().openapi()["paths"].items()
        if full.startswith("/v1/")
        and not (path := full.removeprefix("/v1")).startswith(("/public/", "/ops/"))
        for method in methods
    }
    tools, reasons = set(covered()), set(NO_TOOL)
    assert routes - tools - reasons == set()
    assert (tools | reasons) - routes == set()
    assert tools & reasons == set()
    assert set(OTHER_TOOLS.values()) <= set(CATALOG)


def test_the_table_and_the_manifest_are_up_to_date() -> None:
    server, _ = build_mcp(get_settings(), cast(Any, None))
    listed = {t.name: t.description or "" for t in asyncio.run(server.list_tools())}
    assert set(listed) == set(CATALOG)
    assert (ROOT / "docs" / "agent-actions.md").read_text("utf-8") == document(listed)
    assert MANIFEST["tools"] == {n: e.authority.value for n, e in CATALOG.items()}


def test_actions_use_only_scopes_agents_already_have() -> None:
    held = {s["name"] for s in MANIFEST["scopes"] if s.get("agent")}
    assert {a.scope for a in ACTIONS.values()} <= held


def test_an_id_cannot_change_the_address_and_answers_are_cleaned() -> None:
    for wrong in ("../offers", "..", "a/b", "a?x=1", "", None):
        with pytest.raises(Problem):
            fill("/offers/{offer_id}", {"offer_id": wrong})
    rows = Rows(21, 20)
    raw = {"phone": "1", "text": "Call 09121112233", "rows": [{"first_name": "x"}] * 30}
    assert shown(raw, rows)["rows"] == [{}] * 10
    assert rows.told() == {"rows_shown": {"rows": "21 to 30 of 30"}}
    rows = Rows(None, 20)
    seen = shown(raw, rows)
    assert rows.told()["rows_shown"] == {"rows": "1 to 20 of 30"}
    assert "rows_from=21" in rows.told()["more"]
    assert seen == {"text": "Call [phone]", "rows": [{}] * 20}
    assert reviewed({"phone": "09121112233"}) == {"phone": "•••2233"}
