"""Работа с базой данных SQLite."""
import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA = Path(__file__).with_name("schema.sql")

SOURCES = [
    ("github", "GitHub (новые репозитории)", 0.40),
    ("stackoverflow", "Stack Overflow (вопросы)", 0.30),
    ("hackernews", "Hacker News (публикации)", 0.30),
]


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.executemany(
        "INSERT OR IGNORE INTO sources (code, title, weight) VALUES (?, ?, ?)", SOURCES
    )
    conn.commit()
