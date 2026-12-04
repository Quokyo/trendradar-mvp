"""TrendRadar IT — платформа мониторинга трендов в IT-индустрии (MVP)."""
import os
import secrets

import click
from flask import Flask

from . import db


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("TRENDRADAR_SECRET", secrets.token_hex(16)),
        DATABASE=os.path.join(app.instance_path, "trendradar.sqlite3"),
    )
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.instance_path, exist_ok=True)

    app.teardown_appcontext(db.close_db)

    from . import views
    app.register_blueprint(views.bp)
    app.register_blueprint(views.api)

    register_cli(app)
    return app


def register_cli(app: Flask) -> None:
    from . import services, trends
    from .demo import HISTORY_WEEKS, demo_collectors, weeks_back
    from .collectors import collect

    @app.cli.command("init-db")
    def init_db_cmd():
        """Создать таблицы и справочник источников."""
        conn = db.connect(app.config["DATABASE"])
        db.init_schema(conn)
        click.echo("База данных инициализирована")

    @app.cli.command("grant-admin")
    @click.argument("email")
    def grant_admin(email):
        """Назначить администратора среди зарегистрированных пользователей."""
        conn = db.get_db()
        db.init_schema(conn)
        updated = conn.execute("UPDATE users SET is_admin = 1 WHERE email = ?", (email.strip().lower(),))
        if not updated.rowcount:
            raise click.ClickException("Пользователь с указанным адресом не найден")
        conn.commit()
        click.echo("Права администратора назначены")

    @app.cli.command("seed-demo")
    def seed_demo_cmd():
        """Каталог технологий + 51 неделя демо-данных + демо-пользователь."""
        from werkzeug.security import generate_password_hash
        conn = db.connect(app.config["DATABASE"])
        db.init_schema(conn)
        added = services.seed_catalog(conn)
        last = trends.last_full_week() - __import__("datetime").timedelta(weeks=1)
        result = collect(conn, weeks_back(last, HISTORY_WEEKS - 1), demo_collectors(), sleep=lambda _s: None)
        trends.recalculate(conn, until=last)
        conn.execute(
            "INSERT OR IGNORE INTO users (email, password_hash, is_admin) VALUES (?, ?, 1)",
            ("demo@trendradar.local", generate_password_hash("demo12345")),
        )
        user_id = conn.execute("SELECT id FROM users WHERE email='demo@trendradar.local'").fetchone()["id"]
        for name, thr, direction in (("Model Context Protocol", 30, "up"), ("Rust", 40, "up"), ("jQuery", 5, "down")):
            tech = conn.execute("SELECT id FROM technologies WHERE name = ?", (name,)).fetchone()
            conn.execute("INSERT OR IGNORE INTO watchlist (user_id, tech_id, threshold, direction) VALUES (?, ?, ?, ?)",
                         (user_id, tech["id"], thr, direction))
        conn.commit()
        click.echo(f"Технологий добавлено: {added}; записей метрик: {result['records']}; "
                   f"последняя неделя: {last}. Вход: demo@trendradar.local / demo12345")

    @app.cli.command("collect")
    @click.option("--mode", type=click.Choice(["live", "demo"]), default="live")
    @click.option("--weeks", type=int, default=1, help="Сколько последних завершённых недель собрать")
    @click.option("--technology", "slugs", multiple=True, help="Ограничить сбор указанными slug")
    def collect_cmd(mode, weeks, slugs):
        """Собрать данные, пересчитать индекс и сформировать оповещения."""
        conn = db.connect(app.config["DATABASE"])
        db.init_schema(conn)
        services.seed_catalog(conn)
        tech_ids = []
        for slug in slugs:
            row = conn.execute("SELECT id FROM technologies WHERE slug = ?", (slug,)).fetchone()
            if row is None:
                raise click.ClickException(f"Неизвестная технология: {slug}")
            tech_ids.append(row["id"])
        res = services.run_pipeline(conn, mode=mode, weeks=weeks, tech_ids=tech_ids or None)
        click.echo(f"Статус: {res['status']}; записей: {res['records']}; пересчитано: {res['recalculated']}; "
                   f"оповещений: {res['alerts']}")
        for err in res["errors"][:10]:
            click.echo(f"  ошибка: {err}")
