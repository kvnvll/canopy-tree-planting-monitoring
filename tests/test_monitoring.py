import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from unittest.mock import patch

from PIL import Image
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from app import create_app
from models import Batch, InspectionEdit, Site, User, Visit, db
from services import location_search
from services.monitoring import schedule
from services.reports import PANGASINAN_LOCALITIES


class ScheduleTests(unittest.TestCase):
    def test_manila_date_status_boundaries(self):
        current = date(2026, 12, 7)
        for due_day, expected in [(6, "Overdue"), (7, "Due Today"), (8, "Due Soon"),
                                  (14, "Due Soon"), (15, "Scheduled")]:
            with self.subTest(due=due_day):
                batch = SimpleNamespace(planted_on=date(2026, 11, due_day),
                                        visits=[], inspection_interval_days=None)
                result = schedule(batch, 30, current)
                self.assertEqual((result["due_date"], result["due_status"]),
                                 (date(2026, 12, due_day).isoformat(), expected))


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://",
                               "SECRET_KEY": "tests-only", "SESSION_COOKIE_SECURE": False})
        self.client = self.app.test_client()
        with self.app.app_context():
            password_hash = generate_password_hash("test-password")
            admin = User(username="admin", password_hash=password_hash, role="admin")
            monitor = User(username="monitor", password_hash=password_hash, role="monitor")
            db.session.add_all([admin, monitor])
            db.session.flush()
            site = Site(name="Assigned site", municipality="Lingayen", barangay="A", monitor_id=monitor.id)
            private = Site(name="Private site", municipality="Lingayen", barangay="B")
            for species, location in [("Narra", site), ("Molave", private), ("Banaba", site)]:
                db.session.add(Batch(site=location, species=species, planted=100, planted_on=date(2025, 1, 1)))
            db.session.commit()
        self.addCleanup(self.dispose)

    def dispose(self):
        with self.app.app_context():
            db.engine.dispose()

    def login(self, name):
        token = self.client.get("/login", headers={"Accept":"application/json"}).json["csrf"]
        result = self.client.post("/login", json=dict(username=name, password="test-password"),
                                  headers={"X-CSRF-Token":token})
        self.assertEqual(result.status_code, 200)
        self.headers = {"X-CSRF-Token":result.json["csrf"]}

    def change(self, url, **data):
        return self.client.put(url, json=data, headers=self.headers)

    def visit(self, when, alive, batch=1, notes="Original notes", dead=10):
        response = self.client.post("/api/visits", headers=self.headers, json={
            "batch_id":batch, "visited_on":when, "alive":alive, "dead":dead, "notes":notes})
        self.assertEqual(response.status_code, 201)
        return response.json["id"]

    def rows(self, **filters):
        result = self.client.get("/api/survival-reports", query_string=filters)
        self.assertEqual(result.status_code, 200)
        return {row["batch_id"]:row for row in result.json["rows"]}

    def set_options(self, interval_days="20", threshold="70", warning_threshold="50"):
        return self.client.post("/monitoring/settings", headers=self.headers, data={
            "interval_days":interval_days, "threshold":threshold,
            "warning_threshold":warning_threshold})

    def test_latest_by_date_backdated_correction_deletion_and_override(self):
        self.login("admin")
        settings_saved = self.set_options()
        self.assertEqual(settings_saved.status_code, 302)
        settings_page = self.client.get(settings_saved.headers["Location"])
        self.assertIn(b'data-app-notification="Monitoring settings saved successfully."', settings_page.data)
        self.assertEqual(self.rows()[1]["due_date"], "2025-01-21")
        visit_id = self.visit("2025-02-12", 70)
        self.visit("2025-02-02", 80)
        self.assertEqual(self.rows()[1]["due_date"], "2025-03-04")
        batch = self.client.get("/api/batches/1").json
        batch["inspection_interval_days"] = 10
        self.assertEqual(self.change("/api/batches/1", **batch).status_code, 200)
        self.assertEqual(self.rows()[1]["due_date"], "2025-02-22")
        corrected = self.change(f"/api/visits/{visit_id}", batch_id=1, visited_on="2025-02-05",
                                alive=66, dead=11, notes="Retallied", reason="Original tally was incorrect")
        self.assertEqual(corrected.status_code, 200)
        self.assertEqual(self.rows()[1]["due_date"], "2025-02-15")
        self.assertEqual(self.client.delete(f"/api/visits/{visit_id}", headers=self.headers).status_code, 204)
        self.assertEqual(self.rows()[1]["due_date"], "2025-02-12")
        batch["inspection_interval_days"] = None
        self.assertEqual(self.change("/api/batches/1", **batch).status_code, 200)
        self.assertEqual(self.rows()[1]["due_date"], "2025-02-22")

    def test_threshold_equality_historical_unmonitored_and_permissions(self):
        self.login("admin")
        self.assertEqual(self.set_options().status_code, 302)
        self.assertEqual(self.set_options(threshold="100.01").status_code, 400)
        self.visit("2025-02-02", 69)
        self.visit("2025-02-12", 70)
        self.visit("2025-02-02", 60, batch=2)
        current = self.rows()
        self.assertFalse(current[1]["low_survival"])
        self.assertIsNone(current[3]["rate"])
        self.assertFalse(current[3]["low_survival"])
        self.assertTrue(self.rows(as_of="2025-02-05")[1]["low_survival"])
        self.assertIn(b"Low survival", self.client.get("/reports?as_of=2025-02-05").data)
        self.login("monitor")
        self.assertEqual(self.client.get("/monitoring/settings").status_code, 403)
        self.assertEqual(self.set_options().status_code, 403)
        self.assertEqual(self.change("/api/batches/1", inspection_interval_days=7).status_code, 403)
        self.assertEqual(set(self.rows()), {1, 3})
        follow_up = self.client.get("/follow-up?status=Overdue")
        self.assertIn(b"Assigned site", follow_up.data)
        self.assertNotIn(b"Private site", follow_up.data)
        self.assertEqual(self.client.get("/follow-up?site_id=2").status_code, 404)

    def test_site_coordinates_are_validated(self):
        self.login("admin")
        site = self.client.get("/api/sites/1").json
        site.update(latitude=91, longitude=181)
        self.assertEqual(self.change("/api/sites/1", **site).status_code, 400)
        site.update(latitude=14.5, longitude=None)
        self.assertEqual(self.change("/api/sites/1", **site).status_code, 400)

    def test_site_editor_uses_complete_pangasinan_location_dropdown_data(self):
        self.login("admin")
        page = self.client.get("/records/sites")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'<select name="municipality" required>', page.data)
        self.assertIn(b'<select name="barangay" required disabled>', page.data)
        self.assertIn(b'id="site-location-search-button"', page.data)
        self.assertIn(b'name="latitude"', page.data)
        self.assertIn(b'name="longitude"', page.data)
        self.assertNotIn(b'id="site-picker-map"', page.data)
        self.assertIn(b'id="site-search-coordinate-preview"', page.data)
        choices = self.client.get("/static/pangasinan_locations.json")
        self.assertEqual(choices.status_code, 200)
        data = json.loads(choices.data)
        choices.close()
        self.assertEqual({item["name"] for item in data["municipalities"]}, PANGASINAN_LOCALITIES)
        self.assertEqual(sum(len(item["barangays"]) for item in data["municipalities"]), 1364)
        dagupan = next(item for item in data["municipalities"] if item["name"] == "Dagupan City")
        self.assertIn("Barangay I", dagupan["barangays"])
        self.assertIn("Bonuan Gueset", dagupan["barangays"])

    def test_location_search_uses_server_geocoder_and_limits_results_to_pangasinan(self):
        location_search._lookup.cache_clear()
        self.addCleanup(location_search._lookup.cache_clear)
        self.assertEqual(self.client.get("/api/location-search?q=Lingayen").status_code, 401)
        self.login("admin")
        payload = [
            {"lat": "16.0194", "lon": "120.2298"},
            {"lat": "14.5995", "lon": "120.9842"},
            {"lat": "invalid", "lon": "120.5"},
        ]
        with patch("services.location_search._wait_for_request_slot"), patch(
                "services.location_search.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as remote:
            response = self.client.get("/api/location-search?q=Lingayen")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["results"], [{"lat": 16.0194, "lon": 120.2298}])
        outbound = remote.call_args.args[0]
        self.assertIn("viewbox=119.5%2C16.6%2C121.2%2C15.6", outbound.full_url)
        self.assertIn("CanopyTreePlantingMonitoring", outbound.get_header("User-agent"))

    def test_location_search_retries_transient_provider_errors(self):
        location_search._lookup.cache_clear()
        self.addCleanup(location_search._lookup.cache_clear)
        self.login("admin")
        unavailable = HTTPError(
            "https://nominatim.openstreetmap.org/search", 503, "Unavailable", {}, io.BytesIO())
        payload = io.BytesIO(json.dumps([{"lat": "16.0194", "lon": "120.2298"}]).encode())
        with patch("services.location_search._wait_for_request_slot"), patch(
                "services.location_search.urlopen", side_effect=[unavailable, payload]) as remote:
            response = self.client.get("/api/location-search?q=Lingayen")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["results"], [{"lat": 16.0194, "lon": 120.2298}])
        self.assertEqual(remote.call_count, 2)

    def test_pangasinan_map_uses_latest_reports_and_site_permissions(self):
        self.assertEqual(len(PANGASINAN_LOCALITIES), 48)
        self.assertIn("Dagupan City", PANGASINAN_LOCALITIES)
        self.assertIn("San Fabian", PANGASINAN_LOCALITIES)
        self.assertNotIn("City", PANGASINAN_LOCALITIES)
        self.assertEqual(self.client.get("/api/planting-sites/map").status_code, 401)
        self.login("admin")
        with self.app.app_context():
            monitor = db.session.scalar(db.select(User).filter_by(username="monitor"))
            db.session.add(Site(name="Dagupan site", municipality="Dagupan", barangay="A", monitor_id=monitor.id))
            db.session.commit()
        site = self.client.get("/api/sites/1").json
        site.update(latitude=16.02, longitude=120.23)
        self.assertEqual(self.change("/api/sites/1", **site).status_code, 200)
        self.visit("2025-02-01", 80, batch=1)
        result = self.client.get("/api/planting-sites/map?as_of=2025-02-02")
        self.assertEqual(result.status_code, 200)
        by_id = {site["id"]: site for site in result.json["sites"]}
        self.assertEqual(by_id[3]["municipality"], "Dagupan")
        self.assertEqual(by_id[1]["status"], "danger")
        self.assertEqual(by_id[1]["survival_rate"], 40)
        self.assertEqual(by_id[1]["planted"], 200)
        self.assertEqual(by_id[1]["unaccounted"], 10)
        self.assertEqual(by_id[1]["latest_inspection"], "2025-02-01")
        self.assertEqual(by_id[2]["status"], "no_data")
        self.assertIsNone(by_id[2]["latitude"])
        self.visit("2025-02-02", 90, batch=3)
        self.assertEqual(self.client.get("/api/planting-sites/map?as_of=2025-02-02").json["sites"][0]["status"], "healthy")
        self.visit("2025-02-03", 20, batch=3, dead=0)
        updated = self.client.get("/api/planting-sites/map?as_of=2025-02-03").json["sites"][0]
        self.assertEqual((updated["status"], updated["survival_rate"]), ("moderate", 50))
        self.assertEqual(self.set_options(threshold="80", warning_threshold="60").status_code, 302)
        configured = self.client.get("/api/planting-sites/map?as_of=2025-02-03").json
        self.assertEqual(configured["thresholds"], {"healthy": 80.0, "warning": 60.0})
        self.login("monitor")
        scoped = self.client.get("/api/planting-sites/map?as_of=2025-02-02")
        self.assertEqual([site["name"] for site in scoped.json["sites"]], ["Assigned site", "Dagupan site"])
        map_page = self.client.get("/mapping")
        self.assertEqual(map_page.status_code, 200)
        self.assertIn(b"Pangasinan planting map", map_page.data)
        self.assertIn("Boundary © geoBoundaries", map_page.get_data(as_text=True))
        self.assertIn(b"map-location-warning", map_page.data)
        self.assertIn(b'data-municipal-boundary="https://www.geoboundaries.org/api/current/gbOpen/PHL/ADM3/"', map_page.data)
        self.assertIn(b"San Fabian", map_page.data)
        self.assertIn("https://tile.openstreetmap.org", map_page.headers["Content-Security-Policy"])
        self.assertIn("https://server.arcgisonline.com", map_page.headers["Content-Security-Policy"])
        self.assertIn("style-src-attr 'unsafe-inline'", map_page.headers["Content-Security-Policy"])
        map_script = self.client.get("/static/mapping.js")
        self.assertIn(b"https://tile.openstreetmap.org/{z}/{x}/{y}.png", map_script.data)
        self.assertIn(b"World_Street_Map/MapServer/tile/{z}/{y}/{x}", map_script.data)
        self.assertNotIn(b"CARTO_API_KEY", map_script.data)
        map_script.close()
        app_script = self.client.get("/static/app.js")
        self.assertIn(b"function loadLeaflet()", app_script.data)
        app_script.close()
        demo_page = self.client.get("/mapping?demo=1")
        self.assertEqual(demo_page.status_code, 200)
        self.assertIn(b"Presentation examples only", demo_page.data)
        self.assertIn(b"data-demo=\"yes\"", demo_page.data)

    def test_admin_audit_requires_reason_and_rolls_back_on_history_failure(self):
        self.login("admin")
        visit_id = self.visit("2025-02-02", 75)
        address = f"/api/visits/{visit_id}"
        values = dict(batch_id=1, visited_on="2025-02-08", alive=67, dead=20, notes="Corrected notes")
        self.assertEqual(self.change(address, **values).status_code, 400)
        with patch("app.InspectionEdit", side_effect=lambda **fields: InspectionEdit(**(fields | {"reason":None}))):
            self.assertEqual(self.change(address, **values, reason="Retallied").status_code, 409)
        self.assertEqual(self.client.get(address).json["alive"], 75)
        self.assertEqual(self.change(address, **values, reason="Retallied").status_code, 200)
        with self.app.app_context():
            entry = db.session.scalar(db.select(InspectionEdit))
            self.assertEqual((entry.editor_name, entry.reason, entry.before["notes"], entry.after["notes"]),
                             ("admin", "Retallied", "Original notes", "Corrected notes"))
            self.assertEqual((entry.before["visited_on"], entry.after["visited_on"]), ("2025-02-02", "2025-02-08"))
            self.assertEqual((entry.before["alive"], entry.after["alive"], entry.after["dead"]), (75, 67, 20))
            self.assertIsNotNone(entry.changed_at)
        self.assertIn(b"Retallied", self.client.get(f"/visits/{visit_id}").data)
        self.login("monitor")
        self.assertNotIn(b"Retallied", self.client.get(f"/visits/{visit_id}").data)
        self.assertEqual(self.change(address, **values, reason="Not permitted").status_code, 403)

    def test_photo_timeline_scoped_ordered_and_lazy(self):
        self.login("admin")
        late = self.visit("2025-03-01", 65, notes="Late photo")
        early = self.visit("2025-02-01", 82, notes="Early photo")
        private = self.visit("2025-03-01", 75, batch=2)
        for visit in (late, early, private):
            stream = io.BytesIO()
            Image.new("RGB", (12, 12)).save(stream, format="PNG")
            stream.seek(0)
            result = self.client.post(f"/api/visits/{visit}/photo", headers=self.headers,
                                      data={"photo": (stream, "field.png")})
            self.assertEqual(result.status_code, 200)
        self.login("monitor")
        html = self.client.get("/batches/1").data.split(b'id="photo-timeline"', 1)[1]
        self.assertLess(html.index(b"Early photo"), html.index(b"Late photo"))
        self.assertIn(b"82.00% survival", html)
        self.assertIn(b'loading="lazy"', html)
        self.assertEqual(self.client.get(f"/api/visits/{early}/photo").status_code, 200)
        self.assertEqual(self.client.get(f"/api/visits/{private}/photo").status_code, 404)
        self.assertEqual(self.client.get("/batches/2").status_code, 404)
        self.assertIn(b"No inspection photos yet", self.client.get("/batches/3").data)


class MigrationTests(unittest.TestCase):
    def test_existing_schema_repeated_startup_preserves_legacy_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = (Path(directory) / "old.sqlite").as_posix()
            config = {"SQLALCHEMY_DATABASE_URI": "sqlite:///" + path}
            first = create_app(config)
            with first.app_context():
                site = Site(name="Legacy", municipality="Town", barangay="One")
                db.session.add(Batch(site=site, species="Narra", planted=100, planted_on=date(2025, 1, 1)))
                db.session.commit()
                with db.engine.begin() as connection:
                    for table in ("batch_schedule", "program_settings", "inspection_edit", "login_session",
                                  "account_recovery"):
                        connection.exec_driver_sql("DROP TABLE " + table)
                db.engine.dispose()
            for _ in range(2):
                upgraded = create_app(config)
                with upgraded.app_context():
                    self.assertEqual(db.session.get(Batch, 1).site.name, "Legacy")
                    self.assertIsNone(db.session.get(Batch, 1).inspection_interval_days)
                    self.assertTrue({"batch_schedule", "program_settings", "inspection_edit", "login_session",
                                     "account_recovery"}
                                    <= set(inspect(db.engine).get_table_names()))
                    db.session.remove()
                    db.engine.dispose()

