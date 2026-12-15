from datetime import date
import os
import unittest
from uuid import uuid4

from dotenv import load_dotenv
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from fishing import create_app


class FishingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_dotenv()
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            raise RuntimeError("Укажите DATABASE_URL в .env перед запуском проверок.")
        connection = psycopg.connect(dsn, connect_timeout=3, autocommit=True)
        cls.addClassCleanup(connection.close)
        schema_name = f"test_fishing_{uuid4().hex}"
        schema = sql.Identifier(schema_name)
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        cls.addClassCleanup(connection.execute, sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
        cls.app = create_app({
            "DATABASE_URL": make_conninfo(dsn, options=f"-c search_path={schema_name}"),
            "SECRET_KEY": "testing-only",
            "ADMIN_LOGIN": "tester",
            "ADMIN_PASSWORD": "testing-only",
            "SESSION_COOKIE_SECURE": False,
            "TESTING": True,
        })
        runner = cls.app.test_cli_runner()
        for command in ("init-db", "seed-db", "init-db"):
            result = runner.invoke(args=[command])
            if result.exception:
                raise result.exception
            if result.exit_code:
                raise RuntimeError(result.output)
        cls.today = date.today().isoformat()

    def setUp(self):
        self.client = self.app.test_client()

    def login(self):
        response = self.client.get("/api/session")
        self.headers = {"X-CSRF-Token": response.json["csrf_token"]}
        response = self.client.post("/api/session", headers=self.headers,
                                    json={"login": "tester", "password": "testing-only"})
        self.assertEqual(response.status_code, 200)
        self.headers = {"X-CSRF-Token": response.json["csrf_token"]}

    def test_auth_health_and_logging(self):
        with self.assertLogs(self.app.logger, level="INFO") as logs:
            health = self.client.get("/health")
            self.assertEqual(health.json, {"status": "ok", "database": "ok"})
            self.assertEqual(self.client.get("/api/catches").status_code, 401)
        self.assertIn(f"GET /health status=200 request_id={health.headers['X-Request-ID']}", logs.output[0])
        self.assertEqual(self.client.get("/registry/trips").headers["Location"], "/login")
        self.assertEqual(self.client.get("/api/reports/catches").status_code, 401)
        self.assertEqual(self.client.post("/api/session", json={}).status_code, 403)
        self.login()
        self.assertEqual(self.client.delete("/api/session", headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get("/api/trips").status_code, 401)

    def test_crud_and_invalid_requests(self):
        self.login()
        bank = "/api/banks"
        values = {"name": "Тестовая банка", "area": "Море"}
        self.assertEqual(self.client.post(bank, headers=self.headers, data="{}", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(bank, headers=self.headers, data="{}").status_code, 415)
        created = self.client.post(bank, headers=self.headers, json=values)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.client.post(bank, headers=self.headers, json=values).status_code, 409)
        detail = created.headers["Location"]
        self.assertEqual(self.client.head(bank).status_code, 200)
        self.assertEqual(self.client.head(detail).status_code, 200)
        self.assertEqual(self.client.get(detail).json["name"], values["name"])
        updated = self.client.put(detail, headers=self.headers, json=dict(values, area="Океан"))
        self.assertEqual(updated.json["area"], "Океан")
        self.assertEqual(self.client.delete(detail, headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get(detail).status_code, 404)

    def test_business_rules(self):
        self.login()
        trip = self.client.get("/api/trips/1").json
        self.assertEqual(trip.pop("id"), 1)
        self.assertEqual(trip["departure"], self.today)
        self.assertEqual(self.client.post("/api/trips", headers=self.headers, json=trip).status_code, 409)
        moved = dict(trip, departure="2099-01-01", arrival="2099-01-02")
        self.assertEqual(self.client.put("/api/trips/1", headers=self.headers, json=moved).status_code, 409)
        catch = {"trip_id": 1, "bank_id": 1, "species_id": 1, "caught_on": "2099-01-01", "weight_kg": "10.00"}
        self.assertEqual(self.client.post("/api/catches", headers=self.headers, json=catch).status_code, 400)
        self.assertEqual(self.client.delete("/api/trips/1", headers=self.headers).status_code, 409)

    def test_report_and_web_pages(self):
        self.login()
        api = "/api/reports/catches"
        period = {"start": self.today, "end": self.today}
        response = self.client.get(api, query_string=period)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["start"], self.today)
        self.assertEqual(response.json["total"], {"catch_count": 3, "weight_kg": "272.00"})
        weights = {item["species"]: item["weight_kg"] for item in response.json["items"]}
        self.assertEqual(weights, {"Треска": "210.00", "Пикша": "62.00"})
        empty = self.client.get(api, query_string={"start": "2000-01-01", "end": "2000-01-01"}).json
        self.assertEqual(empty["items"], [])
        self.assertEqual(empty["total"], {"catch_count": 0, "weight_kg": "0.00"})
        self.assertEqual(self.client.get(api, query_string={"start": "2026-02-30"}).status_code, 400)
        reverse = {"start": "2026-12-31", "end": "2026-12-01"}
        self.assertEqual(self.client.get(api, query_string=reverse).status_code, 400)
        report = self.client.get("/reports/catches", query_string=period)
        self.assertIn("Итого", report.get_data(as_text=True))
        self.assertIn("272.00", report.get_data(as_text=True))
        self.assertEqual(self.client.get("/reports/catches", query_string=reverse).status_code, 400)
        for entity in ("boats", "crews", "banks", "species", "trips", "catches"):
            for path in ("", "/new", "/1/edit", "/1/delete"):
                with self.subTest(entity=entity, path=path):
                    self.assertEqual(self.client.get(f"/registry/{entity}{path}").status_code, 200)
