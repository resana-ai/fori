"""Fori schema: branches, requisitions, openings and publications, applicants and applications,
slots, bookings and the waitlist, decisions, documents and offers, inbox, tasks and reports.

Every tenant table gets ENABLE/FORCE ROW LEVEL SECURITY on ``tenant_id`` (handbook §6.6). System
tables without a tenant: OTP challenges and verifications (the person has no organisation yet),
official holiday calendars and ops reference configuration, and rate-limit counters.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-22
"""


from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from fori_api.migrations.rls import disable_rls, enable_rls

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


TENANT_TABLES = (
    "abuse_reports",
    "allocation_changes",
    "applicants",
    "applications",
    "apply_sessions",
    "bookings",
    "branch_closures",
    "branch_imports",
    "branches",
    "candidate_tokens",
    "capacity_templates",
    "decisions",
    "document_requests",
    "eligibility_results",
    "export_jobs",
    "funnel_events",
    "inbox_messages",
    "inbox_threads",
    "notes",
    "offer_batches",
    "offer_templates",
    "offers",
    "offline_ops",
    "openings",
    "policy_reviews",
    "publications",
    "referral_invites",
    "regions",
    "requisitions",
    "review_requests",
    "role_templates",
    "rule_sets",
    "saved_views",
    "scheduled_messages",
    "self_ids",
    "settings",
    "shift_templates",
    "slots",
    "staff_assignments",
    "tasks",
    "usage_records",
    "user_preferences",
    "waitlist_entries",
)


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence("waitlist_position_seq")))
    op.create_table('abuse_reports',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('opening_id', sa.String(length=40), nullable=False),
    sa.Column('reporter_phone_hash', sa.String(length=64), nullable=True),
    sa.Column('reason', sa.String(length=20), nullable=False),
    sa.Column('details', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('action', sa.String(length=40), nullable=True),
    sa.Column('resolved_by', sa.String(length=64), nullable=True),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_abuse_reports_opening_id'), 'abuse_reports', ['opening_id'], unique=False)
    op.create_index(op.f('ix_abuse_reports_tenant_id'), 'abuse_reports', ['tenant_id'], unique=False)
    op.create_table('allocation_changes',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('from_headcount', sa.Integer(), nullable=False),
    sa.Column('to_headcount', sa.Integer(), nullable=False),
    sa.Column('changed_by', sa.String(length=64), nullable=False),
    sa.Column('reason', sa.String(length=200), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_allocation_changes_requisition_id'), 'allocation_changes', ['requisition_id'], unique=False)
    op.create_index(op.f('ix_allocation_changes_tenant_id'), 'allocation_changes', ['tenant_id'], unique=False)
    op.create_table('applicants',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('phone_hash', sa.String(length=64), nullable=False),
    sa.Column('phone_lookup', sa.String(length=64), nullable=False),
    sa.Column('phone_enc', sa.Text(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('resana_user_id', sa.String(length=64), nullable=True),
    sa.Column('channel_refs', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('stopped_channels', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('legal_age_band', sa.String(length=16), nullable=False),
    sa.Column('pool_opt_in', sa.Boolean(), nullable=False),
    sa.Column('pool_until', sa.Date(), nullable=True),
    sa.Column('retention_until', sa.Date(), nullable=True),
    sa.Column('anonymized_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'phone_hash', name='uq_applicants_phone')
    )
    op.create_index(op.f('ix_applicants_phone_lookup'), 'applicants', ['phone_lookup'], unique=False)
    op.create_index(op.f('ix_applicants_tenant_id'), 'applicants', ['tenant_id'], unique=False)
    op.create_table('apply_sessions',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('opening_id', sa.String(length=40), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=False),
    sa.Column('tracking_code', sa.String(length=12), nullable=True),
    sa.Column('phone_hash', sa.String(length=64), nullable=True),
    sa.Column('step', sa.String(length=30), nullable=False),
    sa.Column('answers_partial', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('channel', sa.String(length=10), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_apply_sessions_tenant_id'), 'apply_sessions', ['tenant_id'], unique=False)
    op.create_table('branch_imports',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('filename', sa.String(length=200), nullable=False),
    sa.Column('rows', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('committed_count', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_branch_imports_tenant_id'), 'branch_imports', ['tenant_id'], unique=False)
    op.create_table('export_jobs',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('filters', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('format', sa.String(length=5), nullable=False),
    sa.Column('contains_pii', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('file_id', sa.String(length=40), nullable=True),
    sa.Column('row_count', sa.Integer(), nullable=False),
    sa.Column('requested_by', sa.String(length=64), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('error', sa.String(length=200), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_export_jobs_tenant_id'), 'export_jobs', ['tenant_id'], unique=False)
    op.create_table('funnel_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=True),
    sa.Column('opening_id', sa.String(length=40), nullable=True),
    sa.Column('branch_id', sa.String(length=40), nullable=True),
    sa.Column('publication_id', sa.String(length=40), nullable=True),
    sa.Column('channel', sa.String(length=16), nullable=True),
    sa.Column('step', sa.String(length=30), nullable=True),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_funnel_events_at', 'funnel_events', ['tenant_id', 'kind', 'at'], unique=False)
    op.create_index(op.f('ix_funnel_events_tenant_id'), 'funnel_events', ['tenant_id'], unique=False)
    op.create_table('holiday_calendars',
    sa.Column('jalali_year', sa.Integer(), nullable=False),
    sa.Column('version', sa.String(length=20), nullable=False),
    sa.Column('days', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('approved_by', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('jalali_year')
    )
    op.create_table('offer_batches',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('offer_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('channels', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('created_by_type', sa.String(length=8), nullable=False),
    sa.Column('created_by_id', sa.String(length=64), nullable=False),
    sa.Column('agent', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('sent_by', sa.String(length=64), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('step_up_ref', sa.String(length=80), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_offer_batches_tenant_id'), 'offer_batches', ['tenant_id'], unique=False)
    op.create_table('offer_templates',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('contract_type', sa.String(length=16), nullable=False),
    sa.Column('response_hours', sa.Integer(), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_offer_templates_tenant_id'), 'offer_templates', ['tenant_id'], unique=False)
    op.create_table('offline_ops',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('idempotency_key', sa.String(length=80), nullable=False),
    sa.Column('device_id', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.String(length=64), nullable=False),
    sa.Column('op', sa.String(length=12), nullable=False),
    sa.Column('client_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('result', sa.String(length=10), nullable=False),
    sa.Column('detail', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'idempotency_key', name='uq_offline_ops_key')
    )
    op.create_index(op.f('ix_offline_ops_tenant_id'), 'offline_ops', ['tenant_id'], unique=False)
    op.create_table('otp_challenges',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('phone_lookup', sa.String(length=64), nullable=False),
    sa.Column('phone_enc', sa.Text(), nullable=False),
    sa.Column('purpose', sa.String(length=16), nullable=False),
    sa.Column('ip_hash', sa.String(length=64), nullable=False),
    sa.Column('prefix', sa.String(length=8), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_otp_challenges_created_at'), 'otp_challenges', ['created_at'], unique=False)
    op.create_index(op.f('ix_otp_challenges_ip_hash'), 'otp_challenges', ['ip_hash'], unique=False)
    op.create_index(op.f('ix_otp_challenges_phone_lookup'), 'otp_challenges', ['phone_lookup'], unique=False)
    op.create_index(op.f('ix_otp_challenges_prefix'), 'otp_challenges', ['prefix'], unique=False)
    op.create_table('otp_verifications',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('phone_lookup', sa.String(length=64), nullable=False),
    sa.Column('phone_enc', sa.Text(), nullable=False),
    sa.Column('channel', sa.String(length=10), nullable=False),
    sa.Column('chat_id', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_otp_verifications_phone_lookup'), 'otp_verifications', ['phone_lookup'], unique=False)
    op.create_table('policy_reviews',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=False),
    sa.Column('condition', sa.String(length=200), nullable=False),
    sa.Column('legal_basis', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('requested_by', sa.String(length=64), nullable=False),
    sa.Column('reviewer_id', sa.String(length=64), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_policy_reviews_requisition_id'), 'policy_reviews', ['requisition_id'], unique=False)
    op.create_index(op.f('ix_policy_reviews_tenant_id'), 'policy_reviews', ['tenant_id'], unique=False)
    op.create_table('rate_counters',
    sa.Column('key', sa.String(length=160), nullable=False),
    sa.Column('window_start', sa.DateTime(timezone=True), nullable=False),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.PrimaryKeyConstraint('key', 'window_start')
    )
    op.create_table('reference_configs',
    sa.Column('key', sa.String(length=40), nullable=False),
    sa.Column('version', sa.String(length=40), nullable=False),
    sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('approved_by', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )
    op.create_table('referral_invites',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=True),
    sa.Column('referral_ref', sa.String(length=64), nullable=False),
    sa.Column('phone_hash', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=True),
    sa.Column('tracking_code', sa.String(length=12), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('referral_ref', name='uq_referral_ref')
    )
    op.create_index(op.f('ix_referral_invites_tenant_id'), 'referral_invites', ['tenant_id'], unique=False)
    op.create_table('regions',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_regions_tenant_id'), 'regions', ['tenant_id'], unique=False)
    op.create_table('requisitions',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('role_template', sa.String(length=40), nullable=True),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('employment_type', sa.String(length=16), nullable=False),
    sa.Column('pay', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('shifts', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('required_documents', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('deadline', sa.Date(), nullable=True),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('rule_set_version', sa.Integer(), nullable=False),
    sa.Column('channels', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('lint_findings', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('created_via', sa.String(length=16), nullable=False),
    sa.Column('opened_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('close_reason', sa.String(length=16), nullable=True),
    sa.Column('copied_from', sa.String(length=40), nullable=True),
    sa.Column('pay_confirmed', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_requisitions_status'), 'requisitions', ['status'], unique=False)
    op.create_index(op.f('ix_requisitions_tenant_id'), 'requisitions', ['tenant_id'], unique=False)
    op.create_table('role_templates',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('default_shifts', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('default_documents', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('default_rules', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('lint_version', sa.String(length=20), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_role_templates_tenant_id'), 'role_templates', ['tenant_id'], unique=False)
    op.create_table('saved_views',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('owner_id', sa.String(length=64), nullable=False),
    sa.Column('scope', sa.String(length=8), nullable=False),
    sa.Column('resource', sa.String(length=16), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('filters', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('columns', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_saved_views_owner_id'), 'saved_views', ['owner_id'], unique=False)
    op.create_index(op.f('ix_saved_views_tenant_id'), 'saved_views', ['tenant_id'], unique=False)
    op.create_table('settings',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('scope_id', sa.String(length=40), nullable=False),
    sa.Column('key', sa.String(length=60), nullable=False),
    sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('updated_by', sa.String(length=64), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'scope_id', 'key', name='uq_settings_key')
    )
    op.create_index(op.f('ix_settings_tenant_id'), 'settings', ['tenant_id'], unique=False)
    op.create_table('staff_assignments',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('user_id', sa.String(length=64), nullable=False),
    sa.Column('scope_kind', sa.String(length=10), nullable=False),
    sa.Column('scope_id', sa.String(length=40), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'user_id', 'scope_kind', 'scope_id', 'role', name='uq_staff')
    )
    op.create_index(op.f('ix_staff_assignments_tenant_id'), 'staff_assignments', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_staff_assignments_user_id'), 'staff_assignments', ['user_id'], unique=False)
    op.create_table('tasks',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=True),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('ref', sa.String(length=80), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('assignee_id', sa.String(length=64), nullable=True),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('snoozed_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_by', sa.String(length=64), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_tasks_assignee', 'tasks', ['assignee_id', 'status', 'due_at'], unique=False)
    op.create_index(op.f('ix_tasks_branch_id'), 'tasks', ['branch_id'], unique=False)
    op.create_index(op.f('ix_tasks_tenant_id'), 'tasks', ['tenant_id'], unique=False)
    op.create_table('usage_records',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('metric', sa.String(length=20), nullable=False),
    sa.Column('period', sa.String(length=7), nullable=False),
    sa.Column('subject', sa.String(length=40), nullable=False),
    sa.Column('quantity', sa.Integer(), nullable=False),
    sa.Column('reported', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'metric', 'period', 'subject', name='uq_usage_records')
    )
    op.create_index(op.f('ix_usage_records_tenant_id'), 'usage_records', ['tenant_id'], unique=False)
    op.create_table('user_preferences',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('user_id', sa.String(length=64), nullable=False),
    sa.Column('default_branch_id', sa.String(length=40), nullable=True),
    sa.Column('notifications', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'user_id', name='uq_user_preferences')
    )
    op.create_index(op.f('ix_user_preferences_tenant_id'), 'user_preferences', ['tenant_id'], unique=False)
    op.create_table('applications',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('applicant_id', sa.String(length=40), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=False),
    sa.Column('branch_prefs', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('shift_availability', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('answers', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('source_channel', sa.String(length=16), nullable=False),
    sa.Column('publication_id', sa.String(length=40), nullable=True),
    sa.Column('tracking_code', sa.String(length=12), nullable=True),
    sa.Column('referral_ref', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('applied_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('apply_duration_s', sa.Integer(), nullable=True),
    sa.Column('notice_version', sa.String(length=40), nullable=False),
    sa.Column('consent_ref', sa.String(length=64), nullable=True),
    sa.Column('resana_application_id', sa.String(length=64), nullable=True),
    sa.Column('grant_id', sa.String(length=64), nullable=True),
    sa.Column('verdicts', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('rule_set_version', sa.Integer(), nullable=False),
    sa.Column('order_key', sa.String(length=200), nullable=False),
    sa.Column('answers_fixed', sa.Boolean(), nullable=False),
    sa.Column('reschedules_used', sa.Integer(), nullable=False),
    sa.Column('rebook_allowed', sa.Boolean(), nullable=False),
    sa.Column('invites_to_book', sa.Integer(), nullable=False),
    sa.Column('interviewed_once', sa.Boolean(), nullable=False),
    sa.Column('pending_outcome', sa.String(length=16), nullable=True),
    sa.Column('outcome_due_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('needs_human_check', sa.Boolean(), nullable=False),
    sa.Column('transfer_offer', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('withdrawn_reason', sa.String(length=40), nullable=True),
    sa.Column('labels', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('status_changed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['applicant_id'], ['applicants.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['requisition_id'], ['requisitions.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_applications_publication_id'), 'applications', ['publication_id'], unique=False)
    op.create_index('ix_applications_queue', 'applications', ['requisition_id', 'status', 'applied_at'], unique=False)
    op.create_index(op.f('ix_applications_requisition_id'), 'applications', ['requisition_id'], unique=False)
    op.create_index(op.f('ix_applications_tenant_id'), 'applications', ['tenant_id'], unique=False)
    op.create_index('uq_applications_active', 'applications', ['applicant_id', 'requisition_id'], unique=True, postgresql_where=sa.text("status NOT IN ('hired', 'rejected', 'withdrawn')"))
    op.create_table('branches',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('code', sa.String(length=16), nullable=False),
    sa.Column('public_code', sa.String(length=24), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('region_id', sa.String(length=40), nullable=True),
    sa.Column('city', sa.String(length=80), nullable=True),
    sa.Column('district', sa.String(length=80), nullable=True),
    sa.Column('address_text', sa.Text(), nullable=False),
    sa.Column('geo', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('map_url', sa.String(length=500), nullable=True),
    sa.Column('phone', sa.String(length=32), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('code_locked', sa.Boolean(), nullable=False),
    sa.Column('interviews_on_holidays', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['region_id'], ['regions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('public_code', name='uq_branches_public_code'),
    sa.UniqueConstraint('tenant_id', 'code', name='uq_branches_code')
    )
    op.create_index('ix_branches_region', 'branches', ['tenant_id', 'region_id'], unique=False)
    op.create_index(op.f('ix_branches_tenant_id'), 'branches', ['tenant_id'], unique=False)
    op.create_table('rule_sets',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('rules', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('ordering', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('lint_findings', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('lint_version', sa.String(length=20), nullable=False),
    sa.Column('approved_by', sa.String(length=64), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['requisition_id'], ['requisitions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('requisition_id', 'version', name='uq_rule_sets_version')
    )
    op.create_index(op.f('ix_rule_sets_tenant_id'), 'rule_sets', ['tenant_id'], unique=False)
    op.create_table('branch_closures',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=True),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('start', sa.Time(), nullable=True),
    sa.Column('end', sa.Time(), nullable=True),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_branch_closures_branch_id'), 'branch_closures', ['branch_id'], unique=False)
    op.create_index(op.f('ix_branch_closures_tenant_id'), 'branch_closures', ['tenant_id'], unique=False)
    op.create_table('candidate_tokens',
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('purpose', sa.String(length=12), nullable=False),
    sa.Column('ref_id', sa.String(length=40), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('token_hash')
    )
    op.create_index(op.f('ix_candidate_tokens_application_id'), 'candidate_tokens', ['application_id'], unique=False)
    op.create_index(op.f('ix_candidate_tokens_tenant_id'), 'candidate_tokens', ['tenant_id'], unique=False)
    op.create_table('capacity_templates',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('weekdays', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('start', sa.Time(), nullable=False),
    sa.Column('duration_min', sa.Integer(), nullable=False),
    sa.Column('capacity', sa.Integer(), nullable=False),
    sa.Column('host_user_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('overbook_cap', sa.Float(), nullable=True),
    sa.Column('trial_pay', sa.BigInteger(), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_capacity_templates_branch_id'), 'capacity_templates', ['branch_id'], unique=False)
    op.create_index(op.f('ix_capacity_templates_tenant_id'), 'capacity_templates', ['tenant_id'], unique=False)
    op.create_table('decisions',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('booking_id', sa.String(length=40), nullable=True),
    sa.Column('type', sa.String(length=8), nullable=False),
    sa.Column('reason_code', sa.String(length=24), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('decided_by', sa.String(length=64), nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('previous_status', sa.String(length=16), nullable=False),
    sa.Column('synced_from_offline', sa.Boolean(), nullable=False),
    sa.Column('undone_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('messaged', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_decisions_application_id'), 'decisions', ['application_id'], unique=False)
    op.create_index(op.f('ix_decisions_tenant_id'), 'decisions', ['tenant_id'], unique=False)
    op.create_table('document_requests',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('items', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('requested_by', sa.String(length=64), nullable=False),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('last_reminded_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('reminders_sent', sa.Integer(), nullable=False),
    sa.Column('retention_until', sa.Date(), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_document_requests_application_id'), 'document_requests', ['application_id'], unique=False)
    op.create_index(op.f('ix_document_requests_branch_id'), 'document_requests', ['branch_id'], unique=False)
    op.create_index(op.f('ix_document_requests_tenant_id'), 'document_requests', ['tenant_id'], unique=False)
    op.create_table('eligibility_results',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('rule_set_version', sa.Integer(), nullable=False),
    sa.Column('verdicts', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('order_key', sa.String(length=200), nullable=False),
    sa.Column('evaluated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('trigger', sa.String(length=20), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_eligibility_results_application_id'), 'eligibility_results', ['application_id'], unique=False)
    op.create_index(op.f('ix_eligibility_results_tenant_id'), 'eligibility_results', ['tenant_id'], unique=False)
    op.create_table('inbox_threads',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=10), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('assignee_id', sa.String(length=64), nullable=True),
    sa.Column('core_conversation_id', sa.String(length=64), nullable=True),
    sa.Column('sla_due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_inbox_threads_branch_id'), 'inbox_threads', ['branch_id'], unique=False)
    op.create_index(op.f('ix_inbox_threads_tenant_id'), 'inbox_threads', ['tenant_id'], unique=False)
    op.create_table('notes',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('voice_file_id', sa.String(length=40), nullable=True),
    sa.Column('transcript_status', sa.String(length=10), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_notes_application_id'), 'notes', ['application_id'], unique=False)
    op.create_index(op.f('ix_notes_tenant_id'), 'notes', ['tenant_id'], unique=False)
    op.create_table('offers',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('opening_id', sa.String(length=40), nullable=False),
    sa.Column('template_id', sa.String(length=40), nullable=True),
    sa.Column('role_title', sa.String(length=120), nullable=False),
    sa.Column('shift', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('pay_enc', sa.Text(), nullable=False),
    sa.Column('contract_type', sa.String(length=16), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('response_hours', sa.Integer(), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('sent_by', sa.String(length=64), nullable=True),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('channels', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('responded_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('decline_reason', sa.String(length=200), nullable=True),
    sa.Column('start_status', sa.String(length=10), nullable=False),
    sa.Column('start_confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('extended', sa.Boolean(), nullable=False),
    sa.Column('reminded', sa.Boolean(), nullable=False),
    sa.Column('batch_id', sa.String(length=40), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_offers_branch_id'), 'offers', ['branch_id'], unique=False)
    op.create_index('ix_offers_status', 'offers', ['tenant_id', 'status'], unique=False)
    op.create_index(op.f('ix_offers_tenant_id'), 'offers', ['tenant_id'], unique=False)
    op.create_index('uq_offers_live', 'offers', ['application_id'], unique=True, postgresql_where=sa.text("status IN ('draft', 'sent', 'accepted')"))
    op.create_table('openings',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('requisition_id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('headcount', sa.Integer(), nullable=False),
    sa.Column('filled_count', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('suspended', sa.Boolean(), nullable=False),
    sa.Column('resana_job_id', sa.String(length=40), nullable=True),
    sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('close_reason', sa.String(length=16), nullable=True),
    sa.Column('poster_stale', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ),
    sa.ForeignKeyConstraint(['requisition_id'], ['requisitions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('requisition_id', 'branch_id', name='uq_openings_branch'),
    sa.UniqueConstraint('slug', name='uq_openings_slug')
    )
    op.create_index(op.f('ix_openings_branch_id'), 'openings', ['branch_id'], unique=False)
    op.create_index(op.f('ix_openings_requisition_id'), 'openings', ['requisition_id'], unique=False)
    op.create_index('ix_openings_status', 'openings', ['tenant_id', 'status'], unique=False)
    op.create_index(op.f('ix_openings_tenant_id'), 'openings', ['tenant_id'], unique=False)
    op.create_table('review_requests',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('reviewer_id', sa.String(length=64), nullable=True),
    sa.Column('answer', sa.Text(), nullable=True),
    sa.Column('outcome', sa.String(length=16), nullable=True),
    sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_review_requests_application_id'), 'review_requests', ['application_id'], unique=False)
    op.create_index(op.f('ix_review_requests_tenant_id'), 'review_requests', ['tenant_id'], unique=False)
    op.create_table('scheduled_messages',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('ref_id', sa.String(length=40), nullable=True),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('deadline', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('idempotency_key', sa.String(length=120), nullable=False),
    sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('idempotency_key', name='uq_scheduled_messages_key')
    )
    op.create_index('ix_scheduled_messages_due', 'scheduled_messages', ['status', 'due_at'], unique=False)
    op.create_index(op.f('ix_scheduled_messages_tenant_id'), 'scheduled_messages', ['tenant_id'], unique=False)
    op.create_table('self_ids',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('data_enc', sa.Text(), nullable=False),
    sa.Column('consent_ref', sa.String(length=64), nullable=True),
    sa.Column('retention_until', sa.Date(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('application_id', name='uq_self_ids_application')
    )
    op.create_index(op.f('ix_self_ids_tenant_id'), 'self_ids', ['tenant_id'], unique=False)
    op.create_table('shift_templates',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('key', sa.String(length=32), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('weekdays', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('start', sa.Time(), nullable=False),
    sa.Column('end', sa.Time(), nullable=False),
    sa.Column('includes_night_hours', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_shift_templates_branch_id'), 'shift_templates', ['branch_id'], unique=False)
    op.create_index(op.f('ix_shift_templates_tenant_id'), 'shift_templates', ['tenant_id'], unique=False)
    op.create_table('slots',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('duration_min', sa.Integer(), nullable=False),
    sa.Column('capacity', sa.Integer(), nullable=False),
    sa.Column('effective_capacity', sa.Integer(), nullable=False),
    sa.Column('booked_count', sa.Integer(), nullable=False),
    sa.Column('host_user_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('trial_pay', sa.BigInteger(), nullable=True),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('source', sa.String(length=10), nullable=False),
    sa.Column('template_id', sa.String(length=40), nullable=True),
    sa.Column('includes_night', sa.Boolean(), nullable=False),
    sa.Column('cancel_reason', sa.String(length=200), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['branch_id'], ['branches.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'branch_id', 'kind', 'starts_at', name='uq_slots_time')
    )
    op.create_index('ix_slots_branch_time', 'slots', ['branch_id', 'starts_at'], unique=False)
    op.create_index(op.f('ix_slots_tenant_id'), 'slots', ['tenant_id'], unique=False)
    op.create_table('waitlist_entries',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('branch_id', sa.String(length=40), nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('position', sa.BigInteger(), server_default=sa.text("nextval('waitlist_position_seq')"), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('offered_booking_id', sa.String(length=40), nullable=True),
    sa.Column('offer_expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('unanswered_offers', sa.Integer(), nullable=False),
    sa.Column('left_reason', sa.String(length=40), nullable=True),
    sa.Column('declined_slot_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('application_id', 'branch_id', 'kind', name='uq_waitlist_entry')
    )
    op.create_index(op.f('ix_waitlist_entries_tenant_id'), 'waitlist_entries', ['tenant_id'], unique=False)
    op.create_index('ix_waitlist_order', 'waitlist_entries', ['branch_id', 'kind', 'position'], unique=False)
    op.create_table('bookings',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('slot_id', sa.String(length=40), nullable=False),
    sa.Column('application_id', sa.String(length=40), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('hold_expires_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('hold_token_hash', sa.String(length=64), nullable=True),
    sa.Column('confirmation_asked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('confirmation_answer', sa.String(length=12), nullable=True),
    sa.Column('checkin_code_hash', sa.String(length=64), nullable=True),
    sa.Column('checked_in_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('checkin_method', sa.String(length=10), nullable=True),
    sa.Column('late', sa.Boolean(), nullable=False),
    sa.Column('rebooked_from', sa.String(length=40), nullable=True),
    sa.Column('cancel_reason', sa.String(length=24), nullable=True),
    sa.Column('call_flag', sa.Boolean(), nullable=False),
    sa.Column('via_waitlist', sa.Boolean(), nullable=False),
    sa.Column('proposed_slot_id', sa.String(length=40), nullable=True),
    sa.Column('booked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('no_show_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['slot_id'], ['slots.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_bookings_slot', 'bookings', ['slot_id', 'status'], unique=False)
    op.create_index(op.f('ix_bookings_tenant_id'), 'bookings', ['tenant_id'], unique=False)
    op.create_index('uq_bookings_active', 'bookings', ['application_id'], unique=True, postgresql_where=sa.text("status IN ('held', 'booked', 'confirmed')"))
    op.create_table('inbox_messages',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('thread_id', sa.String(length=40), nullable=False),
    sa.Column('direction', sa.String(length=3), nullable=False),
    sa.Column('author_id', sa.String(length=64), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('from_voice', sa.Boolean(), nullable=False),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['thread_id'], ['inbox_threads.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_inbox_messages_tenant_id'), 'inbox_messages', ['tenant_id'], unique=False)
    op.create_index(op.f('ix_inbox_messages_thread_id'), 'inbox_messages', ['thread_id'], unique=False)
    op.create_table('publications',
    sa.Column('id', sa.String(length=40), nullable=False),
    sa.Column('opening_id', sa.String(length=40), nullable=False),
    sa.Column('channel', sa.String(length=40), nullable=False),
    sa.Column('mode', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('tracking_code', sa.String(length=12), nullable=False),
    sa.Column('external_url', sa.String(length=500), nullable=True),
    sa.Column('connection_id', sa.String(length=40), nullable=True),
    sa.Column('external_ref', sa.String(length=80), nullable=True),
    sa.Column('views', sa.Integer(), nullable=False),
    sa.Column('starts', sa.Integer(), nullable=False),
    sa.Column('applies', sa.Integer(), nullable=False),
    sa.Column('declared_cost', sa.BigInteger(), nullable=True),
    sa.Column('posted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('error', sa.String(length=200), nullable=True),
    sa.Column('tenant_id', sa.String(length=40), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.ForeignKeyConstraint(['opening_id'], ['openings.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('opening_id', 'channel', name='uq_publications_channel'),
    sa.UniqueConstraint('tracking_code', name='uq_publications_tracking')
    )
    op.create_index(op.f('ix_publications_opening_id'), 'publications', ['opening_id'], unique=False)
    op.create_index(op.f('ix_publications_tenant_id'), 'publications', ['tenant_id'], unique=False)
    for table in TENANT_TABLES:
        enable_rls(table)


def downgrade() -> None:
    for table in TENANT_TABLES:
        disable_rls(table)
    op.drop_index(op.f('ix_publications_tenant_id'), table_name='publications')
    op.drop_index(op.f('ix_publications_opening_id'), table_name='publications')
    op.drop_table('publications')
    op.drop_index(op.f('ix_inbox_messages_thread_id'), table_name='inbox_messages')
    op.drop_index(op.f('ix_inbox_messages_tenant_id'), table_name='inbox_messages')
    op.drop_table('inbox_messages')
    op.drop_index('uq_bookings_active', table_name='bookings', postgresql_where=sa.text("status IN ('held', 'booked', 'confirmed')"))
    op.drop_index(op.f('ix_bookings_tenant_id'), table_name='bookings')
    op.drop_index('ix_bookings_slot', table_name='bookings')
    op.drop_table('bookings')
    op.drop_index('ix_waitlist_order', table_name='waitlist_entries')
    op.drop_index(op.f('ix_waitlist_entries_tenant_id'), table_name='waitlist_entries')
    op.drop_table('waitlist_entries')
    op.drop_index(op.f('ix_slots_tenant_id'), table_name='slots')
    op.drop_index('ix_slots_branch_time', table_name='slots')
    op.drop_table('slots')
    op.drop_index(op.f('ix_shift_templates_tenant_id'), table_name='shift_templates')
    op.drop_index(op.f('ix_shift_templates_branch_id'), table_name='shift_templates')
    op.drop_table('shift_templates')
    op.drop_index(op.f('ix_self_ids_tenant_id'), table_name='self_ids')
    op.drop_table('self_ids')
    op.drop_index(op.f('ix_scheduled_messages_tenant_id'), table_name='scheduled_messages')
    op.drop_index('ix_scheduled_messages_due', table_name='scheduled_messages')
    op.drop_table('scheduled_messages')
    op.drop_index(op.f('ix_review_requests_tenant_id'), table_name='review_requests')
    op.drop_index(op.f('ix_review_requests_application_id'), table_name='review_requests')
    op.drop_table('review_requests')
    op.drop_index(op.f('ix_openings_tenant_id'), table_name='openings')
    op.drop_index('ix_openings_status', table_name='openings')
    op.drop_index(op.f('ix_openings_requisition_id'), table_name='openings')
    op.drop_index(op.f('ix_openings_branch_id'), table_name='openings')
    op.drop_table('openings')
    op.drop_index('uq_offers_live', table_name='offers', postgresql_where=sa.text("status IN ('draft', 'sent', 'accepted')"))
    op.drop_index(op.f('ix_offers_tenant_id'), table_name='offers')
    op.drop_index('ix_offers_status', table_name='offers')
    op.drop_index(op.f('ix_offers_branch_id'), table_name='offers')
    op.drop_table('offers')
    op.drop_index(op.f('ix_notes_tenant_id'), table_name='notes')
    op.drop_index(op.f('ix_notes_application_id'), table_name='notes')
    op.drop_table('notes')
    op.drop_index(op.f('ix_inbox_threads_tenant_id'), table_name='inbox_threads')
    op.drop_index(op.f('ix_inbox_threads_branch_id'), table_name='inbox_threads')
    op.drop_table('inbox_threads')
    op.drop_index(op.f('ix_eligibility_results_tenant_id'), table_name='eligibility_results')
    op.drop_index(op.f('ix_eligibility_results_application_id'), table_name='eligibility_results')
    op.drop_table('eligibility_results')
    op.drop_index(op.f('ix_document_requests_tenant_id'), table_name='document_requests')
    op.drop_index(op.f('ix_document_requests_branch_id'), table_name='document_requests')
    op.drop_index(op.f('ix_document_requests_application_id'), table_name='document_requests')
    op.drop_table('document_requests')
    op.drop_index(op.f('ix_decisions_tenant_id'), table_name='decisions')
    op.drop_index(op.f('ix_decisions_application_id'), table_name='decisions')
    op.drop_table('decisions')
    op.drop_index(op.f('ix_capacity_templates_tenant_id'), table_name='capacity_templates')
    op.drop_index(op.f('ix_capacity_templates_branch_id'), table_name='capacity_templates')
    op.drop_table('capacity_templates')
    op.drop_index(op.f('ix_candidate_tokens_tenant_id'), table_name='candidate_tokens')
    op.drop_index(op.f('ix_candidate_tokens_application_id'), table_name='candidate_tokens')
    op.drop_table('candidate_tokens')
    op.drop_index(op.f('ix_branch_closures_tenant_id'), table_name='branch_closures')
    op.drop_index(op.f('ix_branch_closures_branch_id'), table_name='branch_closures')
    op.drop_table('branch_closures')
    op.drop_index(op.f('ix_rule_sets_tenant_id'), table_name='rule_sets')
    op.drop_table('rule_sets')
    op.drop_index(op.f('ix_branches_tenant_id'), table_name='branches')
    op.drop_index('ix_branches_region', table_name='branches')
    op.drop_table('branches')
    op.drop_index('uq_applications_active', table_name='applications', postgresql_where=sa.text("status NOT IN ('hired', 'rejected', 'withdrawn')"))
    op.drop_index(op.f('ix_applications_tenant_id'), table_name='applications')
    op.drop_index(op.f('ix_applications_requisition_id'), table_name='applications')
    op.drop_index('ix_applications_queue', table_name='applications')
    op.drop_index(op.f('ix_applications_publication_id'), table_name='applications')
    op.drop_table('applications')
    op.drop_index(op.f('ix_user_preferences_tenant_id'), table_name='user_preferences')
    op.drop_table('user_preferences')
    op.drop_index(op.f('ix_usage_records_tenant_id'), table_name='usage_records')
    op.drop_table('usage_records')
    op.drop_index(op.f('ix_tasks_tenant_id'), table_name='tasks')
    op.drop_index(op.f('ix_tasks_branch_id'), table_name='tasks')
    op.drop_index('ix_tasks_assignee', table_name='tasks')
    op.drop_table('tasks')
    op.drop_index(op.f('ix_staff_assignments_user_id'), table_name='staff_assignments')
    op.drop_index(op.f('ix_staff_assignments_tenant_id'), table_name='staff_assignments')
    op.drop_table('staff_assignments')
    op.drop_index(op.f('ix_settings_tenant_id'), table_name='settings')
    op.drop_table('settings')
    op.drop_index(op.f('ix_saved_views_tenant_id'), table_name='saved_views')
    op.drop_index(op.f('ix_saved_views_owner_id'), table_name='saved_views')
    op.drop_table('saved_views')
    op.drop_index(op.f('ix_role_templates_tenant_id'), table_name='role_templates')
    op.drop_table('role_templates')
    op.drop_index(op.f('ix_requisitions_tenant_id'), table_name='requisitions')
    op.drop_index(op.f('ix_requisitions_status'), table_name='requisitions')
    op.drop_table('requisitions')
    op.drop_index(op.f('ix_regions_tenant_id'), table_name='regions')
    op.drop_table('regions')
    op.drop_index(op.f('ix_referral_invites_tenant_id'), table_name='referral_invites')
    op.drop_table('referral_invites')
    op.drop_table('reference_configs')
    op.drop_table('rate_counters')
    op.drop_index(op.f('ix_policy_reviews_tenant_id'), table_name='policy_reviews')
    op.drop_index(op.f('ix_policy_reviews_requisition_id'), table_name='policy_reviews')
    op.drop_table('policy_reviews')
    op.drop_index(op.f('ix_otp_verifications_phone_lookup'), table_name='otp_verifications')
    op.drop_table('otp_verifications')
    op.drop_index(op.f('ix_otp_challenges_prefix'), table_name='otp_challenges')
    op.drop_index(op.f('ix_otp_challenges_phone_lookup'), table_name='otp_challenges')
    op.drop_index(op.f('ix_otp_challenges_ip_hash'), table_name='otp_challenges')
    op.drop_index(op.f('ix_otp_challenges_created_at'), table_name='otp_challenges')
    op.drop_table('otp_challenges')
    op.drop_index(op.f('ix_offline_ops_tenant_id'), table_name='offline_ops')
    op.drop_table('offline_ops')
    op.drop_index(op.f('ix_offer_templates_tenant_id'), table_name='offer_templates')
    op.drop_table('offer_templates')
    op.drop_index(op.f('ix_offer_batches_tenant_id'), table_name='offer_batches')
    op.drop_table('offer_batches')
    op.drop_table('holiday_calendars')
    op.drop_index(op.f('ix_funnel_events_tenant_id'), table_name='funnel_events')
    op.drop_index('ix_funnel_events_at', table_name='funnel_events')
    op.drop_table('funnel_events')
    op.drop_index(op.f('ix_export_jobs_tenant_id'), table_name='export_jobs')
    op.drop_table('export_jobs')
    op.drop_index(op.f('ix_branch_imports_tenant_id'), table_name='branch_imports')
    op.drop_table('branch_imports')
    op.drop_index(op.f('ix_apply_sessions_tenant_id'), table_name='apply_sessions')
    op.drop_table('apply_sessions')
    op.drop_index(op.f('ix_applicants_tenant_id'), table_name='applicants')
    op.drop_index(op.f('ix_applicants_phone_lookup'), table_name='applicants')
    op.drop_table('applicants')
    op.drop_index(op.f('ix_allocation_changes_tenant_id'), table_name='allocation_changes')
    op.drop_index(op.f('ix_allocation_changes_requisition_id'), table_name='allocation_changes')
    op.drop_table('allocation_changes')
    op.drop_index(op.f('ix_abuse_reports_tenant_id'), table_name='abuse_reports')
    op.drop_index(op.f('ix_abuse_reports_opening_id'), table_name='abuse_reports')
    op.drop_table('abuse_reports')
    op.execute(sa.schema.DropSequence(sa.Sequence("waitlist_position_seq")))
