from enum import StrEnum


class AccountType(StrEnum):
    CORPORATE = "corporate"
    INDIVIDUAL = "individual"


class UserRole(StrEnum):
    MAKER = "maker"
    CHECKER = "checker"
    OWNER = "owner"


class StaffRole(StrEnum):
    """People who work with the dashboard. An admin can do everything an analyst can."""

    ANALYST = "analyst"
    ADMIN = "admin"


class EventType(StrEnum):
    LOGIN_OK = "LOGIN_OK"
    LOGIN_FAILED = "LOGIN_FAILED"
    OTP_SENT = "OTP_SENT"
    OTP_VERIFIED = "OTP_VERIFIED"
    OTP_FAILED = "OTP_FAILED"
    DEVICE_ADDED = "DEVICE_ADDED"
    BENEFICIARY_ADDED = "BENEFICIARY_ADDED"
    TRANSFER_CREATED = "TRANSFER_CREATED"
    TRANSFER_APPROVED = "TRANSFER_APPROVED"


class TransferStatus(StrEnum):
    PENDING = "PENDING"
    ALLOWED = "ALLOWED"
    STEP_UP = "STEP_UP"
    HELD = "HELD"
    RELEASED = "RELEASED"
    BLOCKED = "BLOCKED"


class DecisionAction(StrEnum):
    ALLOW = "ALLOW"
    STEP_UP = "STEP_UP"
    HOLD = "HOLD"


class AlertStatus(StrEnum):
    OPEN = "OPEN"
    RELEASED = "RELEASED"
    BLOCKED = "BLOCKED"


class Severity(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class InvestigationStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
