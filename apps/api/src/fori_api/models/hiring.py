"""Requisitions, rule sets, openings (one per branch share) and publications (spec §3, §5)."""

from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from fori_api.db import Base, TenantMixin, TimestampMixin, VersionMixin
from fori_api.models.org import jsonb_dict, jsonb_list


class RoleTemplate(Base, TenantMixin, TimestampMixin, VersionMixin):
    """An organisation's own role template; system templates live in code (read-only)."""

    __tablename__ = "role_templates"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    default_shifts: Mapped[list[dict[str, Any]]] = jsonb_list()
    default_documents: Mapped[list[str]] = jsonb_list()
    default_rules: Mapped[list[dict[str, Any]]] = jsonb_list()
    lint_version: Mapped[str] = mapped_column(String(20))


class Requisition(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "requisitions"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    role_template: Mapped[str | None] = mapped_column(String(40), default=None)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    employment_type: Mapped[str] = mapped_column(String(16))
    pay: Mapped[dict[str, Any]] = jsonb_dict()  # {min, max, period, insurance, basis}
    shifts: Mapped[list[dict[str, Any]]] = jsonb_list()
    required_documents: Mapped[list[str]] = jsonb_list()
    deadline: Mapped[date | None] = mapped_column(default=None)
    status: Mapped[str] = mapped_column(String(12), default="draft", index=True)
    rule_set_version: Mapped[int] = mapped_column(default=0)
    channels: Mapped[list[str]] = jsonb_list()
    lint_findings: Mapped[list[dict[str, Any]]] = jsonb_list()
    created_by: Mapped[str] = mapped_column(String(64))
    review_editors: Mapped[list[str]] = jsonb_list()
    created_via: Mapped[str] = mapped_column(String(16), default="console")  # console | mcp
    opened_at: Mapped[datetime | None] = mapped_column(default=None)
    closed_at: Mapped[datetime | None] = mapped_column(default=None)
    close_reason: Mapped[str | None] = mapped_column(String(16), default=None)
    copied_from: Mapped[str | None] = mapped_column(String(40), default=None)
    pay_confirmed: Mapped[bool] = mapped_column(default=True)  # False on a copy until re-approved


class RuleSet(Base, TenantMixin, TimestampMixin):
    __tablename__ = "rule_sets"
    __table_args__ = (UniqueConstraint("requisition_id", "version", name="uq_rule_sets_version"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    requisition_id: Mapped[str] = mapped_column(ForeignKey("requisitions.id", ondelete="CASCADE"))
    version: Mapped[int]
    rules: Mapped[list[dict[str, Any]]] = jsonb_list()
    ordering: Mapped[list[str]] = jsonb_list()
    lint_findings: Mapped[list[dict[str, Any]]] = jsonb_list()
    lint_version: Mapped[str] = mapped_column(String(20))
    approved_by: Mapped[str | None] = mapped_column(String(64), default=None)


class Opening(Base, TenantMixin, TimestampMixin, VersionMixin):
    """The share of one branch in a requisition — and that branch's public ad."""

    __tablename__ = "openings"
    __table_args__ = (
        UniqueConstraint("requisition_id", "branch_id", name="uq_openings_branch"),
        UniqueConstraint("slug", name="uq_openings_slug"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    requisition_id: Mapped[str] = mapped_column(
        ForeignKey("requisitions.id", ondelete="CASCADE"), index=True
    )
    branch_id: Mapped[str] = mapped_column(ForeignKey("branches.id"), index=True)
    headcount: Mapped[int]
    filled_count: Mapped[int] = mapped_column(default=0)
    slug: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(12), default="draft")
    suspended: Mapped[bool] = mapped_column(default=False)  # by Resana ops after an abuse report
    resana_job_id: Mapped[str | None] = mapped_column(String(40), default=None)
    published_at: Mapped[datetime | None] = mapped_column(default=None)
    closed_at: Mapped[datetime | None] = mapped_column(default=None)
    close_reason: Mapped[str | None] = mapped_column(String(16), default=None)
    poster_stale: Mapped[bool] = mapped_column(default=False)


class AllocationChange(Base, TenantMixin, TimestampMixin):
    __tablename__ = "allocation_changes"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    requisition_id: Mapped[str] = mapped_column(String(40), index=True)
    branch_id: Mapped[str] = mapped_column(String(40))
    from_headcount: Mapped[int]
    to_headcount: Mapped[int]
    changed_by: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(200), default="")


class Publication(Base, TenantMixin, TimestampMixin, VersionMixin):
    __tablename__ = "publications"
    __table_args__ = (
        UniqueConstraint("opening_id", "channel", name="uq_publications_channel"),
        UniqueConstraint("tracking_code", name="uq_publications_tracking"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    opening_id: Mapped[str] = mapped_column(
        ForeignKey("openings.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(
        String(40)
    )  # resana | own_channel | board:<p> | guided_manual | qr
    # resana | own_channel | api | companion | guided_manual | qr
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    tracking_code: Mapped[str] = mapped_column(String(12))
    external_url: Mapped[str | None] = mapped_column(String(500), default=None)
    connection_id: Mapped[str | None] = mapped_column(String(40), default=None)  # integrations
    external_ref: Mapped[str | None] = mapped_column(String(80), default=None)  # post or job id
    # a board ad posted by the browser companion: {manage_url, applicants_url} on that board
    links: Mapped[dict[str, str]] = jsonb_dict()
    synced_at: Mapped[datetime | None] = mapped_column(default=None)  # applicants last read
    # the status before Fori was uninstalled for the organisation (``suspended``); a reinstall
    # puts it back
    suspended_from: Mapped[str | None] = mapped_column(String(16), default=None)
    views: Mapped[int] = mapped_column(default=0)
    starts: Mapped[int] = mapped_column(default=0)
    applies: Mapped[int] = mapped_column(default=0)
    declared_cost: Mapped[int | None] = mapped_column(BigInteger, default=None)  # Rials
    posted_at: Mapped[datetime | None] = mapped_column(default=None)
    removed_at: Mapped[datetime | None] = mapped_column(default=None)
    error: Mapped[str | None] = mapped_column(String(200), default=None)


class PolicyReview(Base, TenantMixin, TimestampMixin):
    __tablename__ = "policy_reviews"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    requisition_id: Mapped[str] = mapped_column(String(40), index=True)
    condition: Mapped[str] = mapped_column(String(200))
    legal_basis: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    requested_by: Mapped[str] = mapped_column(String(64))
    reviewer_id: Mapped[str | None] = mapped_column(String(64), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)
    note: Mapped[str | None] = mapped_column(Text, default=None)


class AbuseReport(Base, TenantMixin, TimestampMixin):
    __tablename__ = "abuse_reports"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    opening_id: Mapped[str] = mapped_column(String(40), index=True)
    reporter_phone_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    reason: Mapped[str] = mapped_column(
        String(20)
    )  # asks_money | fake_brand | discrimination | other
    details: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="open")
    action: Mapped[str | None] = mapped_column(String(40), default=None)
    resolved_by: Mapped[str | None] = mapped_column(String(64), default=None)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


Index("ix_openings_status", Opening.tenant_id, Opening.status)
