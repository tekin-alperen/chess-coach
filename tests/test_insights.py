from datetime import datetime, timedelta
from types import SimpleNamespace


from app.insights import _comments, _pct_change, compare, default_tempo, tempo_tabs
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


def row(verdict, earlier=1.0, recent=0.4):
    return dict(label="Hanging a piece", verdict=verdict, earlier=earlier,
                recent=recent)


class TestCompare:
    def test_too_few_events_are_not_compared(self):
        assert compare(2, 500, 4, 500)["verdict"] == "few"

    def test_a_big_drop_over_many_moves_is_a_real_difference(self):
        c = compare(5, 1000, 30, 1000)
        assert c["verdict"] == "less"
        assert c["recent"] == 0.5 and c["earlier"] == 3.0

    def test_a_small_wobble_is_not(self):
        assert compare(9, 1000, 11, 1000)["verdict"] == "same"

    def test_rates_are_per_100_moves_so_period_length_does_not_matter(self):
        # Same rate (2 per 100 moves) over very different amounts of play.
        assert compare(4, 200, 40, 2000)["verdict"] == "same"

    def test_a_rise_is_reported(self):
        assert compare(30, 1000, 5, 1000)["verdict"] == "more"


def test_weekly_change_is_reported_only_when_it_is_real_and_games_are_enough():
    rules = RULES["blitz"]
    need = rules["min_week_games"]

    real = _comments(summary(need, need, [row("less")]), "blitz", rules)
    assert len(real) == 1 and "less often" in real[0] and "per 100 moves" in real[0]

    chance = _comments(summary(need, need, [row("same"), row("few")]), "blitz", rules)
    assert chance == []

    too_few_games = _comments(summary(need - 1, need, [row("less")]), "blitz", rules)
    assert len(too_few_games) == 1 and "at least" in too_few_games[0]


def test_losing_on_time_from_good_positions_is_reported():
    rules = RULES["blitz"]
    need = rules["min_week_games"]
    clock = dict(losses=8, lost_on_time=4, lost_on_time_pct=50, lost_on_time_ok=3,
                 won_on_time=0, trouble_pct=None, opening_use=None, opening_use_games=0)
    out = _comments(summary(need, need, [], clock=clock), "blitz", rules)
    assert any("50%" in c and "equal or better" in c for c in out)


def test_accuracy_trend_over_six_weeks():
    rules = RULES["rapid"]
    need = rules["min_week_games"]
    weeks = [dict(accuracy=a, games=need) for a in (70, 70, 70, 75, 75, 75)]
    out = _comments(summary(need, need, [], weeks=weeks), "rapid", rules)
    assert any("from 70.0 to 75.0" in c for c in out)
