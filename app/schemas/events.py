from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    IPvAnyAddress,
    StringConstraints,
    model_validator,
)

from app.models.enums import EventType
from app.schemas.common import Id, RequestModel, Text

MetadataValue = Annotated[Text, StringConstraints(max_length=200)] | bool | int | None
TRANSFER_STEPS = (EventType.TRANSFER_CREATED, EventType.TRANSFER_APPROVED)


class NewDevice(BaseModel):
    """Metadata required on DEVICE_ADDED."""

    fingerprint: Annotated[Text, StringConstraints(min_length=1, max_length=128)]


class NewBeneficiary(BaseModel):
    """Metadata required on BENEFICIARY_ADDED."""

    beneficiary_id: Id
    bank_code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{1,16}$")]
    account_ref: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]{1,64}$")]


class EventIn(RequestModel):
    # Send the same id when retrying, so the event is not counted twice.
    id: Id | None = None
    type: EventType
    account_id: Id
    user_id: Id | None = None
    device_id: Id | None = None
    ip: IPvAnyAddress | None = None
    transfer_id: Id | None = None
    metadata: dict[Annotated[Text, StringConstraints(max_length=64)], MetadataValue] = Field(
        default_factory=dict, max_length=20
    )
    occurred_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_required_details(self) -> "EventIn":
        # Only a failed login may come from someone or something unknown.
        if self.type != EventType.LOGIN_FAILED and not (self.user_id and self.device_id):
            raise ValueError(f"{self.type} needs user_id and device_id")
        if self.type in TRANSFER_STEPS and not self.transfer_id:
            raise ValueError(f"{self.type} needs transfer_id")
        if self.type == EventType.DEVICE_ADDED:
            NewDevice.model_validate(self.metadata)
        if self.type == EventType.BENEFICIARY_ADDED:
            NewBeneficiary.model_validate(self.metadata)
        return self


class EventOut(BaseModel):
    id: str
