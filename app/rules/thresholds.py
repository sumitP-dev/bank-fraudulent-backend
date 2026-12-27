"""Every threshold used by the rules and the decision, in one place.

These are starting values to tune on simulated data, not industry standards.
"""

from datetime import timedelta

# A device or beneficiary younger than this counts as new.
NEW_DEVICE_AGE = timedelta(hours=24)
NEW_BENEFICIARY_AGE = timedelta(hours=24)

# R1_NEW_DEVICE_PAYEE
LARGE_AMOUNT_PERCENT = 50  # of the typical daily amount
NEW_DEVICE_PAYEE_POINTS = 60

# R3_MISSING_AUTH
OTP_VALID_FOR = timedelta(minutes=10)
APPROVAL_VALID_FOR = timedelta(hours=24)

# R4_VELOCITY
VELOCITY_WINDOW = timedelta(minutes=10)
# Payments to beneficiaries known at least this long, such as staff and regular vendors, do not
# count towards MAX_TRANSFERS. Without this, salary runs and vendor batches are held.
ESTABLISHED_BENEFICIARY_AGE = timedelta(days=30)
MAX_TRANSFERS = 10
MAX_NEW_BENEFICIARIES = 5

# R5_FAILED_AUTH
FAILED_AUTH_WINDOW = timedelta(minutes=30)
FAILED_AUTH_COUNT = 5
FAILED_AUTH_POINTS = 40

# Decision
HOLD_SCORE = 80
STEP_UP_SCORE = 40
MAX_SCORE = 100
