from app.features.transfer import TransferFeatures
from app.rules.reason import Reason


def check(f: TransferFeatures) -> Reason | None:
    if f.same_user:
        detail = "Maker and checker are the same user"
    elif f.shared_device_ids:
        detail = "Maker and checker used the same device"
    else:
        return None
    return Reason("R2_MAKER_CHECKER", detail, hold=True, evidence_ids=f.shared_device_ids)
