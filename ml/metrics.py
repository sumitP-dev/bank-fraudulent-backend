"""Compare decisions with the truth. This is the only place where the two meet."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime

from app.models.enums import DecisionAction
from simulator.world import World

ALLOW, STEP_UP, HOLD = DecisionAction.ALLOW, DecisionAction.STEP_UP, DecisionAction.HOLD


@dataclass(frozen=True)
class Result:
    transfer_id: str
    account_id: str
    created_at: datetime
    amount_paise: int
    is_fraud: bool
    scenario: str
    action: str
    rules: tuple[str, ...]

    @property
    def flagged(self) -> bool:
        return self.action != ALLOW


def join(world: World, decisions: dict[str, dict]) -> list[Result]:
    labels = {label.transfer_id: label for label in world.labels}
    transfers = [t for t in world.transfers if t.id in decisions]
    if len(transfers) != len(decisions):
        raise ValueError("decisions contain unknown transfers")
    return [
        Result(
            transfer_id=t.id,
            account_id=t.account_id,
            created_at=t.created_at,
            amount_paise=t.amount_paise,
            is_fraud=labels[t.id].is_fraud,
            scenario=labels[t.id].scenario,
            action=decisions[t.id]["action"],
            rules=tuple(reason["rule"] for reason in decisions[t.id]["reasons"]),
        )
        for t in transfers
    ]


def measure(results: list[Result]) -> dict:
    fraud = [r for r in results if r.is_fraud]
    normal = [r for r in results if not r.is_fraud]
    false_alarms = sum(r.flagged for r in normal)
    days = len({r.created_at.date() for r in results})
    return {
        "transfers": len(results),
        "overall": {
            **caught(fraud),
            "precision": ratio(sum(r.flagged for r in fraud), false_alarms),
            "normal": len(normal),
            "false_alarms": false_alarms,
            "false_alarm_rate": false_alarms / len(normal) if normal else None,
            "false_alarms_per_day": false_alarms / days if days else None,
        },
        "attacks": {
            name: measure_attack(group, false_alarms) for name, group in by_scenario(fraud).items()
        },
        "normal": {
            name: {
                "transfers": len(group),
                "step_up": sum(r.action == STEP_UP for r in group),
                "hold": sum(r.action == HOLD for r in group),
                "false_alarm_rate": sum(r.flagged for r in group) / len(group),
            }
            for name, group in by_scenario(normal).items()
        },
        "rules": measure_rules(results),
    }


def caught(fraud: list[Result]) -> dict:
    count = len(fraud)
    return {
        "fraud": count,
        "held": sum(r.action == HOLD for r in fraud),
        "stepped_up": sum(r.action == STEP_UP for r in fraud),
        "recall": sum(r.flagged for r in fraud) / count if count else None,
        "recall_hold": sum(r.action == HOLD for r in fraud) / count if count else None,
        "attempted_paise": sum(r.amount_paise for r in fraud),
        "allowed_paise": sum(r.amount_paise for r in fraud if r.action == ALLOW),
    }


def measure_attack(fraud: list[Result], false_alarms: int) -> dict:
    incidents = [measure_incident(group) for group in by_account(fraud).values()]
    incidents.sort(key=lambda incident: incident["started_at"])
    return {
        **caught(fraud),
        # Against all false alarms, because a false alarm belongs to no particular attack.
        "precision": ratio(sum(r.flagged for r in fraud), false_alarms),
        "incidents": incidents,
        "incidents_held": sum(i["seconds_to_hold"] is not None for i in incidents),
        "incidents_unnoticed": sum(not i["noticed"] for i in incidents),
    }


def measure_incident(fraud: list[Result]) -> dict:
    """One attacked account. Money that left before the first hold is lost."""
    fraud = sorted(fraud, key=lambda r: r.created_at)
    first_hold = next((n for n, r in enumerate(fraud) if r.action == HOLD), None)
    before = fraud[:first_hold]  # everything, if there was no hold
    return {
        "account_id": fraud[0].account_id,
        "started_at": fraud[0].created_at.isoformat(),
        "transfers": len(fraud),
        "noticed": any(r.flagged for r in fraud),
        "transfers_before_hold": len(before),
        "seconds_to_hold": None
        if first_hold is None
        else (fraud[first_hold].created_at - fraud[0].created_at).total_seconds(),
        "lost_before_hold_paise": sum(r.amount_paise for r in before if r.action == ALLOW),
        "allowed_paise": sum(r.amount_paise for r in fraud if r.action == ALLOW),
    }


def measure_rules(results: list[Result]) -> dict:
    fraud, normal = Counter(), Counter()
    for result in results:
        (fraud if result.is_fraud else normal).update(result.rules)
    return {rule: {"fraud": fraud[rule], "normal": normal[rule]} for rule in sorted(fraud | normal)}


def ratio(right: int, wrong: int) -> float | None:
    return right / (right + wrong) if right + wrong else None


def by_scenario(results: list[Result]) -> dict[str, list[Result]]:
    return group_by(results, lambda r: r.scenario)


def by_account(results: list[Result]) -> dict[str, list[Result]]:
    return group_by(results, lambda r: r.account_id)


def group_by(results: list[Result], key) -> dict[str, list[Result]]:
    groups = defaultdict(list)
    for result in results:
        groups[key(result)].append(result)
    return dict(sorted(groups.items()))
