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
