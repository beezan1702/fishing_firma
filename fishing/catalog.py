from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import re


@dataclass(frozen=True)
class Field:
    key: str
    title: str
    kind: str = "text"
    limit: int = 100
    relation: str = ""


@dataclass(frozen=True)
class Entity:
    title: str
    fields: tuple[Field, ...]


ENTITIES = {
    "boats": Entity("Катера", (
        Field("name", "Название"),
        Field("registration", "Регистрационный номер", limit=30),
        Field("capacity_kg", "Грузоподъёмность, кг", "decimal"),
    )),
    "crews": Entity("Команды", (
        Field("name", "Название"),
        Field("captain", "Капитан"),
        Field("members", "Число участников", "integer"),
    )),
    "banks": Entity("Рыболовные банки", (
        Field("name", "Название"),
        Field("area", "Район"),
    )),
    "species": Entity("Сорта рыбы", (
        Field("name", "Название"),
    )),
    "trips": Entity("Рейсы", (
        Field("boat_id", "Катер", "relation", relation="boats"),
        Field("crew_id", "Команда", "relation", relation="crews"),
        Field("departure", "Дата выхода", "date"),
        Field("arrival", "Дата возвращения", "date"),
    )),
    "catches": Entity("Улов", (
        Field("trip_id", "Рейс", "relation", relation="trips"),
        Field("bank_id", "Банка", "relation", relation="banks"),
        Field("species_id", "Сорт рыбы", "relation", relation="species"),
        Field("caught_on", "Дата вылова", "date"),
        Field("weight_kg", "Вес, кг", "decimal"),
    )),
}


class InputError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def parse_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError
    return date.fromisoformat(value)


def report_period(start, end):
    try:
        start, end = parse_date(start), parse_date(end)
    except ValueError as error:
        raise InputError("Укажите дату начала и дату окончания периода.") from error
    if start > end:
        raise InputError("Дата начала должна быть не позже даты окончания.")
    return start, end


def parse_field(field, value):
    if field.kind == "text":
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= field.limit or "\x00" in value:
            raise ValueError
        return value.strip()
    if field.kind == "date":
        return parse_date(value)
    if field.kind in {"integer", "relation"}:
        if type(value) not in {str, int} or not re.fullmatch(r"[0-9]{1,10}", str(value)):
            raise ValueError
        number = int(value)
        if not 1 <= number <= 2_147_483_647:
            raise ValueError
        return number
    if type(value) not in {str, int, float}:
        raise ValueError
    raw = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", raw):
        raise ValueError
    number = Decimal(raw)
    if not 0 < number <= Decimal("9999999999.99"):
        raise ValueError
    return number


def validate(entity, data):
    extra = set(data) - {field.key for field in entity.fields}
    if extra:
        raise InputError("Запрос содержит неизвестные поля.")
    values = {}
    for field in entity.fields:
        try:
            values[field.key] = parse_field(field, data.get(field.key))
        except (ValueError, InvalidOperation) as error:
            raise InputError(f"Проверьте поле «{field.title}».") from error
    return values
