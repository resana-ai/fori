"""What we deliver sets Core's assistant address from the deployment's own Core address."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
CORE = "https://core.example.com"


def test_the_delivered_compose_file_switches_the_assistant_on() -> None:
    web = (ROOT / "compose.production.yaml").read_text().split("\n  manager:\n", 1)[1]
    web = re.split(r"\n  [\w-]+:\n", web, maxsplit=1)[0]
    found = re.search(r"^ +RESANA_COPILOT_URL: (.+)$", web, re.MULTILINE)
    assert found is not None
    assert re.sub(r"\$\{CORE_PUBLIC_URL[^}]*\}", CORE, found.group(1)) == f"{CORE}/copilot"


def test_the_chart_takes_the_address_from_its_own_core_setting() -> None:
    values = (ROOT / "deploy/helm/fori/values.yaml").read_text()
    template = '"{{ .Values.config.RESANA_CORE_PUBLIC_URL }}/copilot"'
    assert f"  RESANA_COPILOT_URL: {template}\n" in values
    assert re.search(r"^  RESANA_CORE_PUBLIC_URL: https://\S+$", values, re.MULTILINE)


@pytest.mark.parametrize("name", ["compose.yaml", "compose.production.yaml"])
def test_the_manager_asks_for_no_token_it_does_not_keep(name: str) -> None:
    """Its sign-in keeps only the short access token, so nothing longer is to be issued for it."""
    asked = re.search(r"OIDC_SCOPES: >-\n((?: {8}.+\n)+)", (ROOT / name).read_text())
    assert asked is not None
    scopes = asked.group(1).split()
    assert "openid" in scopes
    assert "offline_access" not in scopes
