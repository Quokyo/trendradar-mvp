"""Расчёт трендового индекса технологий.

Для источника s и технологии i:
    R_s — сумма упоминаний за последние W недель (текущее окно),
    P_s — сумма упоминаний за W недель до этого (базовое окно),
    G_s = (R_s - P_s) / (P_s + k)  — сглаженный относительный прирост.
Трендовый индекс TI = 100 * sum(w_s * G_s) / sum(w_s) по источникам с данными, %.
"""
import json
from datetime import date, timedelta

WINDOW_WEEKS = 4          # W
SMOOTHING = 5             # k — защита от деления на ноль и «шума» малых чисел
INSUFFICIENT = "Недостаточно данных"
STATUS_THRESHOLDS = [     # (нижняя граница TI, статус)
    (40.0, "Взрывной рост"),
    (10.0, "Рост"),
    (-10.0, "Стабильно"),
    (float("-inf"), "Спад"),
]


def week_start(d: date) -> date:
    """Понедельник недели, содержащей дату d."""
    return d - timedelta(days=d.weekday())


def last_full_week(today: date | None = None) -> date:
    """Понедельник последней полностью завершённой недели."""
    today = today or date.today()
    return week_start(today) - timedelta(days=7)


def growth(recent: int, previous: int, k: int = SMOOTHING) -> float:
    return (recent - previous) / (previous + k)


def status_for(index: float | None) -> str:
    if index is None:
        return INSUFFICIENT
    for bound, title in STATUS_THRESHOLDS:
        if index >= bound:
            return title
    return "Спад"


def trend_index(series_by_source: dict[str, list[int | None]], weights: dict[str, float],
                window: int = WINDOW_WEEKS) -> tuple[float | None, dict[str, float], int]:
    """series_by_source: {source: [счётчики по неделям, по возрастанию дат]}.

    Возвращает (TI в %, приросты по источникам, популярность за текущее окно).
    Источники, по которым меньше 2*window недель данных, не учитываются.
    """
    growths: dict[str, float] = {}
    popularity = 0
    for source, series in series_by_source.items():
        values = series[-2 * window:]
        if len(values) < 2 * window or None in values or weights.get(source, 0) <= 0:
            continue
        recent = sum(values[-window:])
        previous = sum(values[:-window])
        growths[source] = growth(recent, previous)
        popularity += recent
    total_w = sum(weights.get(s, 0) for s in growths)
    if not growths or total_w == 0:
        return None, growths, popularity
    ti = 100 * sum(weights.get(s, 0) * g for s, g in growths.items()) / total_w
    return round(ti, 1), {s: round(g * 100, 1) for s, g in growths.items()}, popularity


def preferred_origin(conn, until: date) -> str:
    has_live = conn.execute(
        "SELECT 1 FROM metrics WHERE origin = 'live' AND week_start <= ? LIMIT 1",
        (until.isoformat(),),
    ).fetchone()
    return "live" if has_live else "demo"


def load_series(conn, tech_id: int, until: date, weeks: int, origin: str) -> dict[str, list[int | None]]:
    """Возвращает календарные ряды одного происхождения, пропуски остаются None."""
    labels = [(until - timedelta(weeks=i)).isoformat() for i in range(weeks - 1, -1, -1)]
    positions = {label: i for i, label in enumerate(labels)}
    rows = conn.execute(
        "SELECT source_code, week_start, mentions FROM metrics "
        "WHERE tech_id = ? AND origin = ? AND week_start BETWEEN ? AND ?",
        (tech_id, origin, labels[0], labels[-1]),
    )
    result = {}
    for row in rows:
        if row["week_start"] in positions:
            result.setdefault(row["source_code"], [None] * weeks)[positions[row["week_start"]]] = row["mentions"]
    return result


def recalculate(conn, until: date | None = None) -> list[dict]:
    """Пересчитывает индекс для всех технологий и сохраняет снимок."""
    if until is None:
        row = conn.execute("SELECT MAX(week_start) AS w FROM metrics").fetchone()
        if not row["w"]:
            return []
        until = date.fromisoformat(row["w"])
    weights = {r["code"]: r["weight"] for r in conn.execute("SELECT code, weight FROM sources")}
    origin = preferred_origin(conn, until)
    results = []
    for tech in conn.execute("SELECT id, name FROM technologies ORDER BY id").fetchall():
        series = load_series(conn, tech["id"], until, 2 * WINDOW_WEEKS, origin)
        ti, growths, popularity = trend_index(series, weights)
        status = status_for(ti)
        conn.execute(
            "INSERT INTO trend_snapshots (tech_id, calc_week, trend_index, status, popularity, growth_json) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(tech_id, calc_week) DO UPDATE SET trend_index=excluded.trend_index, "
            "status=excluded.status, popularity=excluded.popularity, growth_json=excluded.growth_json, "
            "created_at=datetime('now')",
            (tech["id"], until.isoformat(), ti if ti is not None else 0.0, status, popularity, json.dumps(growths)),
        )
        results.append({"tech_id": tech["id"], "name": tech["name"], "trend_index": ti,
                        "status": status, "popularity": popularity, "growth": growths})
    conn.commit()
    return results
