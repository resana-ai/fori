"""Public API v1: one router per resource.

Every operation documents the standard RFC 9457 problems; routes that take ``If-Match`` add
``problem_responses(412, 428)``.
"""

from fastapi import APIRouter

from fori_api import problems  # noqa: F401 — registers Fori's problem titles (fa/en)
from fori_api.api.v1 import (
    agent_actions,
    applications,
    branches,
    documents,
    inbox,
    me,
    offers,
    openings,
    ops,
    public,
    referrals,
    replacements,
    reports,
    requisitions,
    settings,
    slots,
)
from fori_api.errors import STANDARD_ERRORS, problem_responses
from fori_api.idempotency import IdempotentRoute

router = APIRouter(route_class=IdempotentRoute, responses=problem_responses(*STANDARD_ERRORS))
# Keep the public branch independent of the larger authenticated router.
public_router = public.router
for module in (
    me,
    branches,
    requisitions,
    openings,
    slots,
    applications,
    documents,
    offers,
    replacements,
    inbox,
    reports,
    settings,
    referrals,
    ops,
    agent_actions,
):
    router.include_router(module.router)
