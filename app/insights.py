"""Turns analyzed games into the numbers and comments shown on the page.
Everything is computed for one time control at a time, using that control's rules."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .analyzer import CATEGORY_LABELS, PHASE_LABELS
from .db import Focus, Game
from .fetchers import initial_seconds
from .pipeline import mine
from .tempo import NAMES, ORDER, RULES, TIPS, group_of, in_time_trouble


def _rate(n: int, games: int) -> float:
    return n / games if games else 0.0


def _pct_change(new: float, old: float) -> float | None:
    if old == 0:
        return None
    return (new - old) / old * 100


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def load_games(s, p) -> list[Game]:
    q = (select(Game).where(mine(p), Game.analyzed.is_(True))
         .options(selectinload(Game.mistakes)).order_by(Game.played_at.desc()))
    return list(s.scalars(q))


def tempo_tabs(games: list[Game], now: datetime) -> list[dict]:
    total, recent = Counter(), Counter()
    for g in games:
        k = group_of(g.time_class)
        total[k] += 1
        if g.played_at >= now - timedelta(days=30):
            recent[k] += 1
    return [dict(key=k, name=NAMES[k], games=total[k], recent=recent[k])
            for k in ORDER if total[k]]


def default_tempo(tabs: list[dict]) -> str | None:
    if not tabs:
        return None
    return max(tabs, key=lambda t: (t["recent"], t["games"]))["key"]


def _window(games, start, end):
    return [g for g in games if start <= g.played_at < end]


def build(s, p, tempo: str | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.utcnow()
    all_games = load_games(s, p)
    tabs = tempo_tabs(all_games, now)
    keys = [t["key"] for t in tabs]
    if tempo not in keys:
        tempo = default_tempo(tabs)
    d = {"labels": CATEGORY_LABELS, "phase_labels": PHASE_LABELS, "tabs": tabs,
         "tempo": tempo, "has_data": bool(tabs)}
    if not tabs:
        return d

    rules = RULES[tempo]
    tips = TIPS[tempo]
    d["tempo_name"], d["rules"] = NAMES[tempo], rules
    games = [g for g in all_games if group_of(g.time_class) == tempo]

    def counted(g):
        return [m for m in g.mistakes if m.win_drop >= rules["min_drop"]]

    def cats(gs) -> Counter:
        return Counter(m.category for g in gs for m in counted(g))

    end_now = now + timedelta(days=1)
    last30 = _window(games, now - timedelta(days=30), end_now)
    this_w = _window(games, now - timedelta(days=7), end_now)
    prev_w = _window(games, now - timedelta(days=14), now - timedelta(days=7))

    # Headline numbers (last 30 days)
    res = Counter(g.result for g in last30)
    m30 = [(g, m) for g in last30 for m in counted(g)]
    d["last30"] = dict(
        games=len(last30), win=res["win"], draw=res["draw"], loss=res["loss"],
        score=round((res["win"] + 0.5 * res["draw"]) / len(last30) * 100) if last30 else None,
        accuracy=_avg(g.accuracy for g in last30),
        mistakes=len(m30),
        per_game=round(_rate(len(m30), len(last30)), 2),
    )
    c30 = cats(last30)
    d["categories"] = sorted(
        [dict(key=k, label=CATEGORY_LABELS[k], count=c30.get(k, 0),
              per_game=round(_rate(c30.get(k, 0), len(last30)), 2)) for k in CATEGORY_LABELS],
        key=lambda x: -x["count"])
    top = d["categories"][0] if d["categories"][0]["count"] else None
    d["top"] = dict(top, tip=tips[top["key"]]) if top else None

    # This week vs last week
    c_this, c_prev = cats(this_w), cats(prev_w)
    d["week"] = dict(this_games=len(this_w), prev_games=len(prev_w), rows=[
        dict(label=label,
             this=round(_rate(c_this[k], len(this_w)), 2),
             prev=round(_rate(c_prev[k], len(prev_w)), 2),
             change=_pct_change(_rate(c_this[k], len(this_w)), _rate(c_prev[k], len(prev_w))),
             n=c_this[k] + c_prev[k])
        for k, label in CATEGORY_LABELS.items()])

    # Weekly trend
    weeks = []
    for w in range(12, -1, -1):
        end = now - timedelta(days=7 * w)
        start = end - timedelta(days=7)
        wg = _window(games, start, end + timedelta(seconds=1))
        weeks.append(dict(label=start.strftime("%d.%m"), games=len(wg),
                          mistakes_per_game=round(_rate(sum(len(counted(g)) for g in wg),
                                                        len(wg)), 2),
                          accuracy=_avg(g.accuracy for g in wg)))
    while weeks and weeks[0]["games"] == 0:
        weeks.pop(0)
    mx = max((w["mistakes_per_game"] for w in weeks), default=0) or 1
    for w in weeks:
        w["height"] = round(w["mistakes_per_game"] / mx * 100)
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
            if st and g.clock_after10 is not None:
                opening_use.append(max(0.0, (st - g.clock_after10) / st * 100))
        d["clock"] = dict(
            losses=len(losses),
            lost_on_time=len(lost_time),
            lost_on_time_pct=round(_rate(len(lost_time), len(losses)) * 100) if losses else None,
            lost_on_time_ok=len(lost_time_ok),
            won_on_time=len(won_time),
            trouble_pct=round(_rate(len(trouble), len(m30)) * 100) if m30 else None,
            opening_use=_avg(opening_use),
        )

    # Phases (last 30 days)
    ph = Counter(m.phase for _, m in m30)
    d["phases"] = [dict(label=PHASE_LABELS[k], count=ph.get(k, 0),
                        pct=round(_rate(ph.get(k, 0), len(m30)) * 100)) for k in PHASE_LABELS]

    # Openings in this time control, weakest first (at least 3 games)
    op = defaultdict(list)
    for g in games:
        if g.opening:
            op[(g.color, g.opening)].append(g)
    ops = []
    for (color, name), gs in op.items():
        if len(gs) < 3:
            continue
        r = Counter(g.result for g in gs)
        ops.append(dict(color="Beyaz" if color == "white" else "Siyah", name=name, games=len(gs),
                        score=round((r["win"] + 0.5 * r["draw"]) / len(gs) * 100),
                        opening_mistakes=sum(1 for g in gs for m in counted(g)
                                             if m.phase == "opening")))
    ops.sort(key=lambda x: (x["score"], -x["games"]))
    d["openings"] = ops[:8]

    # Recent mistakes that count in this time control
    recent = [m for g in games for m in counted(g)]
    recent.sort(key=lambda m: (m.game.played_at, m.ply), reverse=True)
    d["recent"] = recent[:15]

    # Focus topic, judged inside this time control
    focus = s.scalars(select(Focus).where(Focus.ended_at.is_(None))
                      .order_by(Focus.started_at.desc())).first()
    d["focus"] = None
    if focus:
        after = _window(games, focus.started_at, end_now)
        span = max(7, min(30, (now - focus.started_at).days or 7))
        before = _window(games, focus.started_at - timedelta(days=span), focus.started_at)
        ra = _rate(cats(after)[focus.category], len(after))
        rb = _rate(cats(before)[focus.category], len(before))
        ch = _pct_change(ra, rb)
        need = max(5, rules["min_week_games"])
        if len(after) < need:
            verdict = (f"Henüz erken: odaktan sonra {NAMES[tempo]}'te {len(after)} oyun var, "
                       f"en az {need} oyun lazım.")
        elif ch is None:
            verdict = "Önceki dönemde bu hatayı bu tempoda hiç yapmamıştın, karşılaştırma yapılamıyor."
        elif ch <= -20:
            verdict = f"İşe yarıyor: {NAMES[tempo]}'te oyun başına bu hata %{abs(ch):.0f} azaldı."
        elif ch >= 20:
            verdict = (f"{NAMES[tempo]}'te işe yaramamış görünüyor: oyun başına bu hata "
                       f"%{ch:.0f} arttı. Çalışma şeklini değiştirmeyi düşün.")
        else:
            verdict = f"{NAMES[tempo]}'te belirgin bir değişiklik yok, aynı seviyede."
        d["focus"] = dict(id=focus.id, label=CATEGORY_LABELS.get(focus.category, focus.category),
                          started=focus.started_at, note=focus.note, before=round(rb, 2),
                          after=round(ra, 2), before_games=len(before), after_games=len(after),
                          verdict=verdict)

    d["comments"] = _comments(d, tempo, rules)
    return d


def _comments(d, tempo, rules) -> list[str]:
    out = []
    name = NAMES[tempo]
    w = d["week"]
    need = rules["min_week_games"]
    if w["this_games"] >= need and w["prev_games"] >= need:
        for r in w["rows"]:
            if r["change"] is None or r["n"] < 8:
                continue  # too few occurrences to mean anything
            if r["change"] <= -25:
                out.append(f"{r['label']} bu hafta geçen haftaya göre %{abs(r['change']):.0f} azaldı. Güzel gidiyor.")
            elif r["change"] >= 25:
                out.append(f"{r['label']} bu hafta %{r['change']:.0f} arttı. Buna dikkat et.")
    elif w["this_games"] < need:
        out.append(f"Bu hafta {name}'te {w['this_games']} oyun var. Haftalık karşılaştırma için "
                   f"bu tempoda en az {need} oyun lazım.")

    wk = [x for x in d["weeks"] if x["accuracy"] is not None and x["games"] >= need]
    if len(wk) >= 6:
        recent = sum(x["accuracy"] for x in wk[-3:]) / 3
        older = sum(x["accuracy"] for x in wk[-6:-3]) / 3
        if recent - older >= 2:
            out.append(f"Son 3 haftada {name} isabetin {older:.1f}'den {recent:.1f}'e çıktı.")
        elif older - recent >= 2:
            out.append(f"Son 3 haftada {name} isabetin {older:.1f}'den {recent:.1f}'e düştü.")

    c = d.get("clock")
    if c:
        if c["lost_on_time"] >= 3 and c["lost_on_time_pct"] is not None and c["lost_on_time_pct"] >= 25:
            msg = (f"Son 30 günde {name} mağlubiyetlerinin %{c['lost_on_time_pct']}'i zamandan.")
            if c["lost_on_time_ok"]:
                msg += (f" Bunların {c['lost_on_time_ok']} tanesinde pozisyonun iyi ya da eşitti; "
                        "yani oyunu tahtada değil saatte kaybediyorsun.")
            out.append(msg)
        if tempo == "bullet" and c["won_on_time"] >= 3:
            out.append(f"Son 30 günde {c['won_on_time']} bullet oyununu rakibin süresi bitince kazandın. "
                       "Bullet'ta bu meşru bir silah, hızını koru.")
        if c["opening_use"] is not None:
            limit = {"bullet": 20, "blitz": 25, "rapid": 30}.get(tempo, 30)
            if c["opening_use"] > limit:
                out.append(f"{name}'te ilk 10 hamlede sürenin ortalama %{c['opening_use']:.0f}'ini "
                           "harcıyorsun. Açılışı daha hızlı oynarsan sona daha çok süre kalır.")
        if c["trouble_pct"] is not None and c["trouble_pct"] >= 35:
            out.append(f"{name} hatalarının %{c['trouble_pct']}'i zaman baskısında. Sorun bilgiden çok "
                       "saat yönetimi olabilir.")
    return out
