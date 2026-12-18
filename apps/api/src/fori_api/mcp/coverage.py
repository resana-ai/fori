"""Which tool does each action of the console, or why none does; ``docs/agent-actions.md`` is
written from here and a test compares it with the API's routes."""

from fori_api.mcp.catalog import ACTIONS
from fori_api.mcp.tools import CATALOG

OTHER_TOOLS = {
    "GET /agent-actions": "get_agent_action",
    "GET /agent-actions/{action_id}": "get_agent_action",
    "GET /applications": "list_applications",
    "GET /applications/{application_id}": "get_application",
    "GET /branches": "list_branches",
    "GET /dashboard/summary": "get_dashboard_summary",
    "GET /offers": "list_offers",
    "GET /openings": "list_branch_openings",
    "GET /replacements": "find_replacements",
    "GET /replacements/{replacement_id}": "find_replacements",
    "GET /reports/branch-health": "get_branch_health",
    "GET /reports/channels": "get_channel_report",
    "GET /reports/funnel": "get_branch_funnel",
    "GET /reports/time-to-hire": "get_time_to_hire",
    "GET /requisitions": "list_requisitions",
    "GET /slots": "list_slots",
    "GET /slots/{slot_id}": "list_slots",
    "GET /staffing": "get_staffing_board",
    "POST /applications": "import_applicant",
    "POST /applications/{application_id}/kadr-transfer": "propose_kadr_transfer",
    "POST /offers/send": "send_offer",
    "POST /offers/{offer_id}/confirm-start": "record_start",
    "POST /offers/{offer_id}/no-start": "record_start",
    "POST /openings/{opening_id}/pause": "pause_opening",
    "POST /openings/{opening_id}/publications": "post_opening",
    "POST /requisitions": "create_opening",
    "POST /requisitions/{requisition_id}/open": "publish_opening",
    "POST /requisitions/{requisition_id}/rules/reevaluate": "screen_applications",
}
FILE = "Raw file bytes: a tool never carries them."
DEVELOPER = "Developer settings with a secret."
SETTINGS = (
    "It needs the right to read or change settings, which Resana's agents do not hold; the "
    "settings page does it."
)
PERSON = "It shows an applicant's name or phone number; tools give ids only."
YES = "The person's own yes or no to an agent's request."
PARTNER = "For a connected product or company system, not for a page."
DOOR = "Done at the door with the person's code, or on a phone without a connection."
NO_TOOL = {
    "POST /agent-actions/{action_id}/approve": YES,
    "POST /agent-actions/{action_id}/reject": YES,
    "GET /applicants/{applicant_id}": PERSON,
    "POST /applications/{application_id}/call": PERSON,
    "GET /slots/{slot_id}/attendance/print": PERSON,
    "POST /uploads": FILE,
    "GET /branches/import-template": FILE,
    "POST /branches/import": FILE,
    "GET /branches/import/{import_id}": FILE,
    "POST /branches/import/{import_id}/commit": FILE,
    "GET /branches/{branch_id}/poster": FILE,
    "GET /openings/{opening_id}/poster": FILE,
    "GET /document-requests/{request_id}/items/{item_id}/view": FILE,
    "GET /offers/{offer_id}/pdf": FILE,
    "POST /exports": FILE,
    "GET /exports/{export_id}": FILE,
    "GET /branches/{branch_id}/settings": SETTINGS,
    "PUT /branches/{branch_id}/settings": SETTINGS,
    "GET /settings/scheduling": SETTINGS,
    "PUT /settings/scheduling": SETTINGS,
    "GET /settings/offer-policy": SETTINGS,
    "PUT /settings/offer-policy": SETTINGS,
    "GET /settings/retention": SETTINGS,
    "PUT /settings/retention": SETTINGS,
    "GET /settings/apply": SETTINGS,
    "PUT /settings/apply": SETTINGS,
    "GET /settings/templates": SETTINGS,
    "PUT /settings/templates": SETTINGS,
    "POST /settings/templates/{kind}/test": SETTINGS,
    "GET /usage": SETTINGS,
    "GET /webhooks": DEVELOPER,
    "POST /webhooks": DEVELOPER,
    "DELETE /webhooks/{webhook_id}": DEVELOPER,
    "POST /webhooks/{webhook_id}/test": DEVELOPER,
    "GET /hires": PARTNER,
    "GET /hires/{application_id}": PARTNER,
    "POST /referrals": PARTNER,
    "GET /referrals/{referral_id}": PARTNER,
    "POST /slots/{slot_id}/check-in": DOOR,
    "POST /offline-sync": DOOR,
    "GET /me": "The signed-in person; every call already carries who it is for.",
    "GET /regions/{region_id}": "One row of the list list_company_records gives.",
}


def covered() -> dict[str, tuple[str, str]]:
    found = {route: (tool, CATALOG[tool].authority.value) for route, tool in OTHER_TOOLS.items()}
    for action in ACTIONS.values():
        for route in action.routes:
            found[route] = (action.name, action.kind)
    return found


def document(described: dict[str, str]) -> str:
    """``described``: each tool's description, as the MCP server lists it."""
    lines = [
        "# What an assistant can do in Fori",
        "",
        "Written by `python scripts/agent_actions.py` from `apps/api/src/fori_api/mcp`. A test "
        "compares it with the API's routes, so a new action needs a tool or a reason.",
        "",
        "Classes: `read` looks. `write` changes something inside the company. `outward` reaches "
        "another person or changes what is public, `critical` decides about a person or cannot be "
        "undone; both wait until Resana's policy or a person allows them.",
        "",
        f"Tools: {len(described)}.",
        "",
        "## Tools",
        "",
        "| Tool | Class | What it does |",
        "| --- | --- | --- |",
    ]
    for name in sorted(described):
        first = " ".join(described[name].split()).split(". ")[0].rstrip(".").replace("|", "/")
        lines.append(f"| `{name}` | {CATALOG[name].authority.value} | {first}. |")
    lines += [
        "",
        "## Actions of the pages",
        "",
        "| Address | Tool | Class |",
        "| --- | --- | --- |",
    ]
    for route, (tool, kind) in sorted(covered().items(), key=lambda x: x[0].split(" ")[::-1]):
        lines.append(f"| `{route}` | `{tool}` | {kind} |")
    lines += ["", "## Without a tool", "", "| Address | Reason |", "| --- | --- |"]
    for route, reason in sorted(NO_TOOL.items(), key=lambda x: x[0].split(" ")[::-1]):
        lines.append(f"| `{route}` | {reason} |")
    return "\n".join(lines) + "\n"
