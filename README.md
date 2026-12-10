# Chess Coach

[![tests](https://github.com/tekin-alperen/chess-coach/actions/workflows/tests.yml/badge.svg)](https://github.com/tekin-alperen/chess-coach/actions/workflows/tests.yml)

A personal chess coach that downloads your Chess.com and Lichess games every day, analyzes them with Stockfish, groups your mistakes by type, and shows whether each type is getting better or worse over time.

Most analysis tools stop at a single game. This one looks across many games and answers a different question: **what kind of mistake do I keep making, and is the thing I am practicing actually helping?**

**Live demo:** https://chess-coach-production-6768fc09.up.railway.app/ (read-only, running daily on my own Chess.com and Lichess games)

## What it does

- **Daily sync** of new games from Chess.com and, optionally, Lichess (public APIs, no login).
- **Engine analysis** of every move you play, with configurable depth.
- **Mistake types backed by the engine line**: hanging a piece, missing the opponent's threat, missing a tactic, or "no clear motif" when the line shows nothing concrete.
- **Separate rules per time control**: bullet, blitz, rapid and daily games are judged differently (see below).
- **Clock handling** for timed games: games lost on time, how many of those were from a good or equal position, wins on time, and how much of the clock the first ten moves use.
- **Trends**: mistakes per 100 moves and approximate accuracy by week, this week against last week, and the openings you come out of behind.
- **Focus topic**: pick a mistake type to work on, and the app compares its rate before and after you started.

## How mistakes are judged

A move counts as a mistake when it lowers your winning chances by more than the threshold for that time control. Winning chances come from the engine score with the same formula Lichess uses, so a 200-centipawn loss in an equal position weighs more than the same loss in a position that is already won.

| Time control | Counts as a mistake | Time trouble |
|---|---|---|
| Bullet | 30%+ drop (blunders only) | under 10 s or 15% of the starting clock |
| Blitz | 20%+ drop | under 20 s or 10% of the starting clock |
| Rapid | 10%+ drop (inaccuracies too) | under 60 s or 10% of the starting clock |
| Daily | 10%+ drop | not measured |

The rules live in [`app/tempo.py`](app/tempo.py). A mistake is then given a type from two engine lines: the best line before your move, and the opponent's best line after it. Each line is played out until captures stop (at most 12 plies) and the material is counted. A label only says what the line shows, and the line is shown next to it as evidence:

- **Hanging piece**: the opponent's first reply takes a piece that your move left unprotected, and the line wins at least 2 points of material.
- **Missed threat**: the piece was already under attack before your move, or the opponent wins material after a forcing move (check, fork), or your move allows a forced mate.
- **Missed tactic**: the best line before your move won at least 2 points of material or mated, and you played something else.
- **No clear motif**: your winning chances dropped but the line shows no concrete material change or mate. The app does not guess why.

Clock: `%clk` in a PGN is the time left after the move, increment included, so the time spent on a move is the clock at the start of the turn plus the increment minus the clock after it. Time trouble is judged by the clock when the move started, not after it.

## Design decisions

- **Evidence, not diagnosis.** Labels come from material won or lost along the engine's lines in [`app/analyzer.py`](app/analyzer.py), and each one is shown with its line. Moves without a concrete motif are reported as such rather than given a cognitive label like "no plan".
- **Different standards per time control.** Counting a small inaccuracy in a bullet game as a mistake drowns the real problems in noise, so each time control has its own threshold, tips and clock rules.
- **No conclusions from small samples.** Rates are per 100 of your moves, so long and short games weigh the same. Two periods are only called different when the gap is unlikely to be chance (a binomial test on the counts, |z| ≥ 2, with at least eight occurrences), and the wording says "shows up less often", not "it worked". A focus verdict also needs enough games on both sides.
- **One engine call per position.** Each position is analyzed once and reused as both "after my move" and "before the opponent's move", roughly halving engine time.
- **Text in one place.** All interface wording lives in [`app/text.json`](app/text.json); code and templates refer to it by key, and a test checks that every key exists.
- **Re-analysis on rule changes.** Each game stores the analysis version. When the rules change, older games are re-analyzed in the background instead of mixing old and new labels.
- **Failures are not silent.** A game whose analysis fails is retried on later runs and set aside only after three failures. A Chess.com month that does not download is reported, and the next run fetches the whole window again; "last complete update" only moves when every download and analysis went through.
- **Openings by position, not result.** Openings are ranked by the engine evaluation after your 10th move, so a lost endgame does not count against the opening.

## Tests

The suite covers the time-control rules, every mistake type on hand-built positions, increment-aware clock math, a full analysis run with a scripted engine, Chess.com and Lichess parsing against fake HTTP responses (including a month that fails to download), retries of failed analyses, the history window, the period comparison test, configuration, and the interface text. A few tests run real Stockfish on known games; they are skipped when Stockfish is not installed. CI installs Stockfish and runs everything on every push and pull request.

```sh
pip install -r requirements.txt -r requirements-dev.txt
pytest
```

## Run locally

Requires Python 3.12+ and [Stockfish](https://stockfishchess.org/download/).

```sh
pip install -r requirements.txt
export STOCKFISH_PATH=/path/to/stockfish
export CHESSCOM_USERNAME=your_name        # or edit profile.json
uvicorn app.main:app --reload
```

Open http://localhost:8000. Without `DATABASE_URL` the app uses a local SQLite file. The first sync downloads and analyzes the last 90 days, so the page fills in gradually.

## Deploy

The repository includes a `Dockerfile` (with Stockfish installed) and a `railway.json`. On [Railway](https://railway.com):

1. Create a project from this repository; the Dockerfile is detected automatically.
2. Add a PostgreSQL database and set the app's `DATABASE_URL` variable to `${{Postgres.DATABASE_URL}}`.
3. Generate a domain under **Settings → Networking**.

Any host that runs a Docker container and provides PostgreSQL works the same way.

## Configuration

Whose games to analyze is read from `profile.json`; environment variables override it.

| Variable | Default | Meaning |
|---|---|---|
| `CHESSCOM_USERNAME` | from `profile.json` | Chess.com account to analyze |
| `LICHESS_USERNAME` | from `profile.json` | Lichess account to analyze (optional) |
| `HISTORY_DAYS` | 90 | How far back to download (7–730) |
| `DATABASE_URL` | local SQLite | PostgreSQL connection string |
| `STOCKFISH_PATH` | `/usr/games/stockfish` | Path to the engine |
| `ANALYSIS_DEPTH` | 12 | Search depth; lower is faster, higher is more accurate |
| `ENGINE_THREADS` | 1 | CPU threads for Stockfish |
| `SYNC_HOUR_UTC` | 9 | Hour of the daily sync |
| `READ_ONLY` | 0 | Set to `1` for a public demo: visitors can view everything but cannot start a sync or change the focus topic |

You can also start a sync at any time from the dashboard.

## Limitations

- One player per deployment; there are no user accounts.
- Mistake types describe what the engine line shows, not why you played the move; they can be wrong when the line is cut short or the depth is low.
- Accuracy is approximate (Lichess' formula, averaged per move) and is not the same as Chess.com's accuracy.
- Analysis runs in the web process, so a large first sync takes a while on a small server.

## Built with

Python · FastAPI · SQLAlchemy · PostgreSQL · python-chess · Stockfish · APScheduler · Docker
