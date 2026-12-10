"""Point the app at a throwaway database and profile before any app module is imported."""
import json
import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="chess-coach-tests-"))
(_tmp / "profile.json").write_text(json.dumps({"chesscom_username": "demo_player"}))
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp / 'test.db'}"
os.environ["PROFILE_FILE"] = str(_tmp / "profile.json")
os.environ["ENABLE_SCHEDULER"] = "0"
for var in ("CHESSCOM_USERNAME", "LICHESS_USERNAME", "HISTORY_DAYS", "READ_ONLY"):
    os.environ.pop(var, None)


# Imported only after the environment above is set.
from datetime import datetime, timedelta  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app import main  # noqa: E402
from app.analyzer import ANALYSIS_VERSION  # noqa: E402
from app.db import Focus, Game, Mistake, SessionLocal, init_db  # noqa: E402

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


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
                                     win_drop=45.0, fen_before=START_FEN))
        s.add(game)
        s.commit()
    # Not used as a context manager, so the startup sync does not run.
    return TestClient(main.app)
