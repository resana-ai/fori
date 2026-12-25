"""Tokens issued by the real Resana Core: signature, issuer and audience checks, people versus
agents (a dynamically registered client the person consented to) and relations from Core authz."""

from typing import Any

import pytest
from fastapi import FastAPI

from fori_api.errors import Problem
from fori_api.security import Principal, decode_token, ensure_relation, principal_from_claims

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

FORI = "openid profile fori.profile:read fori.openings:read"


async def test_a_person_s_token_is_accepted(app: FastAPI, people: Any) -> None:
    core = people.core
    token = core.token(core.people["usr_admin"], FORI)
    claims = await decode_token(token)
    principal = principal_from_claims(claims, token, people.org("org_test"))
    assert principal.sub == people.uid("usr_admin")
    assert principal.scopes >= {"fori.profile:read", "fori.openings:read"}
    assert principal.kind == "user"
    assert not principal.is_agent
    assert token not in repr(principal)


async def test_an_agent_s_token_names_the_agent(app: FastAPI, people: Any) -> None:
    core = people.core
    token = core.token(core.people["usr_hq"], FORI, agent=True)
    principal = principal_from_claims(await decode_token(token), token, people.org("org_test"))
    assert principal.sub == people.uid("usr_hq")
    assert principal.is_agent
    assert principal.agent
    assert principal.client_id == core.agent_client()


async def test_tampered_and_foreign_tokens_are_rejected(app: FastAPI, people: Any) -> None:
    core = people.core
    token = core.token(core.people["usr_admin"], FORI)
    header, payload, signature = token.split(".")
    flipped = signature[:-2] + ("AA" if signature[-2:] != "AA" else "BB")
    # an agent client's token without any fori scope is for Core only (aud lacks fori)
    core_only = core.token(core.people["usr_viewer"], "openid profile", agent=True)
    for bad in (f"{header}.{payload}.{flipped}", core_only, "not-a-jwt"):
        with pytest.raises(Problem) as exc:
            await decode_token(bad)
        assert exc.value.status == 401
        assert exc.value.slug == "invalid-token"


async def test_relations_come_from_core_authz(app: FastAPI, people: Any) -> None:
    platform = app.state.platform
    org = people.org("org_test")
    admin = Principal(sub=people.uid("usr_admin"), scopes=frozenset(), org_id=org)
    assert await ensure_relation(platform, admin, "owner", "admin") == "owner"
    viewer = Principal(sub=people.uid("usr_viewer"), scopes=frozenset(), org_id=org)
    with pytest.raises(Problem) as forbidden:
        await ensure_relation(platform, viewer, "owner")
    assert forbidden.value.status == 403
    outsider = Principal(sub=people.uid("usr_other"), scopes=frozenset(), org_id=org)
    with pytest.raises(Problem) as foreign:
        await ensure_relation(platform, outsider, "member")
    assert foreign.value.status == 403
    with pytest.raises(Problem) as no_org:
        await ensure_relation(
            platform, Principal(sub=admin.sub, scopes=frozenset(), org_id=None), "member"
        )
    assert no_org.value.slug == "org-required"
