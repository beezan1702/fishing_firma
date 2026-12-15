# Схема данных

Схему PostgreSQL устанавливает команда `flask --app fishing init-db`. SQL хранится в [fishing/schema.sql](../fishing/schema.sql).

```mermaid
erDiagram
    boats ||--o{ trips : "выходит в рейс"
    crews ||--o{ trips : "участвует в рейсе"
    trips ||--o{ catches : "содержит улов"
    banks ||--o{ catches : "место вылова"
    species ||--o{ catches : "сорт рыбы"
```

| Таблица | Поля помимо `id` |
| --- | --- |
| `boats` | `name varchar(100)`, `registration varchar(30)`, `capacity_kg numeric(12,2)` |
| `crews` | `name varchar(100)`, `captain varchar(100)`, `members integer` |
| `banks` | `name varchar(100)`, `area varchar(100)` |
| `species` | `name varchar(100)` |
| `trips` | `boat_id integer`, `crew_id integer`, `departure date`, `arrival date` |
| `catches` | `trip_id integer`, `bank_id integer`, `species_id integer`, `caught_on date`, `weight_kg numeric(12,2)` |

Первичные ключи `id` генерируются автоматически. Все поля обязательны. Регистрационный номер катера и названия команд, банок и сортов рыбы уникальны. Вес, грузоподъёмность и число участников должны быть положительными. Внешние ключи запрещают удаление используемых записей.

Приложение проверяет пересечения рейсов для одного катера или команды и принадлежность даты вылова периоду рейса. Изменения рейсов и улова выполняются в транзакции с блокировкой таблицы рейсов, поэтому одновременные операции проходят эти проверки последовательно. Составные индексы рейсов поддерживают поиск пересечений по катеру и команде. Индексы по внешним ключам улова помогают находить зависимые записи.
