from pathlib import Path

import pytest

from resana_core import registry, scopes

PRODUCTS = Path(__file__).resolve().parents[2] / "deploy" / "products"


def test_write_includes_read() -> None:
    assert scopes.held(["core.jobs:write"]) >= {"core.jobs:write", "core.jobs:read"}
    assert scopes.missing(["core.jobs:read"], ["core.jobs:write"]) == []
    assert scopes.missing(["core.jobs:write"], ["core.jobs:read"]) == ["core.jobs:write"]
    assert scopes.missing(["core.ai:use"], ["core.ai:write"]) == ["core.ai:use"]


def test_defaults_are_the_listed_core_scopes_but_staff_only_ones() -> None:
    listed = ["platform", "kadr.*", "core.admin", "core.jobs:write", "core.me:read"]
    assert scopes.listed(listed) == ["core.me:read", "core.admin", "core.jobs:write"]
    assert scopes.defaults(listed) == ["core.me:read", "core.jobs:write"]
    assert scopes.listed(["core.*"]) == []
    # a request that names no core scope gets the defaults; one that names some gets those
    assert scopes.with_defaults(["platform"], listed) == [
        "platform",
        "core.me:read",
        "core.jobs:write",
    ]
    assert scopes.with_defaults(["platform", "core.jobs:read"], listed) == [
        "platform",
        "core.jobs:read",
    ]
    assert scopes.may_hold("core.jobs:read", listed)
    assert scopes.may_hold("core.admin", listed)
    assert not scopes.may_hold("core.outreach:write", listed)


def test_routes_and_tools_name_known_scopes() -> None:
    for (method, path), needed in scopes.ROUTE_SCOPES.items():
        assert method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
        assert path.startswith(scopes.PREFIX)
        assert set(needed) <= set(scopes.CORE_SCOPES), (method, path)
    assert scopes.required("HEAD", f"{scopes.PREFIX}/me") == ("core.me:read",)
    assert scopes.required("GET", f"{scopes.PREFIX}/nowhere") is None
    assert scopes.security("GET", f"{scopes.PREFIX}/plans") == []
    assert scopes.security("GET", f"{scopes.PREFIX}/ai/prompts/{{prompt_id}}") == [
        {"oauth2": ["core.ai:read"]}
    ]
    assert scopes.security("GET", f"{scopes.PREFIX}/files/{{file_id}}/content") == [
        {},
        {"oauth2": ["core.files:read"]},
    ]
    assert all(name.startswith("core.") for name in scopes.TOOL_SCOPES)
    for name, (en, fa) in scopes.CORE_SCOPES.items():
        assert name.startswith("core.")
        assert en
        assert fa


def test_manifest_clients_list_only_known_core_scopes() -> None:
    raw = {
        "id": "acme",
        "name": {"en": "Acme", "fa": "اکمی"},
        "oidc_clients": [
            {
                "client_id": "acme-api",
                "grant_types": ["client_credentials"],
                "scopes": ["platform", "core.jobs:write", "core.jobs:publish"],
            }
        ],
    }
    with pytest.raises(
        registry.ManifestError, match=r"unknown core scopes \['core.jobs:publish'\]"
    ):
        registry.parse_manifest(raw)
    raw["oidc_clients"][0]["scopes"] = ["platform", "core.jobs:write"]
    assert registry.parse_manifest(raw).oidc_clients[0].scopes == ["platform", "core.jobs:write"]


def test_every_product_client_that_reaches_the_platform_lists_core_scopes() -> None:
    for manifest in registry.load_dir(PRODUCTS, env={}):
        for client in manifest.oidc_clients:
            core = scopes.listed(client.scopes)
            if "platform" in client.scopes or client.kind != "service":
                assert core, (manifest.id, client.client_id)
            assert "core.admin" not in core or client.kind != "service", client.client_id


def test_the_contract_lists_the_same_scopes() -> None:
    contract = (PRODUCTS.parents[1] / "docs" / "contract.md").read_text(encoding="utf-8")
    missing = []
    for (method, path), needed in scopes.ROUTE_SCOPES.items():
        cell = ", ".join(f"`{n}`" for n in needed) or "none"
        if (method, path) in scopes.SIGNED:
            cell += " (or a signed link)"
        row = f"| {method} | `{path.removeprefix(scopes.PREFIX)}` | {cell} |"
        if row not in contract:
            missing.append(row)
    for tool, scope in scopes.TOOL_SCOPES.items():
        if f"| `{tool}` | `{scope}` |" not in contract:
            missing.append(tool)
    missing.extend(name for name in scopes.CORE_SCOPES if f"| `{name}` |" not in contract)
    assert not missing, "docs/contract.md (Scopes) is out of date:\n" + "\n".join(missing)
