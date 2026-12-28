"""Add a staff member from the command line, for example the first admin.

python -m scripts.add_staff asha admin
"""

import argparse
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import OwnerSettings
from app.models import AuditLog, Staff
from app.models.enums import StaffRole
from app.schemas.staff import NewStaff
from app.staff import MIN_PASSWORD, hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Add a staff member")
    parser.add_argument("username")
    parser.add_argument("role", choices=list(StaffRole))
    args = parser.parse_args()

    # Never an argument: those are visible to other programs and stay in the shell history.
    if sys.stdin.isatty():
        password = getpass.getpass(f"Password, at least {MIN_PASSWORD} characters: ")
        if getpass.getpass("Again: ") != password:
            raise SystemExit("The passwords are different")
    else:
        password = sys.stdin.readline().rstrip("\n")
    try:
        new = NewStaff(username=args.username, role=args.role, password=password)
    except ValidationError as exc:
        # Without the values, which include the password.
        raise SystemExit("; ".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors())) from None

    with Session(create_engine(OwnerSettings().database_url, hide_parameters=True)) as db:
        staff = Staff(
            username=new.username,
            role=new.role,
            password_hash=hash_password(new.password.get_secret_value()),
        )
        db.add(staff)
        try:
            db.flush()
        except IntegrityError:
            raise SystemExit("This username is taken") from None
        details = {"username": staff.username, "role": staff.role}
        db.add(
            AuditLog(actor="command line", action="STAFF_ADDED", target=staff.id, details=details)
        )
        db.commit()
    print(f"{new.username} can log in as {new.role}")


if __name__ == "__main__":
    main()
