"""Сбор еженедельных упоминаний технологий из открытых API.

Используются только публичные эндпоинты без ключей (ключ GitHub — опционально):
  * GitHub Search API      — число репозиториев, созданных за неделю по запросу;
  * Stack Exchange API 2.3 — число вопросов с тегом за неделю (filter=total);
  * HN Algolia Search API  — число публикаций (stories) за неделю.
"""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

USER_AGENT = "TrendRadar-IT/1.0 (course project MVP)"
TIMEOUT = 15


class SourceError(RuntimeError):
    pass


def http_get_json(url: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                import gzip
                raw = gzip.decompress(raw)
            return json.loads(raw.decode("utf-8"))
    except Exception as exc:  # сеть, HTTP-ошибка, некорректный JSON
        raise SourceError(f"{url.split('?')[0]}: {exc}") from exc


def _ts(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


class GitHubCollector:
    code = "github"
    origin = "live"
    base = "https://api.github.com/search/repositories"
    pause = 6.5  # без токена — не более 10 поисковых запросов в минуту

    def __init__(self, fetch=http_get_json, token: str | None = None):
        self.fetch = fetch
        self.token = token or os.environ.get("GITHUB_TOKEN")
        if self.token:
            self.pause = 2.1

    def count(self, tech, week: date) -> int:
        end = week + timedelta(days=6)
        q = f'{tech["query"]} in:name,description,topics created:{week.isoformat()}..{end.isoformat()}'
        url = f"{self.base}?{urllib.parse.urlencode({'q': q, 'per_page': 1})}"
        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = self.fetch(url, headers)
        if "total_count" not in data:
            raise SourceError(f"GitHub: неожиданный ответ {str(data)[:120]}")
        return int(data["total_count"])


class StackOverflowCollector:
    code = "stackoverflow"
    origin = "live"
    base = "https://api.stackexchange.com/2.3/questions"
    pause = 0.2

    def __init__(self, fetch=http_get_json):
        self.fetch = fetch

    def count(self, tech, week: date) -> int:
        if not tech["so_tag"]:
            raise SourceError("для технологии не задан тег Stack Overflow")
        params = {"tagged": tech["so_tag"], "site": "stackoverflow", "filter": "total",
                  "fromdate": _ts(week), "todate": _ts(week + timedelta(days=7)) - 1}
        data = self.fetch(f"{self.base}?{urllib.parse.urlencode(params)}", None)
        if "total" not in data:
            raise SourceError(f"Stack Overflow: неожиданный ответ {str(data)[:120]}")
        return int(data["total"])


class HackerNewsCollector:
    code = "hackernews"
    origin = "live"
    base = "https://hn.algolia.com/api/v1/search"
    pause = 0.1

    def __init__(self, fetch=http_get_json):
        self.fetch = fetch

    def count(self, tech, week: date) -> int:
        params = {"query": tech["query"], "tags": "story", "hitsPerPage": 0,
                  "numericFilters": f"created_at_i>={_ts(week)},created_at_i<{_ts(week + timedelta(days=7))}"}
        data = self.fetch(f"{self.base}?{urllib.parse.urlencode(params)}", None)
        if "nbHits" not in data:
            raise SourceError(f"Hacker News: неожиданный ответ {str(data)[:120]}")
        return int(data["nbHits"])


def default_collectors(fetch=http_get_json):
    return [GitHubCollector(fetch), StackOverflowCollector(fetch), HackerNewsCollector(fetch)]


def collect(conn, weeks: list[date], collectors=None, tech_ids: list[int] | None = None,
            sleep=time.sleep) -> dict:
    """Собирает данные за указанные недели и сохраняет их в metrics (upsert).

    Ошибка одного источника не прерывает сбор по остальным — она записывается в журнал.
    """
    collectors = collectors or default_collectors()
    mode = "demo" if all(getattr(c, "origin", "live") == "demo" for c in collectors) else "live"
    run_id = conn.execute("INSERT INTO collection_runs (mode) VALUES (?)", (mode,)).lastrowid
    conn.commit()
    sql = "SELECT id, name, query, so_tag FROM technologies"
    techs = conn.execute(sql).fetchall()
    if tech_ids:
        techs = [t for t in techs if t["id"] in tech_ids]
    saved, errors = 0, []
    for tech in techs:
        for collector in collectors:
            for week in weeks:
                try:
                    value = collector.count(tech, week)
                except SourceError as exc:
                    errors.append(f"{tech['name']}/{collector.code}/{week}: {exc}")
                    continue
                finally:
                    sleep(collector.pause)
                record = conn.execute(
                    "INSERT INTO metrics (tech_id, source_code, week_start, mentions, origin) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT(tech_id, source_code, week_start) "
                    "DO UPDATE SET mentions=excluded.mentions, origin=excluded.origin, collected_at=datetime('now') "
                    "WHERE metrics.origin != 'live' OR excluded.origin = 'live'",
                    (tech["id"], collector.code, week.isoformat(), value, getattr(collector, "origin", "live")),
                )
                saved += record.rowcount
        conn.commit()
    status = "ok" if not errors else ("partial" if saved else "failed")
    conn.execute(
        "UPDATE collection_runs SET finished_at=datetime('now'), status=?, records=?, errors=? WHERE id=?",
        (status, saved, "\n".join(errors[:50]) or None, run_id),
    )
    conn.commit()
    return {"run_id": run_id, "status": status, "records": saved, "errors": errors}
