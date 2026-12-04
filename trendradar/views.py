"""HTTP-маршруты: веб-интерфейс и REST API."""
import csv
import io
import re
from functools import wraps

from flask import (Blueprint, Response, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import services
from .db import get_db
from .trends import INSUFFICIENT, STATUS_THRESHOLDS

bp = Blueprint("web", __name__)
api = Blueprint("api", __name__, url_prefix="/api")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STATUSES = [t for _b, t in STATUS_THRESHOLDS] + [INSUFFICIENT]


# ---------- служебное ----------
@bp.before_app_request
def load_user():
    uid = session.get("user_id")
    g.user = None
    if uid:
        g.user = get_db().execute("SELECT id, email, is_admin FROM users WHERE id = ?", (uid,)).fetchone()
        if g.user:
            g.unread = get_db().execute(
                "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0", (uid,)
            ).fetchone()[0]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Войдите, чтобы продолжить", "warn")
            return redirect(url_for("web.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user["is_admin"]:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def categories(conn):
    return [r[0] for r in conn.execute("SELECT DISTINCT category FROM technologies ORDER BY category")]


# ---------- публичные страницы ----------
@bp.route("/")
def index():
    conn = get_db()
    category = request.args.get("category") or None
    status = request.args.get("status") or None
    q = request.args.get("q") or None
    rows = services.ranking(conn, category, status, q)
    all_rows = services.ranking(conn)
    summary = {
        "total": len(all_rows),
        "rising": sum(1 for r in all_rows if r["status"] in ("Взрывной рост", "Рост")),
        "falling": sum(1 for r in all_rows if r["status"] == "Спад"),
        "week": services.latest_week(conn),
        "origin": services.data_origin(conn),
    }
    return render_template("index.html", rows=rows, summary=summary, categories=categories(conn),
                           statuses=STATUSES, f={"category": category, "status": status, "q": q})


@bp.route("/tech/<slug>")
def tech(slug):
    conn = get_db()
    t = conn.execute("SELECT * FROM technologies WHERE slug = ?", (slug,)).fetchone()
    if t is None:
        abort(404)
    snap = next((r for r in services.ranking(conn) if r["id"] == t["id"]), None)
    watch = None
    if g.user:
        watch = conn.execute("SELECT * FROM watchlist WHERE user_id = ? AND tech_id = ?",
                             (g.user["id"], t["id"])).fetchone()
    sources = {r["code"]: dict(r) for r in conn.execute("SELECT * FROM sources")}
    return render_template("tech.html", t=t, snap=snap, watch=watch, sources=sources)


@bp.route("/compare")
def compare():
    conn = get_db()
    techs = conn.execute("SELECT name, slug FROM technologies ORDER BY name").fetchall()
    selected = [s for s in request.args.getlist("t") if s][:4]
    return render_template("compare.html", techs=techs, selected=selected)


# ---------- аутентификация ----------
@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        error = None
        if not EMAIL_RE.match(email):
            error = "Укажите корректный адрес электронной почты"
        elif len(password) < 8:
            error = "Пароль должен содержать не менее 8 символов"
        else:
            conn = get_db()
            if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                error = "Пользователь с такой почтой уже зарегистрирован"
            else:
                cur = conn.execute("INSERT INTO users (email, password_hash) VALUES (?, ?)",
                                   (email, generate_password_hash(password)))
                conn.commit()
                session.clear()
                session["user_id"] = cur.lastrowid
                flash("Аккаунт создан", "ok")
                return redirect(url_for("web.index"))
        flash(error, "error")
        return render_template("auth.html", mode="register", email=email), 400
    return render_template("auth.html", mode="register")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], request.form.get("password", "")):
            flash("Неверная почта или пароль", "error")
            return render_template("auth.html", mode="login", email=email), 401
        session.clear()
        session["user_id"] = user["id"]
        nxt = request.args.get("next", "")
        return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("web.index"))
    return render_template("auth.html", mode="login")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("web.index"))


# ---------- отслеживание и оповещения ----------
@bp.route("/watchlist")
@login_required
def watchlist():
    conn = get_db()
    items = conn.execute(
        "SELECT w.*, t.name, t.slug, CASE WHEN s.status NOT IN ('Недостаточно данных', 'Нет данных') THEN s.trend_index END AS trend_index, s.status FROM watchlist w "
        "JOIN technologies t ON t.id = w.tech_id "
        "LEFT JOIN trend_snapshots s ON s.tech_id = w.tech_id AND s.calc_week = ? "
        "WHERE w.user_id = ? ORDER BY t.name", (services.latest_week(conn), g.user["id"])).fetchall()
    notes = conn.execute(
        "SELECT n.*, t.slug FROM notifications n JOIN technologies t ON t.id = n.tech_id "
        "WHERE n.user_id = ? ORDER BY n.calc_week DESC, n.id DESC LIMIT 50", (g.user["id"],)).fetchall()
    return render_template("watchlist.html", items=items, notes=notes)


@bp.route("/watchlist/add", methods=["POST"])
@login_required
def watch_add():
    conn = get_db()
    tech_id = request.form.get("tech_id", type=int)
    threshold = request.form.get("threshold", type=float)
    direction = request.form.get("direction", "up")
    t = conn.execute("SELECT slug FROM technologies WHERE id = ?", (tech_id,)).fetchone()
    if t is None:
        abort(404)
    if threshold is None or not (0 < threshold <= 1000) or direction not in ("up", "down"):
        flash("Порог должен быть числом от 1 до 1000 %", "error")
        return redirect(url_for("web.tech", slug=t["slug"]))
    conn.execute(
        "INSERT INTO watchlist (user_id, tech_id, threshold, direction) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(user_id, tech_id) DO UPDATE SET threshold=excluded.threshold, direction=excluded.direction",
        (g.user["id"], tech_id, threshold, direction))
    conn.commit()
    flash("Технология добавлена в список отслеживания", "ok")
    return redirect(url_for("web.tech", slug=t["slug"]))


@bp.route("/watchlist/<int:item_id>/delete", methods=["POST"])
@login_required
def watch_delete(item_id):
    conn = get_db()
    conn.execute("DELETE FROM watchlist WHERE id = ? AND user_id = ?", (item_id, g.user["id"]))
    conn.commit()
    return redirect(url_for("web.watchlist"))


@bp.route("/notifications/read", methods=["POST"])
@login_required
def notifications_read():
    conn = get_db()
    conn.execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (g.user["id"],))
    conn.commit()
    return redirect(url_for("web.watchlist"))


# ---------- управление данными ----------
@bp.route("/admin")
@admin_required
def admin():
    conn = get_db()
    runs = conn.execute("SELECT * FROM collection_runs ORDER BY id DESC LIMIT 15").fetchall()
    techs = conn.execute("SELECT * FROM technologies ORDER BY category, name").fetchall()
    return render_template("admin.html", runs=runs, techs=techs, categories=categories(conn),
                           origin=services.data_origin(conn), week=services.latest_week(conn))


@bp.route("/admin/technologies", methods=["POST"])
@admin_required
def admin_add_tech():
    f = request.form
    try:
        services.add_technology(get_db(), f.get("name", ""), f.get("category", ""), f.get("query", ""), f.get("so_tag"))
        flash("Технология добавлена. Данные появятся после следующего сбора", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("web.admin"))


@bp.route("/admin/collect", methods=["POST"])
@admin_required
def admin_collect():
    mode = request.form.get("mode", "demo")
    weeks = request.form.get("weeks", 1, type=int)
    try:
        res = services.run_pipeline(get_db(), mode=mode, weeks=weeks)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("web.admin"))
    level = "ok" if res["status"] == "ok" else "warn"
    flash(f"Сбор ({mode}) завершён: {res['status']}, записей {res['records']}, "
          f"пересчитано технологий {res['recalculated']}, новых оповещений {res['alerts']}"
          + (f", ошибок {len(res['errors'])}" if res["errors"] else ""), level)
    return redirect(url_for("web.admin"))


# ---------- REST API ----------
@api.route("/trends")
def api_trends():
    conn = get_db()
    rows = services.ranking(conn, request.args.get("category"), request.args.get("status"), request.args.get("q"))
    return jsonify({"calc_week": services.latest_week(conn), "count": len(rows), "items": rows})


@api.route("/technologies/<slug>/series")
def api_series(slug):
    conn = get_db()
    t = conn.execute("SELECT id, name FROM technologies WHERE slug = ?", (slug,)).fetchone()
    if t is None:
        return jsonify({"error": "not found"}), 404
    weeks = max(8, min(request.args.get("weeks", 26, type=int), 104))
    return jsonify({"name": t["name"], **services.series(conn, t["id"], weeks)})


@api.route("/export.csv")
def api_export():
    rows = services.ranking(get_db())
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Технология", "Категория", "Трендовый индекс, %", "Статус", "Упоминаний за 4 недели",
                "GitHub, %", "Stack Overflow, %", "Hacker News, %"])
    for r in rows:
        gr = r["growth"]
        w.writerow([r["name"], r["category"], r["trend_index"], r["status"], r["popularity"],
                    gr.get("github", ""), gr.get("stackoverflow", ""), gr.get("hackernews", "")])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=trendradar.csv"})
