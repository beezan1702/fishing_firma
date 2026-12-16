from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path

import click
import psycopg
from flask import current_app, g
from flask.cli import with_appcontext
from psycopg import errors, sql
from psycopg.rows import dict_row

from .catalog import ENTITIES, InputError


def connection():
    if "db" not in g:
        g.db = psycopg.connect(
            current_app.config["DATABASE_URL"], row_factory=dict_row,
            connect_timeout=3, autocommit=True,
        )
    return g.db


def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@contextmanager
def write_transaction(entity):
    db = connection()
    try:
        with db.transaction():
            if entity in {"trips", "catches"}:
                db.execute("LOCK TABLE trips IN SHARE ROW EXCLUSIVE MODE")
            yield db
    except errors.UniqueViolation as error:
        raise InputError("Запись с таким названием или номером уже существует.", 409) from error
    except errors.ForeignKeyViolation as error:
        raise InputError("Есть связанные записи или одна из выбранных записей отсутствует.", 409) from error


def get_record(entity, record_id):
    if not 1 <= record_id <= 2_147_483_647:
        raise InputError("Запись не найдена.", 404)
    query = sql.SQL("SELECT * FROM {} WHERE id = %s").format(sql.Identifier(entity))
    record = connection().execute(query, (record_id,)).fetchone()
    if record is None:
        raise InputError("Запись не найдена.", 404)
    return record


def list_records(entity):
    query = sql.SQL("SELECT * FROM {} ORDER BY id DESC").format(sql.Identifier(entity))
    return connection().execute(query).fetchall()


def catch_report(start, end):
    items = connection().execute("""
        SELECT banks.id AS bank_id, banks.name AS bank,
               species.id AS species_id, species.name AS species,
               COUNT(*) AS catch_count, SUM(catches.weight_kg) AS weight_kg
        FROM catches
        JOIN banks ON banks.id = catches.bank_id
        JOIN species ON species.id = catches.species_id
        WHERE catches.caught_on BETWEEN %s AND %s
        GROUP BY banks.id, species.id
        ORDER BY banks.name, species.name
    """, (start, end)).fetchall()
    return {
        "start": start,
        "end": end,
        "items": items,
        "total": {
            "catch_count": sum(item["catch_count"] for item in items),
            "weight_kg": sum((item["weight_kg"] for item in items), Decimal("0.00")),
        },
    }


def labels(entity):
    if entity == "trips":
        rows = connection().execute("""
            SELECT trips.id, boats.name, trips.departure, trips.arrival
            FROM trips JOIN boats ON boats.id = trips.boat_id ORDER BY trips.departure DESC, trips.id DESC
        """).fetchall()
        return {
            row["id"]: f'№{row["id"]} · {row["name"]} · {row["departure"]:%d.%m.%Y}–{row["arrival"]:%d.%m.%Y}'
            for row in rows
        }
    return {row["id"]: row["name"] for row in list_records(entity)}


def check_trip(db, values, record_id):
    departure = values["departure"]
    arrival = values["arrival"]
    if departure > arrival:
        raise InputError("Дата выхода должна быть не позже даты возвращения.")
    overlap = db.execute("""
        SELECT id FROM trips
        WHERE id <> %s AND departure <= %s AND arrival >= %s
          AND (boat_id = %s OR crew_id = %s)
        LIMIT 1
    """, (record_id, arrival, departure, values["boat_id"], values["crew_id"])).fetchone()
    if overlap:
        raise InputError(f'Катер или команда уже заняты в рейсе №{overlap["id"]}.', 409)
    outside = db.execute("""
        SELECT id FROM catches WHERE trip_id = %s AND (caught_on < %s OR caught_on > %s) LIMIT 1
    """, (record_id, departure, arrival)).fetchone()
    if outside:
        raise InputError("Новый период рейса не охватывает зарегистрированный улов.", 409)


def check_catch(db, values):
    trip = db.execute(
        "SELECT departure, arrival FROM trips WHERE id = %s", (values["trip_id"],)
    ).fetchone()
    if trip is None:
        raise InputError("Выбранный рейс отсутствует.", 409)
    if not trip["departure"] <= values["caught_on"] <= trip["arrival"]:
        raise InputError("Дата вылова должна попадать в период рейса.")


def save_record(entity, values, record_id=None):
    table = sql.Identifier(entity)
    columns = [sql.Identifier(key) for key in values]
    with write_transaction(entity) as db:
        if record_id is not None:
            get_record(entity, record_id)
        if entity == "trips":
            check_trip(db, values, record_id or 0)
        if entity == "catches":
            check_catch(db, values)
        if record_id is None:
            query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
                table, sql.SQL(", ").join(columns),
                sql.SQL(", ").join([sql.Placeholder()] * len(columns)),
            )
            record = db.execute(query, tuple(values.values())).fetchone()
        else:
            assignments = [sql.SQL("{} = %s").format(column) for column in columns]
            query = sql.SQL("UPDATE {} SET {} WHERE id = %s RETURNING *").format(
                table, sql.SQL(", ").join(assignments),
            )
            record = db.execute(query, (*values.values(), record_id)).fetchone()
        if record is None:
            raise InputError("Запись не найдена.", 404)
        return record


def delete_record(entity, record_id):
    if not 1 <= record_id <= 2_147_483_647:
        raise InputError("Запись не найдена.", 404)
    with write_transaction(entity) as db:
        query = sql.SQL("DELETE FROM {} WHERE id = %s").format(sql.Identifier(entity))
        if db.execute(query, (record_id,)).rowcount == 0:
            raise InputError("Запись не найдена.", 404)


@click.command("init-db")
@with_appcontext
def init_db():
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    db = connection()
    with db.transaction():
        db.execute(schema)
    click.echo("Схема базы данных установлена.")


@click.command("seed-db")
@click.option("--if-empty", is_flag=True)
@with_appcontext
def seed_db(if_empty):
    db = connection()
    today = date.today()
    with db.transaction():
        for entity in ENTITIES:
            if db.execute(sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier(entity))).fetchone():
                if if_empty:
                    return
                raise click.ClickException("Демонстрационные данные добавляются только в пустую базу.")
        boat = save_record("boats", {"name": "Чайка", "registration": "МР-1042", "capacity_kg": 1800})
        crew = save_record("crews", {"name": "Северная", "captain": "Иван Крылов", "members": 5})
        north = save_record("banks", {"name": "Северная банка", "area": "Баренцево море"})
        east = save_record("banks", {"name": "Восточная банка", "area": "Баренцево море"})
        cod = save_record("species", {"name": "Треска"})
        haddock = save_record("species", {"name": "Пикша"})
        trip = save_record("trips", {
            "boat_id": boat["id"], "crew_id": crew["id"], "departure": today, "arrival": today,
        })
        for bank, species, weight in [(north, cod, "125.50"), (north, cod, "84.50"), (east, haddock, "62")]:
            save_record("catches", {
                "trip_id": trip["id"], "bank_id": bank["id"], "species_id": species["id"],
                "caught_on": today, "weight_kg": weight,
            })
    click.echo("Демонстрационные данные добавлены.")
