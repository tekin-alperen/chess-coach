"""The site downloads are tested against fake HTTP responses, so no network is used."""
import json
from datetime import datetime

import httpx
import pytest

from app import fetchers
from app.fetchers import _opening_from_pgn, fetch_chesscom, fetch_lichess, initial_seconds


@pytest.mark.parametrize("time_control, seconds", [
    ("180+2", 180.0),
    ("600", 600.0),
    ("1/86400", None),
    ("-", None),
    ("", None),
    (None, None),
    ("abc", None),
])
def test_initial_seconds(time_control, seconds):
    assert initial_seconds(time_control) == seconds


def test_opening_from_chesscom_url_drops_the_move_list():
    pgn = ('[ECO "B01"]\n'
           '[ECOUrl "https://www.chess.com/openings/Scandinavian-Defense-Mieses-Kotrc-Variation-3.Nc3"]')
    assert _opening_from_pgn(pgn) == ("B01", "Scandinavian Defense Mieses Kotrc Variation")


def test_opening_from_lichess_opening_tag():
    pgn = '[ECO "C50"]\n[Opening "Italian Game"]'
    assert _opening_from_pgn(pgn) == ("C50", "Italian Game")


def test_opening_missing():
    assert _opening_from_pgn("1. e4 e5") == (None, None)


def use_fake_http(monkeypatch, handler):
    monkeypatch.setattr(fetchers, "_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(handler)))


def chesscom_game(uuid, end_time, white, black, white_result, black_result, rules="chess"):
    return {
        "uuid": uuid, "url": f"https://www.chess.com/game/live/{uuid}", "end_time": end_time,
        "rules": rules, "time_class": "blitz", "time_control": "180+2",
        "pgn": '[ECO "C20"]\n[Opening "Kings Pawn"]\n\n1. e4 e5 *',
        "white": {"username": white, "rating": 1500, "result": white_result},
        "black": {"username": black, "rating": 1450, "result": black_result},
    }


def test_fetch_chesscom_reads_results_and_skips_old_or_variant_games(monkeypatch):
    since = datetime(2026, 11, 15)
    nov_16 = int(datetime(2026, 11, 16).timestamp())
    nov_01 = int(datetime(2026, 11, 1).timestamp())
    games = [
        chesscom_game("win", nov_16, "Alperen", "opp", "win", "resigned"),
        chesscom_game("draw", nov_16, "opp", "alperen", "agreed", "agreed"),
        chesscom_game("loss", nov_16, "opp", "alperen", "win", "timeout"),
        chesscom_game("too-old", nov_01, "alperen", "opp", "win", "resigned"),
        chesscom_game("variant", nov_16, "alperen", "opp", "win", "resigned", rules="chess960"),
    ]
    archives = "https://api.chess.com/pub/player/alperen/games/archives"

    def handler(request):
        url = str(request.url)
        if url == archives:
            return httpx.Response(200, json={"archives": [
                "https://api.chess.com/pub/player/alperen/games/2026/10",
                "https://api.chess.com/pub/player/alperen/games/2026/11"]})
        if url.endswith("/2026/11"):
            return httpx.Response(200, json={"games": games})
        pytest.fail(f"unexpected request {url}")  # October is before `since` and is skipped

    use_fake_http(monkeypatch, handler)
    out = fetch_chesscom("Alperen", since)

    assert [(g["external_id"], g["color"], g["result"]) for g in out] == [
        ("win", "white", "win"), ("draw", "black", "draw"), ("loss", "black", "loss")]
    assert out[0]["username"] == "alperen"
    assert out[0]["opp_name"] == "opp"


def test_fetch_chesscom_unknown_user(monkeypatch):
    use_fake_http(monkeypatch, lambda request: httpx.Response(404))
    with pytest.raises(ValueError):
        fetch_chesscom("nobody", datetime(2026, 1, 1))


def test_fetch_lichess_reads_ndjson_and_skips_aborted_and_variants(monkeypatch):
    def game(gid, winner=None, status="mate", variant="standard", white="alperen", black="opp"):
        g = {"id": gid, "variant": variant, "status": status, "speed": "rapid",
             "lastMoveAt": 1_795_000_000_000, "pgn": "1. e4 e5 *",
             "clock": {"initial": 600, "increment": 5},
             "opening": {"eco": "C20", "name": "King's Pawn Game"},
             "players": {"white": {"user": {"name": white}, "rating": 1600},
                         "black": {"user": {"name": black}, "rating": 1650}}}
        if winner:
            g["winner"] = winner
        return g

    lines = [game("w1", winner="white"), game("d1", status="draw"), game("l1", winner="white", white="opp",
                                                           black="alperen"),
             game("ab", status="aborted"), game("v1", variant="chess960")]
    body = "\n".join(json.dumps(g) for g in lines) + "\n\n"
    use_fake_http(monkeypatch, lambda request: httpx.Response(200, text=body))

    out = fetch_lichess("Alperen", datetime(2026, 11, 1))

    assert [(g["external_id"], g["color"], g["result"]) for g in out] == [
        ("w1", "white", "win"), ("d1", "white", "draw"), ("l1", "black", "loss")]
    assert out[0]["time_control"] == "600+5"
    assert out[0]["url"] == "https://lichess.org/w1"


def test_fetch_chesscom_reports_a_month_that_failed(monkeypatch):
    since = datetime(2026, 10, 1)
    nov_16 = int(datetime(2026, 11, 16).timestamp())

    def handler(request):
        url = str(request.url)
        if url.endswith("/games/archives"):
            return httpx.Response(200, json={"archives": [
                "https://api.chess.com/pub/player/alperen/games/2026/10",
                "https://api.chess.com/pub/player/alperen/games/2026/11"]})
        if url.endswith("/2026/10"):
            return httpx.Response(500)
        return httpx.Response(200, json={"games": [
            chesscom_game("ok", nov_16, "alperen", "opp", "win", "resigned")]})

    use_fake_http(monkeypatch, handler)
    with pytest.raises(fetchers.PartialFetch) as info:
        fetch_chesscom("alperen", since)
    assert info.value.failed == ["2026-10"]
    assert [g["external_id"] for g in info.value.games] == ["ok"]
