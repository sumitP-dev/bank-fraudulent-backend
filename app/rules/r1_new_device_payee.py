from app.features.transfer import TransferFeatures
from app.rules import thresholds as t
from app.rules.reason import Reason


def check(f: TransferFeatures) -> Reason | None:
    # An unknown device is treated as new.
    new_device = f.device_age is None or f.device_age < t.NEW_DEVICE_AGE
    new_beneficiary = f.beneficiary_age < t.NEW_BENEFICIARY_AGE
    # Whole-number comparison, so no rounding at the threshold.
    large = f.amount_paise * 100 > f.typical_daily_amount_paise * t.LARGE_AMOUNT_PERCENT
    if not (new_device and new_beneficiary and large):
        return None
    return Reason(
        rule="R1_NEW_DEVICE_PAYEE",
        detail=(
            f"New device, new beneficiary, and more than {t.LARGE_AMOUNT_PERCENT}% "
            "of the typical daily amount"
        ),
        points=t.NEW_DEVICE_PAYEE_POINTS,
        evidence_ids=tuple(filter(None, (f.device_id, f.beneficiary_id))),
    )
