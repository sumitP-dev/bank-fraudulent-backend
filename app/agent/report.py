"""The fixed format of a report, and the checks before one is accepted."""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agent.masking import Masker, UnknownAlias

MAX_SUMMARY = 2000
MAX_DESCRIPTION = 300
MAX_ITEMS = 30
EVIDENCE = ("event_", "transfer_", "device_", "beneficiary_")


class Recommendation(StrEnum):
    """Advice for the analyst. Nothing in the system acts on it."""

    BLOCK = "BLOCK"
    RELEASE = "RELEASE"
    CONTACT_CUSTOMER = "CONTACT_CUSTOMER"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Moment(Strict):
    evidence_id: str = Field(description="The event, transfer, device or beneficiary, e.g. event_3")
    description: str = Field(description="What happened, in one short sentence")


class RawReport(Strict):
    summary: str = Field(description="What happened and why it is or is not suspicious")
    timeline: list[Moment] = Field(description="The key moments. Times are added automatically.")
    evidence_ids: list[str] = Field(description="Every item that supports the recommendation")
    recommendation: Recommendation


class InvalidReport(Exception):
    """Says what is wrong, so that the LLM can correct it."""


@dataclass(frozen=True)
class Report:
    summary: str
    timeline: list[dict]
    evidence_ids: list[str]
    recommendation: Recommendation


def accept(text: str, masker: Masker) -> Report:
    try:
        raw = RawReport.model_validate_json(text)
    except ValidationError as exc:
        raise InvalidReport("it does not match the required JSON format") from exc
    if not raw.summary.strip() or len(raw.summary) > MAX_SUMMARY:
        raise InvalidReport(f"the summary must have 1 to {MAX_SUMMARY} characters")
    if not 1 <= len(raw.evidence_ids) <= MAX_ITEMS or len(raw.timeline) > MAX_ITEMS:
        raise InvalidReport(f"it needs 1 to {MAX_ITEMS} evidence ids and at most that many moments")
    if any(len(moment.description) > MAX_DESCRIPTION for moment in raw.timeline):
        raise InvalidReport(f"a description has more than {MAX_DESCRIPTION} characters")
    try:
        timeline = [
            {
                # From the database, so the LLM cannot get a time wrong.
                "at": masker.time_of(moment.evidence_id),
                "evidence_id": evidence(moment.evidence_id, masker),
                "description": clean(masker.unmask(moment.description)),
            }
            for moment in raw.timeline
        ]
        ids = [evidence(alias, masker) for alias in raw.evidence_ids]
        summary = clean(masker.unmask(raw.summary))
    except UnknownAlias as exc:
        raise InvalidReport(str(exc)) from exc
    if any(moment["at"] is None for moment in timeline):
        raise InvalidReport("a timeline item has no known time")
    timeline.sort(key=lambda moment: moment["at"])
    return Report(
        summary=summary,
        timeline=[{**moment, "at": moment["at"].isoformat()} for moment in timeline],
        evidence_ids=list(dict.fromkeys(ids)),
        recommendation=raw.recommendation,
    )


def evidence(alias: str, masker: Masker) -> str:
    if not alias.startswith(EVIDENCE):
        raise UnknownAlias(f"{alias[:40]!r} is not an event, transfer, device or beneficiary")
    return masker.real(alias)


def clean(text: str) -> str:
    """Postgres cannot store NUL, and other control characters have no place in a report."""
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text).strip()
