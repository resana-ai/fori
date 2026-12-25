"""Kadr referrals require an active applicant opt-in and contact data."""

from datetime import timedelta

from fori_api import clock
from fori_api.models import Applicant
from fori_api.services.kadr import consented


def test_consent_is_current_on_the_last_day_only() -> None:
    person = Applicant(pool_opt_in=True, phone_enc="encrypted", pool_until=clock.now().date())
    assert consented(person)
    person.pool_until = clock.now().date() - timedelta(days=1)
    assert not consented(person)


def test_withdrawn_erased_or_unreachable_applicants_cannot_transfer() -> None:
    person = Applicant(pool_opt_in=False, phone_enc="encrypted")
    assert not consented(person)
    person.pool_opt_in = True
    assert consented(person)
    person.phone_enc = ""
    assert not consented(person)
    person.phone_enc = "encrypted"
    person.anonymized_at = clock.now()
    assert not consented(person)
