from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for

from . import db
from .auth import sign_in
from .catalog import ENTITIES, InputError, report_period, validate


bp = Blueprint("web", __name__)


def login_redirect():
    return redirect(url_for("web.login"))


@bp.app_context_processor
def navigation():
    return {"entities": ENTITIES}


@bp.get("/")
def home():
    return redirect(url_for(".records", entity="trips"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if sign_in(request.form.get("login"), request.form.get("password")):
            return redirect(url_for(".home"), code=303)
        return render_template("login.html", error="Неверный логин или пароль."), 401
    if "user" in session:
        return redirect(url_for(".home"))
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for(".login"), code=303)


def entity_spec(entity):
    if entity not in ENTITIES:
        abort(404)
    return ENTITIES[entity]


def choices(spec):
    return {field.key: db.labels(field.relation) for field in spec.fields if field.relation}


@bp.get("/reports/catches")
def catch_report():
    start = request.args.get("start", "")
    end = request.args.get("end", "")
    if "start" not in request.args and "end" not in request.args:
        today = date.today()
        start, end = today.replace(day=1).isoformat(), today.isoformat()
    try:
        period = report_period(start, end)
    except InputError as error:
        return render_template("report.html", start=start, end=end, error=str(error)), error.status
    return render_template("report.html", start=start, end=end, report=db.catch_report(*period))


@bp.get("/registry/<entity>")
def records(entity):
    spec = entity_spec(entity)
    return render_template("registry.html", entity=entity, spec=spec, rows=db.list_records(entity), options=choices(spec))


@bp.route("/registry/<entity>/new", methods=["GET", "POST"])
@bp.route("/registry/<entity>/<int:record_id>/edit", methods=["GET", "POST"])
def edit(entity, record_id=None):
    spec = entity_spec(entity)
    values = {}
    error = None
    status = 200
    if request.method == "POST":
        values = {key: value for key, value in request.form.items() if key != "csrf_token"}
        try:
            db.save_record(entity, validate(spec, values), record_id)
        except InputError as failure:
            error, status = str(failure), failure.status
        else:
            flash("Запись сохранена.")
            return redirect(url_for(".records", entity=entity), code=303)
    elif record_id is not None:
        values = db.get_record(entity, record_id)
    return render_template("edit.html", entity=entity, spec=spec, record_id=record_id,
                           values=values, options=choices(spec), error=error), status


@bp.route("/registry/<entity>/<int:record_id>/delete", methods=["GET", "POST"])
def delete(entity, record_id):
    spec = entity_spec(entity)
    if request.method == "POST":
        db.delete_record(entity, record_id)
        flash("Запись удалена.")
        return redirect(url_for(".records", entity=entity), code=303)
    row = db.get_record(entity, record_id)
    return render_template("delete.html", entity=entity, spec=spec, row=row, options=choices(spec))
