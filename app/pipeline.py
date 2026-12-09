"""Daily job: fetch new games, then analyze those not analyzed yet.
Run by hand with:  python -m app.pipeline"""
import logging
import threading
from datetime import datetime, timedelta

from sqlalchemy import func, or_, and_, select

from .analyzer import analyze_pgn, open_engine
from .db import Game, Mistake, SessionLocal, get_profile, init_db
from .fetchers import fetch_chesscom, fetch_lichess

log = logging.getLogger("pipeline")
_lock = threading.Lock()
status = {"running": False, "message": "", "started": None, "finished": None, "errors": []}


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
            status["message"] = f"{source}: oyunlar indiriliyor"
            attr = f"{source}_fetched_from"
            fetched_from = getattr(p, attr)
            since = _since(s, source, user, cutoff, fetched_from)
            try:
                games = fn(user, since)
            except Exception as e:  # keep going with the other site
                log.exception("fetch failed")
                status["errors"].append(f"{source}: {e}")
                continue
            setattr(p, attr, since if fetched_from is None else min(fetched_from, since))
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
        ids = list(s.scalars(select(Game.id).where(mine(p), Game.analyzed.is_(False),
                                                   Game.analysis_failed.is_(False))
                             .order_by(Game.played_at.desc())))
    if max_games:
        ids = ids[:max_games]
    if not ids:
        return 0
    engine = open_engine()
    try:
        for n, gid in enumerate(ids, 1):
            status["message"] = f"Analiz: {n}/{len(ids)} oyun"
            with SessionLocal() as s:
                g = s.get(Game, gid)
                try:
                    r = analyze_pgn(g.pgn, g.color, engine, g.time_control)
                except Exception as e:
                    log.warning("analysis failed for %s: %s", gid, e)
                    g.analysis_failed = True
                    s.commit()
                    if "engine" in str(e).lower():
                        engine.quit()
                        engine = open_engine()
                    continue
                g.mistakes.clear()
                for m in r["mistakes"]:
                    g.mistakes.append(Mistake(**m))
                g.my_moves, g.avg_cp_loss, g.accuracy = r["my_moves"], r["avg_cp_loss"], r["accuracy"]
                g.analyzed = True
                s.commit()
                done += 1
    finally:
        engine.quit()
    return done


def run_sync() -> None:
    if not _lock.acquire(blocking=False):
        return
    status.update(running=True, started=datetime.utcnow(), errors=[], message="Başlıyor")
    try:
        added = fetch_new()
        analyzed = analyze_pending()
        with SessionLocal() as s:
            get_profile(s).last_sync = datetime.utcnow()
            s.commit()
        status["message"] = f"Bitti: {added} yeni oyun, {analyzed} oyun analiz edildi"
    except Exception as e:
        log.exception("sync failed")
        status["errors"].append(str(e))
        status["message"] = "Hata ile bitti"
    finally:
        status.update(running=False, finished=datetime.utcnow())
        _lock.release()


def run_sync_in_background() -> bool:
    if status["running"]:
        return False
    threading.Thread(target=run_sync, daemon=True).start()
    return True


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db()
    run_sync()
    print(status["message"], status["errors"])
