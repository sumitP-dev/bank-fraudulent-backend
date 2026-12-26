from dataclasses import dataclass


@dataclass(frozen=True)
class Reason:
    """Why a rule fired. A rule either adds points or demands a hold."""

    rule: str
    detail: str
    points: int = 0
    hold: bool = False
    evidence_ids: tuple[str, ...] = ()
