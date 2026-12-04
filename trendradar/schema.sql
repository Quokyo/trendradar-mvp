-- TrendRadar IT: схема базы данных (SQLite)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sources (
    code   TEXT PRIMARY KEY,          -- github | stackoverflow | hackernews
    title  TEXT NOT NULL,
    weight REAL NOT NULL CHECK (weight >= 0 AND weight <= 1)
);

CREATE TABLE IF NOT EXISTS technologies (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    slug       TEXT NOT NULL UNIQUE,
    category   TEXT NOT NULL,
    query      TEXT NOT NULL,         -- поисковая фраза для GitHub / Hacker News
    so_tag     TEXT,                  -- тег Stack Overflow
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS metrics (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    tech_id      INTEGER NOT NULL REFERENCES technologies(id) ON DELETE CASCADE,
    source_code  TEXT    NOT NULL REFERENCES sources(code),
    week_start   TEXT    NOT NULL,    -- понедельник недели, ISO-дата
    mentions     INTEGER NOT NULL CHECK (mentions >= 0),
    origin       TEXT    NOT NULL DEFAULT 'live' CHECK (origin IN ('live', 'demo')),
    collected_at TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (tech_id, source_code, week_start)
);

CREATE TABLE IF NOT EXISTS trend_snapshots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tech_id     INTEGER NOT NULL REFERENCES technologies(id) ON DELETE CASCADE,
    calc_week   TEXT    NOT NULL,     -- последняя учтённая неделя
    trend_index REAL    NOT NULL,
    status      TEXT    NOT NULL,
    popularity  INTEGER NOT NULL,
    growth_json TEXT    NOT NULL,     -- приросты по источникам
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (tech_id, calc_week)
);

CREATE TABLE IF NOT EXISTS watchlist (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tech_id    INTEGER NOT NULL REFERENCES technologies(id) ON DELETE CASCADE,
    threshold  REAL    NOT NULL CHECK (threshold > 0 AND threshold <= 1000),
    direction  TEXT    NOT NULL DEFAULT 'up' CHECK (direction IN ('up', 'down')),
    created_at TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, tech_id)
);

CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tech_id     INTEGER NOT NULL REFERENCES technologies(id) ON DELETE CASCADE,
    calc_week   TEXT    NOT NULL,
    trend_index REAL    NOT NULL,
    message     TEXT    NOT NULL,
    is_read     INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (user_id, tech_id, calc_week)
);

CREATE TABLE IF NOT EXISTS collection_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    mode        TEXT NOT NULL,        -- live | demo
    started_at  TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT,
    status      TEXT NOT NULL DEFAULT 'running',
    records     INTEGER NOT NULL DEFAULT 0,
    errors      TEXT
);

CREATE INDEX IF NOT EXISTS idx_metrics_tech_week ON metrics (tech_id, week_start);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications (user_id, is_read);
