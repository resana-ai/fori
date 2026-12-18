"""Combine concurrent first holds for one group interview inside one slot lock.

Each request has passed independent validation, rate and PostgreSQL receipt
checks. A grouped write stores a separate response under each winner's own
claim in the same transaction as the seats. Unrelated, locked or ambiguous
applications always go through the normal booking transaction.
"""

import asyncio
from collections import Counter
from datetime import timedelta
from typing import Any

from fastapi import Response
from fastapi.encoders import jsonable_encoder
from pydantic import TypeAdapter
from sqlalchemy import select

from fori_api import clock
from fori_api.batch import KeyedBatch
from fori_api.db import SessionMaker
from fori_api.domain.tokens import hash_token
from fori_api.errors import Problem
from fori_api.idempotency import BookingClaim, record_holds, release_bookings
from fori_api.models.candidates import Applicant, Application, CandidateToken
from fori_api.models.hiring import Opening
from fori_api.models.org import Branch
from fori_api.models.scheduling import Booking, Slot
from fori_api.services import config, portal, scheduling
from fori_api.services.common import bind_tenant, find_across_tenants

type Decision = Problem | Response | None
type Attempt = tuple[str, BookingClaim | None]
_HOLD = TypeAdapter(dict[str, Any])


class HoldQueue:
    def __init__(self, sessions: SessionMaker, width: int) -> None:
        self._sessions = sessions
        self._requests = KeyedBatch(self._run, width)

    async def attempt(self, slot_id: str, token: str, claim: BookingClaim | None) -> Decision:
        if not slot_id or len(slot_id) > 40 or claim is None:
            return None
        future = self._requests.add(slot_id, (hash_token(token), claim))
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # Do not let a disconnect release a claim before the DB commits.
            # Any accepted hold can be retrieved by replaying its receipt.
            await future
            raise

    async def _check(self, requests: list[tuple[str, str]]) -> list[Decision]:
        """Read-only capacity check. Without a receipt there is no grouped write."""
        return list(
            await asyncio.gather(
                *(self._requests.add(slot, (digest, None)) for slot, digest in requests)
            )
        )

    async def _run(self, slot: str, requests: list[Attempt]) -> list[Decision]:
        counts = Counter(digest for digest, _ in requests)
        unique = {digest: claim for digest, claim in requests if counts[digest] == 1}
        if not unique:
            return [None] * len(requests)
        # Admission order is local to this worker. The slot lock still arbitrates
        # across workers. Settle each claim only after this transaction committed.
        decisions = await self._full(slot, unique)
        for digest, decision in decisions.items():
            claim = unique[digest]
            if claim is not None and decision is not None:
                claim.settled = True
        return [decisions.get(digest) for digest, _ in requests]

    async def _full(
        self, slot_id: str, claims: dict[str, BookingClaim | None]
    ) -> dict[str, Decision]:
        digests = list(claims)
        async with self._sessions() as session, session.begin():
            # Just one public lookup. Bypass is off before reading any private rows.
            token = await find_across_tenants(
                session,
                select(CandidateToken).where(
                    CandidateToken.token_hash == digests[0],
                    CandidateToken.purpose == "portal",
                    CandidateToken.expires_at > clock.now(),
                ),
            )
            if token is None or not token.tenant_id:
                return {}
            await bind_tenant(session, token.tenant_id)
            slot = await session.get(Slot, slot_id, with_for_update=True)
            if slot is None or slot.kind != "group_interview" or slot.tenant_id != token.tenant_id:
                return {}
            # Fast path only for first holds, one eligible branch and identical
            # age rules. Reschedules, trial shifts, concurrent edits and unrelated
            # organisations return to the normal handler for their own decision.
            # These tenant IDs are non-null. IS NOT DISTINCT FROM preserves
            # the same filter and lets PostgreSQL use the applicant, application
            # and token keys instead of rescanning a new tenant for every link.
            rows = await session.execute(
                select(
                    CandidateToken.token_hash,
                    Application.status,
                    Application.verdicts,
                    Applicant.legal_age_band,
                    Application.id,
                )
                .join_from(
                    CandidateToken, Application, Application.id == CandidateToken.application_id
                )
                .join(Applicant, Applicant.id == Application.applicant_id)
                .join(Opening, Opening.requisition_id == Application.requisition_id)
                .where(
                    CandidateToken.token_hash.in_(digests),
                    CandidateToken.purpose == "portal",
                    CandidateToken.expires_at > clock.now(),
                    CandidateToken.tenant_id.is_not_distinct_from(token.tenant_id),
                    Application.tenant_id.is_not_distinct_from(token.tenant_id),
                    Application.status == "eligible",
                    Applicant.tenant_id.is_not_distinct_from(token.tenant_id),
                    Applicant.anonymized_at.is_(None),
                    Applicant.legal_age_band == "adult",
                    Opening.tenant_id.is_not_distinct_from(token.tenant_id),
                    Opening.branch_id == slot.branch_id,
                    Opening.status.in_(("open", "paused")),
                    Opening.suspended.is_(False),
                )
                # The normal order is application then slot. Never wait for
                # the inverse lock order if a candidate is being changed.
                .with_for_update(of=Application, skip_locked=True)
            )
            settings = await config.effective(session, slot.branch_id)
            eligible: dict[str, str] = {}
            applications: Counter[str] = Counter()
            for digest, status, verdicts, age_band, application_id in rows:
                branches = scheduling.eligible_verdicts(verdicts)
                if branches != [slot.branch_id]:
                    continue
                try:
                    scheduling.validate_booking(
                        status=status,
                        branches=branches,
                        age_band=age_band,
                        slot=slot,
                        settings=settings,
                    )
                except Problem:
                    continue
                eligible[digest] = application_id
                applications[application_id] += 1
            if not eligible:
                return {}
            # A different slot may have been held while waiting for the
            # application lock. Re-read after taking the locks (READ COMMITTED).
            active = set(
                await session.scalars(
                    select(Booking.application_id).where(
                        Booking.application_id.in_(applications.keys()),
                        Booking.status.in_(scheduling.ACTIVE),
                    )
                )
            )
            candidates = [
                (digest, application_id)
                for digest in digests
                if (application_id := eligible.get(digest)) is not None
                and applications[application_id] == 1
                and application_id not in active
            ]
            if not candidates:
                return {}
            live = await scheduling.live_count(session, slot.id)
            available = max(0, slot.effective_capacity - live)
            results: dict[str, Decision] = {}
            replies: list[tuple[BookingClaim, Response]] = []
            if available:
                branch = await session.get(Branch, slot.branch_id)
                expires_at = clock.now() + timedelta(minutes=settings.scheduling.hold_minutes)
                for digest, application_id in candidates:
                    claim = claims[digest]
                    if claim is None:
                        continue
                    booking, token_value = scheduling.create_hold(
                        session,
                        slot=slot,
                        application_id=application_id,
                        expires_at=expires_at,
                    )
                    view = portal.hold_view(booking, token_value, slot, branch)
                    reply = Response(_HOLD.dump_json(view), media_type="application/json")
                    replies.append((claim, reply))
                    results[digest] = reply
                    if len(replies) == available:
                        break
                if replies:
                    slot.booked_count = live + len(replies)
                    await session.flush()
                    await record_holds(session, replies)
                if len(replies) < available or len(replies) == len(candidates):
                    return results
            alternatives = await scheduling.free_slots(
                session,
                branch_ids=[slot.branch_id],
                young_worker=False,
                kind=slot.kind,
                cutoff_hours=settings.booking_cutoff_hours,
                limit=3,
                exclude=[slot.id],
            )
            reason = scheduling.full_slot(slot, alternatives)
            # Only the slot and its alternatives are shared, never a response object.
            # Serialize dates once for all eligible applicants in this transaction.
            fields = jsonable_encoder(reason.extra)
            refused = []
            for digest, _ in candidates:
                if digest not in results:
                    results[digest] = Problem(
                        reason.status, reason.slug, reason.title, reason.detail, **fields
                    )
                    if owner := claims[digest]:
                        refused.append((owner.key, owner.claim))
            if refused:
                await release_bookings(session, refused)
            return results
