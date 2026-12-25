import pytest

from fori_api.services.action_reviews import requires_two


@pytest.mark.parametrize("values", [None, [], {}, {"type": None, "action": []}, "hold"])
@pytest.mark.parametrize("tool", ["decide_application", "update_many_applications"])
def test_ambiguous_application_summary_keeps_independent_review(tool: str, values: object) -> None:
    assert requires_two(tool, {"values": values})


@pytest.mark.parametrize(
    ("action", "dual"),
    [("hold", False), ("request_documents", False), ("invite_to_book", False), ("reject", True)],
)
def test_bulk_approval_exceptions_use_exact_action(action: str, dual: bool) -> None:
    assert requires_two("update_many_applications", {"values": {"action": action}}) is dual
    assert requires_two("decide_application", {"values": {"type": action}}) is (action != "hold")
