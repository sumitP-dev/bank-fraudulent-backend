from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, SecretStr, StringConstraints

from app.models.enums import StaffRole
from app.schemas.common import RequestModel
from app.staff import MAX_PASSWORD, MIN_PASSWORD

Username = Annotated[
    str, StringConstraints(to_lower=True, pattern=r"^[A-Za-z][A-Za-z0-9._-]{2,31}$")
]
NewPassword = Annotated[SecretStr, Field(min_length=MIN_PASSWORD, max_length=MAX_PASSWORD)]
# Whatever was typed. The length limit only keeps the work small.
TypedPassword = Annotated[SecretStr, Field(max_length=MAX_PASSWORD)]


class LoginRequest(RequestModel):
    username: Annotated[str, StringConstraints(to_lower=True, max_length=MAX_PASSWORD)]
    password: TypedPassword


class PasswordChange(RequestModel):
    current_password: TypedPassword
    new_password: NewPassword


class NewStaff(RequestModel):
    username: Username
    role: StaffRole
    password: NewPassword


class StaffChange(RequestModel):
    active: bool


class Me(BaseModel):
    username: str
    role: StaffRole


class StaffOut(Me):
    id: str
    active: bool
    created_at: datetime


class AuditRecord(BaseModel):
    id: str
    actor: str
    action: str
    target: str
    created_at: datetime


class AuditPage(BaseModel):
    total: int
    items: list[AuditRecord]
