import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from . import insights
from .analyzer import CATEGORY_LABELS, PHASE_LABELS
from .config import ENABLE_SCHEDULER, SYNC_HOUR_UTC
from .db import Focus, Game, SessionLocal, get_profile, init_db, my_usernames
from .pipeline import mine, run_sync, run_sync_in_background, status

logging.basicConfig(level=logging.INFO)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["fenlink"] = (
    lambda fen, color="white": "https://lichess.org/analysis/standard/"
    + fen.replace(" ", "_") + f"?color={color}")
templates.env.filters["dt"] = lambda d: d.strftime("%d.%m.%Y %H:%M") if d else "-"
templates.env.filters["d"] = lambda d: d.strftime("%d.%m.%Y") if d else "-"
TC_LABELS = {"bullet": "Bullet", "blitz": "Blitz", "rapid": "Rapid", "classical": "Klasik",
             "daily": "Günlük", "correspondence": "Yazışmalı", "ultraBullet": "UltraBullet"}
templates.env.filters["tc"] = lambda k: TC_LABELS.get(k, k)
RESULT_LABELS = {"win": "Kazandı", "loss": "Kaybetti", "draw": "Berabere"}
templates.env.filters["res"] = lambda k: RESULT_LABELS.get(k, k)

scheduler = BackgroundScheduler(timezone="UTC")


@asynccontextmanager
async def lifespan(app):
    init_db()
    if ENABLE_SCHEDULER:
        scheduler.add_job(run_sync, "cron", hour=SYNC_HOUR_UTC, minute=0, id="daily",
                          replace_existing=True, max_instances=1, coalesce=True)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(lifespan=lifespan)


def _page(request, name, **ctx):
    return templates.TemplateResponse(request, name, {"status": status, **ctx})


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/status")
def sync_status():
    return JSONResponse({k: (v.isoformat() if isinstance(v, datetime) else v)
                         for k, v in status.items()})


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    with SessionLocal() as s:
        p = get_profile(s)
        if not my_usernames(p):
            return RedirectResponse("/settings", status_code=303)
        total = s.scalar(select(func.count()).select_from(Game).where(mine(p)))
        analyzed = s.scalar(select(func.count()).select_from(Game)
                            .where(mine(p), Game.analyzed.is_(True)))
        data = insights.build(s, p)
        return _page(request, "dashboard.html", p=p, d=data, total=total, analyzed=analyzed,
                     categories=CATEGORY_LABELS, sync_hour=SYNC_HOUR_UTC)


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0):
    with SessionLocal() as s:
        return _page(request, "settings.html", p=get_profile(s), saved=saved)


@app.post("/settings")
def settings_save(chesscom_username: str = Form(""), lichess_username: str = Form(""),
                  history_days: int = Form(90)):
    with SessionLocal() as s:
        p = get_profile(s)
        cc, li = chesscom_username.strip() or None, lichess_username.strip() or None
        if (cc or "").lower() != (p.chesscom_username or "").lower():
            p.chesscom_fetched_from = None
        if (li or "").lower() != (p.lichess_username or "").lower():
            p.lichess_fetched_from = None
        p.chesscom_username, p.lichess_username = cc, li
        p.history_days = max(7, min(730, history_days))
        s.commit()
        has_user = bool(my_usernames(p))
    if has_user:
        run_sync_in_background()
        return RedirectResponse("/", status_code=303)
    return RedirectResponse("/settings?saved=1", status_code=303)


@app.post("/sync")
def sync_now():
    run_sync_in_background()
    return RedirectResponse("/", status_code=303)


@app.post("/focus")
def focus_start(category: str = Form(...), note: str = Form("")):
    if category not in CATEGORY_LABELS:
        return RedirectResponse("/", status_code=303)
    with SessionLocal() as s:
        now = datetime.utcnow()
        for f in s.scalars(select(Focus).where(Focus.ended_at.is_(None))):
            f.ended_at = now
        s.add(Focus(category=category, started_at=now, note=note.strip() or None))
        s.commit()
    return RedirectResponse("/", status_code=303)


@app.post("/focus/end")
def focus_end():
    with SessionLocal() as s:
        for f in s.scalars(select(Focus).where(Focus.ended_at.is_(None))):
            f.ended_at = datetime.utcnow()
        s.commit()
    return RedirectResponse("/", status_code=303)


@app.get("/games", response_class=HTMLResponse)
def games_list(request: Request, page: int = 1, tc: str = "", result: str = ""):
    per = 50
    with SessionLocal() as s:
        p = get_profile(s)
        q = select(Game).where(mine(p))
        if tc:
            q = q.where(Game.time_class == tc)
        if result:
            q = q.where(Game.result == result)
        total = s.scalar(select(func.count()).select_from(q.subquery()))
        games = list(s.scalars(q.options(selectinload(Game.mistakes))
                               .order_by(Game.played_at.desc())
                               .offset((page - 1) * per).limit(per)))
        tcs = list(s.scalars(select(Game.time_class).where(mine(p)).distinct()))
        return _page(request, "games.html", games=games, page=page,
                     pages=max(1, -(-total // per)), total=total, tc=tc, result=result, tcs=tcs)


@app.get("/games/{gid}", response_class=HTMLResponse)
def game_detail(request: Request, gid: int):
    with SessionLocal() as s:
        g = s.get(Game, gid, options=[selectinload(Game.mistakes)])
        if g is None:
            return RedirectResponse("/games", status_code=303)
        return _page(request, "game.html", g=g, labels=CATEGORY_LABELS, phases=PHASE_LABELS)
