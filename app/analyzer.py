"""Stockfish analysis and mistake classification."""
import math
import time

import chess
import chess.engine

from .config import ANALYSIS_DEPTH, ENGINE_THREADS, STOCKFISH_PATH
from .fetchers import initial_seconds, parse_pgn
from .tempo import group_of, in_time_trouble

# Bump when analysis output changes; older games get re-analyzed in the background.
ANALYSIS_VERSION = 2
STORE_MIN_DROP = 10  # store inaccuracies too; each time control decides what it counts

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9,
          chess.KING: 100}
MATE = 10000
CLAMP = 1000

CATEGORY_LABELS = {
    "hanging_piece": "Boşta taş bırakma",
    "missed_threat": "Rakibin tehdidini görmeme",
    "missed_tactic": "Kaçırılan taktik",
    "opening_error": "Açılış hatası",
    "middlegame_plan": "Orta oyunda plansızlık",
    "endgame_error": "Oyun sonu hatası",
}

PHASE_LABELS = {"opening": "Açılış", "middlegame": "Orta oyun", "endgame": "Oyun sonu"}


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
    raise RuntimeError(f"Stockfish başlatılamadı: {type(last).__name__}: {last}")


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


def _loses_material(board_after: chess.Board, reply: chess.Move, me: chess.Color) -> bool:
    """Opponent's best reply captures one of my pieces and actually wins material."""
    if not board_after.is_capture(reply) or board_after.is_en_passant(reply):
        return False
    victim = board_after.piece_at(reply.to_square)
    attacker = board_after.piece_at(reply.from_square)
    if victim is None or attacker is None or victim.color != me:
        return False
    if VALUES[victim.piece_type] > VALUES[attacker.piece_type]:
        return True
    return not board_after.is_attacked_by(me, reply.to_square)


def _classify(board: chess.Board, move: chess.Move, best: chess.Move | None,
              reply: chess.Move | None, before_score: int, after_reply_score: int,
              me: chess.Color, phase: str) -> str:
    after = board.copy(stack=False)
    after.push(move)

    # Had a forced mate and played something else.
    if before_score >= MATE - 100 and best is not None and best != move:
        return "missed_tactic"
    # Allowed a forced mate.
    if after_reply_score <= -(MATE - 100):
        return "missed_threat"

    if reply is not None and _loses_material(after, reply, me):
        sq = reply.to_square
        if sq == move.to_square:
            return "hanging_piece"          # moved a piece to an unsafe square
        # Was that piece already under attack before my move? Then the threat was there.
        if board.piece_at(sq) is not None and board.is_attacked_by(not me, sq):
            pre = board.copy(stack=False)
            pre.turn = not me
            pre.ep_square = None
            threat = chess.Move(reply.from_square, sq)
            if pre.is_legal(threat) and _loses_material(pre, threat, me):
                return "missed_threat"
        return "hanging_piece"              # my move removed a defender / opened a line

    if best is not None and (board.is_capture(best) or board.gives_check(best)):
        return "missed_tactic"

    if reply is not None and after.gives_check(reply):
        return "missed_threat"

    return {"opening": "opening_error", "endgame": "endgame_error"}.get(phase, "middlegame_plan")


def termination_of(game, result: str) -> str:
    """'time' when the game ended on the clock, otherwise 'other'."""
    t = (game.headers.get("Termination") or "").lower()
    if "on time" in t or "time forfeit" in t:
        return "time"
    return "other"


def analyze_pgn(pgn: str, color: str, engine: chess.engine.SimpleEngine,
                time_control: str | None = None, depth: int = ANALYSIS_DEPTH,
                time_class: str | None = None) -> dict:
    game = parse_pgn(pgn)
    if game is None:
        raise ValueError("PGN okunamadı")
    me = chess.WHITE if color == "white" else chess.BLACK
    start = initial_seconds(time_control)
    group = group_of(time_class)
    limit = chess.engine.Limit(depth=depth)

    board = game.board()
    nodes = list(game.mainline())
    moves = [n.move for n in nodes]
    clocks = [n.clock() for n in nodes]

    # One engine call per position: infos[i] = analysis of the position before move i.
    infos = []
    b = board.copy()
    for mv in moves:
        infos.append(engine.analyse(b, limit))
        b.push(mv)
    final_board = b
    infos.append(None if final_board.is_game_over() else engine.analyse(final_board, limit))

    mistakes, losses, accs = [], [], []
    b = board.copy()
    for i, mv in enumerate(moves):
        mover = b.turn
        if mover == me:
            before = _score(infos[i], me)
            if infos[i + 1] is None:
                outcome = final_board.outcome()
                after = (MATE if outcome.winner == me else -MATE if outcome.winner is not None
                         else 0)
            else:
                after = _score(infos[i + 1], me)
            b_cl, a_cl = max(-CLAMP, min(CLAMP, before)), max(-CLAMP, min(CLAMP, after))
            cp_loss = max(0, b_cl - a_cl)
            losses.append(cp_loss)
            drop = max(0.0, win_pct(b_cl) - win_pct(a_cl))
            accs.append(max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * drop) - 3.1669)))

            if drop >= STORE_MIN_DROP:
                best = infos[i]["pv"][0] if infos[i].get("pv") else None
                reply = (infos[i + 1]["pv"][0]
                         if infos[i + 1] is not None and infos[i + 1].get("pv") else None)
                phase = _phase(b)
                cat = _classify(b, mv, best, reply, before, after, me, phase)
                clock = clocks[i]
                trouble = in_time_trouble(group, clock, start)
                after_board = b.copy(stack=False)
                after_board.push(mv)
                mistakes.append(dict(
                    ply=i + 1,
                    move_number=b.fullmove_number,
                    phase=phase,
                    category=cat,
                    severity=("blunder" if drop >= 30 else "mistake" if drop >= 20
                              else "inaccuracy"),
                    played=b.san(mv),
                    best=b.san(best) if best and best in b.legal_moves else None,
                    opp_reply=(after_board.san(reply)
                               if reply and reply in after_board.legal_moves else None),
                    cp_loss=int(cp_loss),
                    win_drop=round(drop, 1),
                    fen_before=b.fen(),
                    clock_left=clock,
                    time_trouble=bool(trouble),
                ))
        b.push(mv)

    # Clock and final-position facts, used for the time-management view.
    my_idx = [i for i in range(len(moves)) if (i % 2 == 0) == (board.turn == me)]
    my_clocks = [clocks[i] for i in my_idx if clocks[i] is not None]
    if infos[-1] is not None:
        final_eval = _score(infos[-1], me)
    else:
        o = final_board.outcome()
        final_eval = MATE if o and o.winner == me else -MATE if o and o.winner is not None else 0
    return dict(
        final_eval=max(-CLAMP, min(CLAMP, final_eval)),
        clock_end=my_clocks[-1] if my_clocks else None,
        clock_after10=my_clocks[9] if len(my_clocks) >= 10 else None,
        termination=termination_of(game, ""),
        my_moves=len(losses),
        avg_cp_loss=round(sum(losses) / len(losses), 1) if losses else None,
        accuracy=round(sum(accs) / len(accs), 1) if accs else None,
        mistakes=mistakes,
    )
