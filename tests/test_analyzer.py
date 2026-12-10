import chess
import chess.engine
import chess.pgn
import io
import pytest

import shutil

from app.analyzer import (MATE, _phase, analyze_pgn, classify, clock_facts, increment_seconds,
                          material, play_line, termination_of, win_pct)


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


def mv(*ucis):
    return [chess.Move.from_uci(u) for u in ucis]


class TestMaterialAndLines:
    def test_start_position_is_balanced(self):
        assert material(chess.Board(), chess.WHITE) == 0

    def test_counts_from_the_given_side(self):
        b = board("4k3/8/8/3n4/8/8/8/3RK3 w - - 0 1")   # white rook vs black knight
        assert material(b, chess.WHITE) == 2
        assert material(b, chess.BLACK) == -2

    def test_line_stops_at_an_illegal_move(self):
        end, played = play_line(chess.Board(), mv("e2e4", "e2e4"))
        assert played == mv("e2e4")

    def test_line_keeps_going_past_the_limit_only_while_capturing(self):
        quiet = ["g1f3", "g8f6", "f3g1", "f6g8"] * 3
        _, played = play_line(chess.Board(), mv(*quiet))
        assert len(played) == 8


# White rook d1 can take an undefended knight on d5.
FREE_KNIGHT = "4k3/8/8/3n4/8/8/8/3RK3 w - - 0 1"
# White bishop d5 is defended by the c3 knight and attacked by the d8 rook.
DEFENDED_BISHOP = "3rk3/8/8/3B4/8/2N5/8/4K3 w - - 0 1"
# A black knight on d4 forks g1 and c1 via e2 if the white king steps to g1.
FORK_SETUP = "4k3/8/8/8/3n4/8/8/2Q4K w - - 0 1"


class TestClassify:
    def test_moving_the_queen_to_an_attacked_square_is_hanging_piece(self):
        b = board(AFTER_E4_D5)
        c = classify(b, uci(b, "d1g4"), mv("e4d5"), mv("c8g4"), 40, -900, chess.WHITE)
        assert c["category"] == "hanging_piece"
        assert c["material_swing"] == -9
        assert c["evidence"] == "material_lost" and "Bxg4" in c["refutation_line"]

    def test_removing_a_defender_is_hanging_piece(self):
        b = board(DEFENDED_BISHOP)
        c = classify(b, uci(b, "c3a4"), mv("e1e2"), mv("d8d5"), 0, -300, chess.WHITE)
        assert c["category"] == "hanging_piece"

    def test_ignoring_an_existing_attack_is_missed_threat(self):
        b = board(BISHOP_ATTACKED)
        c = classify(b, uci(b, "a2a3"), mv("b5c4"), mv("a6b5"), 0, -300, chess.WHITE)
        assert c["category"] == "missed_threat"

    def test_allowing_a_fork_is_missed_threat(self):
        b = board(FORK_SETUP)
        c = classify(b, uci(b, "h1g1"), mv("c1c2"), mv("d4e2", "g1f1", "e2c1"), 0, -900,
                     chess.WHITE)
        assert c["category"] == "missed_threat"
        assert c["material_swing"] == -9

    def test_allowing_mate_is_missed_threat(self):
        b = chess.Board()
        c = classify(b, uci(b, "f2f3"), mv("e2e4"), mv("e7e5"), 0, -MATE, chess.WHITE)
        assert c["category"] == "missed_threat"
        assert c["evidence"] == "mate_allowed"

    def test_skipping_a_forced_mate_is_missed_tactic(self):
        b = chess.Board()
        c = classify(b, uci(b, "d2d4"), mv("e2e4"), [], MATE - 3, 0, chess.WHITE)
        assert c["category"] == "missed_tactic"

    def test_skipping_a_free_piece_is_missed_tactic(self):
        b = board(FREE_KNIGHT)
        c = classify(b, uci(b, "e1e2"), mv("d1d5"), mv("e8e7"), 300, 0, chess.WHITE)
        assert c["category"] == "missed_tactic"
        assert c["material_swing"] == 3
        assert c["evidence"] == "material_missed" and "Rxd5" in c["best_line"]

    def test_a_capture_that_wins_nothing_is_not_called_a_tactic(self):
        b = board("4k3/8/4p3/3p4/4P3/8/8/4K3 w - - 0 1")   # exd5 exd5 is an even trade
        c = classify(b, uci(b, "e1e2"), mv("e4d5", "e6d5"), mv("e8e7"), 50, -50, chess.WHITE)
        assert c["category"] == "unclassified"

    def test_a_loss_without_a_concrete_motif_is_unclassified(self):
        b = chess.Board()
        c = classify(b, uci(b, "g2g4"), mv("e2e4"), mv("e7e5"), 30, -150, chess.WHITE)
        assert c["category"] == "unclassified"
        assert c["best_line"] == "1. e4"


class TestClock:
    def test_increment_is_read_from_the_time_control(self):
        assert increment_seconds("180+2") == 2
        assert increment_seconds("600") == 0
        assert increment_seconds(None) == 0

    def test_time_spent_counts_the_increment(self):
        # My clock after each of my moves (increment already added), as in a PGN.
        clocks = [181, None, 170, None, 172]
        f = clock_facts(clocks, [0, 2, 4], 180, 2)
        assert f["before"] == {0: 180, 2: 181, 4: 170}
        assert f["spent"] == {0: 1, 2: 13, 4: 0}

    def test_missing_clock_breaks_the_chain(self):
        f = clock_facts([None, None, 50], [0, 2], 60, 0)
        assert f["before"] == {}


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
    assert m["evidence"] == "material_lost" and m["material_swing"] == -9
    assert result["final_eval"] == -900


def test_analyze_pgn_rejects_unreadable_pgn():
    with pytest.raises(ValueError):
        analyze_pgn("", "white", ScriptedEngine([]))


def test_analyze_pgn_records_time_spent_with_increment():
    pgn = ("1. e4 { [%clk 0:03:01] } d5 { [%clk 0:03:01] } 2. Qg4 { [%clk 0:02:50] } "
           "Bxg4 { [%clk 0:02:59] } *")
    engine = ScriptedEngine([(30, ["e2e4"]), (30, ["d7d5"]), (40, ["e4d5"]), (-900, ["c8g4"]),
                             (-900, [])])
    m = analyze_pgn(pgn, "white", engine, time_control="180+2", time_class="blitz")["mistakes"][0]
    assert m["clock_left"] == 181       # when the decision began
    assert m["time_spent"] == 13        # 181 + 2 - 170


STOCKFISH = shutil.which("stockfish") or (
    "/usr/games/stockfish" if shutil.which("/usr/games/stockfish") else None)
needs_stockfish = pytest.mark.skipif(STOCKFISH is None, reason="Stockfish is not installed")


@pytest.fixture
def stockfish():
    e = chess.engine.SimpleEngine.popen_uci(STOCKFISH)
    yield e
    e.quit()


@needs_stockfish
def test_real_engine_hung_queen(stockfish):
    r = analyze_pgn("1. e4 d5 2. Qg4 Bxg4 *", "white", stockfish, depth=10)
    m = next(m for m in r["mistakes"] if m["played"] == "Qg4")
    assert m["category"] == "hanging_piece"
    assert m["severity"] == "blunder"


@needs_stockfish
def test_real_engine_allowed_tactic(stockfish):
    # Blackburne Shilling trap: 5.Nxf7?? lets ...Qxg2 win the h1 rook with a mating attack.
    pgn = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nd4 4. Nxe5 Qg5 5. Nxf7 Qxg2 6. Rf1 Qxe4+ 7. Be2 Nf3# 0-1"
    r = analyze_pgn(pgn, "white", stockfish, depth=10)
    nxf7 = next(m for m in r["mistakes"] if m["played"] == "Nxf7")
    assert nxf7["category"] == "missed_threat"
    assert nxf7["severity"] in ("mistake", "blunder")  # exact size varies by Stockfish version
    assert "Qxg2" in nxf7["refutation_line"]
