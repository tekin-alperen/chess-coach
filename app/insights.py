"""Turns analyzed games into the numbers and comments shown on the page.

Everything is computed for one time control at a time, using that control's rules, and only
for games inside the history window. Rates are per 100 of my moves so long and short games
weigh the same. Comments describe what was seen; they do not claim a cause, and a change is
only mentioned when it is larger than chance would easily explain."""
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .analyzer import CATEGORIES, PHASES
from .db import Focus, Game
from .fetchers import initial_seconds
from .pipeline import mine
from .tempo import ORDER, RULES, group_of, in_time_trouble
from .text import labels, t

MIN_EVENTS = 8   # occurrences needed (both periods together) before comparing two periods


def _rate(n: int, d: int) -> float:
    return n / d if d else 0.0


def _per100(n: int, moves: int) -> float:
    return round(n / moves * 100, 2) if moves else 0.0


def _pct_change(new: float, old: float) -> float | None:
    if old == 0:
        return None
    return (new - old) / old * 100


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def compare(c1: int, m1: int, c2: int, m2: int) -> dict:
    """Compare two counts over different numbers of moves (period 1 = recent).
    If the rate were the same in both periods, c1 would follow Binomial(c1+c2, m1/(m1+m2));
    z says how far the observed c1 is from that. |z| >= 2 is treated as a real difference."""
    n = c1 + c2
    r1, r2 = _per100(c1, m1), _per100(c2, m2)
    out = dict(recent=r1, earlier=r2, change=_pct_change(r1, r2), events=n, z=None,
               verdict="few")
    if n < MIN_EVENTS or not m1 or not m2:
        return out
    p = m1 / (m1 + m2)
    sd = math.sqrt(n * p * (1 - p))
    z = (c1 - n * p) / sd if sd else 0.0
    out["z"] = round(z, 2)
    out["verdict"] = "less" if z <= -2 else "more" if z >= 2 else "same"
    return out


def load_games(s, p, since: datetime) -> list[Game]:
    q = (select(Game).where(mine(p), Game.analyzed.is_(True), Game.played_at >= since)
         .options(selectinload(Game.mistakes)).order_by(Game.played_at.desc()))
    return list(s.scalars(q))


def tempo_tabs(games: list[Game], now: datetime) -> list[dict]:
    total, recent = Counter(), Counter()
    for g in games:
        k = group_of(g.time_class)
        total[k] += 1
        if g.played_at >= now - timedelta(days=30):
            recent[k] += 1
    return [dict(key=k, name=t(f"tempo.{k}"), games=total[k], recent=recent[k])
            for k in ORDER if total[k]]


def default_tempo(tabs: list[dict]) -> str | None:
    if not tabs:
        return None
    return max(tabs, key=lambda t: (t["recent"], t["games"]))["key"]


def _window(games, start, end):
    return [g for g in games if start <= g.played_at < end]


def severity_counts(mistakes) -> dict:
    c = Counter(m.severity for m in mistakes)
    return dict(total=len(mistakes), blunder=c["blunder"], mistake=c["mistake"],
                inaccuracy=c["inaccuracy"])


def build(s, p, tempo: str | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.utcnow()
    all_games = load_games(s, p, now - timedelta(days=p.history_days))
    tabs = tempo_tabs(all_games, now)
    keys = [t["key"] for t in tabs]
    if tempo not in keys:
        tempo = default_tempo(tabs)
    category_labels = labels("category", CATEGORIES)
    d = {"labels": category_labels, "phase_labels": labels("phase", PHASES), "tabs": tabs,
         "tempo": tempo, "has_data": bool(tabs)}
    if not tabs:
        return d

    rules = RULES[tempo]
    d["tempo_name"], d["rules"] = t(f"tempo.{tempo}"), rules
    d["intro"] = t(f"tempo_intro.{tempo}")
    games = [g for g in all_games if group_of(g.time_class) == tempo]

    def counted(g):
        return [m for m in g.mistakes if m.win_drop >= rules["min_drop"]]

    def cats(gs) -> Counter:
        return Counter(m.category for g in gs for m in counted(g))

    def moves(gs) -> int:
        return sum(g.my_moves or 0 for g in gs)

    end_now = now + timedelta(days=1)
    last30 = _window(games, now - timedelta(days=30), end_now)
    this_w = _window(games, now - timedelta(days=7), end_now)
    prev_w = _window(games, now - timedelta(days=14), now - timedelta(days=7))
    mv30 = moves(last30)

    # Headline numbers (last 30 days)
    res = Counter(g.result for g in last30)
    m30 = [(g, m) for g in last30 for m in counted(g)]
    d["last30"] = dict(
        games=len(last30), moves=mv30, win=res["win"], draw=res["draw"], loss=res["loss"],
        accuracy=_avg(g.accuracy for g in last30),
        mistakes=len(m30),
        per100=_per100(len(m30), mv30),
    )
    c30 = cats(last30)
    d["categories"] = sorted(
        [dict(key=k, label=category_labels[k], count=c30.get(k, 0),
              per100=_per100(c30.get(k, 0), mv30)) for k in CATEGORIES],
        key=lambda x: -x["count"])
    # The most common *concrete* motif; "no clear motif" is not something to drill.
    concrete = [c for c in d["categories"] if c["key"] != "unclassified" and c["count"]]
    top = concrete[0] if concrete else None
    d["top"] = dict(top, tip=t(f"tip.{tempo}.{top['key']}")) if top else None

    # This week vs last week, per 100 moves
    c_this, c_prev = cats(this_w), cats(prev_w)
    mt, mp = moves(this_w), moves(prev_w)
    d["week"] = dict(this_games=len(this_w), prev_games=len(prev_w), rows=[
        dict(key=k, label=label, **compare(c_this[k], mt, c_prev[k], mp))
        for k, label in category_labels.items()])

    # Weekly trend
    weeks = []
    for w in range(12, -1, -1):
        end = now - timedelta(days=7 * w)
        start = end - timedelta(days=7)
        wg = _window(games, start, end + timedelta(seconds=1))
        weeks.append(dict(label=start.strftime(t("format.week")), games=len(wg),
                          per100=_per100(sum(len(counted(g)) for g in wg), moves(wg)),
                          accuracy=_avg(g.accuracy for g in wg)))
    while weeks and weeks[0]["games"] == 0:
        weeks.pop(0)
    mx = max((w["per100"] for w in weeks), default=0) or 1
    for w in weeks:
        w["height"] = round(w["per100"] / mx * 100)
    d["weeks"] = weeks

    # Clock handling (not for daily games)
    d["clock"] = None
    if rules["has_clock"]:
        losses = [g for g in last30 if g.result == "loss"]
        lost_time = [g for g in losses if g.termination == "time"]
        lost_time_ok = [g for g in lost_time if g.final_eval is not None and g.final_eval >= -150]
        won_time = [g for g in last30 if g.result == "win" and g.termination == "time"]
        trouble = [m for g, m in m30
                   if in_time_trouble(tempo, m.clock_left, initial_seconds(g.time_control))]
        opening_use = []
        for g in last30:
            st = initial_seconds(g.time_control)
            if st and g.opening_spent is not None:
                opening_use.append(min(100.0, g.opening_spent / st * 100))
        d["clock"] = dict(
            losses=len(losses),
            lost_on_time=len(lost_time),
            lost_on_time_pct=round(_rate(len(lost_time), len(losses)) * 100) if losses else None,
            lost_on_time_ok=len(lost_time_ok),
            won_on_time=len(won_time),
            trouble_pct=round(_rate(len(trouble), len(m30)) * 100) if m30 else None,
            opening_use=_avg(opening_use),
            opening_use_games=len(opening_use),
        )

    # Phases (last 30 days)
    ph = Counter(m.phase for _, m in m30)
    d["phases"] = [dict(label=d["phase_labels"][k], count=ph.get(k, 0),
                        pct=round(_rate(ph.get(k, 0), len(m30)) * 100)) for k in PHASES]

    # Openings: judged by the position you reach after your 10th move, not by the result.
    op = defaultdict(list)
    for g in games:
        if g.opening and g.opening_eval is not None:
            op[(g.color, g.opening)].append(g)
    ops = []
    for (color, name), gs in op.items():
        if len(gs) < 3:
            continue
        r = Counter(g.result for g in gs)
        ops.append(dict(color=t(f"color.{color}"), name=name, games=len(gs),
                        eval=round(sum(g.opening_eval for g in gs) / len(gs) / 100, 1),
                        score=round((r["win"] + 0.5 * r["draw"]) / len(gs) * 100)))
    ops.sort(key=lambda x: (x["eval"], -x["games"]))
    d["openings"] = [o for o in ops if o["eval"] < 0][:8]

    # Recent mistakes that count in this time control
    recent = [m for g in games for m in counted(g)]
    recent.sort(key=lambda m: (m.game.played_at, m.ply), reverse=True)
    d["recent"] = recent[:15]

    # Focus topic, compared inside this time control
    focus = s.scalars(select(Focus).where(Focus.ended_at.is_(None))
                      .order_by(Focus.started_at.desc())).first()
    d["focus"] = None
    if focus:
        d["focus"] = _focus(focus, games, counted, moves, now, end_now, tempo, rules,
                            category_labels)

    d["comments"] = _comments(d, tempo, rules)
    return d


def _focus(focus, games, counted, moves, now, end_now, tempo, rules, category_labels) -> dict:
    name = t(f"tempo.{tempo}")
    label = category_labels.get(focus.category)
    base = dict(id=focus.id, label=label or focus.category, started=focus.started_at,
                note=focus.note)
    if label is None:
        return dict(base, verdict=t("focus.old_label"), before=None, after=None,
                    before_games=0, after_games=0)
    after = _window(games, focus.started_at, end_now)
    span = max(7, min(30, (now - focus.started_at).days or 7))
    before = _window(games, focus.started_at - timedelta(days=span), focus.started_at)
    ca = sum(1 for g in after for m in counted(g) if m.category == focus.category)
    cb = sum(1 for g in before for m in counted(g) if m.category == focus.category)
    cmp = compare(ca, moves(after), cb, moves(before))
    need = max(5, rules["min_week_games"])
    if len(after) < need or len(before) < need:
        verdict = t("focus.too_few_games", tempo=name, need=need, before=len(before),
                    after=len(after))
        return dict(base, verdict=verdict, before=None, after=None,
                    before_games=len(before), after_games=len(after))
    else:
        verdict = t(f"focus.{cmp['verdict']}", tempo=name)
    return dict(base, verdict=verdict, before=cmp["earlier"], after=cmp["recent"],
                before_games=len(before), after_games=len(after))


def _comments(d, tempo, rules) -> list[str]:
    out = []
    name = t(f"tempo.{tempo}")
    w = d["week"]
    need = rules["min_week_games"]
    if w["this_games"] >= need and w["prev_games"] >= need:
        for r in w["rows"]:
            if r.get("verdict") in ("less", "more"):
                out.append(t(f"comment.week_{r['verdict']}", label=r["label"],
                             earlier=r["earlier"], recent=r["recent"]))
    elif w["this_games"] < need:
        out.append(t("comment.week_few_games", games=w["this_games"], tempo=name, need=need))

    wk = [x for x in d["weeks"] if x["accuracy"] is not None and x["games"] >= need]
    if len(wk) >= 6:
        recent = sum(x["accuracy"] for x in wk[-3:]) / 3
        older = sum(x["accuracy"] for x in wk[-6:-3]) / 3
        if recent - older >= 2:
            out.append(t("comment.accuracy_up", tempo=name, old=f"{older:.1f}", new=f"{recent:.1f}"))
        elif older - recent >= 2:
            out.append(t("comment.accuracy_down", tempo=name, old=f"{older:.1f}", new=f"{recent:.1f}"))

    c = d.get("clock")
    if c:
        if c["lost_on_time"] >= 3 and c["lost_on_time_pct"] is not None and c["lost_on_time_pct"] >= 25:
            msg = t("comment.lost_on_time", pct=c["lost_on_time_pct"], tempo=name)
            if c["lost_on_time_ok"]:
                msg += t("comment.lost_on_time_ok", n=c["lost_on_time_ok"])
            out.append(msg)
        if tempo == "bullet" and c["won_on_time"] >= 3:
            out.append(t("comment.won_on_time", n=c["won_on_time"]))
        if c["opening_use"] is not None and c.get("opening_use_games", 0) >= need:
            limit = {"bullet": 20, "blitz": 25, "rapid": 30}.get(tempo, 30)
            if c["opening_use"] > limit:
                out.append(t("comment.opening_time", tempo=name, pct=f"{c['opening_use']:.0f}"))
        if c["trouble_pct"] is not None and c["trouble_pct"] >= 35:
            out.append(t("comment.time_trouble", pct=c["trouble_pct"], tempo=name))
    return out
