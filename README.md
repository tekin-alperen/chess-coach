# Chess Coach

[![tests](https://github.com/tekin-alperen/chess-coach/actions/workflows/tests.yml/badge.svg)](https://github.com/tekin-alperen/chess-coach/actions/workflows/tests.yml)

A personal chess coach that downloads your Chess.com and Lichess games every day, analyzes them with Stockfish, groups your mistakes by type, and shows whether each type is getting better or worse over time.

Most analysis tools stop at a single game. This one looks across many games and answers a different question: **what kind of mistake do I keep making, and is the thing I am practicing actually helping?**

**Live demo:** https://chess-coach-production-6768fc09.up.railway.app/ (read-only, running daily on my own Chess.com and Lichess games)

## What it does

- **Daily sync** of new games from Chess.com and, optionally, Lichess (public APIs, no login).
- **Engine analysis** of every move you play, with configurable depth.
- **Mistake types**: hanging a piece, missing the opponent's threat, missing a tactic, and otherwise opening, middlegame or endgame errors.
- **Separate rules per time control**: bullet, blitz, rapid and daily games are judged differently (see below).
- **Clock handling** for timed games: games lost on time, how many of those were from a good or equal position, wins on time, and how much of the clock the first ten moves use.
- **Trends**: mistakes per game and accuracy by week, this week against last week, and the weakest openings.
- **Focus topic**: pick a mistake type to work on, and the app compares its rate before and after you started.

## How mistakes are judged

A move counts as a mistake when it lowers your winning chances by more than the threshold for that time control. Winning chances come from the engine score with the same formula Lichess uses, so a 200-centipawn loss in an equal position weighs more than the same loss in a position that is already won.

| Time control | Counts as a mistake | Time trouble |
|---|---|---|
| Bullet | 30%+ drop (blunders only) | under 10 s or 15% of the starting clock |
| Blitz | 20%+ drop | under 20 s or 10% of the starting clock |
| Rapid | 10%+ drop (inaccuracies too) | under 60 s or 10% of the starting clock |
| Daily | 10%+ drop | not measured |

The rules live in [`app/tempo.py`](app/tempo.py). A mistake is then given a type:

- **Hanging piece**: the opponent's best reply wins one of your pieces that is undefended or worth more than the attacker.
- **Missed threat**: the piece was already attacked before your move, you allowed a forced mate, or the opponent's best reply is a check you did not account for.
- **Missed tactic**: you had a mate, a capture or a check that won, and played something else.
- Anything else is labeled by game phase: **opening**, **middlegame plan** or **endgame** error.

## Design decisions

- **Rules, not a model.** Classification uses simple, readable rules in [`app/analyzer.py`](app/analyzer.py). It is approximate, but every label can be explained and tested, and it is consistent enough to show whether a mistake type is rising or falling.
- **Different standards per time control.** Counting a small inaccuracy in a bullet game as a mistake drowns the real problems in noise, so each time control has its own threshold, tips and clock rules.
- **No conclusions from small samples.** Week-to-week comments only appear when both weeks have enough games and the mistake type occurred at least eight times across the two weeks. A focus verdict waits for at least five games.
- **One engine call per position.** Each position is analyzed once and reused as both "after my move" and "before the opponent's move", roughly halving engine time.
- **Text in one place.** All interface wording lives in [`app/text.json`](app/text.json); code and templates refer to it by key, and a test checks that every key exists.
- **Re-analysis on rule changes.** Each game stores the analysis version. When the rules change, older games are re-analyzed in the background instead of mixing old and new labels.

## Tests

The suite covers the time-control rules, every mistake type, a full analysis run with a scripted engine standing in for Stockfish, Chess.com and Lichess parsing against fake HTTP responses, configuration, and the weekly comment rules. It needs neither Stockfish nor network access and runs on every push and pull request.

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
- Mistake types are rule-based estimates, not a coach's judgment.
- Analysis runs in the web process, so a large first sync takes a while on a small server.

## Built with

Python · FastAPI · SQLAlchemy · PostgreSQL · python-chess · Stockfish · APScheduler · Docker
