from app.features.transfer import TransferFeatures
from app.rules import thresholds as t
from app.rules.reason import Reason


def check(f: TransferFeatures) -> Reason | None:
    count = len(f.failed_auth_event_ids)
    if count < t.FAILED_AUTH_COUNT:
        return None
    minutes = int(t.FAILED_AUTH_WINDOW.total_seconds() // 60)
    return Reason(
        rule="R5_FAILED_AUTH",
        detail=f"{count} failed logins or OTPs in the last {minutes} minutes",
        points=t.FAILED_AUTH_POINTS,
        evidence_ids=f.failed_auth_event_ids,
    )
