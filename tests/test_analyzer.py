import chess
import chess.engine
import chess.pgn
import io
import pytest

from app.analyzer import (MATE, _classify, _loses_material, _phase, analyze_pgn, termination_of,
                          win_pct)


def board(fen: str) -> chess.Board:
    return chess.Board(fen)


def uci(b: chess.Board, move: str) -> chess.Move:
    m = chess.Move.from_uci(move)
    assert m in b.legal_moves, f"{move} is not legal in {b.fen()}"
    return m


# 1.e4 d5, white to move. The c8 bishop sees g4.
AFTER_E4_D5 = "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
# 1.e4 a6 2.Bb5?, white to move again: the b5 bishop is already attacked by the a6 pawn.
BISHOP_ATTACKED = "rnbqkbnr/1ppppppp/p7/1B6/4P3/8/PPPP1PPP/RNBQK1NR w KQkq - 0 3"


class TestWinPct:
    def test_even_position_is_fifty_percent(self):
        assert win_pct(0) == pytest.approx(50)

    def test_is_symmetric(self):
        assert win_pct(300) + win_pct(-300) == pytest.approx(100)

    def test_grows_with_advantage_and_stays_in_range(self):
        values = [win_pct(cp) for cp in (-1000, -200, 0, 200, 1000)]
        assert values == sorted(values)
        assert all(0 <= v <= 100 for v in values)


class TestPhase:
    def test_start_position_is_opening(self):
        assert _phase(chess.Board()) == "opening"

    def test_full_material_after_move_12_is_middlegame(self):
        b = chess.Board()
        b.fullmove_number = 20
        assert _phase(b) == "middlegame"

    def test_little_material_is_endgame_even_early(self):
        assert _phase(board("4k3/8/8/8/8/8/8/R3K3 w - - 0 5")) == "endgame"


class TestLosesMaterial:
    def test_bishop_takes_queen(self):
        b = board(AFTER_E4_D5)
        b.push(uci(b, "d1g4"))
        assert _loses_material(b, uci(b, "c8g4"), chess.WHITE)

    def test_undefended_pawn_is_a_loss(self):
        b = board("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
        assert _loses_material(b, uci(b, "e4d5"), chess.BLACK)

    def test_even_trade_on_a_defended_square_is_not_a_loss(self):
        b = board("4k3/8/4p3/3p4/4P3/8/8/4K3 w - - 0 1")
        assert not _loses_material(b, uci(b, "e4d5"), chess.BLACK)

    def test_quiet_reply_is_not_a_loss(self):
        b = chess.Board()
        b.push(uci(b, "e2e4"))
        assert not _loses_material(b, uci(b, "e7e5"), chess.WHITE)


class TestClassify:
    def test_moving_a_piece_to_an_attacked_square_is_hanging_piece(self):
        b = board(AFTER_E4_D5)
        move = uci(b, "d1g4")
        after = b.copy()
        after.push(move)
        reply = uci(after, "c8g4")
        assert _classify(b, move, None, reply, 40, -900, chess.WHITE, "opening") == "hanging_piece"

    def test_ignoring_an_existing_attack_is_missed_threat(self):
        b = board(BISHOP_ATTACKED)
        move = uci(b, "a2a3")
        after = b.copy()
        after.push(move)
        reply = uci(after, "a6b5")
        assert _classify(b, move, None, reply, 0, -300, chess.WHITE, "opening") == "missed_threat"

    def test_allowing_mate_is_missed_threat(self):
        b = chess.Board()
        assert _classify(b, uci(b, "f2f3"), None, None, 0, -MATE, chess.WHITE,
                         "opening") == "missed_threat"

    def test_skipping_a_forced_mate_is_missed_tactic(self):
        b = chess.Board()
        best, played = uci(b, "e2e4"), uci(b, "d2d4")
        assert _classify(b, played, best, None, MATE - 3, 0, chess.WHITE,
                         "opening") == "missed_tactic"

    def test_skipping_a_winning_capture_is_missed_tactic(self):
        b = board(AFTER_E4_D5)
        best, played = uci(b, "e4d5"), uci(b, "a2a3")
        assert _classify(b, played, best, None, 100, 0, chess.WHITE, "opening") == "missed_tactic"

    @pytest.mark.parametrize("phase, category", [
        ("opening", "opening_error"),
        ("middlegame", "middlegame_plan"),
        ("endgame", "endgame_error"),
    ])
    def test_other_mistakes_fall_back_to_the_phase(self, phase, category):
        b = chess.Board()
        played, best = uci(b, "e2e4"), uci(b, "d2d4")
        after = b.copy()
        after.push(played)
        reply = uci(after, "e7e5")
        assert _classify(b, played, best, reply, 30, -100, chess.WHITE, phase) == category


@pytest.mark.parametrize("termination, expected", [
    ("alperen won on time", "time"),
    ("Time forfeit", "time"),
    ("Normal", "other"),
    ("", "other"),
])
def test_termination_of(termination, expected):
    game = chess.pgn.read_game(io.StringIO(f'[Termination "{termination}"]\n\n1. e4 *'))
    assert termination_of(game, "") == expected


class ScriptedEngine:
    """Stands in for Stockfish: returns prepared scores (white's view) in call order."""

    def __init__(self, steps):
        self.steps = list(steps)

    def analyse(self, b, limit):
        cp, pv = self.steps.pop(0)
        return {"score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE),
                "pv": [chess.Move.from_uci(m) for m in pv]}


def test_analyze_pgn_finds_and_classifies_a_hung_queen():
    pgn = "1. e4 d5 2. Qg4 Bxg4 *"
    engine = ScriptedEngine([
        (30, ["e2e4"]),     # before 1.e4
        (30, ["d7d5"]),     # before 1...d5
        (40, ["e4d5"]),     # before 2.Qg4: best was exd5
        (-900, ["c8g4"]),   # before 2...Bxg4: black wins the queen
        (-900, []),         # final position
    ])
    result = analyze_pgn(pgn, "white", engine, time_control="180+2", time_class="blitz")

    assert engine.steps == []
    assert result["my_moves"] == 2
    assert len(result["mistakes"]) == 1
    m = result["mistakes"][0]
    assert m["ply"] == 3
    assert m["played"] == "Qg4"
    assert m["best"] == "exd5"
    assert m["opp_reply"] == "Bxg4"
    assert m["category"] == "hanging_piece"
    assert m["severity"] == "blunder"
    assert m["phase"] == "opening"
    assert result["final_eval"] == -900


def test_analyze_pgn_rejects_unreadable_pgn():
    with pytest.raises(ValueError):
        analyze_pgn("", "white", ScriptedEngine([]))
