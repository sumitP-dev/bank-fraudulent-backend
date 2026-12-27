from dataclasses import replace
from datetime import timedelta
from math import isnan

from app.features.vector import FEATURES, to_vector
from app.models.enums import AccountType
from tests.test_rules import CLEAN, RISKY


def named(features):
    return dict(zip(FEATURES, to_vector(features), strict=True))


def test_values_of_a_clean_transfer():
    values = named(CLEAN)
    assert values["amount_vs_typical_day"] == 0.1
    assert values["beneficiary_age_hours"] == values["maker_device_age_hours"] == 720
    assert values["otp_missing"] == values["approval_missing"] == values["shared_device"] == 0


def test_risky_values():
    values = named(replace(RISKY, otp_event_id=None, approval_event_id=None, same_user=True))
    assert values["beneficiary_age_hours"] == values["maker_device_age_hours"] == 0
    assert values["otp_missing"] == values["approval_missing"] == 1
    assert values["same_maker_and_checker"] == 1


def test_individuals_need_no_approval():
    person = replace(CLEAN, account_type=AccountType.INDIVIDUAL, approval_event_id=None)
    assert named(person)["approval_missing"] == 0


def test_unknown_is_not_zero_and_old_ages_are_capped():
    values = named(replace(CLEAN, checker_device_age=None, velocity=None))
    assert isnan(values["checker_device_age_hours"]) and isnan(values["new_beneficiaries_10min"])
    older = replace(CLEAN, beneficiary_age=timedelta(days=900))
    assert to_vector(older) == to_vector(CLEAN)


def test_a_typical_amount_of_zero_does_not_fail():
    assert named(replace(CLEAN, typical_daily_amount_paise=0))["amount_vs_typical_day"] == 10_000


def test_the_model_never_sees_the_clock_or_who_it_is():
    assert not [n for n in FEATURES if n.endswith("_id") or "time" in n or "remark" in n]
