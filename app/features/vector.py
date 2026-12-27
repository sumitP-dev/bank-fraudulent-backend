"""The numbers the ML model sees. Training and live scoring both use this one function.

The hour of the day is left out on purpose: the training data has no genuine night payments, so a
model would learn "night means fraud" from a gap in the data. IDs and remarks are left out too.
"""

from datetime import timedelta

from app.features.transfer import TransferFeatures

# Beyond this, older makes no difference.
MAX_AGE = timedelta(days=30)

FEATURES = (
    "corporate_account",
    "amount_vs_typical_day",
    "amount_24h_vs_typical_day",
    "transfers_24h",
    "beneficiaries_24h",
    "transfers_to_recent_beneficiaries_24h",
    "transfers_to_recent_beneficiaries_10min",
    "new_beneficiaries_10min",
    "beneficiary_age_hours",
    "maker_device_age_hours",
    "checker_device_age_hours",
    "otp_missing",
    "approval_missing",
    "same_maker_and_checker",
    "shared_device",
    "failed_logins_or_otps_30min",
)


def to_vector(f: TransferFeatures) -> list[float]:
    """Values in the order of FEATURES. NaN means unknown, which XGBoost accepts."""
    typical = max(f.typical_daily_amount_paise, 1)
    nan = float("nan")
    values = {
        "corporate_account": f.is_corporate,
        "amount_vs_typical_day": f.amount_paise / typical,
        "amount_24h_vs_typical_day": f.history.amount_paise / typical,
        "transfers_24h": f.history.transfers,
        "beneficiaries_24h": f.history.beneficiaries,
        "transfers_to_recent_beneficiaries_24h": f.history.transfers_to_recent,
        "transfers_to_recent_beneficiaries_10min": f.velocity.transfers if f.velocity else nan,
        "new_beneficiaries_10min": f.velocity.new_beneficiaries if f.velocity else nan,
        "beneficiary_age_hours": hours(f.beneficiary_age),
        "maker_device_age_hours": hours(f.device_age),
        "checker_device_age_hours": hours(f.checker_device_age),
        "otp_missing": f.otp_event_id is None,
        "approval_missing": f.is_corporate and f.approval_event_id is None,
        "same_maker_and_checker": f.same_user,
        "shared_device": bool(f.shared_device_ids),
        "failed_logins_or_otps_30min": len(f.failed_auth_event_ids),
    }
    return [float(values[name]) for name in FEATURES]


def hours(age: timedelta | None) -> float:
    return float("nan") if age is None else min(age, MAX_AGE).total_seconds() / 3600
