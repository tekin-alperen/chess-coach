"""Stockfish analysis and mistake classification."""
import math
import time

import chess
import chess.engine

from .config import ANALYSIS_DEPTH, ENGINE_THREADS, STOCKFISH_PATH
from .fetchers import initial_seconds, parse_pgn
from .tempo import group_of, in_time_trouble

# Bump when analysis output changes; older games get re-analyzed in the background.
ANALYSIS_VERSION = 3
STORE_MIN_DROP = 10  # store inaccuracies too; each time control decides what it counts

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9,
          chess.KING: 100}
MATE = 10000
CLAMP = 1000
LINE_PLIES = 8        # how far an engine line is played out to measure material
LINE_PLIES_MAX = 12   # keep going past LINE_PLIES only while captures continue
MATERIAL_MIN = 2      # pawns of material that make a motif concrete

# Labels only claim what the engine line shows. Anything without a concrete motif is
# reported as such, not guessed at. Display names and explanations are in app/text.json.
CATEGORIES = ("hanging_piece", "missed_threat", "missed_tactic", "unclassified")
PHASES = ("opening", "middlegame", "endgame")
# What the evidence for a label is; shown with the engine line through app/text.json.
EVIDENCE = ("mate_missed", "mate_allowed", "material_lost", "material_missed", "none")



def open_engine(attempts: int = 3) -> chess.engine.SimpleEngine:
    # On a busy or freshly started server Stockfish can be slow to answer; give it time.
    last = None
    for i in range(attempts):
        try:
            e = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH, timeout=60)
            e.configure({"Threads": ENGINE_THREADS, "Hash": 64})
            return e
        except Exception as ex:
            last = ex
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"Could not start Stockfish: {type(last).__name__}: {last}")


def close_engine(e) -> None:
    try:
        e.quit()
    except Exception:
        try:
            e.close()
        except Exception:
            pass


def win_pct(cp: int) -> float:
    """Lichess' formula: centipawns -> winning chances (0-100)."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def _score(info, color: chess.Color) -> int:
    return info["score"].pov(color).score(mate_score=MATE)


def _phase(board: chess.Board) -> str:
    non_pawn = sum(VALUES[p.piece_type] for p in board.piece_map().values()
                   if p.piece_type not in (chess.PAWN, chess.KING))
    if non_pawn <= 13:
        return "endgame"
    if board.fullmove_number <= 12:
        return "opening"
    return "middlegame"


def material(board: chess.Board, color: chess.Color) -> int:
    """Material balance in pawns from `color`'s point of view (kings not counted)."""
    total = 0
    for p in board.piece_map().values():
        if p.piece_type == chess.KING:
            continue
        total += VALUES[p.piece_type] if p.color == color else -VALUES[p.piece_type]
    return total


def play_line(board: chess.Board, pv: list[chess.Move] | None):
    """Play an engine line far enough to see who wins material.
    Returns (board at the end, moves actually played)."""
    b = board.copy(stack=False)
    played = []
    for i, mv in enumerate(pv or []):
        if i >= LINE_PLIES_MAX or mv not in b.legal_moves:
            break
        if i >= LINE_PLIES and not b.is_capture(mv):
            break
        b.push(mv)
        played.append(mv)
    return b, played


def line_san(board: chess.Board, moves: list[chess.Move]) -> str | None:
    if not moves:
        return None
    try:
        return board.variation_san(moves)
    except ValueError:
        return None


def _first_capture_of(board: chess.Board, moves, victim_color: chess.Color):
    """First move in `moves` that captures a piece of `victim_color`: (index, square)."""
    b = board.copy(stack=False)
    for i, mv in enumerate(moves):
        if b.is_capture(mv):
            target = mv.to_square
            if b.is_en_passant(mv):
                target = mv.to_square + (-8 if b.turn == chess.WHITE else 8)
            piece = b.piece_at(target)
            if piece is not None and piece.color == victim_color:
                return i, mv.to_square
        b.push(mv)
    return None, None


def _threat_existed(board: chess.Board, sq: int, me: chess.Color) -> bool:
    """Before my move, could the opponent already take on `sq` and win material?"""
    piece = board.piece_at(sq)
    if piece is None or piece.color != me or not board.is_attacked_by(not me, sq):
        return False
    cheapest = min(VALUES[board.piece_at(a).piece_type] for a in board.attackers(not me, sq))
    if cheapest < VALUES[piece.piece_type]:
        return True
    return not board.is_attacked_by(me, sq)


def classify(board: chess.Board, move: chess.Move, best_pv, reply_pv,
             before_score: int, after_score: int, me: chess.Color) -> dict:
    """Label a costly move using only what the engine lines show.
    best_pv: engine line from the position before my move.
    reply_pv: engine line (opponent to move) after my move."""
    after = board.copy(stack=False)
    after.push(move)
    best_end, best_moves = play_line(board, best_pv)
    reply_end, reply_moves = play_line(after, reply_pv)
    best_gain = material(best_end, me) - material(board, me)
    reply_loss = material(after, me) - material(reply_end, me)
    best_line, reply_line = line_san(board, best_moves), line_san(after, reply_moves)
    out = dict(best_line=best_line, refutation_line=reply_line, material_swing=None)

    if before_score >= MATE - 100 and best_pv and best_pv[0] != move:
        return dict(out, category="missed_tactic", evidence="mate_missed")
    if after_score <= -(MATE - 100):
        return dict(out, category="missed_threat", evidence="mate_allowed")

    if reply_loss >= MATERIAL_MIN:
        idx, sq = _first_capture_of(after, reply_moves, me)
        out = dict(out, material_swing=-reply_loss)
        evidence = "material_lost"
        if idx == 0:
            # The very first reply takes one of my pieces: was it left en prise by my move?
            if sq == move.to_square or not _threat_existed(board, sq, me):
                return dict(out, category="hanging_piece", evidence=evidence)
            return dict(out, category="missed_threat", evidence=evidence)
        # Material goes after a check, fork or other forcing move: a tactic I allowed.
        return dict(out, category="missed_threat", evidence=evidence)

    if best_gain >= MATERIAL_MIN and best_pv and best_pv[0] != move:
        return dict(out, category="missed_tactic", material_swing=best_gain,
                    evidence="material_missed")

    return dict(out, category="unclassified", evidence="none")


def termination_of(game, result: str) -> str:
    """'time' when the game ended on the clock, otherwise 'other'."""
    t = (game.headers.get("Termination") or "").lower()
    if "on time" in t or "time forfeit" in t:
        return "time"
    return "other"


def increment_seconds(time_control: str | None) -> float:
    if not time_control or "+" not in time_control:
        return 0.0
    try:
        return float(time_control.split("+")[1])
    except ValueError:
        return 0.0


def clock_facts(clocks: list, my_idx: list[int], start: float | None, inc: float) -> dict:
    """For each of my moves: the clock when my turn began, and the time I spent on it.
    %clk in a PGN is the time left after the move, increment already added; so
    spent = clock at start of turn + increment - clock after the move."""
    before, spent = {}, {}
    prev = start
    for i in my_idx:
        after = clocks[i]
        if after is None:
            prev = None
            continue
        if prev is not None:
            before[i] = prev
            spent[i] = max(0.0, prev + inc - after)
        prev = after
    return {"before": before, "spent": spent}


def analyze_pgn(pgn: str, color: str, engine: chess.engine.SimpleEngine,
                time_control: str | None = None, depth: int = ANALYSIS_DEPTH,
                time_class: str | None = None) -> dict:
    game = parse_pgn(pgn)
    if game is None:
        raise ValueError("Could not read the PGN")
    me = chess.WHITE if color == "white" else chess.BLACK
    start = initial_seconds(time_control)
    inc = increment_seconds(time_control)
    group = group_of(time_class)
    limit = chess.engine.Limit(depth=depth)

    board = game.board()
    nodes = list(game.mainline())
    moves = [n.move for n in nodes]
    clocks = [n.clock() for n in nodes]
    my_idx = [i for i in range(len(moves)) if (i % 2 == 0) == (board.turn == me)]
    cf = clock_facts(clocks, my_idx, start, inc)

    # One engine call per position: infos[i] = analysis of the position before move i.
    infos = []
    b = board.copy()
    for mv in moves:
        infos.append(engine.analyse(b, limit))
        b.push(mv)
    final_board = b
    infos.append(None if final_board.is_game_over() else engine.analyse(final_board, limit))

    def score_after(i):
        if infos[i + 1] is None:
            o = final_board.outcome()
            return MATE if o and o.winner == me else -MATE if o and o.winner is not None else 0
        return _score(infos[i + 1], me)

    mistakes, losses, accs = [], [], []
    b = board.copy()
    for i, mv in enumerate(moves):
        if b.turn == me:
            before, after = _score(infos[i], me), score_after(i)
            b_cl, a_cl = max(-CLAMP, min(CLAMP, before)), max(-CLAMP, min(CLAMP, after))
            cp_loss = max(0, b_cl - a_cl)
            losses.append(cp_loss)
            drop = max(0.0, win_pct(b_cl) - win_pct(a_cl))
            accs.append(max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * drop) - 3.1669)))

            if drop >= STORE_MIN_DROP:
                best_pv = infos[i].get("pv") or []
                reply_pv = (infos[i + 1].get("pv") or []) if infos[i + 1] is not None else []
                c = classify(b, mv, best_pv, reply_pv, before, after, me)
                after_board = b.copy(stack=False)
                after_board.push(mv)
                best = best_pv[0] if best_pv else None
                reply = reply_pv[0] if reply_pv else None
                clock_before = cf["before"].get(i)
                mistakes.append(dict(
                    ply=i + 1,
                    move_number=b.fullmove_number,
                    phase=_phase(b),
                    category=c["category"],
                    evidence=c["evidence"],
                    best_line=(c["best_line"] or "")[:160] or None,
                    refutation_line=(c["refutation_line"] or "")[:160] or None,
                    material_swing=c["material_swing"],
                    severity=("blunder" if drop >= 30 else "mistake" if drop >= 20
                              else "inaccuracy"),
                    played=b.san(mv),
                    best=b.san(best) if best and best in b.legal_moves else None,
                    opp_reply=(after_board.san(reply)
                               if reply and reply in after_board.legal_moves else None),
                    cp_loss=int(cp_loss),
                    win_drop=round(drop, 1),
                    fen_before=b.fen(),
                    clock_left=clock_before,           # clock when the decision began
                    time_spent=cf["spent"].get(i),
                    time_trouble=bool(in_time_trouble(group, clock_before, start)),
                ))
        b.push(mv)

    # Game-level facts for the time-management and opening views.
    my_clocks = [clocks[i] for i in my_idx if clocks[i] is not None]
    first10 = my_idx[:10]
    opening_spent = (sum(cf["spent"][i] for i in first10)
                     if len(first10) == 10 and all(i in cf["spent"] for i in first10) else None)
    opening_eval = (max(-CLAMP, min(CLAMP, score_after(my_idx[9]))) if len(my_idx) >= 10 else None)
    if infos[-1] is not None:
        final_eval = _score(infos[-1], me)
    else:
        o = final_board.outcome()
        final_eval = MATE if o and o.winner == me else -MATE if o and o.winner is not None else 0
    return dict(
        final_eval=max(-CLAMP, min(CLAMP, final_eval)),
        clock_end=my_clocks[-1] if my_clocks else None,
        opening_spent=opening_spent,
        opening_eval=opening_eval,
        termination=termination_of(game, ""),
        my_moves=len(losses),
        avg_cp_loss=round(sum(losses) / len(losses), 1) if losses else None,
        accuracy=round(sum(accs) / len(accs), 1) if accs else None,
        mistakes=mistakes,
    )
