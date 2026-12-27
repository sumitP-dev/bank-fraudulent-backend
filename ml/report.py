"""Turn the measurements into a readable report."""

ATTACKS = {
    "A_account_takeover": "A: account takeover",
    "B_mass_drain": "B: mass drain",
    "C_auth_bypass": "C: OTP or approval bypassed",
    "D_slow_drain": "D: slow drain",
}


def render(metrics: dict, seed: int, rules_only: bool = False) -> str:
    overall = metrics["overall"]
    attacks = {ATTACKS.get(name, name): value for name, value in metrics["attacks"].items()}
    parts = [
        f"# Detection report: {'rules only' if rules_only else 'rules and ML'}, seed {seed}",
        f"{metrics['transfers']:,} simulated transfers over 30 days, sent through the API. "
        f"{overall['fraud']:,} of them are fraud.",
        "**These numbers come from synthetic data and do not predict results at a real bank.** "
        f"Fraud is {percent(overall['fraud'] / metrics['transfers'])} of transfers here, far "
        "more than in real life, so real precision would be much lower.",
        "## Summary",
        table(
            ["Measure", "Result"],
            [
                ["Fraud caught (recall), held or stepped up", percent(overall["recall"])],
                ["Fraud held", percent(overall["recall_hold"])],
                ["Precision", percent(overall["precision"])],
                [
                    "False-alarm rate",
                    f"{percent(overall['false_alarm_rate'])} "
                    f"({overall['false_alarms']:,} of {overall['normal']:,} normal transfers)",
                ],
                ["False alarms per day", f"{overall['false_alarms_per_day']:.0f}"],
                ["Fraud attempted", rupees(overall["attempted_paise"])],
                ["Fraud allowed through", rupees(overall["allowed_paise"])],
            ],
        ),
        "## By attack",
        table(
            ["Attack", "Transfers", "Held", "Stepped up", "Missed", "Recall", "Precision"],
            [
                [
                    name,
                    a["fraud"],
                    a["held"],
                    a["stepped_up"],
                    a["fraud"] - a["held"] - a["stepped_up"],
                    percent(a["recall"]),
                    percent(a["precision"]),
                ]
                for name, a in attacks.items()
            ],
        ),
        "Precision compares each attack with all false alarms, so a rare attack always scores low.",
        "## Time and money, per attacked account",
        "Time runs from the first fraudulent transfer to the first hold. "
        '"Stepped up" means extra verification was demanded, so no money left without it.',
        table(
            ["Attack", "Account", "Transfers before hold", "Time to hold", "Lost before hold"]
            + ["Allowed in total"],
            [
                [
                    name,
                    incident["account_id"][:12],
                    f"{incident['transfers_before_hold']} of {incident['transfers']}",
                    time_to_hold(incident),
                    rupees(incident["lost_before_hold_paise"]),
                    rupees(incident["allowed_paise"]),
                ]
                for name, a in attacks.items()
                for incident in a["incidents"]
            ],
        ),
        "## What is still missed",
        misses(attacks),
        "## False alarms by kind of normal traffic",
        table(
            ["Traffic", "Transfers", "Held", "Stepped up", "False-alarm rate"],
            [
                [
                    name.replace("_", " ").capitalize(),
                    n["transfers"],
                    n["hold"],
                    n["step_up"],
                    percent(n["false_alarm_rate"]),
                ]
                for name, n in metrics["normal"].items()
            ],
        ),
        "## What each rule and the ML score contributed",
        table(
            ["Rule", "Fired on fraud", "Fired on normal traffic"],
            [[rule, r["fraud"], r["normal"]] for rule, r in metrics["rules"].items()],
        ),
    ]
    return "\n\n".join(parts) + "\n"


def misses(attacks: dict) -> str:
    lines = []
    for name, attack in attacks.items():
        missed = attack["fraud"] - attack["held"] - attack["stepped_up"]
        if missed:
            unnoticed = attack["incidents_unnoticed"]
            lines.append(
                f"- **{name}**: {missed:,} of {attack['fraud']:,} transfers allowed, worth "
                f"{rupees(attack['allowed_paise'])}. Attacked accounts with no alert at all: "
                f"{unnoticed} of {len(attack['incidents'])}."
            )
    return "\n".join(lines) or "Nothing in this run."


def table(headers: list[str], rows: list[list]) -> str:
    lines = [headers, ["---"] * len(headers), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.1%}"


def time_to_hold(incident: dict) -> str:
    if incident["seconds_to_hold"] is None:
        return "Stepped up" if incident["noticed"] else "Never noticed"
    minutes, rest = divmod(round(incident["seconds_to_hold"]), 60)
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"


def rupees(paise: int) -> str:
    """Whole rupees with Indian digit grouping: 12345678 rupees is ₹1,23,45,678."""
    digits = str(paise // 100)
    head, tail = digits[:-3], digits[-3:]
    pairs = []
    while head:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join([*pairs, tail])
