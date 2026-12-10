from datetime import datetime, timedelta
from types import SimpleNamespace

from app.insights import _comments, _pct_change, default_tempo, tempo_tabs
from app.tempo import RULES

NOW = datetime(2026, 12, 9, 12, 0)


def test_pct_change():
    assert _pct_change(1.5, 1.0) == 50
    assert _pct_change(0.5, 1.0) == -50
    assert _pct_change(1.0, 0) is None


def test_tempo_tabs_count_all_and_recent_games_in_display_order():
    games = [SimpleNamespace(time_class=tc, played_at=NOW - timedelta(days=age))
             for tc, age in [("blitz", 1), ("blitz", 40), ("bullet", 2), ("rapid", 50),
                             ("classical", 3)]]
    tabs = tempo_tabs(games, NOW)
    assert [(t["key"], t["games"], t["recent"]) for t in tabs] == [
        ("bullet", 1, 1), ("blitz", 2, 1), ("rapid", 2, 1)]


def test_default_tempo_prefers_the_most_played_recently():
    tabs = [dict(key="bullet", recent=1, games=50), dict(key="blitz", recent=5, games=10)]
    assert default_tempo(tabs) == "blitz"
    assert default_tempo([]) is None


def summary(this_games, prev_games, rows, clock=None, weeks=()):
    return {"week": dict(this_games=this_games, prev_games=prev_games, rows=rows),
            "weeks": list(weeks), "clock": clock}


def row(change, n):
    return dict(label="Hanging a piece", change=change, n=n)


def test_weekly_change_needs_enough_games_and_occurrences():
    rules = RULES["blitz"]
    need = rules["min_week_games"]

    big_drop = _comments(summary(need, need, [row(-50, 10)]), "blitz", rules)
    assert big_drop == ["Hanging a piece is down 50% this week compared with last week. "
                        "Good progress."]

    too_few_mistakes = _comments(summary(need, need, [row(-50, 4)]), "blitz", rules)
    assert too_few_mistakes == []

    too_few_games = _comments(summary(need - 1, need, [row(-50, 10)]), "blitz", rules)
    assert len(too_few_games) == 1 and f"at least {need} games" in too_few_games[0]


def test_losing_on_time_from_good_positions_is_reported():
    rules = RULES["blitz"]
    need = rules["min_week_games"]
    clock = dict(losses=8, lost_on_time=4, lost_on_time_pct=50, lost_on_time_ok=3,
                 won_on_time=0, trouble_pct=None, opening_use=None)
    out = _comments(summary(need, need, [], clock=clock), "blitz", rules)
    assert ("50% of your Blitz losses in the last 30 days were on time. In 3 of them your "
            "position was equal or better, so you are losing on the clock, not on the board."
            in out)


def test_accuracy_trend_over_six_weeks():
    rules = RULES["rapid"]
    need = rules["min_week_games"]
    weeks = [dict(accuracy=a, games=need) for a in (70, 70, 70, 75, 75, 75)]
    out = _comments(summary(need, need, [], weeks=weeks), "rapid", rules)
    assert "Your Rapid accuracy rose from 70.0 to 75.0 over the last 3 weeks." in out

