"""Create .env from .env.example, replacing each CHANGE_ME with a random secret."""

import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    target = ROOT / ".env"
    lines = (ROOT / ".env.example").read_text().splitlines()
    filled = [
        line.replace("CHANGE_ME", secrets.token_urlsafe(32)) if "=CHANGE_ME" in line else line
        for line in lines
        if not line.startswith("#")
    ]
    try:
        # O_EXCL refuses to overwrite an existing .env; 0o600 makes it owner-only.
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(".env already exists, leaving it unchanged")
        return
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(filled).strip() + "\n")
    print("Created .env with random passwords")


if __name__ == "__main__":
    main()
