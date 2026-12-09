import os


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
DEFAULT_HISTORY_DAYS = int(os.getenv("DEFAULT_HISTORY_DAYS", "90"))
USER_AGENT = os.getenv("HTTP_USER_AGENT", "chess-coach personal analysis app")
