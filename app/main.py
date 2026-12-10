import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from . import config, insights
from .analyzer import ANALYSIS_VERSION, CATEGORIES, PHASES
from .insights import severity_counts
from .config import ENABLE_SCHEDULER, SYNC_HOUR_UTC
from .db import Focus, Game, SessionLocal, get_profile, init_db, my_usernames
from .tempo import RULES, group_of
from .text import labels, t
from .pipeline import has_pending, mine, run_sync, run_sync_in_background, status

logging.basicConfig(level=logging.INFO)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["fenlink"] = (
    lambda fen, color="white": "https://lichess.org/analysis/standard/"
    + fen.replace(" ", "_") + f"?color={color}")

scheduler = BackgroundScheduler(timezone="UTC")


@asynccontextmanager
async def lifespan(app):
    init_db()
    with SessionLocal() as s:
        p = get_profile(s)
        # First start, or a username in profile.json is new/changed: fetch right away.
        never_fetched = ((p.chesscom_username and p.chesscom_fetched_from is None)
                         or (p.lichess_username and p.lichess_fetched_from is None))
        # Also resume if a previous run stopped with games still waiting for analysis.
        if never_fetched or has_pending(s, p):
            run_sync_in_background(delay=20)  # let the server finish starting first
    if ENABLE_SCHEDULER:
        scheduler.add_job(run_sync, "cron", hour=SYNC_HOUR_UTC, minute=0, id="daily",
                          replace_existing=True, max_instances=1, coalesce=True)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(lifespan=lifespan)


def _helpers() -> dict:
    """Text and formatting functions for the templates."""
    def label(prefix: str, key: str | None) -> str:
        text = t(f"{prefix}.{key}")
        return key if text == f"{prefix}.{key}" else text  # unknown value: show it as is

    return dict(
        t=t,
        dt=lambda d: d.strftime(t("format.datetime")) if d else "-",
        date=lambda d: d.strftime(t("format.date")) if d else "-",
        pct=lambda v: t("percent", value=v),
        n_games=lambda n: t("n_games_one" if n == 1 else "n_games", n=n),
        tc_label=lambda k: label("time_class", k),
        res=lambda k: label("result", k),
        color=lambda c: label("color", c),
        evidence=evidence_text,
        help=lambda k: label("category_help", k),
    )


def evidence_text(m) -> str:
    """What the engine line shows for a marked move, in words."""
    if not m.evidence:
        return ""
    line = m.best_line if m.evidence in ("mate_missed", "material_missed") else m.refutation_line
    points = abs(m.material_swing) if m.material_swing is not None else ""
    return t(f"evidence.{m.evidence}", line=line or "", points=points)


def _page(request, name, **ctx):
    return templates.TemplateResponse(
        request, name, {"status": status, "read_only": config.READ_ONLY, **_helpers(), **ctx})


def writable() -> None:
    """Blocks actions that change data when the app runs as a read-only demo."""
    if config.READ_ONLY:
        raise HTTPException(status_code=403, detail="This demo is read-only.")


@app.get("/health")
def health():
    return {"ok": True, "analysis_version": ANALYSIS_VERSION}


@app.get("/status")
def sync_status():
    return JSONResponse({k: (v.isoformat() if isinstance(v, datetime) else v)
                         for k, v in status.items()})


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, tc: str | None = None):
    with SessionLocal() as s:
        p = get_profile(s)
        if not my_usernames(p):
            return HTMLResponse(t("error.no_username"), status_code=500)
        window = (mine(p), Game.played_at >= datetime.utcnow() - timedelta(days=p.history_days))
        total = s.scalar(select(func.count()).select_from(Game).where(*window))
        analyzed = s.scalar(select(func.count()).select_from(Game)
                            .where(*window, Game.analyzed.is_(True)))
        failed = s.scalar(select(func.count()).select_from(Game)
                          .where(*window, Game.analysis_failed.is_(True)))
        data = insights.build(s, p, tempo=tc)
        pending = s.scalar(select(func.count()).select_from(Game).where(
            *window, Game.analysis_version < ANALYSIS_VERSION, Game.analysis_failed.is_(False)))
        return _page(request, "dashboard.html", p=p, d=data, total=total, analyzed=analyzed,
                     failed=failed, categories=labels("category", CATEGORIES),
                     sync_hour=SYNC_HOUR_UTC, pending=pending)


@app.post("/sync", dependencies=[Depends(writable)])
def sync_now(tc: str = Form("")):
    run_sync_in_background()
    return RedirectResponse(f"/?tc={tc}" if tc else "/", status_code=303)


@app.post("/focus", dependencies=[Depends(writable)])
def focus_start(category: str = Form(...), note: str = Form(""), tc: str = Form("")):
    back = f"/?tc={tc}" if tc else "/"
    if category not in CATEGORIES:
        return RedirectResponse(back, status_code=303)
    with SessionLocal() as s:
        now = datetime.utcnow()
        for f in s.scalars(select(Focus).where(Focus.ended_at.is_(None))):
            f.ended_at = now
        s.add(Focus(category=category, started_at=now, note=note.strip() or None))
        s.commit()
    return RedirectResponse(back, status_code=303)


@app.post("/focus/end", dependencies=[Depends(writable)])
def focus_end(tc: str = Form("")):
    with SessionLocal() as s:
        for f in s.scalars(select(Focus).where(Focus.ended_at.is_(None))):
            f.ended_at = datetime.utcnow()
        s.commit()
    return RedirectResponse(f"/?tc={tc}" if tc else "/", status_code=303)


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
        sev = {g.id: severity_counts(g.mistakes) for g in games}
        return _page(request, "games.html", games=games, sev=sev, page=page,
                     pages=max(1, -(-total // per)), total=total, tc=tc, result=result, tcs=tcs)


@app.get("/games/{gid}", response_class=HTMLResponse)
def game_detail(request: Request, gid: int):
    with SessionLocal() as s:
        g = s.get(Game, gid, options=[selectinload(Game.mistakes)])
        if g is None:
            return RedirectResponse("/games", status_code=303)
        grp = group_of(g.time_class)
        return _page(request, "game.html", g=g, labels=labels("category", CATEGORIES),
                     phases=labels("phase", PHASES), tempo_name=t(f"tempo.{grp}"),
                     min_drop=RULES[grp]["min_drop"], sev=severity_counts(g.mistakes))
