"""Download and analysis bookkeeping: partial downloads, retries, the history window."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import delete

from app import insights, pipeline
from app.db import Focus, Game, Mistake, SessionLocal, get_profile, init_db
from app.fetchers import PartialFetch


def game_row(ext, days_ago=1, **kw):
    base = dict(source="chesscom", external_id=ext, username="demo_player",
                played_at=datetime.utcnow() - timedelta(days=days_ago), time_class="blitz",
                time_control="180+2", color="white", result="win", pgn="1. e4 *")
    base.update(kw)
    return base


@pytest.fixture
def db():
    init_db()
    with SessionLocal() as s:
        s.execute(delete(Focus))
        s.execute(delete(Mistake))
        s.execute(delete(Game))
        p = get_profile(s)
        p.chesscom_fetched_from = None
        p.lichess_username = None
        s.commit()
    pipeline.status.update(errors=[], failed_games=0)
    yield


def test_partial_download_keeps_games_but_does_not_mark_the_window_done(db, monkeypatch):
    def partial(user, since):
        raise PartialFetch([game_row("arrived")], ["2026-10"])
    monkeypatch.setattr(pipeline, "fetch_chesscom", partial)

    assert pipeline.fetch_new() == 1
    with SessionLocal() as s:
        assert get_profile(s).chesscom_fetched_from is None
    assert any("2026-10" in e for e in pipeline.status["errors"])


def test_complete_download_marks_the_window_done(db, monkeypatch):
    monkeypatch.setattr(pipeline, "fetch_chesscom", lambda user, since: [game_row("a")])
    pipeline.fetch_new()
    with SessionLocal() as s:
        assert get_profile(s).chesscom_fetched_from is not None


def test_a_failing_game_is_retried_and_set_aside_after_three_runs(db, monkeypatch):
    with SessionLocal() as s:
        s.add(Game(**game_row("bad")))
        s.commit()
    monkeypatch.setattr(pipeline, "open_engine", lambda: object())
    monkeypatch.setattr(pipeline, "close_engine", lambda e: None)

    def boom(*a, **kw):
        raise TimeoutError()
    monkeypatch.setattr(pipeline, "analyze_pgn", boom)

    for run in range(1, 4):
        pipeline.analyze_pending()
        with SessionLocal() as s:
            g = s.query(Game).filter_by(external_id="bad").one()
            assert g.analysis_attempts == run
            assert g.last_error == "TimeoutError"
            assert g.analysis_failed is (run == pipeline.MAX_ATTEMPTS)


def test_dashboard_only_uses_games_inside_the_history_window(db):
    with SessionLocal() as s:
        s.add(Game(**game_row("new", days_ago=5, analyzed=True, my_moves=30)))
        s.add(Game(**game_row("old", days_ago=200, analyzed=True, my_moves=30)))
        s.commit()
        p = get_profile(s)
        games = insights.load_games(s, p, datetime.utcnow() - timedelta(days=p.history_days))
    assert [g.external_id for g in games] == ["new"]
