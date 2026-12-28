"""Hide who is involved before anything goes to the LLM.

Every id becomes a short name such as device_1. The report uses those names, and they are turned
back into real ids afterwards. A name that was never handed out does not exist, so evidence the
LLM made up is noticed.
"""

import re
from datetime import datetime

KINDS = ("account", "user", "device", "beneficiary", "transfer", "event", "bank", "ip")
ALIAS = re.compile(rf"\b(?:{'|'.join(KINDS)})_\d+\b")

# The only words of a customer's remark the LLM may see. Anything else could be a name, a number
# or an instruction, and no filter can recognise all of those.
SAFE_WORDS = frozenset(
    """
    advance balance bill bonus commission consulting deposit donation electricity emi expense
    fee fees final first freight gst insurance invoice loan maintenance material materials
    monthly new office part payment purchase quarterly refund reimbursement rent repair salary
    second service services settlement supplies tax transport travel tuition urgent vendor
    wages water weekly yearly for of and the
    """.split()
)
HIDDEN = "[hidden]"


class UnknownAlias(ValueError):
    pass


class Masker:
    """The names used in one investigation."""

    def __init__(self) -> None:
        self._aliases: dict[tuple[str, str], str] = {}
        self._real: dict[str, str] = {}
        self._times: dict[str, datetime] = {}

    def alias(self, kind: str, real: str | None, at: datetime | None = None) -> str | None:
        if real is None:
            return None
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind}")
        if (kind, real) not in self._aliases:
            number = sum(known == kind for known, _ in self._aliases) + 1
            self._aliases[kind, real] = f"{kind}_{number}"
            self._real[f"{kind}_{number}"] = real
        alias = self._aliases[kind, real]
        if at is not None:
            self._times[alias] = at
        return alias

    def real(self, alias: str) -> str:
        if alias not in self._real:
            raise UnknownAlias(f"{alias[:40]!r} does not exist")
        return self._real[alias]

    def time_of(self, alias: str) -> datetime | None:
        return self._times.get(alias)

    def unmask(self, text: str) -> str:
        return ALIAS.sub(lambda match: self.real(match.group()), text)


def safe_remarks(remarks: str) -> str:
    """Keep only ordinary payment words, in order. A run of other text becomes one [hidden]."""
    kept: list[str] = []
    for word in remarks.split():
        plain = word.strip(".,:;-!?()").lower()
        shown = plain if plain in SAFE_WORDS else HIDDEN
        if shown != HIDDEN or kept[-1:] != [HIDDEN]:
            kept.append(shown)
    return " ".join(kept)
