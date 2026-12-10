"""With READ_ONLY=1 the public demo can be viewed but not changed."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app import config, main
from app.analyzer import ANALYSIS_VERSION
from app.db import Focus, Game, Mistake, SessionLocal, init_db


@pytest.fixture
def syncs(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "run_sync_in_background", lambda *a, **kw: calls.append(1))
    return calls


@pytest.fixture
def client(syncs):
    init_db()
    with SessionLocal() as s:
        s.execute(delete(Focus))
        s.execute(delete(Mistake))
        s.execute(delete(Game))
        # One analyzed game, so the dashboard renders in full and not its empty state.
        game = Game(source="chesscom", external_id="g1", username="demo_player",
                    played_at=datetime.utcnow() - timedelta(days=1), time_class="blitz",
                    time_control="180+2", color="white", result="loss", pgn="1. e4 *",
                    analyzed=True, analysis_version=ANALYSIS_VERSION, accuracy=80.0,
                    my_moves=20, termination="other", final_eval=-300)
        game.mistakes.append(Mistake(ply=21, move_number=11, phase="middlegame",
                                     category="hanging_piece", severity="blunder",
                                     played="Qg4", best="Nf3", opp_reply="Bxg4", cp_loss=900,
                                     win_drop=45.0, fen_before=chess_start()))
        s.add(game)
        s.commit()
    # Not used as a context manager, so the startup sync does not run.
    return TestClient(main.app)


@pytest.fixture
def read_only(monkeypatch):
    monkeypatch.setattr(config, "READ_ONLY", True)


def chess_start() -> str:
    return "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def focus_count() -> int:
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(Focus))


class TestReadOnly:
    def test_sync_is_refused(self, client, read_only, syncs):
        r = client.post("/sync", follow_redirects=False)
        assert r.status_code == 403
        assert syncs == []

    def test_focus_cannot_be_started(self, client, read_only):
        r = client.post("/focus", data={"category": "hanging_piece"}, follow_redirects=False)
        assert r.status_code == 403
        assert focus_count() == 0

    def test_focus_cannot_be_ended(self, client, read_only):
        r = client.post("/focus/end", follow_redirects=False)
        assert r.status_code == 403

    def test_dashboard_has_no_forms_that_change_data(self, client, read_only):
        r = client.get("/")
        assert r.status_code == 200
        assert "Odak konusu" in r.text  # the full dashboard, not the empty state
        assert 'action="/sync"' not in r.text
        assert 'action="/focus' not in r.text
        assert "Salt okunur demo" in r.text

    def test_pages_and_health_still_work(self, client, read_only):
        assert client.get("/games").status_code == 200
        with SessionLocal() as s:
            game_id = s.scalar(select(Game.id))
        assert client.get(f"/games/{game_id}").status_code == 200
        assert client.get("/health").json() == {"ok": True}


class TestWritable:
    def test_sync_starts(self, client, syncs):
        r = client.post("/sync", follow_redirects=False)
        assert r.status_code == 303
        assert syncs == [1]

    def test_focus_can_be_started(self, client):
        r = client.post("/focus", data={"category": "hanging_piece"}, follow_redirects=False)
        assert r.status_code == 303
        assert focus_count() == 1

    def test_dashboard_shows_the_forms(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert 'action="/sync"' in r.text
        assert 'action="/focus"' in r.text
