"""Формирование оповещений по спискам отслеживания."""


def generate_alerts(conn, calc_week: str) -> int:
    """Создаёт уведомления для записей watchlist, у которых трендовый индекс
    за неделю calc_week пересёк порог пользователя. Повторно за ту же неделю
    уведомление не создаётся (уникальный ключ user_id, tech_id, calc_week)."""
    rows = conn.execute(
        """
        SELECT w.user_id, w.tech_id, w.threshold, w.direction, t.name,
               s.trend_index, s.status
        FROM watchlist w
        JOIN trend_snapshots s ON s.tech_id = w.tech_id AND s.calc_week = ?
        JOIN technologies t ON t.id = w.tech_id
        WHERE s.status NOT IN ('Недостаточно данных', 'Нет данных')
        """,
        (calc_week,),
    ).fetchall()
    created = 0
    for r in rows:
        ti = r["trend_index"]
        if r["direction"] == "up" and ti >= r["threshold"]:
            msg = f"{r['name']}: трендовый индекс {ti:+.1f}% превысил порог +{r['threshold']:.0f}% ({r['status']})"
        elif r["direction"] == "down" and ti <= -r["threshold"]:
            msg = f"{r['name']}: трендовый индекс {ti:+.1f}% опустился ниже порога −{r['threshold']:.0f}% ({r['status']})"
        else:
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO notifications (user_id, tech_id, calc_week, trend_index, message) "
            "VALUES (?, ?, ?, ?, ?)",
            (r["user_id"], r["tech_id"], calc_week, ti, msg),
        )
        created += cur.rowcount
    conn.commit()
    return created
