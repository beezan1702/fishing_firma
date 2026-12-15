from flask import Blueprint, abort, jsonify, request, session, url_for

from . import db
from .auth import sign_in
from .catalog import ENTITIES, InputError, report_period, validate


bp = Blueprint("api", __name__, url_prefix="/api")


def payload():
    data = request.get_json()
    if not isinstance(data, dict):
        raise InputError("Ожидается объект JSON.")
    return data


@bp.get("/session")
def session_info():
    from . import csrf_token

    return jsonify(user=session.get("user"), csrf_token=csrf_token())


@bp.post("/session")
def login():
    data = payload()
    if not sign_in(data.get("login"), data.get("password")):
        raise InputError("Неверный логин или пароль.", 401)
    return session_info()


@bp.delete("/session")
def logout():
    session.clear()
    return "", 204


@bp.get("/reports/catches")
def catch_report():
    start, end = report_period(request.args.get("start"), request.args.get("end"))
    return jsonify(db.catch_report(start, end))


@bp.route("/<entity>", methods=["GET", "POST"])
def collection(entity):
    if entity not in ENTITIES:
        abort(404)
    if request.method in {"GET", "HEAD"}:
        return jsonify(items=db.list_records(entity))
    record = db.save_record(entity, validate(ENTITIES[entity], payload()))
    return jsonify(record), 201, {"Location": url_for(".detail", entity=entity, record_id=record["id"])}


@bp.route("/<entity>/<int:record_id>", methods=["GET", "PUT", "DELETE"])
def detail(entity, record_id):
    if entity not in ENTITIES:
        abort(404)
    if request.method in {"GET", "HEAD"}:
        return jsonify(db.get_record(entity, record_id))
    if request.method == "DELETE":
        db.delete_record(entity, record_id)
        return "", 204
    return jsonify(db.save_record(entity, validate(ENTITIES[entity], payload()), record_id))
