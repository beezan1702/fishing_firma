CREATE TABLE IF NOT EXISTS boats (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(100) NOT NULL,
    registration varchar(30) NOT NULL UNIQUE,
    capacity_kg numeric(12, 2) NOT NULL CHECK (capacity_kg > 0)
);

CREATE TABLE IF NOT EXISTS crews (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(100) NOT NULL UNIQUE,
    captain varchar(100) NOT NULL,
    members integer NOT NULL CHECK (members > 0)
);

CREATE TABLE IF NOT EXISTS banks (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(100) NOT NULL UNIQUE,
    area varchar(100) NOT NULL
);

CREATE TABLE IF NOT EXISTS species (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name varchar(100) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS trips (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    boat_id integer NOT NULL REFERENCES boats (id) ON DELETE RESTRICT,
    crew_id integer NOT NULL REFERENCES crews (id) ON DELETE RESTRICT,
    departure date NOT NULL,
    arrival date NOT NULL,
    CHECK (departure <= arrival)
);

CREATE TABLE IF NOT EXISTS catches (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trip_id integer NOT NULL REFERENCES trips (id) ON DELETE RESTRICT,
    bank_id integer NOT NULL REFERENCES banks (id) ON DELETE RESTRICT,
    species_id integer NOT NULL REFERENCES species (id) ON DELETE RESTRICT,
    caught_on date NOT NULL,
    weight_kg numeric(12, 2) NOT NULL CHECK (weight_kg > 0)
);

CREATE INDEX IF NOT EXISTS trips_boat_dates_idx ON trips (boat_id, departure, arrival);
CREATE INDEX IF NOT EXISTS trips_crew_dates_idx ON trips (crew_id, departure, arrival);
CREATE INDEX IF NOT EXISTS catches_trip_idx ON catches (trip_id);
CREATE INDEX IF NOT EXISTS catches_bank_idx ON catches (bank_id);
CREATE INDEX IF NOT EXISTS catches_species_idx ON catches (species_id);
CREATE INDEX IF NOT EXISTS catches_caught_on_idx ON catches (caught_on);
