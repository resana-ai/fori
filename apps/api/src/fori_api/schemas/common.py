from datetime import date
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field
from pydantic_core import PydanticCustomError

from fori_api.domain.calendar import FIRST_YEAR, LAST_YEAR, plausible
from fori_common.money import Money

__all__ = [
    "MAX_RIALS",
    "LinkHost",
    "Me",
    "Money",
    "OrgOut",
    "PlausibleDate",
    "PlausibleDatetime",
    "kept",
]

# Ten trillion Toman: far above any pay or ad cost, and sums of them still fit in a bigint.
MAX_RIALS = 10**14


def _in_range[D: date](value: D) -> D:
    if not plausible(value):
        raise PydanticCustomError(
            "date_out_of_range",
            "The year must be between {first} and {last}",
            {"first": FIRST_YEAR, "last": LAST_YEAR},
        )
    return value


# Every date or time a request carries: an absurd year is a 422 like any other invalid input. A time
# needs its offset, since it is compared with the API's own aware times.
PlausibleDate = Annotated[date, AfterValidator(_in_range)]
PlausibleDatetime = Annotated[AwareDatetime, AfterValidator(_in_range)]


def _link(value: str) -> str:
    if value.startswith(("http://", "https://")):
        try:
            host = urlsplit(value).hostname
        except ValueError:  # an unbalanced "[" or a character that normalises to "/" in the host
            host = None
        if not host:
            raise PydanticCustomError("url_parsing", "Input should be a URL with a valid host")
    return value


# For a web address a person types (a map link, an ad's address, a webhook), after its Field in
# ``Annotated[str, Field(...), LinkHost]``: kept as typed, but its host must parse, or a page or
# client trips over it later. Other schemes (geo:) are left to the field's pattern.
LinkHost = AfterValidator(_link)


def kept[T](value: T | None) -> T:
    """A PATCH field that must keep a value, as ``_kept = field_validator(...)(kept)``: left out it
    stays as it is, null is a 422. Fields that may be empty are cleared with null."""
    if value is None:
        raise PydanticCustomError("not_null", "Cannot be emptied; leave the field out to keep it")
    return value


class OrgOut(BaseModel):
    id: str
    name: str
    role: str | None = None


class Me(BaseModel):
    """Who is calling, in which organisation, and what they may do here."""

    id: str
    name: str
    org_id: str | None
    orgs: list[OrgOut]
    relations: list[str]
    scopes: list[str]
    is_agent: bool
    mcp_enabled: bool | None = Field(
        None,
        description="MCP access for this organisation when include_mcp is requested.",
    )
    installed: bool = Field(
        True,
        description="Whether Fori is installed for this organisation in Resana; while it is not, "
        "Core refuses Fori for it, its channels and queued texts are paused, and an owner or "
        "admin installs it again in Resana",
    )
