"""Typed payloads of the Core Platform API (/platform/v1) that this product uses."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class OrgRef(BaseModel):
    id: str
    name: str
    role: str | None = None


class PlatformUser(BaseModel):
    id: str
    name: str
    email: str | None = None  # contact fields only when Core lets Fori see them
    email_verified: bool | None = None
    phone: str | None = None
    phone_verified: bool | None = None
    locale: Literal["fa", "en"] = "fa"
    orgs: list[OrgRef] = Field(default_factory=list)


class OrgMember(BaseModel):
    user_id: str
    name: str
    role: str
    department: str | None = None


class OtpChallenge(BaseModel):
    id: str
    expires_at: datetime
    destination_masked: str


class Upload(BaseModel):
    file_id: str
    upload_url: str
    expires_at: datetime


class Recipient(BaseModel):
    """A Resana user, or a contact without an account (candidate, referee); Core never stores it."""

    user_id: str | None = None
    phone: str | None = None
    email: str | None = None
    locale: Literal["fa", "en"] = "fa"


type Channel = Literal["in_app", "push", "email", "sms", "telegram", "bale"]


def _in_app() -> list[Channel]:
    return ["in_app"]


class Notification(BaseModel):
    recipient: Recipient
    template: str  # e.g. "fori.thing_created"
    data: dict[str, Any] = Field(default_factory=dict)
    channels: list[Channel] = Field(default_factory=_in_app)
    org_id: str | None = None
    respect_quiet_hours: bool = True
    idempotency_key: str | None = None


class Entitlements(BaseModel):
    plan: str
    limits: dict[str, int] = Field(default_factory=dict)  # -1 = unlimited
    features: list[str] = Field(default_factory=list)  # the plan's flag limits that are on
    usage: dict[str, int] = Field(default_factory=dict)  # metered this period, by unit

    @field_validator("limits", mode="before")
    @classmethod
    def _unlimited(cls, value: Any) -> Any:
        """Resana Core sends ``null`` for an unlimited allowance; this product uses -1."""
        if isinstance(value, dict):
            return {key: -1 if limit is None else limit for key, limit in value.items()}
        return value

    def limit(self, key: str) -> int:
        return self.limits.get(key, 0)

    def has(self, feature: str) -> bool:
        return feature in self.features


