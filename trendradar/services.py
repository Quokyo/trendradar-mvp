"""Прикладные операции платформы: конвейер обновления, выборки для интерфейса."""
import json
from datetime import date, timedelta

from . import alerts, collectors, demo, trends
from .catalog import DEFAULT_TECHNOLOGIES, slugify


def add_technology(conn, name: str, category: str, query: str, so_tag: str | None) -> int:
    name, category, query = name.strip(), category.strip(), query.strip()
    if not name or not category or not query:
        raise ValueError("Название, категория и поисковый запрос обязательны")
    if len(name) > 60:
        raise ValueError("Название не должно превышать 60 символов")
    slug = slugify(name)
    exists = conn.execute("SELECT 1 FROM technologies WHERE name = ? OR slug = ?", (name, slug)).fetchone()
    if exists:
        raise ValueError(f"Технология «{name}» уже есть в каталоге")
    cur = conn.execute(
        "INSERT INTO technologies (name, slug, category, query, so_tag) VALUES (?, ?, ?, ?, ?)",
        (name, slug, category, query, (so_tag or "").strip() or None),
    )
    conn.commit()
    return cur.lastrowid


def seed_catalog(conn) -> int:
    added = 0
    for name, category, query, tag in DEFAULT_TECHNOLOGIES:
        try:
            add_technology(conn, name, category, query, tag)
            added += 1
        except ValueError:
            pass
    return added


def run_pipeline(conn, mode: str = "demo", weeks: int = 1, today: date | None = None,
                 collector_list=None, sleep=None, tech_ids: list[int] | None = None) -> dict:
    """Ключевой сценарий: сбор -> пересчёт индекса -> оповещения."""
    if weeks < 1 or weeks > 12:
        raise ValueError("Число недель должно быть от 1 до 12")
    last = trends.last_full_week(today)
    target_weeks = demo.weeks_back(last, weeks)
    if collector_list is None:
        collector_list = demo.demo_collectors() if mode == "demo" else collectors.default_collectors()
    kwargs = {"sleep": sleep} if sleep else {}
    result = collectors.collect(conn, target_weeks, collector_list, tech_ids=tech_ids, **kwargs)
    # Пересчёт выполняется по последней неделе, за которую данные действительно есть:
    # при неудачном сборе неделя без данных не должна трактоваться как нулевая активность.
    origin = trends.preferred_origin(conn, last)
    row = conn.execute("SELECT MAX(week_start) AS w FROM metrics WHERE week_start <= ? AND origin = ?",
                       (last.isoformat(), origin)).fetchone()
    if not row["w"]:
        result.update(recalculated=0, alerts=0, calc_week=None)
        return result
    calc_week = date.fromisoformat(row["w"])
    snapshot = trends.recalculate(conn, until=calc_week)
    result["recalculated"] = len(snapshot)
    result["alerts"] = alerts.generate_alerts(conn, calc_week.isoformat())
    result["calc_week"] = calc_week.isoformat()
    return result


def latest_week(conn) -> str | None:
    row = conn.execute("SELECT MAX(calc_week) AS w FROM trend_snapshots").fetchone()
    return row["w"]


def ranking(conn, category: str | None = None, status: str | None = None, q: str | None = None) -> list[dict]:
    week = latest_week(conn)
    if not week:
        return []
    sql = ("SELECT t.id, t.name, t.slug, t.category, s.trend_index, s.status, s.popularity, s.growth_json "
           "FROM trend_snapshots s JOIN technologies t ON t.id = s.tech_id WHERE s.calc_week = ?")
    params: list = [week]
    if category:
        sql += " AND t.category = ?"
        params.append(category)
    if status:
        sql += " AND s.status = ?"
        params.append(status)
    if q:
        sql += " AND lower(t.name) LIKE ?"
        params.append(f"%{q.lower()}%")
    sql += " ORDER BY (s.status = ?) ASC, s.trend_index DESC, s.popularity DESC"
    params.append(trends.INSUFFICIENT)
    rows = []
    for r in conn.execute(sql, params).fetchall():
        d = dict(r)
        d["growth"] = json.loads(d.pop("growth_json"))
        if d["status"] in (trends.INSUFFICIENT, "Нет данных"):
            d["trend_index"] = None
            d["status"] = trends.INSUFFICIENT
        rows.append(d)
    return rows


def series(conn, tech_id: int, weeks: int = 26) -> dict:
    latest = latest_week(conn)
    if not latest:
        return {"weeks": [], "sources": {}}
    last = date.fromisoformat(latest)
    origin = trends.preferred_origin(conn, last)
    labels = [(last - timedelta(weeks=i)).isoformat() for i in range(weeks - 1, -1, -1)]
    data = trends.load_series(conn, tech_id, last, weeks, origin)
    return {"weeks": labels, "sources": {s: data.get(s, [None] * weeks) for s in demo.SOURCES},
            "origin": origin}


def data_origin(conn) -> dict:
    rows = conn.execute("SELECT origin, COUNT(*) AS n FROM metrics GROUP BY origin").fetchall()
    return {r["origin"]: r["n"] for r in rows}
