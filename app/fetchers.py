"""Download games from the public Chess.com and Lichess APIs (no login needed)."""
import io
import json
import logging
import re
import time
from datetime import datetime, timezone

import chess.pgn
import httpx

from .config import USER_AGENT

log = logging.getLogger("fetchers")

class PartialFetch(Exception):
    """Some monthly archives could not be downloaded. Carries the games that did arrive."""

    def __init__(self, games: list[dict], failed: list[str]):
        super().__init__(f"could not download {len(failed)} monthly archive(s): "
                         f"{', '.join(failed)}")
        self.games = games
        self.failed = failed


DRAW_CODES = {"agreed", "repetition", "stalemate", "insufficient", "50move",
              "timevsinsufficient"}


def _client() -> httpx.Client:
    return httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True)


def _get(client: httpx.Client, url: str, **kw) -> httpx.Response:
    # Chess.com asks for serial requests; back off politely on 429.
    for attempt in range(5):
        r = client.get(url, **kw)
        if r.status_code == 429:
            time.sleep(5 * (attempt + 1))
            continue
        return r
    return r


def _opening_from_pgn(pgn: str) -> tuple[str | None, str | None]:
    eco = name = None
    m = re.search(r'\[ECO "([^"]*)"\]', pgn)
    if m:
        eco = m.group(1)
    m = re.search(r'\[ECOUrl "[^"]*/openings/([^"]*)"\]', pgn)
    if m:
        name = m.group(1).replace("-", " ").strip()
        # Chess.com appends the move list to the slug ("...Defense 3.Nc3 Nf6"); keep the name part.
        name = re.split(r"\s\d+\.", name)[0].strip()
    else:
        m = re.search(r'\[Opening "([^"]*)"\]', pgn)
        if m:
            name = m.group(1)
    return eco, name


def fetch_chesscom(username: str, since: datetime) -> list[dict]:
    """Return standard-rules games ending at or after `since` (UTC, naive)."""
    out: list[dict] = []
    failed: list[str] = []
    u = username.lower()
    since_month = (since.year, since.month)
    with _client() as c:
        r = _get(c, f"https://api.chess.com/pub/player/{u}/games/archives")
        if r.status_code == 404:
            raise ValueError(f"Chess.com user not found: {username}")
        r.raise_for_status()
        for month_url in r.json().get("archives", []):
            parts = month_url.rstrip("/").split("/")
            y, m = int(parts[-2]), int(parts[-1])
            if (y, m) < since_month:
                continue
            try:
                mr = _get(c, month_url)
            except httpx.HTTPError as e:
                log.warning("chess.com archive %s failed: %s", month_url, e)
                failed.append(f"{y}-{m:02d}")
                continue
            if mr.status_code != 200:
                log.warning("chess.com archive %s -> %s", month_url, mr.status_code)
                failed.append(f"{y}-{m:02d}")
                continue
            for g in mr.json().get("games", []):
                if g.get("rules") != "chess" or not g.get("pgn"):
                    continue
                end = datetime.fromtimestamp(g["end_time"], tz=timezone.utc).replace(tzinfo=None)
                if end < since:
                    continue
                white, black = g["white"], g["black"]
                is_white = white["username"].lower() == u
                me, opp = (white, black) if is_white else (black, white)
                res = me.get("result")
                result = "win" if res == "win" else "draw" if res in DRAW_CODES else "loss"
                eco, opening = _opening_from_pgn(g["pgn"])
                out.append(dict(
                    source="chesscom",
                    external_id=g.get("uuid") or g["url"],
                    username=u,
                    url=g.get("url"),
                    played_at=end,
                    time_class=g.get("time_class", "unknown"),
                    time_control=g.get("time_control"),
                    color="white" if is_white else "black",
                    result=result,
                    my_rating=me.get("rating"),
                    opp_name=opp.get("username"),
                    opp_rating=opp.get("rating"),
                    eco=eco, opening=opening,
                    pgn=g["pgn"],
                ))
    if failed:
        raise PartialFetch(out, failed)
    return out


def fetch_lichess(username: str, since: datetime) -> list[dict]:
    out: list[dict] = []
    u = username.lower()
    since_ms = int(since.replace(tzinfo=timezone.utc).timestamp() * 1000)
    params = {"since": since_ms, "opening": "true", "pgnInJson": "true", "clocks": "true",
              "moves": "true"}
    with _client() as c:
        with c.stream("GET", f"https://lichess.org/api/games/user/{u}", params=params,
                      headers={"Accept": "application/x-ndjson"}) as r:
            if r.status_code == 404:
                raise ValueError(f"Lichess user not found: {username}")
            r.raise_for_status()
            for line in r.iter_lines():
                if not line.strip():
                    continue
                g = json.loads(line)
                if g.get("variant") != "standard" or not g.get("pgn"):
                    continue
                if g.get("status") in ("aborted", "noStart"):
                    continue
                pw, pb = g["players"]["white"], g["players"]["black"]
                wname = (pw.get("user") or {}).get("name", "").lower()
                is_white = wname == u
                me, opp = (pw, pb) if is_white else (pb, pw)
                winner = g.get("winner")
                color = "white" if is_white else "black"
                result = "draw" if not winner else ("win" if winner == color else "loss")
                op = g.get("opening") or {}
                ts = g.get("lastMoveAt") or g.get("createdAt")
                out.append(dict(
                    source="lichess",
                    external_id=g["id"],
                    username=u,
                    url=f"https://lichess.org/{g['id']}",
                    played_at=datetime.fromtimestamp(ts / 1000, tz=timezone.utc).replace(tzinfo=None),
                    time_class=g.get("speed", "unknown"),
                    time_control=(f"{g['clock']['initial']}+{g['clock']['increment']}"
                                  if g.get("clock") else None),
                    color=color,
                    result=result,
                    my_rating=me.get("rating"),
                    opp_name=(opp.get("user") or {}).get("name") or "AI",
                    opp_rating=opp.get("rating"),
                    eco=op.get("eco"), opening=op.get("name"),
                    pgn=g["pgn"],
                ))
    return out


def initial_seconds(time_control: str | None) -> float | None:
    """'180+2' -> 180, '600' -> 600, daily '1/86400' -> None."""
    if not time_control or "/" in time_control or time_control == "-":
        return None
    try:
        return float(time_control.split("+")[0])
    except ValueError:
        return None


def parse_pgn(pgn: str):
    return chess.pgn.read_game(io.StringIO(pgn))
