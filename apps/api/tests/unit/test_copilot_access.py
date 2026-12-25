"""Fori only advertises branch Copilot when Core grants the plan feature."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from fori_api.api.v1.me import get_me
from fori_api.platform.models import Entitlements
from fori_api.security import Principal


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("requested", "member", "enabled", "installed", "expected"),
    [
        (True, True, True, True, True),
        (True, True, False, True, False),
        (False, True, True, True, None),
        (True, False, True, True, None),
        (True, True, True, False, None),
    ],
)
async def test_branch_copilot_availability(
    monkeypatch: pytest.MonkeyPatch,
    requested: bool,
    member: bool,
    enabled: bool,
    installed: bool,
    expected: bool | None,
) -> None:
    monkeypatch.setattr(
        "fori_api.api.v1.me.installs.uninstalled", AsyncMock(return_value=not installed)
    )
    principal = Principal(sub="usr_1", scopes=frozenset(), org_id="org_1")
    org = SimpleNamespace(id="org_1" if member else "org_2", name="Org", role="admin")
    platform = AsyncMock()
    platform.get_user.return_value = SimpleNamespace(id="usr_1", name="Owner", orgs=[org])
    platform.authz_check.return_value = True
    platform.entitlements.return_value = Entitlements(
        plan="example", features=["mcp"] if enabled else []
    )
    me = await get_me(principal, platform, AsyncMock(), include_mcp=requested)
    assert me.mcp_enabled is expected
    if expected is None:
        platform.entitlements.assert_not_awaited()
    else:
        platform.entitlements.assert_awaited_once_with("org_1")
