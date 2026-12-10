"""Daily job: fetch new games, then analyze those not analyzed yet.
Run by hand with:  python -m app.pipeline"""
import logging
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import func, or_, and_, select

from .analyzer import ANALYSIS_VERSION, analyze_pgn, close_engine, open_engine
from .db import Game, Mistake, SessionLocal, get_profile, init_db
from .fetchers import PartialFetch, fetch_chesscom, fetch_lichess
from .text import t

MAX_ATTEMPTS = 3  # a game that fails this many runs in a row is set aside

log = logging.getLogger("pipeline")
_lock = threading.Lock()
status = {"running": False, "message": "", "started": None, "finished": None, "errors": [],
          "failed_games": 0}


def _msg(key: str, **args) -> str:
    return t(f"status.{key}", **args)


def err_text(e: BaseException) -> str:
    msg = str(e).strip()
    return f"{type(e).__name__}: {msg}" if msg else type(e).__name__


def has_pending(s, p) -> bool:
    return s.scalar(select(func.count()).select_from(Game).where(
        mine(p), _needs_analysis())) > 0


def _needs_analysis():
    # New games, and games analyzed by an older version of the analysis.
    return and_(Game.analysis_failed.is_(False),
                or_(Game.analyzed.is_(False), Game.analysis_version < ANALYSIS_VERSION))


def mine(p):
    """SQL filter for games that belong to the usernames currently in settings."""
    conds = []
    if p.chesscom_username:
        conds.append(and_(Game.source == "chesscom", Game.username == p.chesscom_username.lower()))
    if p.lichess_username:
        conds.append(and_(Game.source == "lichess", Game.username == p.lichess_username.lower()))
    return or_(*conds) if conds else Game.id == -1


def _since(s, source: str, username: str, cutoff: datetime,
           fetched_from: datetime | None) -> datetime:
    # The full history window is not downloaded yet (first run or the window grew).
    if fetched_from is None or cutoff < fetched_from - timedelta(days=1):
        return cutoff
    newest = s.scalar(select(func.max(Game.played_at)).where(
        Game.source == source, Game.username == username.lower()))
    if newest is None:
        return max(cutoff, fetched_from)
    return max(cutoff, newest - timedelta(days=1))


def fetch_new() -> int:
    added = 0
    with SessionLocal() as s:
        p = get_profile(s)
        cutoff = datetime.utcnow() - timedelta(days=p.history_days)
        jobs = []
        if p.chesscom_username:
            jobs.append(("chesscom", p.chesscom_username, fetch_chesscom))
        if p.lichess_username:
            jobs.append(("lichess", p.lichess_username, fetch_lichess))
        for source, user, fn in jobs:
            status["message"] = _msg("downloading",
                                     source="Chess.com" if source == "chesscom" else "Lichess")
            attr = f"{source}_fetched_from"
            fetched_from = getattr(p, attr)
            since = _since(s, source, user, cutoff, fetched_from)
            complete = True
            try:
                games = fn(user, since)
            except PartialFetch as e:
                # Keep what arrived, but do not mark the window as downloaded: the next run
                # fetches the whole window again so the missing months are filled in.
                log.warning("partial fetch from %s: %s", source, e)
                status["errors"].append(f"{source}: {e}")
                games, complete = e.games, False
            except Exception as e:  # keep going with the other site
                log.exception("fetch failed")
                status["errors"].append(f"{source}: {err_text(e)}")
                continue
            if complete:
                setattr(p, attr, since if fetched_from is None else min(fetched_from, since))
            else:
                setattr(p, attr, None)
            existing = set(s.scalars(select(Game.external_id).where(Game.source == source)))
            for g in games:
                if g["external_id"] in existing:
                    continue
                s.add(Game(**g))
                existing.add(g["external_id"])
                added += 1
            s.commit()
    return added


def analyze_pending(max_games: int | None = None) -> int:
    done = 0
    with SessionLocal() as s:
        p = get_profile(s)
        # Never-analyzed games first, then re-analysis of older ones; newest first.
        ids = list(s.scalars(select(Game.id).where(mine(p), _needs_analysis())
                             .order_by(Game.analyzed, Game.played_at.desc())))
    if max_games:
        ids = ids[:max_games]
    if not ids:
        return 0
    engine = open_engine()
    try:
        for n, gid in enumerate(ids, 1):
            status["message"] = _msg("analyzing", n=n, total=len(ids))
            with SessionLocal() as s:
                g = s.get(Game, gid)
                try:
                    r = analyze_pgn(g.pgn, g.color, engine, g.time_control,
                                    time_class=g.time_class)
                except Exception as e:
                    log.warning("analysis failed for game %s: %s", gid, err_text(e))
                    # Try again on later runs; give up only after repeated failures.
                    g.analysis_attempts = (g.analysis_attempts or 0) + 1
                    g.last_error = err_text(e)[:200]
                    g.analysis_failed = g.analysis_attempts >= MAX_ATTEMPTS
                    s.commit()
                    status["failed_games"] = status.get("failed_games", 0) + 1
                    # The engine may be stuck or dead after a failure; start a fresh one.
                    close_engine(engine)
                    engine = open_engine()
                    continue
                g.mistakes.clear()
                for m in r["mistakes"]:
                    g.mistakes.append(Mistake(**m))
                g.my_moves, g.avg_cp_loss, g.accuracy = r["my_moves"], r["avg_cp_loss"], r["accuracy"]
                g.termination, g.final_eval = r["termination"], r["final_eval"]
                g.clock_end = r["clock_end"]
                g.opening_spent, g.opening_eval = r["opening_spent"], r["opening_eval"]
                g.analysis_attempts, g.last_error = 0, None
                g.analysis_version = ANALYSIS_VERSION
                g.analyzed = True
                s.commit()
                done += 1
    finally:
        close_engine(engine)
    return done


def run_sync() -> None:
    if not _lock.acquire(blocking=False):
        return
    status.update(running=True, started=datetime.utcnow(), errors=[], message=_msg("starting"),
                  failed_games=0)
    try:
        added = fetch_new()
        analyzed = analyze_pending()
        with SessionLocal() as s:
            p = get_profile(s)
            p.last_attempt = datetime.utcnow()
            # "Last sync" only moves when every download and analysis went through.
            if not status["errors"] and not status["failed_games"]:
                p.last_sync = p.last_attempt
            s.commit()
        msg = _msg("done", added=added, analyzed=analyzed)
        if status["failed_games"]:
            msg += _msg("retry_later", n=status["failed_games"])
        status["message"] = msg
    except Exception as e:
        log.exception("sync failed")
        status["errors"].append(err_text(e))
        status["message"] = _msg("failed")
    finally:
        status.update(running=False, finished=datetime.utcnow())
        _lock.release()


def run_sync_in_background(delay: float = 0) -> bool:
    if status["running"]:
        return False

    def go():
        if delay:
            time.sleep(delay)
        run_sync()
    threading.Thread(target=go, daemon=True).start()
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db()
    run_sync()
    print(status["message"], status["errors"])
