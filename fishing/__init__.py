from datetime import date
from hmac import compare_digest
import logging
import os
from secrets import token_urlsafe

from dotenv import load_dotenv
from flask import Flask, abort, current_app, g, jsonify, render_template, request, session
from flask.json.provider import DefaultJSONProvider
from psycopg import Error as DatabaseError
from werkzeug.exceptions import HTTPException

from . import api, db, web
from .catalog import InputError


HTTP_MESSAGES = {
    400: "Некорректный запрос.",
    401: "Войдите в систему.",
    403: "Обновите страницу или получите новый токен формы.",
    404: "Страница или запись не найдена.",
    405: "Метод запроса не поддерживается.",
    413: "Запрос слишком большой.",
    415: "Ожидается запрос с Content-Type: application/json.",
    500: "Внутренняя ошибка приложения.",
}


class JSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, date):
            return value.isoformat()
        return DefaultJSONProvider.default(value)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = token_urlsafe(32)
    return session["csrf_token"]


def check_origin_token():
    supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    expected = session.get("csrf_token")
    if not expected or not compare_digest(supplied.encode(), expected.encode()):
        abort(403)


def error_response(status, message):
    if request.path == "/api" or request.path.startswith("/api/"):
        return jsonify(error=message, status=status), status
    return render_template("error.html", status=status, message=message), status


def create_app(config=None):
    load_dotenv()
    app = Flask(__name__)
    app.json = JSONProvider(app)
    app.config.from_mapping(
        DATABASE_URL=os.getenv("DATABASE_URL"),
        SECRET_KEY=os.getenv("SECRET_KEY"),
        ADMIN_LOGIN=os.getenv("ADMIN_LOGIN", "admin"),
        ADMIN_PASSWORD=os.getenv("ADMIN_PASSWORD"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE") == "1",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config:
        app.config.update(config)
    missing = [key for key in ("DATABASE_URL", "SECRET_KEY", "ADMIN_LOGIN", "ADMIN_PASSWORD") if not app.config[key]]
    if missing:
        raise RuntimeError("Заполните переменные окружения: " + ", ".join(missing))

    level = os.getenv("LOG_LEVEL", "INFO").upper()
    app.logger.setLevel(getattr(logging, level, logging.INFO))
    app.teardown_appcontext(db.close_db)
    app.cli.add_command(db.init_db)
    app.cli.add_command(db.seed_db)
    app.add_template_global(csrf_token)
    app.add_template_filter(lambda value: value.strftime("%d.%m.%Y") if isinstance(value, date) else value, "display")
    app.register_blueprint(web.bp)
    app.register_blueprint(api.bp)

    @app.before_request
    def protect_request():
        g.request_id = token_urlsafe(9)
        if request.endpoint is None or request.endpoint in {"static", "health"}:
            return None
        if request.endpoint not in {"web.login", "api.login", "api.session_info"} and "user" not in session:
            if request.blueprint == "web":
                return web.login_redirect()
            abort(401)
        if request.method in {"POST", "PUT", "DELETE"}:
            check_origin_token()
        return None

    @app.after_request
    def log_response(response):
        request_id = getattr(g, "request_id", "-")
        route = request.url_rule.rule if request.url_rule else "-"
        if response.status_code >= 400:
            level = logging.ERROR if response.status_code >= 500 else logging.WARNING
        else:
            level = logging.INFO
        app.logger.log(level, "%s %s status=%s request_id=%s", request.method, route, response.status_code, request_id)
        response.headers["X-Request-ID"] = request_id
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health():
        try:
            db.connection().execute("SELECT id FROM catches LIMIT 1")
        except DatabaseError as error:
            app.logger.error("Проверка БД: %s SQLSTATE=%s", type(error).__name__, error.sqlstate)
            return jsonify(status="unavailable", database="error"), 503
        return jsonify(status="ok", database="ok")

    @app.errorhandler(InputError)
    def invalid_input(error):
        return error_response(error.status, str(error))

    @app.errorhandler(HTTPException)
    def http_error(error):
        response, status = error_response(error.code, HTTP_MESSAGES.get(error.code, "Ошибка запроса."))
        response = app.make_response((response, status))
        if "Allow" in error.get_response().headers:
            response.headers["Allow"] = error.get_response().headers["Allow"]
        return response

    @app.errorhandler(DatabaseError)
    def database_error(error):
        current_app.logger.error("Ошибка БД: %s SQLSTATE=%s", type(error).__name__, error.sqlstate)
        return error_response(503, "Ошибка базы данных. Повторите запрос позже.")

    return app
