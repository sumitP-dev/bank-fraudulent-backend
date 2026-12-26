from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints


def no_control_characters(value: str) -> str:
    # Postgres cannot store NUL, and the others can forge lines in logs.
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("control characters are not allowed")
    return value


Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


def text(max_length: int, min_length: int = 0) -> Any:
    """Trimmed text. The limits must come first, so they apply to the trimmed value."""
    limits = StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)
    return Annotated[str, limits, AfterValidator(no_control_characters)]


class RequestModel(BaseModel):
    # Unknown fields are an error, so a label or a typo can never slip through unnoticed.
    model_config = ConfigDict(extra="forbid")
