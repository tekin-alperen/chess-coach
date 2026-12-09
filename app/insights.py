"""Turns analyzed games into the numbers and comments shown on the page."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .analyzer import CATEGORY_LABELS, PHASE_LABELS
from .db import Focus, Game
from .pipeline import mine

TIPS = {
    "hanging_piece": "Hamleyi oynamadan önce son bir kez sor: bu hamleden sonra hangi taşım "
                     "korumasız kalıyor, gittiği kareyi rakip alabilir mi?",
    "missed_threat": "Rakip her hamle yaptığında önce 'bu hamle neyi tehdit ediyor?' diye bak. "
                     "Şah, taş alma ve saldırı olasılıklarını kendi planından önce kontrol et.",
    "missed_tactic": "Her hamlede önce zorlayıcı hamlelere bak: şah çekmeler, taş almalar, "
                     "tehditler. Günde 15 dakika taktik bulmacası bu kategoriyi en hızlı düzeltir.",
    "opening_error": "Ezber yerine ilk 10 hamlede üç kurala uy: merkez, taş gelişimi, rok. "
                     "Aynı taşı iki kez oynamadan önce iki kez düşün.",
    "middlegame_plan": "Plan bulamadığında rakibin en zayıf noktasını ara ve kendi en kötü "
                       "duran taşını daha iyi bir kareye götür.",
    "endgame_error": "Oyun sonunda şahını aktif kullan ve piyon yarışlarını hesapla. "
                     "Acele etme, önce rakibin karşı oyununu kes.",
}


TC_NAMES = {"bullet": "Bullet", "blitz": "Blitz", "rapid": "Rapid", "classical": "Klasik",
            "daily": "Günlük", "correspondence": "Yazışmalı"}


def _rate(n: int, games: int) -> float:
    return n / games if games else 0.0


def _pct_change(new: float, old: float) -> float | None:
    if old == 0:
        return None
    return (new - old) / old * 100


def load_games(s, p) -> list[Game]:
    q = (select(Game).where(mine(p), Game.analyzed.is_(True))
         .options(selectinload(Game.mistakes)).order_by(Game.played_at.desc()))
    return list(s.scalars(q))


def _window(games, start, end):
    return [g for g in games if start <= g.played_at < end]


def _cat_counts(games) -> Counter:
    c = Counter()
    for g in games:
        for m in g.mistakes:
            c[m.category] += 1
    return c


def build(s, p, now: datetime | None = None) -> dict:
    now = now or datetime.utcnow()
    games = load_games(s, p)
    d = {"labels": CATEGORY_LABELS, "phase_labels": PHASE_LABELS, "has_data": bool(games)}
    if not games:
        return d

    last30 = _window(games, now - timedelta(days=30), now + timedelta(days=1))
    this_w = _window(games, now - timedelta(days=7), now + timedelta(days=1))
    prev_w = _window(games, now - timedelta(days=14), now - timedelta(days=7))

    # Headline numbers (last 30 days)
    res = Counter(g.result for g in last30)
    accs = [g.accuracy for g in last30 if g.accuracy is not None]
    cats30 = _cat_counts(last30)
    d["last30"] = dict(
        games=len(last30), win=res["win"], draw=res["draw"], loss=res["loss"],
        accuracy=round(sum(accs) / len(accs), 1) if accs else None,
        blunders=sum(1 for g in last30 for m in g.mistakes if m.severity == "blunder"),
    )
    d["categories"] = [
        dict(key=k, label=CATEGORY_LABELS[k], count=cats30.get(k, 0),
             per_game=round(_rate(cats30.get(k, 0), len(last30)), 2))
        for k in CATEGORY_LABELS
    ]
    d["categories"].sort(key=lambda x: -x["count"])
    top = d["categories"][0] if d["categories"] and d["categories"][0]["count"] else None
    d["top"] = dict(top, tip=TIPS[top["key"]]) if top else None

    # This week vs last week
    c_this, c_prev = _cat_counts(this_w), _cat_counts(prev_w)
    rows = []
    for k, label in CATEGORY_LABELS.items():
        a, b = _rate(c_this[k], len(this_w)), _rate(c_prev[k], len(prev_w))
        rows.append(dict(label=label, this=round(a, 2), prev=round(b, 2),
                         change=_pct_change(a, b)))
    d["week"] = dict(this_games=len(this_w), prev_games=len(prev_w), rows=rows)

    # Weekly trend over the whole history window (max 13 weeks)
    weeks = []
    for w in range(12, -1, -1):
        end = now - timedelta(days=7 * w)
        start = end - timedelta(days=7)
        wg = _window(games, start, end + timedelta(seconds=1))
        wa = [g.accuracy for g in wg if g.accuracy is not None]
        weeks.append(dict(
            label=start.strftime("%d.%m"), games=len(wg),
            mistakes_per_game=round(_rate(sum(len(g.mistakes) for g in wg), len(wg)), 2),
            accuracy=round(sum(wa) / len(wa), 1) if wa else None,
        ))
    while weeks and weeks[0]["games"] == 0:
        weeks.pop(0)
    mx = max((w["mistakes_per_game"] for w in weeks), default=0) or 1
    for w in weeks:
        w["height"] = round(w["mistakes_per_game"] / mx * 100)
    d["weeks"] = weeks

    # By time control (all games in history)
    tc = defaultdict(list)
    for g in games:
        tc[g.time_class].append(g)
    order = ["bullet", "blitz", "rapid", "classical", "daily", "correspondence"]
    d["time_classes"] = []
    for k in sorted(tc, key=lambda x: order.index(x) if x in order else 99):
        gs = tc[k]
        r = Counter(g.result for g in gs)
        a = [g.accuracy for g in gs if g.accuracy is not None]
        d["time_classes"].append(dict(
            name=k, games=len(gs),
            score=round((r["win"] + 0.5 * r["draw"]) / len(gs) * 100),
            accuracy=round(sum(a) / len(a), 1) if a else None,
            blunders_per_game=round(_rate(sum(1 for g in gs for m in g.mistakes
                                              if m.severity == "blunder"), len(gs)), 2),
        ))

    # Phases and time trouble (last 30 days)
    m30 = [m for g in last30 for m in g.mistakes]
    ph = Counter(m.phase for m in m30)
    d["phases"] = [dict(label=PHASE_LABELS[k], count=ph.get(k, 0),
                        pct=round(_rate(ph.get(k, 0), len(m30)) * 100)) for k in PHASE_LABELS]
    d["time_trouble_pct"] = round(_rate(sum(m.time_trouble for m in m30), len(m30)) * 100) if m30 else None

    # Openings: weakest ones with at least 3 games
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
                        opening_mistakes=sum(1 for g in gs for m in g.mistakes
                                             if m.phase == "opening")))
    ops.sort(key=lambda x: (x["score"], -x["games"]))
    d["openings"] = ops[:8]

    # Recent big mistakes
    recent = [m for g in games for m in g.mistakes]
    recent.sort(key=lambda m: (m.game.played_at, m.ply), reverse=True)
    d["recent"] = recent[:15]

    # Focus topic: did the work pay off?
    focus = s.scalars(select(Focus).where(Focus.ended_at.is_(None))
                      .order_by(Focus.started_at.desc())).first()
    d["focus"] = None
    if focus:
        after = _window(games, focus.started_at, now + timedelta(days=1))
        span = max(7, min(30, (now - focus.started_at).days or 7))
        before = _window(games, focus.started_at - timedelta(days=span), focus.started_at)
        ra = _rate(_cat_counts(after)[focus.category], len(after))
        rb = _rate(_cat_counts(before)[focus.category], len(before))
        ch = _pct_change(ra, rb)
        if len(after) < 5:
            verdict = f"Henüz erken: odaktan sonra {len(after)} oyun var, en az 5 oyun lazım."
        elif ch is None:
            verdict = "Önceki dönemde bu hatayı hiç yapmamıştın, karşılaştırma yapılamıyor."
        elif ch <= -20:
            verdict = f"İşe yarıyor: oyun başına bu hata %{abs(ch):.0f} azaldı."
        elif ch >= 20:
            verdict = (f"İşe yaramamış görünüyor: oyun başına bu hata %{ch:.0f} arttı. "
                       "Çalışma şeklini değiştirmeyi düşün.")
        else:
            verdict = "Belirgin bir değişiklik yok, aynı seviyede."
        d["focus"] = dict(id=focus.id, label=CATEGORY_LABELS.get(focus.category, focus.category),
                          started=focus.started_at, note=focus.note, before=round(rb, 2),
                          after=round(ra, 2), before_games=len(before), after_games=len(after),
                          verdict=verdict)

    d["comments"] = _comments(d)
    return d


def _comments(d) -> list[str]:
    out = []
    w = d["week"]
    if w["this_games"] >= 5 and w["prev_games"] >= 5:
        for r in w["rows"]:
            if r["change"] is None or max(r["this"], r["prev"]) * min(w["this_games"], w["prev_games"]) < 2:
                continue  # too few occurrences to mean anything
            if r["change"] <= -25:
                out.append(f"{r['label']} bu hafta geçen haftaya göre %{abs(r['change']):.0f} azaldı. Güzel gidiyor.")
            elif r["change"] >= 25:
                out.append(f"{r['label']} bu hafta %{r['change']:.0f} arttı. Buna dikkat et.")
    elif w["this_games"] < 5:
        out.append("Bu hafta 5'ten az analiz edilmiş oyun var, haftalık karşılaştırma için az.")

    wk = [x for x in d["weeks"] if x["accuracy"] is not None and x["games"] >= 3]
    if len(wk) >= 6:
        recent = sum(x["accuracy"] for x in wk[-3:]) / 3
        older = sum(x["accuracy"] for x in wk[-6:-3]) / 3
        if recent - older >= 2:
            out.append(f"Son 3 haftada isabetin {older:.1f}'den {recent:.1f}'e çıktı.")
        elif older - recent >= 2:
            out.append(f"Son 3 haftada isabetin {older:.1f}'den {recent:.1f}'e düştü.")

    if d.get("time_trouble_pct") is not None and d["time_trouble_pct"] >= 35:
        out.append(f"Son 30 gündeki hatalarının %{d['time_trouble_pct']}'i zaman baskısında. "
                   "Sorun bilgiden çok saat yönetimi olabilir.")

    tcs = [t for t in d["time_classes"] if t["games"] >= 10]
    if len(tcs) >= 2:
        worst = max(tcs, key=lambda t: t["blunders_per_game"])
        best = min(tcs, key=lambda t: t["blunders_per_game"])
        if worst["blunders_per_game"] >= 1.5 * max(best["blunders_per_game"], 0.1):
            out.append(f"{TC_NAMES.get(worst['name'], worst['name'])} oyunlarında oyun başına "
                       f"{worst['blunders_per_game']} büyük hata yapıyorsun, "
                       f"{TC_NAMES.get(best['name'], best['name'])} oyunlarında "
                       f"{best['blunders_per_game']}.")
    return out
