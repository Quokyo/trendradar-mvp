"""Генератор демонстрационных данных.

Используется, когда внешние API недоступны (нет сети, исчерпаны лимиты),
а также для воспроизводимых проверок. Значения детерминированы: одна и та же
технология, источник и неделя всегда дают одно и то же число.
Все такие записи помечаются origin='demo' и отображаются в интерфейсе.
"""
import hashlib
import math
import random
from datetime import date, timedelta

from .trends import last_full_week

HISTORY_WEEKS = 52


def default_anchor() -> date:
    """Неделя № 0 демонстрационного ряда: за 51 неделю до последней завершённой."""
    return last_full_week() - timedelta(weeks=HISTORY_WEEKS - 1)

# Базовый уровень упоминаний в неделю (github, stackoverflow, hackernews) и профиль динамики
PROFILES = {
    "Model Context Protocol": ((40, 2, 6), "explode:47"),
    "LangChain": ((260, 90, 14), "cooling"),
    "PyTorch": ((520, 160, 18), "stable"),
    "Ollama": ((120, 8, 9), "explode:36"),
    "Rust": ((900, 230, 45), "grow:1.008"),
    "Go": ((1100, 260, 30), "stable"),
    "Kotlin": ((650, 210, 8), "stable"),
    "TypeScript": ((2600, 620, 25), "stable"),
    "Zig": ((90, 6, 12), "grow:1.025"),
    "React": ((3200, 1100, 30), "stable"),
    "Svelte": ((260, 40, 7), "stable"),
    "htmx": ((70, 12, 9), "grow:1.03"),
    "jQuery": ((300, 210, 2), "decline:0.985"),
    "FastAPI": ((480, 110, 6), "grow:1.015"),
    "Spring Boot": ((900, 380, 3), "stable"),
    "Bun": ((140, 15, 10), "grow:1.028"),
    "PostgreSQL": ((700, 420, 28), "stable"),
    "ClickHouse": ((60, 25, 6), "grow:1.022"),
    "DuckDB": ((80, 18, 9), "grow:1.04"),
    "Kubernetes": ((800, 240, 16), "stable"),
    "Terraform": ((420, 150, 8), "cooling"),
    "OpenTofu": ((25, 3, 3), "grow:1.045"),
    "WebAssembly": ((180, 30, 12), "stable"),
    "Flutter": ((900, 520, 5), "decline:0.993"),
}
SOURCES = ("github", "stackoverflow", "hackernews")


def _factor(profile: str, n: int) -> float:
    """Множитель уровня на неделе n (n=0 — первая неделя демонстрационного ряда)."""
    if profile.startswith("explode"):  # логистический взлёт с центром в неделе c
        c = int(profile.split(":")[1])
        return 0.3 + 6.0 / (1 + math.exp(-(n - c) / 3.5))
    if profile.startswith("grow"):  # устойчивый рост с недельным темпом r
        return float(profile.split(":")[1]) ** n
    if profile == "cooling":      # пик и плавное охлаждение
        return 1.25 * math.exp(-((n - 20) / 30) ** 2) + 0.15
    if profile.startswith("decline"):  # спад с недельным темпом r < 1
        return float(profile.split(":")[1]) ** n
    return 1.0 + 0.04 * math.sin(n / 8)  # stable


def demo_value(tech_name: str, source: str, week: date, anchor: date | None = None) -> int:
    base, profile = PROFILES.get(tech_name, ((50, 10, 3), "stable"))
    n = (week - (anchor or default_anchor())).days // 7
    level = base[SOURCES.index(source)] * _factor(profile, n)
    if source == "stackoverflow":  # общее снижение активности платформы
        level *= 0.996 ** n
    seed = int(hashlib.md5(f"{tech_name}|{source}|{week}".encode()).hexdigest()[:8], 16)
    noise = random.Random(seed).gauss(1.0, 0.08)
    return max(0, round(level * noise))


class DemoCollector:
    """Имитация источника с тем же интерфейсом, что и реальные сборщики."""
    origin = "demo"
    pause = 0

    def __init__(self, code: str, anchor: date | None = None):
        self.code = code
        self.anchor = anchor

    def count(self, tech, week: date) -> int:
        return demo_value(tech["name"], self.code, week, self.anchor)


def demo_collectors(anchor: date | None = None):
    return [DemoCollector(s, anchor) for s in SOURCES]


def weeks_back(last: date, count: int) -> list[date]:
    return [last - timedelta(weeks=i) for i in range(count - 1, -1, -1)]
