import json

import pytest

from app import config


@pytest.mark.parametrize("given, expected", [
    ("postgres://u:p@host:5432/db", "postgresql+psycopg://u:p@host:5432/db"),
    ("postgresql://u:p@host:5432/db", "postgresql+psycopg://u:p@host:5432/db"),
    ("sqlite:///./x.db", "sqlite:///./x.db"),
])
def test_db_url_adds_the_postgres_driver(monkeypatch, given, expected):
    monkeypatch.setenv("DATABASE_URL", given)
    assert config._db_url() == expected


@pytest.fixture
def profile_file(tmp_path, monkeypatch):
    path = tmp_path / "profile.json"
    monkeypatch.setattr(config, "PROFILE_FILE", path)
    for var in ("CHESSCOM_USERNAME", "LICHESS_USERNAME", "HISTORY_DAYS"):
        monkeypatch.delenv(var, raising=False)
    return path


def test_profile_comes_from_the_file(profile_file):
    profile_file.write_text(json.dumps(
        {"chesscom_username": "a", "lichess_username": "", "history_days": 30}))
    assert config.load_profile_config() == {
        "chesscom_username": "a", "lichess_username": None, "history_days": 30}


def test_environment_overrides_the_file(profile_file, monkeypatch):
    profile_file.write_text(json.dumps({"chesscom_username": "a", "history_days": 30}))
    monkeypatch.setenv("CHESSCOM_USERNAME", " b ")
    monkeypatch.setenv("HISTORY_DAYS", "60")
    p = config.load_profile_config()
    assert p["chesscom_username"] == "b"
    assert p["history_days"] == 60


@pytest.mark.parametrize("days, expected", [(1, 7), (5000, 730)])
def test_history_days_is_kept_in_range(profile_file, days, expected):
    profile_file.write_text(json.dumps({"history_days": days}))
    assert config.load_profile_config()["history_days"] == expected


def test_missing_file_uses_defaults(profile_file):
    p = config.load_profile_config()
    assert p["chesscom_username"] is None
    assert p["history_days"] == config.DEFAULT_HISTORY_DAYS
