from app.features.transfer import TransferFeatures
from app.rules.reason import Reason


def check(f: TransferFeatures) -> Reason | None:
    missing = []
    if f.otp_event_id is None:
        missing.append("no valid OTP verification")
    if f.is_corporate and f.approval_event_id is None:
        missing.append("no valid checker approval")
    if not missing:
        return None
    detail = " and ".join(missing) + " for this transfer"
    return Reason("R3_MISSING_AUTH", detail[0].upper() + detail[1:], hold=True)
