"""Автоматизированные проверки MVP TrendRadar IT (unittest, без сети).

Идентификаторы тестов T-xx соответствуют таблице функционального тестирования
в пояснительной записке.
"""
import json
import os
from unittest.mock import patch
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from trendradar import create_app, db, services, trends, alerts  # noqa: E402
from trendradar.collectors import (GitHubCollector, HackerNewsCollector, SourceError,  # noqa: E402
                                   StackOverflowCollector, collect)
from trendradar.demo import demo_collectors, demo_value, weeks_back  # noqa: E402

TODAY = date(2026, 11, 26)               # фиксированная «текущая» дата для воспроизводимости
LAST = trends.last_full_week(TODAY)      # 2026-11-16


def fresh_conn():
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    conn = db.connect(path)
    db.init_schema(conn)
    return conn, path


class TrendMathTests(unittest.TestCase):
    def test_T01_growth_formula(self):
        """T-01: прирост G = (R - P) / (P + k)."""
        self.assertAlmostEqual(trends.growth(150, 95), 0.55)
        self.assertAlmostEqual(trends.growth(0, 0), 0.0)
        self.assertAlmostEqual(trends.growth(10, 0), 2.0)

    def test_T02_weighted_index(self):
        """T-02: индекс — взвешенное среднее приростов по источникам с данными."""
        series = {"github": [10] * 4 + [20] * 4, "stackoverflow": [10] * 8}
        ti, growths, pop = trends.trend_index(series, {"github": 0.4, "stackoverflow": 0.3, "hackernews": 0.3})
        g_gh = (80 - 40) / 45
        self.assertAlmostEqual(ti, round(100 * (0.4 * g_gh) / 0.7, 1))
        self.assertEqual(set(growths), {"github", "stackoverflow"})
        self.assertEqual(pop, 80 + 40)

    def test_T03_short_series_ignored(self):
        """T-03: источник с неполной историей (< 8 недель) не учитывается."""
        ti, growths, _ = trends.trend_index({"github": [1, 2, 3]}, {"github": 1})
        self.assertEqual((ti, growths), (None, {}))

    def test_T04_status_boundaries(self):
        """T-04: границы статусов."""
        self.assertEqual(trends.status_for(40), "Взрывной рост")
        self.assertEqual(trends.status_for(39.9), "Рост")
        self.assertEqual(trends.status_for(10), "Рост")
        self.assertEqual(trends.status_for(9.9), "Стабильно")
        self.assertEqual(trends.status_for(-10), "Стабильно")
        self.assertEqual(trends.status_for(-10.1), "Спад")

    def test_T05_week_helpers(self):
        """T-05: последняя завершённая неделя начинается с понедельника."""
        self.assertEqual(LAST, date(2026, 11, 16))
        self.assertEqual(LAST.weekday(), 0)
        self.assertEqual(trends.last_full_week(date(2026, 11, 23)), date(2026, 11, 16))


class CollectorTests(unittest.TestCase):
    tech = {"id": 1, "name": "Rust", "query": "rust", "so_tag": "rust"}

    def test_T06_github_request_and_parse(self):
        """T-06: сборщик GitHub формирует запрос за неделю и читает total_count."""
        calls = []
        c = GitHubCollector(fetch=lambda url, h: calls.append((url, h)) or {"total_count": 321}, token="x")
        self.assertEqual(c.count(self.tech, date(2026, 11, 9)), 321)
        self.assertIn("created%3A2026-11-09..2026-11-15", calls[0][0])
        self.assertEqual(calls[0][1]["Authorization"], "Bearer x")

    def test_T07_stackoverflow_and_hn_parse(self):
        """T-07: сборщики Stack Overflow (total) и Hacker News (nbHits)."""
        so = StackOverflowCollector(fetch=lambda url, h: {"total": 77})
        hn = HackerNewsCollector(fetch=lambda url, h: {"nbHits": 12, "hits": []})
        self.assertEqual(so.count(self.tech, LAST), 77)
        self.assertEqual(hn.count(self.tech, LAST), 12)

    def test_T08_unexpected_response(self):
        """T-08: ответ без ожидаемого поля (например, превышен лимит) -> SourceError."""
        c = GitHubCollector(fetch=lambda url, h: {"message": "API rate limit exceeded"})
        with self.assertRaises(SourceError):
            c.count(self.tech, LAST)

    def test_T09_partial_failure_does_not_stop_collection(self):
        """T-09: отказ одного источника не прерывает сбор по остальным; ошибка в журнале."""
        conn, path = fresh_conn()
        services.add_technology(conn, "Rust", "Языки", "rust", "rust")

        def broken(url, h):
            raise SourceError("timeout")
        res = collect(conn, [LAST], [GitHubCollector(fetch=broken), HackerNewsCollector(fetch=lambda u, h: {"nbHits": 5})],
                      sleep=lambda s: None)
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["records"], 1)
        run = conn.execute("SELECT status, errors FROM collection_runs").fetchone()
        self.assertEqual(run["status"], "partial")
        self.assertIn("timeout", run["errors"])
        conn.close(); os.remove(path)

    def test_T10_upsert_idempotent(self):
        """T-10: повторный сбор той же недели обновляет запись, а не дублирует её."""
        conn, path = fresh_conn()
        services.add_technology(conn, "Rust", "Языки", "rust", "rust")
        for value in (5, 9):
            collect(conn, [LAST], [HackerNewsCollector(fetch=lambda u, h, v=value: {"nbHits": v})], sleep=lambda s: None)
        rows = conn.execute("SELECT mentions FROM metrics").fetchall()
        self.assertEqual([r["mentions"] for r in rows], [9])
        conn.close(); os.remove(path)

    def test_T25_github_pacing_includes_failures(self):
        conn, path = fresh_conn()
        self.addCleanup(os.remove, path)
        self.addCleanup(conn.close)
        services.add_technology(conn, "Rust", "Языки", "rust", "rust")
        clock = 0.0
        requests = []

        def fetch(url, headers):
            requests.append(clock)
            return {} if len(requests) % 2 else {"total_count": 1}

        def sleep(seconds):
            nonlocal clock
            clock += seconds

        with patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            collect(conn, weeks_back(LAST, 12), [GitHubCollector(fetch=fetch)], sleep=sleep)
        self.assertEqual(len(requests), 12)
        self.assertTrue(all(sum(t <= x < t + 60 for x in requests) <= 10 for t in requests))
        self.assertTrue(all(b - a == 6.5 for a, b in zip(requests, requests[1:])))


    def test_T11_demo_deterministic(self):
        """T-11: демо-генератор детерминирован и неотрицателен."""
        a = demo_value("Rust", "github", LAST, anchor=date(2025, 11, 24))
        b = demo_value("Rust", "github", LAST, anchor=date(2025, 11, 24))
        self.assertEqual(a, b)
        self.assertGreaterEqual(a, 0)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.conn, self.path = fresh_conn()
        services.seed_catalog(self.conn)
        anchor = LAST - timedelta(weeks=51)
        collect(self.conn, weeks_back(LAST - timedelta(weeks=1), 51), demo_collectors(anchor), sleep=lambda s: None)
        self.anchor = anchor

    def tearDown(self):
        self.conn.close(); os.remove(self.path)

    def test_T12_end_to_end_alert(self):
        """T-12: сквозной сценарий: отслеживание -> сбор недели -> пересчёт -> оповещение."""
        self.conn.execute("INSERT INTO users (email, password_hash) VALUES ('u@x.ru', 'h')")
        mcp = self.conn.execute("SELECT id FROM technologies WHERE name='Model Context Protocol'").fetchone()["id"]
        pg = self.conn.execute("SELECT id FROM technologies WHERE name='PostgreSQL'").fetchone()["id"]
        self.conn.execute("INSERT INTO watchlist (user_id, tech_id, threshold) VALUES (1, ?, 30), (1, ?, 30)", (mcp, pg))
        self.conn.commit()
        res = services.run_pipeline(self.conn, weeks=1, today=TODAY, collector_list=demo_collectors(self.anchor),
                                    sleep=lambda s: None)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["records"], 24 * 3)
        self.assertEqual(res["recalculated"], 24)
        notes = self.conn.execute("SELECT tech_id, message FROM notifications").fetchall()
        self.assertEqual([n["tech_id"] for n in notes], [mcp])           # PostgreSQL ниже порога
        self.assertIn("превысил порог +30%", notes[0]["message"])
        # повторный запуск за ту же неделю не дублирует оповещение
        res2 = services.run_pipeline(self.conn, weeks=1, today=TODAY, collector_list=demo_collectors(self.anchor),
                                     sleep=lambda s: None)
        self.assertEqual(res2["alerts"], 0)

    def test_T23_failed_collection_keeps_previous_week(self):
        """T-23: при полном отказе источников индекс считается по последней неделе с данными."""
        def broken(url, h):
            raise SourceError("network unreachable")
        before = LAST - timedelta(weeks=1)
        trends.recalculate(self.conn, until=before)
        expected = {r["name"]: r["trend_index"] for r in services.ranking(self.conn)}
        res = services.run_pipeline(self.conn, weeks=1, today=TODAY, sleep=lambda s: None,
                                    collector_list=[GitHubCollector(fetch=broken), HackerNewsCollector(fetch=broken)])
        self.assertEqual(res["status"], "failed")
        self.assertEqual(res["calc_week"], before.isoformat())
        self.assertEqual({r["name"]: r["trend_index"] for r in services.ranking(self.conn)}, expected)

    def test_T24_gap_and_mixed_origins(self):
        tid = self.conn.execute("SELECT id FROM technologies WHERE name='Rust'").fetchone()[0]
        weeks = weeks_back(LAST, 8)
        github = GitHubCollector(fetch=lambda u, h: {"total_count": 0})
        collect(self.conn, weeks[:3] + weeks[4:], [github], [tid], sleep=lambda _: None)
        collect(self.conn, weeks, demo_collectors(self.anchor), [tid], sleep=lambda _: None)
        trends.recalculate(self.conn, until=LAST)
        row = next(r for r in services.ranking(self.conn) if r["id"] == tid)
        self.assertIsNone(row["trend_index"])
        self.assertEqual(row["status"], "Недостаточно данных")
        series = services.series(self.conn, tid, 8)
        self.assertEqual(series["origin"], "live")
        self.assertEqual(series["sources"]["github"], [0, 0, 0, None, 0, 0, 0, 0])
        self.assertEqual(series["sources"]["hackernews"], [None] * 8)
        collect(self.conn, weeks[3:4], [github], [tid], sleep=lambda _: None)
        trends.recalculate(self.conn, until=LAST)
        row = next(r for r in services.ranking(self.conn) if r["id"] == tid)
        self.assertEqual(row["trend_index"], 0.0)
        self.assertEqual(row["status"], "Стабильно")

    def test_T13_ranking_order_and_filters(self):
        """T-13: рейтинг отсортирован по индексу, фильтры по категории и статусу работают."""
        trends.recalculate(self.conn, until=LAST - timedelta(weeks=1))
        rows = services.ranking(self.conn)
        self.assertEqual(len(rows), 24)
        idx = [r["trend_index"] for r in rows]
        self.assertEqual(idx, sorted(idx, reverse=True))
        self.assertTrue(all(r["category"] == "Данные" for r in services.ranking(self.conn, category="Данные")))
        self.assertTrue(all(r["status"] == "Спад" for r in services.ranking(self.conn, status="Спад")))

    def test_T14_add_technology_validation(self):
        """T-14: дубликат и пустые поля при добавлении технологии отклоняются."""
        with self.assertRaises(ValueError):
            services.add_technology(self.conn, "Rust", "Языки", "rust", "rust")
        with self.assertRaises(ValueError):
            services.add_technology(self.conn, "", "Языки", "x", None)
        tid = services.add_technology(self.conn, "Gleam", "Языки", "gleam lang", "gleam")
        self.assertEqual(self.conn.execute("SELECT slug FROM technologies WHERE id=?", (tid,)).fetchone()[0], "gleam")


class WebTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        self.app = create_app({"TESTING": True, "DATABASE": self.path, "SECRET_KEY": "test"})
        conn = db.connect(self.path)
        db.init_schema(conn)
        services.seed_catalog(conn)
        anchor = LAST - timedelta(weeks=51)
        collect(conn, weeks_back(LAST, 52), demo_collectors(anchor), sleep=lambda s: None)
        trends.recalculate(conn, until=LAST)
        conn.close()
        self.client = self.app.test_client()

    def tearDown(self):
        os.remove(self.path)

    def register(self, email="ann@example.com", password="secret123"):
        return self.client.post("/register", data={"email": email, "password": password})

    def test_T15_dashboard_and_api(self):
        """T-15: главная страница и API рейтинга доступны без входа."""
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Рейтинг IT-трендов", r.get_data(as_text=True))
        data = self.client.get("/api/trends").get_json()
        self.assertEqual(data["count"], 24)
        self.assertEqual(data["calc_week"], LAST.isoformat())

    def test_T16_series_api(self):
        """T-16: API временного ряда возвращает 26 недель по трём источникам; 404 для неизвестной."""
        d = self.client.get("/api/technologies/rust/series?weeks=26").get_json()
        self.assertEqual(len(d["weeks"]), 26)
        self.assertEqual(set(d["sources"]), {"github", "stackoverflow", "hackernews"})
        self.assertEqual(self.client.get("/api/technologies/nope/series").status_code, 404)

    def test_T17_registration_validation(self):
        """T-17: регистрация: короткий пароль и повторная почта отклоняются."""
        self.assertEqual(self.client.post("/register", data={"email": "a@b.ru", "password": "123"}).status_code, 400)
        self.assertEqual(self.register().status_code, 302)
        self.client.post("/logout")
        r = self.register()
        self.assertEqual(r.status_code, 400)
        self.assertIn("уже зарегистрирован", r.get_data(as_text=True))

    def test_T18_login(self):
        """T-18: вход с неверным паролем -> 401, с верным -> переход на главную."""
        self.register(); self.client.post("/logout")
        self.assertEqual(self.client.post("/login", data={"email": "ann@example.com", "password": "bad"}).status_code, 401)
        r = self.client.post("/login", data={"email": "ann@example.com", "password": "secret123"})
        self.assertEqual(r.status_code, 302)

    def test_T19_watchlist_requires_login_and_validates(self):
        """T-19: отслеживание доступно только после входа; порог вне диапазона отклоняется."""
        self.assertEqual(self.client.get("/watchlist").status_code, 302)
        self.register()
        self.client.post("/watchlist/add", data={"tech_id": 1, "threshold": 0, "direction": "up"})
        self.assertNotIn("Model Context Protocol", self.client.get("/watchlist").get_data(as_text=True).split("Оповещения")[0])
        self.client.post("/watchlist/add", data={"tech_id": 1, "threshold": 25, "direction": "up"})
        self.assertIn("рост выше +25%", self.client.get("/watchlist").get_data(as_text=True))

    def test_T20_admin_access(self):
        """T-20: обычная регистрация и явное локальное назначение администратора."""
        self.register("admin@example.com")
        self.assertEqual(self.client.get("/admin").status_code, 403)
        result = self.app.test_cli_runner().invoke(args=["grant-admin", "admin@example.com"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self.client.get("/admin").status_code, 200)
        self.client.post("/logout")
        self.register("user@example.com"); self.assertEqual(self.client.get("/admin").status_code, 403)

    def test_T26_watchlists_and_notifications_are_private(self):
        self.register("owner@example.com")
        self.client.post("/watchlist/add", data={"tech_id": 1, "threshold": 25, "direction": "up"})
        with db.connect(self.path) as conn:
            item = conn.execute("SELECT id, user_id FROM watchlist").fetchone()
            conn.execute(
                "INSERT INTO notifications (user_id, tech_id, calc_week, trend_index, message) "
                "VALUES (?, 1, ?, 26, 'Частное оповещение')",
                (item["user_id"], LAST.isoformat()),
            )
        self.client.post("/logout")
        self.register("other@example.com")
        page = self.client.get("/watchlist").get_data(as_text=True)
        self.assertNotIn("Частное оповещение", page)
        self.assertNotIn("рост выше +25%", page)
        self.client.post(f"/watchlist/{item['id']}/delete")
        self.client.post("/notifications/read")
        with db.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT is_read FROM notifications").fetchone()[0], 0)

    def test_T21_csv_export(self):
        """T-21: экспорт рейтинга в CSV (UTF-8 с BOM, разделитель «;»)."""
        r = self.client.get("/api/export.csv")
        text = r.data.decode("utf-8-sig")
        self.assertEqual(r.mimetype, "text/csv")
        self.assertEqual(len(text.strip().splitlines()), 25)
        self.assertTrue(text.startswith("Технология;Категория;Трендовый индекс"))

    def test_T22_open_redirect_blocked(self):
        """T-22: параметр next не позволяет перенаправить на внешний сайт."""
        self.register(); self.client.post("/logout")
        r = self.client.post("/login?next=//evil.example", data={"email": "ann@example.com", "password": "secret123"})
        self.assertEqual(r.headers["Location"], "/")


if __name__ == "__main__":
    unittest.main(verbosity=2)
