"""Create .env from .env.example, replacing each CHANGE_ME with a random secret.

If .env exists, only settings missing from it are added. Existing values never change.
"""

import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def add_missing(example: Path, target: Path) -> list[str]:
    existing = target.read_text() if target.exists() else ""
    present = {line.split("=", 1)[0] for line in existing.splitlines()}
    added = []
    for line in example.read_text().splitlines():
        name, separator, value = line.partition("=")
        if line.startswith("#") or not separator or name in present:
            continue
        added.append(f"{name}={secrets.token_urlsafe(32) if value == 'CHANGE_ME' else value}")
    if added:
        # 0o600 makes a new file readable by its owner only.
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "w") as file:
            if existing and not existing.endswith("\n"):
                file.write("\n")
            file.write("\n".join(added) + "\n")
    return [line.split("=", 1)[0] for line in added]


if __name__ == "__main__":
    names = add_missing(ROOT / ".env.example", ROOT / ".env")
    print(f"Added to .env: {', '.join(names)}" if names else ".env is up to date")
