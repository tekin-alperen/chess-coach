"""Interface text: every key the app uses exists, and the app is English only."""
import re
from pathlib import Path

from sqlalchemy import select

from app.analyzer import CATEGORIES, PHASES
from app.db import Game, SessionLocal
from app.tempo import GROUPS, ORDER
from app.text import TEXT, labels, t

APP = Path(__file__).resolve().parent.parent / "app"
SOURCES = [*APP.glob("*.py"), *APP.glob("*.json"), *APP.glob("templates/*.html")]


def test_every_value_the_code_shows_has_text():
    keys = ([f"category.{c}" for c in CATEGORIES] + [f"phase.{p}" for p in PHASES]
            + [f"tempo.{g}" for g in ORDER] + [f"tempo_intro.{g}" for g in ORDER]
            + [f"tip.{g}.{c}" for g in ORDER for c in CATEGORIES]
            + [f"time_class.{k}" for k in GROUPS]
            + [f"result.{r}" for r in ("win", "loss", "draw")]
            + [f"color.{c}" for c in ("white", "black")])
    assert [k for k in keys if k not in TEXT] == []


def test_every_literal_key_in_code_and_templates_exists():
    used = set()
    for path in SOURCES:
        if path.suffix == ".json":
            continue
        source = path.read_text(encoding="utf-8")
        used |= set(re.findall(r"""\bt\(\s*['"]([a-z_]+(?:\.[a-z_]+)*)['"]""", source))
        used |= {f"status.{k}" for k in re.findall(r"""_msg\(\s*['"]([a-z_]+)['"]""", source)}
    assert len(used) > 50, "the pattern should find the keys used across the app"
    assert sorted(used - set(TEXT)) == []


def test_the_app_contains_no_turkish_text():
    # Turkish letters, written as escapes so this file stays ASCII.
    turkish = re.compile("[\u00e7\u011f\u0131\u00f6\u015f\u00fc\u00c7\u011e\u0130\u00d6\u015e\u00dc]")
    offenders = [str(p.relative_to(APP)) for p in SOURCES
                 if turkish.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_text_is_filled_in_and_unknown_keys_are_returned_as_is():
    assert t("n_games", n=3) == "3 games"
    assert t("no.such.key") == "no.such.key"
    assert labels("phase", PHASES)["endgame"] == "Endgame"


def test_pages_are_english(client):
    r = client.get("/")
    assert '<html lang="en">' in r.text
    assert "Focus topic" in r.text


def test_game_page_labels(client):
    with SessionLocal() as s:
        game_id = s.scalar(select(Game.id))
    r = client.get(f"/games/{game_id}")
    assert r.status_code == 200
    missing = [w for w in ("Lost", "White", "Blitz", "Hanging a piece", "Middlegame", "45.0%")
               if w not in r.text]
    assert missing == []


def test_one_game_is_singular(client):
    r = client.get("/games")
    assert "1 game<" in r.text and "1 games" not in r.text


def test_dates_are_year_first(client):
    with SessionLocal() as s:
        played = s.scalar(select(Game.played_at))
    assert played.strftime("%Y-%m-%d %H:%M") in client.get("/games").text
