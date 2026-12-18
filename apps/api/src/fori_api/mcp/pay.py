"""Pay in Fori's tools: the assistant is offered whole toman; Fori keeps Rials."""

from typing import Annotated, Any, Self

from pydantic import Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from fori_api.domain import money
from fori_api.domain.legal import PayPeriod
from fori_api.domain.pay import Pay
from fori_api.errors import Problem
from fori_api.schemas.common import MAX_RIALS
from fori_api.schemas.hiring import In, PayIn
from fori_api.settings import get_settings


class PayToman(In):
    """Pay in whole toman. The answer repeats it in words; tell the person those words."""

    min_toman: Annotated[
        money.Toman | None,
        Field(description="Needed. Whole toman for one period: 25 million toman is 25000000."),
    ] = None
    max_toman: Annotated[
        money.Toman | None,
        Field(description="Whole toman: 35 million toman is 35000000. Leave out for one amount."),
    ] = None
    period: PayPeriod
    insurance: bool
    basis: Annotated[
        str | None,
        Field(max_length=200, description="Declared basis when below the legal minimum"),
    ] = None
    # Rials: callers from before the toman fields; not offered to an assistant
    min: SkipJsonSchema[Annotated[int | None, Field(ge=0, le=MAX_RIALS)]] = None
    max: SkipJsonSchema[Annotated[int | None, Field(ge=0, le=MAX_RIALS)]] = None

    @model_validator(mode="after")
    def _amount(self) -> Self:
        if self.min_toman is None and self.min is None:
            raise ValueError("min_toman is needed: whole toman, 25 million toman is 25000000")
        if (self.min_toman is not None or self.max_toman is not None) and (
            self.min is not None or self.max is not None
        ):
            raise ValueError("Use min_toman and max_toman together without the legacy rial fields")
        return self

    def rials(self) -> PayIn:
        """What Fori stores; an implausible amount is refused with what to send."""
        toman = self.min_toman is not None
        low = self.min_toman if toman else (self.min or 0) // money.RIALS
        high = self.max_toman if toman else self.max and self.max // money.RIALS
        try:
            money.ensure_range(low, high, self.period, get_settings().pay_limits_toman)
        except money.ImplausiblePayError as exc:
            raise Problem(422, "validation-error", "Invalid input", str(exc)) from exc
        return PayIn(
            min=(self.min_toman or 0) * money.RIALS if toman else self.min or 0,
            max=(self.max_toman * money.RIALS if self.max_toman is not None else None)
            if toman
            else self.max,
            period=self.period,
            insurance=self.insurance,
            basis=self.basis,
        )


def _amount_note(what: str, example: str) -> Any:
    return Field(description=f"{what}, in whole toman: {example}. The answer repeats it in words.")


# tool -> its one amount: the page's Rial field, the kind of limit, and what the assistant is told
AMOUNTS: dict[str, tuple[str, str, Any]] = {
    "create_slot": (
        "trial_pay",
        "trial",
        _amount_note("Pay for the whole trial shift", "800 thousand toman is 800000"),
    ),
    "update_publication": (
        "declared_cost",
        "ad",
        _amount_note("What the ad cost", "2 million toman is 2000000; 0 when it was free"),
    ),
}


def offered(tool: str) -> dict[str, tuple[Any, None]]:
    """The toman field an assistant sees, and the Rial field kept for callers from before it."""
    if tool not in AMOUNTS:
        return {}
    name, _, note = AMOUNTS[tool]
    hidden: Any = SkipJsonSchema
    return {
        f"{name}_toman": (Annotated[money.Toman | None, note], None),
        name: (hidden[Annotated[int | None, Field(ge=0, le=MAX_RIALS)]], None),
    }


def _one(row: dict[str, Any], name: str, kind: str) -> dict[str, str] | None:
    """Rials under ``name``, whichever of the two fields was sent; the amount in words."""
    sent = row.pop(f"{name}_toman", None)
    if sent is None and row.get(name) is None:
        return None
    if sent is not None and row.get(name) is not None:
        raise Problem(422, "validation-error", "Invalid input", f"Send only {name}_toman")
    try:
        toman = money.whole(sent) if sent is not None else int(row[name]) // money.RIALS
        toman = int(toman)
        if toman:
            money.ensure_plausible(toman, kind, get_settings().pay_limits_toman)
    except money.ImplausiblePayError as exc:
        raise Problem(422, "validation-error", "Invalid input", str(exc)) from exc
    except (TypeError, ValueError) as exc:
        raise Problem(
            422, "validation-error", "Invalid input", f"{name}_toman is a whole number of toman"
        ) from exc
    if sent is not None:
        row[name] = toman * money.RIALS
    return money.in_words(toman, toman, kind)


def _hours(values: dict[str, Any]) -> dict[str, str] | None:
    """The trial shifts inside a branch's weekly interview hours."""
    sent = values.get("values")
    if not isinstance(sent, dict):
        return None
    rows = sent.get("items")
    if not isinstance(rows, list):
        return None
    changed = [dict(r) if isinstance(r, dict) else r for r in rows]
    said = [w for r in changed if isinstance(r, dict) and (w := _one(r, "trial_pay", "trial"))]
    values["values"] = {**sent, "items": changed}
    if not said:
        return None
    return {k: "، ".join(dict.fromkeys(w[k] for w in said)) for k in ("fa", "en")}


def in_words(pay: PayIn | Pay) -> dict[str, str]:
    high = pay.min if pay.max is None else pay.max
    said = money.in_words(pay.min // money.RIALS, high // money.RIALS, pay.period)
    return {
        "fa": f"{said['fa']}، {'با بیمه' if pay.insurance else 'بدون بیمه'}",
        "en": f"{said['en']}, {'with' if pay.insurance else 'without'} insurance",
    }


def to_rials(tool: str, values: dict[str, Any]) -> dict[str, str] | None:
    """Put Rials in ``values`` in place; the amount in words when there was one."""
    if tool == "set_branch_hours":
        return _hours(values)
    if tool in AMOUNTS:
        name, kind, _ = AMOUNTS[tool]
        return _one(values, name, kind)
    inner = values.get("values")
    if isinstance(inner, dict) and isinstance(inner.get("pay"), dict):  # a tool with a choice
        stored = PayToman.model_validate(inner["pay"]).rials()
        values["values"] = {**inner, "pay": stored.model_dump(mode="json")}
        return in_words(stored)
    pay = values.get("pay")
    if not isinstance(pay, PayToman):
        return None
    stored = pay.rials()
    values["pay"] = stored.model_dump(mode="json")
    return in_words(stored)
