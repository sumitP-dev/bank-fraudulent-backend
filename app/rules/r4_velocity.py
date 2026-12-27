from app.features.transfer import TransferFeatures
from app.rules import thresholds as t
from app.rules.reason import Reason


def check(f: TransferFeatures) -> Reason | None:
    # Missing counters are handled by the decision, which holds the transfer.
    if f.velocity is None:
        return None
    transfers, new = f.velocity.transfers, f.velocity.new_beneficiaries
    if transfers <= t.MAX_TRANSFERS and new <= t.MAX_NEW_BENEFICIARIES:
        return None
    minutes = int(t.VELOCITY_WINDOW.total_seconds() // 60)
    return Reason(
        rule="R4_VELOCITY",
        detail=(
            f"{transfers} transfers to beneficiaries added in the last"
            f" {t.ESTABLISHED_BENEFICIARY_AGE.days} days, {new} of them new,"
            f" in {minutes} minutes"
        ),
        hold=True,
    )
