"""With READ_ONLY=1 the public demo can be viewed but not changed."""
import pytest
from sqlalchemy import func, select

from app import config
from app.db import Focus, Game, SessionLocal


@pytest.fixture
def read_only(monkeypatch):
    monkeypatch.setattr(config, "READ_ONLY", True)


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
        assert "Focus topic" in r.text  # the full dashboard, not the empty state
        assert 'action="/sync"' not in r.text
        assert 'action="/focus' not in r.text
        assert "Read-only demo" in r.text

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
