"""Each time control is judged by its own rules.

Bullet: there is no time to calculate deeply, so only real blunders count as mistakes and
clock handling is judged separately. Blitz sits in between. Rapid and daily games give time
to think, so smaller inaccuracies count too and time trouble means something else."""

GROUPS = {"ultraBullet": "bullet", "bullet": "bullet", "blitz": "blitz", "rapid": "rapid",
          "classical": "rapid", "daily": "daily", "correspondence": "daily"}
ORDER = ["bullet", "blitz", "rapid", "daily"]

RULES = {
    "bullet": dict(
        min_drop=30,            # winning-chance drop (%) that counts as a mistake here
        trouble_abs=10,         # seconds left that count as time trouble
        trouble_pct=0.15,       # ... or this share of the starting clock
        min_week_games=10,      # games per week needed for week-to-week comments
        has_clock=True,
    ),
    "blitz": dict(
        min_drop=20, trouble_abs=20, trouble_pct=0.10, min_week_games=6, has_clock=True),
    "rapid": dict(
        min_drop=10, trouble_abs=60, trouble_pct=0.10, min_week_games=3, has_clock=True),
    "daily": dict(
        min_drop=10, trouble_abs=None, trouble_pct=None, min_week_games=2, has_clock=False),
}

# Names, intros and tips for each time control are in app/locales/*.json.


def group_of(time_class: str | None) -> str:
    return GROUPS.get(time_class or "", "blitz")


def in_time_trouble(group: str, clock: float | None, start: float | None) -> bool:
    r = RULES[group]
    if not r["has_clock"] or clock is None:
        return False
    if clock < r["trouble_abs"]:
        return True
    return bool(start and clock < r["trouble_pct"] * start)
