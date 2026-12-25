"""Pure parts of token handling: principals from claims and delegated (agent) actors.

Signature, issuer, audience and expiry checks run against tokens issued by the real Core in
``tests/integration/test_security_core.py``.
"""

from fori_api.security import actor_of, principal_from_claims


def test_principals_from_claims() -> None:
    principal = principal_from_claims(
        {"sub": "usr_1", "scope": "a:read b:write", "name": "نگار"}, "t", "org_1"
    )
    assert principal.sub == "usr_1"
    assert principal.scopes == {"a:read", "b:write"}
    assert principal.org_id == "org_1"
    assert principal.subject == "user:usr_1"
    assert not principal.is_agent
    assert principal.kind == "user"
    service = principal_from_claims({"sub": "svc", "token_type": "service"}, "t", None)
    assert service.kind == "service"


def test_agent_tokens_are_recognised() -> None:
    principal = principal_from_claims(
        {"sub": "usr_1", "scope": ["x"], "act": {"sub": "agent:jooya"}}, "t", None
    )
    assert principal.agent == "agent:jooya"
    assert principal.is_agent
    assert principal.run_id is None


def test_delegated_gateway_tokens_carry_the_agent_run() -> None:
    """Core's MCP gateway: aud = fori, sub = the person, act = {sub: resana-core, run: …}."""
    principal = principal_from_claims(
        {
            "sub": "usr_1",
            "aud": "fori",
            "azp": "resana-core",
            "scope": "fori.openings:read fori.publications:write",
            "act": {"sub": "resana-core", "run": "run_01J"},
        },
        "t",
        "org_1",
    )
    assert principal.sub == "usr_1"
    assert principal.agent == "resana-core"
    assert principal.run_id == "run_01J"
    assert principal.client_id == "resana-core"
    assert principal.kind == "agent"
    # a delegation chain keeps the outer actor and finds the run further down
    assert actor_of({"sub": "resana-core", "act": {"sub": "agent:copilot", "run_id": "r2"}}) == (
        "resana-core",
        "r2",
    )
    assert actor_of({"sub": "resana-core", "agent": "resana.hire_copilot"}) == (
        "resana.hire_copilot",
        None,
    )
    assert actor_of(None) == (None, None)
    assert actor_of({"run": "r"}) == (None, None)
