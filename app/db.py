from datetime import datetime

from sqlalchemy import (Boolean, inspect, text, DateTime, Float, ForeignKey, Integer, String, Text,
                        UniqueConstraint, create_engine)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import DATABASE_URL, DEFAULT_HISTORY_DAYS, load_profile_config

engine = create_engine(DATABASE_URL, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class Profile(Base):
    """Profile settings live in the database and are edited from the settings page.
    Nothing about the user is written in the code."""
    __tablename__ = "profile"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chesscom_username: Mapped[str | None] = mapped_column(String(64))
    lichess_username: Mapped[str | None] = mapped_column(String(64))
    history_days: Mapped[int] = mapped_column(Integer, default=DEFAULT_HISTORY_DAYS)
    last_sync: Mapped[datetime | None] = mapped_column(DateTime)       # last complete sync
    last_attempt: Mapped[datetime | None] = mapped_column(DateTime)    # last try, even if partial
    # How far back each site has been fully downloaded (reset when the username changes).
    chesscom_fetched_from: Mapped[datetime | None] = mapped_column(DateTime)
    lichess_fetched_from: Mapped[datetime | None] = mapped_column(DateTime)


class Game(Base):
    __tablename__ = "games"
    __table_args__ = (UniqueConstraint("source", "external_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(16))          # chesscom | lichess
    external_id: Mapped[str] = mapped_column(String(128))
    username: Mapped[str] = mapped_column(String(64), index=True)  # lowercased
    url: Mapped[str | None] = mapped_column(String(255))
    played_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    time_class: Mapped[str] = mapped_column(String(16))      # bullet blitz rapid classical daily
    time_control: Mapped[str | None] = mapped_column(String(32))
    color: Mapped[str] = mapped_column(String(5))            # white | black
    result: Mapped[str] = mapped_column(String(5))           # win | loss | draw
    my_rating: Mapped[int | None] = mapped_column(Integer)
    opp_name: Mapped[str | None] = mapped_column(String(64))
    opp_rating: Mapped[int | None] = mapped_column(Integer)
    eco: Mapped[str | None] = mapped_column(String(8))
    opening: Mapped[str | None] = mapped_column(String(160))
    pgn: Mapped[str] = mapped_column(Text)
    analyzed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    analysis_failed: Mapped[bool] = mapped_column(Boolean, default=False)
    my_moves: Mapped[int | None] = mapped_column(Integer)
    avg_cp_loss: Mapped[float | None] = mapped_column(Float)
    accuracy: Mapped[float | None] = mapped_column(Float)
    analysis_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    termination: Mapped[str | None] = mapped_column(String(8))     # time | other
    final_eval: Mapped[int | None] = mapped_column(Integer)        # my view, centipawns
    clock_end: Mapped[float | None] = mapped_column(Float)         # my clock at my last move
    clock_after10: Mapped[float | None] = mapped_column(Float)     # no longer used (v2)
    opening_spent: Mapped[float | None] = mapped_column(Float)     # seconds on my first 10 moves
    opening_eval: Mapped[int | None] = mapped_column(Integer)      # my eval after my 10th move
    analysis_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(200))
    mistakes: Mapped[list["Mistake"]] = relationship(
        back_populates="game", cascade="all, delete-orphan", order_by="Mistake.ply")


class Mistake(Base):
    __tablename__ = "mistakes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id", ondelete="CASCADE"), index=True)
    ply: Mapped[int] = mapped_column(Integer)
    move_number: Mapped[int] = mapped_column(Integer)
    phase: Mapped[str] = mapped_column(String(12))           # opening middlegame endgame
    category: Mapped[str] = mapped_column(String(24), index=True)
    severity: Mapped[str] = mapped_column(String(12))        # mistake | blunder
    played: Mapped[str] = mapped_column(String(12))
    best: Mapped[str | None] = mapped_column(String(12))
    opp_reply: Mapped[str | None] = mapped_column(String(12))
    cp_loss: Mapped[int] = mapped_column(Integer)
    win_drop: Mapped[float] = mapped_column(Float)
    fen_before: Mapped[str] = mapped_column(String(100))
    clock_left: Mapped[float | None] = mapped_column(Float)  # seconds left when my turn began
    time_spent: Mapped[float | None] = mapped_column(Float)  # seconds spent on this move
    evidence: Mapped[str | None] = mapped_column(String(220))
    best_line: Mapped[str | None] = mapped_column(String(160))
    refutation_line: Mapped[str | None] = mapped_column(String(160))
    material_swing: Mapped[int | None] = mapped_column(Integer)
    time_trouble: Mapped[bool] = mapped_column(Boolean, default=False)
    game: Mapped[Game] = relationship(back_populates="mistakes")


class Focus(Base):
    """A topic you decided to work on, so we can compare before/after."""
    __tablename__ = "focus"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    note: Mapped[str | None] = mapped_column(String(255))


# Columns added after the first release. create_all() does not add columns to tables that
# already exist, so add them by hand.
NEW_COLUMNS = {
    "games": {
        "analysis_version": "INTEGER NOT NULL DEFAULT 0",
        "termination": "VARCHAR(8)",
        "final_eval": "INTEGER",
        "clock_end": "FLOAT",
        "clock_after10": "FLOAT",
        "opening_spent": "FLOAT",
        "opening_eval": "INTEGER",
        "analysis_attempts": "INTEGER NOT NULL DEFAULT 0",
        "last_error": "VARCHAR(200)",
    },
    "mistakes": {
        "time_spent": "FLOAT",
        "evidence": "VARCHAR(220)",
        "best_line": "VARCHAR(160)",
        "refutation_line": "VARCHAR(160)",
        "material_swing": "INTEGER",
    },
    "profile": {
        "last_attempt": "TIMESTAMP",
    },
}


def _migrate() -> None:
    insp = inspect(engine)
    with engine.begin() as conn:
        for table, cols in NEW_COLUMNS.items():
            if not insp.has_table(table):
                continue
            have = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols.items():
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def init_db() -> None:
    _migrate()
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        # Earlier versions gave up on a game after one failure; let those be retried.
        conn.execute(text("UPDATE games SET analysis_failed = :f "
                          "WHERE analysis_failed = :t AND analysis_attempts < 3"),
                     {"f": False, "t": True})
    apply_profile_config()


def apply_profile_config() -> None:
    """profile.json is the source of truth; copy it into the database on every start."""
    cfg = load_profile_config()
    with SessionLocal() as s:
        p = get_profile(s)
        if (cfg["chesscom_username"] or "").lower() != (p.chesscom_username or "").lower():
            p.chesscom_fetched_from = None
        if (cfg["lichess_username"] or "").lower() != (p.lichess_username or "").lower():
            p.lichess_fetched_from = None
        p.chesscom_username = cfg["chesscom_username"]
        p.lichess_username = cfg["lichess_username"]
        p.history_days = cfg["history_days"]
        s.commit()


def get_profile(s) -> Profile:
    p = s.get(Profile, 1)
    if p is None:
        p = Profile(id=1, history_days=DEFAULT_HISTORY_DAYS)
        s.add(p)
        s.commit()
    return p


def my_usernames(p: Profile) -> list[str]:
    return [u.lower() for u in (p.chesscom_username, p.lichess_username) if u]
