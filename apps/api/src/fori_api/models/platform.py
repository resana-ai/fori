"""Tables every Resana product has: the transactional outbox, the consumer de-duplication log, the
stored answers of ``Idempotency-Key`` requests, and the tombstones of erased accounts and closed
organisations (Core's account erasure)."""

from datetime import datetime
from typing import Any

from sqlalchemy import Index, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, utcnow
from fori_api.models.org import jsonb_dict


class OutboxEvent(Base):
    """Written in the same transaction as the change; the relay publishes it (handbook §6.7)."""

    __tablename__ = "outbox"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # CloudEvents id (evt_…)
    topic: Mapped[str] = mapped_column(String(120))  # e.g. fori.thing or core.audit.ingest
    key: Mapped[str] = mapped_column(String(80))  # partition key = entity id
    payload: Mapped[bytes] = mapped_column(LargeBinary)  # structured CloudEvent JSON, ids only
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(default=None)
    # set aside (``events.aside``): "deletion" (about a person's data) or "entry"
    refused: Mapped[str | None] = mapped_column(String(20), default=None)

    __table_args__ = (
        Index("ix_outbox_unpublished", "created_at", postgresql_where="published_at IS NULL"),
        Index("ix_outbox_refused", "refused", postgresql_where="refused IS NOT NULL"),
    )


class ProcessedEvent(Base):
    """``INSERT … ON CONFLICT DO NOTHING`` makes every consumer idempotent."""

    __tablename__ = "processed_events"

    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    consumer: Mapped[str] = mapped_column(String(80), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(default=utcnow)


class IdempotencyRecord(Base):
    """One ``Idempotency-Key`` of one caller (README §7): pending while the first request runs,
    then the stored response; kept until ``expires_at`` (24 h)."""

    __tablename__ = "idempotency_records"

    key: Mapped[str] = mapped_column(String(300), primary_key=True)  # caller hash : key
    fingerprint: Mapped[str] = mapped_column(String(64))
    record: Mapped[dict[str, Any]] = jsonb_dict()
    expires_at: Mapped[datetime] = mapped_column(index=True)


class ErasedUser(Base):
    """A Resana account Core erased (``core.user.deleted``). Replays, retries, late webhooks and
    imports check it and never bring the person's data back; ``counts`` says what Fori erased
    (numbers only, never personal data) and answers Core's ``core.dsr.requested``."""

    __tablename__ = "erased_users"

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    requested_at: Mapped[datetime | None] = mapped_column(default=None)
    erased_at: Mapped[datetime | None] = mapped_column(default=None)  # by Core
    recorded_at: Mapped[datetime] = mapped_column(default=utcnow)
    counts: Mapped[dict[str, Any]] = jsonb_dict()


class OrgInstall(Base):
    """Whether Fori is installed for an organisation in Resana (``core.product.installed`` and
    ``core.product.uninstalled``). No row: installed (Core installs Fori when the organisation is
    created through it or moves to a plan). ``changed_at`` is Core's time of the change, so an
    older event never undoes a newer one."""

    __tablename__ = "org_installs"

    org_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    installed: Mapped[bool]
    changed_at: Mapped[datetime]
    source: Mapped[str | None] = mapped_column(String(20), default=None)
    recorded_at: Mapped[datetime] = mapped_column(default=utcnow)


class ClosedOrg(Base):
    """An organisation its owner closed in Core (``core.org.closed``): Fori stops serving it."""

    __tablename__ = "closed_orgs"

    org_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    closed_at: Mapped[datetime]
    recorded_at: Mapped[datetime] = mapped_column(default=utcnow)
