import json
import os
from pathlib import Path


def _db_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite:///./chess_coach.db")
    # Railway gives postgres:// or postgresql://; SQLAlchemy needs a driver name.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _db_url()
STOCKFISH_PATH = os.getenv("STOCKFISH_PATH", "/usr/games/stockfish")
ANALYSIS_DEPTH = int(os.getenv("ANALYSIS_DEPTH", "12"))
ENGINE_THREADS = int(os.getenv("ENGINE_THREADS", "1"))
SYNC_HOUR_UTC = int(os.getenv("SYNC_HOUR_UTC", "9"))
ENABLE_SCHEDULER = os.getenv("ENABLE_SCHEDULER", "1") == "1"
# Public demo: visitors can look but cannot start a sync or change the focus topic.
# The daily scheduled sync still runs.
READ_ONLY = os.getenv("READ_ONLY", "0") == "1"
DEFAULT_HISTORY_DAYS = int(os.getenv("DEFAULT_HISTORY_DAYS", "90"))
USER_AGENT = os.getenv("HTTP_USER_AGENT", "chess-coach personal analysis app")

PROFILE_FILE = Path(os.getenv("PROFILE_FILE", Path(__file__).resolve().parent.parent / "profile.json"))


def load_profile_config() -> dict:
    """Who to analyze. Comes from profile.json; environment variables override it."""
    data = {}
    if PROFILE_FILE.exists():
        data = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    cc = os.getenv("CHESSCOM_USERNAME", data.get("chesscom_username") or "")
    li = os.getenv("LICHESS_USERNAME", data.get("lichess_username") or "")
    days = int(os.getenv("HISTORY_DAYS", data.get("history_days") or DEFAULT_HISTORY_DAYS))
    return {"chesscom_username": cc.strip() or None, "lichess_username": li.strip() or None,
            "history_days": max(7, min(730, days))}
