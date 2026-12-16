import csv
import io
import json
import re
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from openpyxl import load_workbook
from PIL import Image
from werkzeug.security import generate_password_hash
from werkzeug.test import EnvironBuilder

from app import create_app
from models import AccountRecovery, Batch, FieldPhoto, LoginSession, Site, User, Visit, db
from pipeline.acquire import Acquire
from pipeline.base import PipelineStage
from pipeline.run import ImportContext
from pipeline.store import Store
from services import gbif, reports
from services.rules import RuleError, counts, day, integer, today


class RulesTests(unittest.TestCase):
    def test_counts_and_rate(self):
        self.assertEqual(counts("80", 15, 100), (80, 15))
        self.assertEqual(reports.percentage(80, 100), 80)
        self.assertEqual(counts(0, 100, 100), (0, 100))
        self.assertIsNone(reports.percentage(0, 0))
        for alive, dead in [(-1, 0), (False, 0), (1.5, 0), (80, 21), (1, None)]:
            with self.subTest(alive=alive, dead=dead), self.assertRaises(RuleError):
                counts(alive, dead, 100)

    def test_dates_and_integer(self):
        self.assertEqual(day(today().isoformat(), "Visit"), today())
        for value in (None, "2025-02-29", "20250101", (today()+timedelta(days=1)).isoformat()):
            with self.subTest(value=value), self.assertRaises(RuleError):
                day(value, "Visit")
        with self.assertRaises(RuleError):
            integer(0, "Planted", 1)

    def test_recursive_group_total(self):
        self.assertEqual(reports.totals({"Town": {"Barangay": {1: [
            {"alive": 0, "planted": 100}, {"alive": None, "planted": 120}
        ]}}}), (2, 1, 0, 100))

    def test_pipeline_abstract_method_and_acquire_failures(self):
        with self.assertRaises(TypeError):
            PipelineStage(None)
        for raw in (b"", b"wrong,header\n", b"\xff"):
            with self.subTest(raw=raw):
                context = ImportContext(io.BytesIO(raw), None)
                self.assertEqual(Acquire(context).execute([context.source]), [])
                self.assertEqual(context.stages[0]["errors"], 1)
        context = ImportContext(io.BytesIO(b"batch_id,visited_on,alive,dead\n"), None)
        self.assertEqual(Acquire(context).execute([context.source]), [])
        self.assertEqual(context.stages[0]["errors"], 0)


class SystemTests(unittest.TestCase):
    def setUp(self):
        config = {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "unit-test"}
        self.app = create_app(config)
        self.addCleanup(self.dispose_database)
        self.client = self.app.test_client()
        with self.app.app_context():
            admin = User(username="testadmin", role="admin", password_hash=generate_password_hash("admin-test-only"))
            monitor = User(username="testmonitor", role="monitor", password_hash=generate_password_hash("monitor-test-only"))
            db.session.add_all([admin, monitor])
            db.session.flush()
            db.session.add_all([
                Site(name="Assigned", municipality="Town", barangay="One", monitor_id=monitor.id),
                Site(name="Private", municipality="Town", barangay="One"),
                Site(name="Standalone", municipality="Town", barangay="Two"),
            ])
            db.session.flush()
            db.session.add_all([
                Batch(site_id=1, species="Narra", planted_on=date(2025, 1, 1), planted=100),
                Batch(site_id=2, species="Molave", planted_on=date(2025, 1, 1), planted=50),
                Batch(site_id=1, species="Narra", planted_on=date(2025, 1, 1), planted=1000),
            ])
            db.session.commit()

    def dispose_database(self):
        with self.app.app_context():
            db.engine.dispose()

    def login(self, username="testadmin", password="admin-test-only"):
        csrf = self.client.get("/login", headers={"Accept": "application/json"}).json["csrf"]
        response = self.client.post("/login", json=dict(username=username, password=password),
                                    headers={"X-CSRF-Token": csrf})
        self.assertEqual(response.status_code, 200)
        self.headers = {"X-CSRF-Token": response.json["csrf"]}

    def visit(self, batch=1, day="2025-02-01", alive=80, dead=15):
        return self.client.post("/api/visits", headers=self.headers,
                                json=dict(batch_id=batch, visited_on=day, alive=alive, dead=dead))

    def test_authorization_and_csrf(self):
        self.assertEqual(self.client.get("/api/sites").status_code, 401)
        self.login("testmonitor", "monitor-test-only")
        self.assertEqual([site["id"] for site in self.client.get("/api/sites").json], [1])
        self.assertEqual(self.client.get("/api/batches/2").status_code, 404)
        self.assertEqual(self.visit(batch=2).status_code, 404)
        self.assertEqual(self.client.post("/api/visits", json={}).status_code, 403)
        self.assertEqual(self.client.get("/api/users").status_code, 403)

    def test_monitor_updates_only_their_username(self):
        self.assertEqual(self.client.get("/account").status_code, 302)
        self.login()
        self.assertEqual(self.client.get("/account").status_code, 403)
        self.login("testmonitor", "monitor-test-only")
        self.assertIn(b"My Account", self.client.get("/account").data)
        form = {"action": "profile", "current_password": "monitor-test-only", "username": "testadmin"}
        self.assertEqual(self.client.post("/account", data=form).status_code, 403)
        self.assertEqual(self.client.post("/account", data=form, headers=self.headers).status_code, 409)
        form.update(username="newmonitor", current_password="wrong-password")
        self.assertEqual(self.client.post("/account", data=form, headers=self.headers).status_code, 400)
        form.update(current_password="monitor-test-only", username=" NewMonitor ", user_id=1, role="admin")
        result = self.client.post("/account", data=form, headers=self.headers, follow_redirects=True)
        self.assertIn(b"Username updated.", result.data)
        self.assertIn(b'value="newmonitor"', result.data)
        self.assertEqual(self.client.get("/api/users").status_code, 403)
        self.assertEqual([site["id"] for site in self.client.get("/api/sites").json], [1])
        self.client = self.app.test_client()
        self.login("newmonitor", "monitor-test-only")

    def test_monitor_changes_password_and_revokes_sessions_and_recovery(self):
        self.login("testmonitor", "monitor-test-only")
        current = {"current_password": "monitor-test-only"}
        issued = self.client.post("/account", data=dict(current, action="recovery"), headers=self.headers)
        self.assertIn(b"New recovery code created.", issued.data)
        name = self.app.config["SESSION_COOKIE_NAME"]
        other = self.app.test_client()
        other.set_cookie(name, self.client.get_cookie(name).value)
        payload = dict(current, action="password", password="changed-password", confirm_password="mismatch")
        self.assertEqual(self.client.post("/account", data=payload, headers=self.headers).status_code, 400)
        self.assertEqual(other.get("/api/sites").status_code, 200)
        payload["confirm_password"] = payload["password"]
        response = self.client.post("/account", data=payload, headers=self.headers, follow_redirects=True)
        self.assertIn(b"Password changed.", response.data)
        self.assertEqual(other.get("/api/sites").status_code, 401)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccountRecovery, 2))
        csrf = self.client.get("/login", headers={"Accept": "application/json"}).json["csrf"]
        self.assertEqual(self.client.post("/login", headers={"X-CSRF-Token": csrf},
                                         json={"username": "testmonitor", "password": current["current_password"]})
                         .status_code, 401)
        self.login("testmonitor", payload["password"])

    def test_monitor_recovery_replaces_code_and_uses_it_once(self):
        self.login("testmonitor", "monitor-test-only")
        form = {"action": "recovery", "current_password": "monitor-test-only"}

        def issue_code():
            issued = self.client.post("/account", data=form, headers=self.headers)
            self.assertEqual(issued.status_code, 200)
            self.assertEqual(issued.headers["Cache-Control"], "private, no-store")
            return re.search(rb'<code class="recovery-code">([^<]+)</code>', issued.data)[1].decode()

        previous, current = issue_code(), issue_code()
        self.assertNotEqual(previous, current)
        self.assertNotIn(current.encode(), self.client.get("/account").data)
        with self.app.app_context():
            self.assertNotEqual(db.session.get(AccountRecovery, 2).code_hash, current)
        signed_in = self.client
        self.client = self.app.test_client()
        self.assertIn(b"Reset password", self.client.get("/forgot-password").data)
        csrf = self.client.get("/login", headers={"Accept": "application/json"}).json["csrf"]
        headers = {"X-CSRF-Token": csrf}
        form = {"username": "testmonitor", "recovery_code": previous,
                "password": "recovered-password", "confirm_password": "recovered-password"}
        self.assertEqual(self.client.post("/forgot-password", data=form).status_code, 403)
        self.assertEqual(self.client.post("/forgot-password", headers=headers, data=form).status_code, 400)
        form["recovery_code"] = current
        self.assertEqual(self.client.post("/forgot-password", headers=headers,
                                          data=dict(form, username="testadmin")).status_code, 400)
        self.assertEqual(self.client.post("/forgot-password", headers=headers,
                                          data=dict(form, confirm_password="mismatch")).status_code, 400)
        reset = self.client.post("/forgot-password", headers=headers, data=form, follow_redirects=True)
        self.assertIn(b"Password reset.", reset.data)
        self.assertEqual(signed_in.get("/api/sites").status_code, 401)
        csrf = self.client.get("/login", headers={"Accept": "application/json"}).json["csrf"]
        self.assertEqual(self.client.post("/forgot-password", headers={"X-CSRF-Token": csrf}, data=form)
                         .status_code, 400)
        self.login("testmonitor", form["password"])

    def test_head_and_invalid_record_paths_do_not_enter_write_handlers(self):
        self.login()
        self.assertEqual(self.upload_photo("/api/sites/1/photo").status_code, 200)
        for path in ("/api/users", "/api/users/1"):
            self.assertEqual(self.client.head(path).status_code, 200)
        self.login("testmonitor", "monitor-test-only")
        for path in ("/api/sites", "/api/sites/1", "/api/batches/1", "/api/sites/1/photo"):
            with self.subTest(path=path):
                response = self.client.head(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, b"")
        for key in ("0", "2147483648", "9" * 5000):
            self.assertEqual(self.client.get("/api/sites/" + key).status_code, 404)
        method = self.client.patch("/api/sites/1")
        self.assertEqual(method.status_code, 405)
        self.assertIn("GET", method.headers["Allow"])

    def test_logout_password_reset_and_expiry_revoke_copied_session(self):
        name = self.app.config["SESSION_COOKIE_NAME"]

        def copied_client():
            other = self.app.test_client()
            other.set_cookie(name, self.client.get_cookie(name).value)
            self.assertEqual(other.get("/api/sites").status_code, 200)
            return other

        self.login("testmonitor", "monitor-test-only")
        copy = copied_client()
        self.assertEqual(self.client.post("/logout").status_code, 403)
        self.assertEqual(self.client.post("/logout", headers=self.headers).status_code, 302)
        self.assertEqual(copy.get("/api/sites").status_code, 401)

        self.login("testmonitor", "monitor-test-only")
        copy = copied_client()
        self.client = self.app.test_client()
        self.login()
        update = self.client.put("/api/users/2", headers=self.headers,
                                 json={"username": "testmonitor", "password": "updated-test-only"})
        self.assertEqual(update.status_code, 200)
        self.assertEqual(copy.get("/api/sites").status_code, 401)

        self.login("testmonitor", "updated-test-only")
        with self.app.app_context():
            db.session.execute(db.update(LoginSession).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
            db.session.commit()
        self.assertEqual(self.client.get("/api/sites").status_code, 401)

    def test_unencodable_fields_return_validation_error(self):
        self.login()
        for data in ({"username": "new-monitor", "password": "long-enough-\ud800"},
                     {"username": "long-enough-\ud800", "password": "test-password-only"}):
            self.assertEqual(self.client.post("/api/users", headers=self.headers, json=data).status_code, 400)
        response = self.client.post("/api/sites", headers=self.headers,
                                    json={"name": "Invalid\x00", "municipality": "Town", "barangay": "One"})
        self.assertEqual(response.status_code, 400)

    def test_invalid_settings_stay_on_form_without_saving(self):
        self.login()
        response = self.client.post("/monitoring/settings", headers=self.headers,
                                    data={"interval_days": "45", "threshold": "105"})
        self.assertEqual(response.status_code, 400)
        self.assertIn(b'role="alert">Survival threshold', response.data)
        self.assertIn(b'value="45"', response.data)
        self.assertIn(b'value="105"', response.data)
        self.assertIn(b'value="30"', self.client.get("/monitoring/settings").data)

    def test_scoped_report_filters_escape_labels_and_normalize_species(self):
        with self.app.app_context():
            db.session.get(Site, 1).name = "<b>Assigned</b>"
            db.session.get(Batch, 1).species = "NÁRRA"
            db.session.get(Batch, 3).species = "nárra"
            db.session.get(Site, 2).name = "＝1+2"
            db.session.commit()
        self.login()
        self.visit()
        report = self.client.get("/api/survival-reports?site_id=001&species=nárra").json
        self.assertEqual([row["batch_id"] for row in report["rows"]], [1, 3])
        self.assertEqual(len(report["species"]), 1)
        self.assertEqual(report["summary"]["rate"], 80)
        page = self.client.get("/reports?site_id=001&species=nárra")
        self.assertIn(b'<option value="1" selected>', page.data)
        self.assertIn(b"Survival by species", page.data)
        self.assertIn(b"&lt;b&gt;Assigned&lt;/b&gt;", page.data)
        self.assertNotIn(b"<b>Assigned</b>", page.data)
        self.assertIn("default-src 'self'", page.headers["Content-Security-Policy"])
        self.assertIn("worker-src 'self' blob:", page.headers["Content-Security-Policy"])
        self.assertIn("https://tile.openstreetmap.org", page.headers["Content-Security-Policy"])
        self.assertIn("https://server.arcgisonline.com", page.headers["Content-Security-Policy"])
        self.assertNotIn("style-src-attr", page.headers["Content-Security-Policy"])
        self.assertIn("no-store", page.headers["Cache-Control"])
        download = self.client.get("/api/survival-reports/export.csv?site_id=2")
        csv_rows = list(csv.reader(io.StringIO(download.text.lstrip("\ufeff"))))
        self.assertTrue(all(len(row) == len(reports.EXPORT_HEADERS) for row in csv_rows))
        self.assertEqual(csv_rows[0][0], "Survival Report")
        self.assertEqual(csv_rows[1][:2], ["Report date", report["as_of"]])
        self.assertEqual(csv_rows[3], reports.EXPORT_HEADERS)
        self.assertEqual(csv_rows[4][1], "'＝1+2")
        workbook = load_workbook(io.BytesIO(
            self.client.get("/api/survival-reports/export.xlsx?site_id=2").data), data_only=True)
        self.assertEqual(workbook["Survival Report"]["B6"].value, "'＝1+2")
        self.assertNotEqual(workbook["Survival Report"]["B6"].data_type, "f")

    def test_rejected_sign_in_keeps_username_and_clears_password(self):
        token = self.client.get("/login", headers={"Accept": "application/json"}).json["csrf"]
        for username in ("testadmin", "unknown-account"):
            result = self.client.post("/login", data={"username": username, "password": "invalid-test-value",
                                                     "csrf": token})
            self.assertEqual(result.status_code, 401)
            self.assertIn(b"Username or password is incorrect.", result.data)
            self.assertIn(f'value="{username}"'.encode(), result.data)
            self.assertNotIn(b"invalid-test-value", result.data)

    def test_login_password_visibility_control(self):
        page = self.client.get("/login")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'id="login-password" required type="password"', page.data)
        self.assertIn(b'id="toggle-login-password" aria-controls="login-password" aria-label="Show password" aria-pressed="false">Show</button>',
                      page.data)
        self.assertIn(b"canopy-species-period-20261217-1", page.data)

    def test_role_starting_actions_and_sample_csv(self):
        self.login()
        dashboard = self.client.get("/").data
        self.assertIn(b"Add planting site", dashboard)
        self.assertIn(b"View survival report", dashboard)
        self.assertIn(b">Mapping</a>", dashboard)
        self.assertNotIn(b"Pangasinan map", dashboard)
        sample = self.client.get("/pipeline/sample.csv")
        self.assertEqual(sample.status_code, 200)
        self.assertTrue(sample.data.lstrip(b"\xef\xbb\xbf").startswith(b"batch_id,visited_on,alive,dead"))
        sample.close()
        self.login("testmonitor", "monitor-test-only")
        dashboard = self.client.get("/").data
        self.assertIn(b"Field dashboard", dashboard)
        self.assertIn(b"Open assigned site", dashboard)
        self.assertNotIn(b"Add planting site", dashboard)
        self.assertIn(b"Monitoring coverage", self.client.get("/help").data)
        self.assertEqual(self.visit().json["survival_rate"], 80)

    def upload_photo(self, path, content=None, caption="Field notes"):
        if content is None:
            file = io.BytesIO()
            Image.new("RGB", (40, 30), "#284633").save(file, format="PNG")
            content = file.getvalue()
        with closing(EnvironBuilder(path=path, method="POST", headers=self.headers,
                                    data={"photo": (io.BytesIO(content), "field.png"), "caption": caption})) as builder:
            environment = builder.get_environ()
            with environment["wsgi.input"]:
                return self.client.open(environment)

    def test_photo_replace_remove_and_parent_delete(self):
        self.login()
        path = "/api/sites/3/photo"
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.upload_photo(path).status_code, 200)
        image = self.client.get(path)
        self.assertEqual(image.mimetype, "image/webp")
        self.assertIn("no-store", image.headers["Cache-Control"])
        self.assertEqual(Image.open(io.BytesIO(image.data)).size, (40, 30))
        self.assertEqual(self.upload_photo(path, caption="New caption").json["caption"], "New caption")
        self.assertEqual(self.client.delete(path, headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.upload_photo(path)
        self.assertEqual(self.client.delete("/api/sites/3", headers=self.headers).status_code, 204)
        with self.app.app_context():
            self.assertEqual(db.session.scalar(db.select(db.func.count(FieldPhoto.id))), 0)

    def test_photo_rejects_invalid_oversize_and_missing_csrf(self):
        self.login()
        path = "/api/batches/1/photo"
        self.assertEqual(self.upload_photo(path, b"<script>invalid</script>").status_code, 400)
        self.assertEqual(self.upload_photo(path, b"x" * (5 * 1024**2 + 1)).status_code, 413)
        self.headers = {}
        self.assertEqual(self.upload_photo(path).status_code, 403)
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_jpeg_upload_normalizes_orientation_and_strips_metadata(self):
        self.login()
        path = "/api/batches/1/photo"
        original = Image.new("RGB", (40, 30), "green")
        exif = original.getexif()
        exif[274] = 6  # Rotate 90 degrees clockwise.
        exif[315] = "Private camera owner"
        content = io.BytesIO()
        original.save(content, format="JPEG", exif=exif)
        self.assertEqual(self.upload_photo(path, content.getvalue()).status_code, 200)
        with Image.open(io.BytesIO(self.client.get(path).data)) as normalized:
            self.assertEqual((normalized.format, normalized.size), ("WEBP", (30, 40)))
            self.assertFalse(normalized.getexif())

    def test_photo_permissions_follow_assignments_and_visit_reporter(self):
        self.login()
        visit = self.visit().json
        self.upload_photo("/api/batches/1/photo")
        self.upload_photo("/api/batches/2/photo")
        self.login("testmonitor", "monitor-test-only")
        self.assertEqual(self.client.get("/api/batches/1/photo").status_code, 200)
        self.assertEqual(self.client.get("/api/batches/2/photo").status_code, 404)
        self.assertEqual(self.upload_photo("/api/batches/1/photo").status_code, 403)
        self.assertEqual(self.upload_photo(f'/api/visits/{visit["id"]}/photo').status_code, 403)
        own_visit = self.visit(day="2025-02-02").json
        self.assertEqual(self.upload_photo(f'/api/visits/{own_visit["id"]}/photo').status_code, 200)
        self.assertEqual(self.client.get("/sites/2").status_code, 404)
        self.assertEqual(self.client.get("/sites/1").status_code, 200)

    def test_trend_and_cards_share_the_existing_survival_calculation(self):
        self.login()
        self.visit()
        self.visit(day="2025-03-01", alive=60, dead=30)
        self.visit(batch=2, day="2025-02-15", alive=10, dead=35)
        result = self.client.get("/api/survival-reports?as_of=2025-02-28").json
        self.assertEqual(result["trend"], [{"date": "2025-02-01", "rate": 80}, {"date": "2025-02-15", "rate": 60}])
        self.assertEqual(result["summary"]["rate"], 60)
        self.assertEqual((result["summary"]["planted"], result["summary"]["dead"],
                          result["summary"]["unaccounted"]), (1150, 50, 10))
        self.assertEqual(len(result["awaiting"]), 1)
        page = self.client.get("/reports?as_of=2025-02-28")
        self.assertIn(b'<svg viewBox="0 0 100 100"', page.data)
        self.assertIn(b"trend-bar status-healthy", page.data)
        self.assertIn(b"trend-bar status-moderate", page.data)
        self.assertNotIn(b'style="--height:', page.data)

    def test_monthly_and_yearly_species_trends_use_latest_batch_inspection(self):
        self.login()
        self.visit(day="2025-02-01", alive=80, dead=15)
        self.visit(day="2025-02-20", alive=60, dead=20)
        self.visit(batch=2, day="2025-02-15", alive=10, dead=35)
        self.visit(day="2025-03-05", alive=90, dead=5)

        report = self.client.get("/api/survival-reports?as_of=2025-03-31").json
        february = next(point for point in report["monthly_trends"] if point["period"] == "2025-02")
        march = next(point for point in report["monthly_trends"] if point["period"] == "2025-03")
        year = next(point for point in report["yearly_trends"] if point["period"] == "2025")
        self.assertEqual((february["top_alive_species"], february["alive_count"]), (["Narra"], 60))
        self.assertEqual((february["top_dead_species"], february["dead_count"]), (["Molave"], 35))
        self.assertEqual((march["top_alive_species"], march["alive_count"]), (["Narra"], 90))
        self.assertEqual((march["top_dead_species"], march["dead_count"]), (["Narra"], 5))
        self.assertEqual((year["top_alive_species"], year["alive_count"]), (["Narra"], 90))
        self.assertEqual((year["top_dead_species"], year["dead_count"]), (["Molave"], 35))
        historical = self.client.get("/api/survival-reports?as_of=2025-02-28").json
        self.assertEqual([point["period"] for point in historical["monthly_trends"]], ["2025-02"])
        self.assertEqual(historical["yearly_trends"][0]["alive_count"], 60)
        page = self.client.get("/reports?as_of=2025-03-31")
        self.assertIn(b"Monthly species trends", page.data)
        self.assertIn(b"Yearly species trends", page.data)

    def test_fresh_user_creation_assignment_and_visit(self):
        self.login()
        created = self.client.post("/api/users", headers=self.headers,
                                   json=dict(username="fresh", password="fresh-test-only"))
        self.assertEqual(created.status_code, 201)
        self.assertNotIn("password", created.json)
        updated = self.client.put("/api/sites/1", headers=self.headers, json=dict(
            name="Assigned", municipality="Town", barangay="One", monitor_id=created.json["id"]))
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(self.client.post("/logout", headers=self.headers).status_code, 302)
        self.login("fresh", "fresh-test-only")
        result = self.visit()
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.json["unaccounted"], 5)
        self.assertEqual(result.json["reporter_id"], created.json["id"])
        self.assertEqual(self.client.delete("/api/visits/1", headers=self.headers).status_code, 403)

    def test_manage_monitor_account_without_losing_history(self):
        self.login()
        account = self.client.post("/api/users", headers=self.headers, json={
            "username": "temporary", "password": "temporary-test-only"
        }).json
        route = f'/api/users/{account["id"]}'
        response = self.client.put(route, headers=self.headers, json={"username": "renamed"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(route).json["username"], "renamed")
        self.assertEqual(self.client.delete(route, headers=self.headers).status_code, 204)
        self.assertEqual(self.client.delete("/api/users/2", headers=self.headers).status_code, 409)

    def test_store_recovers_from_conflict_and_keeps_other_rows(self):
        with self.app.app_context():
            actor = db.session.get(User, 1)
            context = ImportContext(None, actor)
            first = Visit(batch_id=1, visited_on=date(2025, 1, 2), alive=0, dead=0, reporter_id=1)
            duplicate = Visit(batch_id=1, visited_on=date(2025, 1, 2), alive=0, dead=0, reporter_id=1)
            last = Visit(batch_id=1, visited_on=date(2025, 1, 3), alive=100, dead=0, reporter_id=1)
            stored = Store(context).execute([(2, first, 0), (3, duplicate, 0), (4, last, 100)])
            self.assertEqual([row[0] for row in stored], [2, 4])
            self.assertEqual(context.rejected[0]["line"], 3)
            db.session.rollback()
            self.assertEqual(db.session.scalar(db.select(db.func.count(Visit.id))), 0)

    def test_validation_and_batch_edit_protection(self):
        self.login()
        for kwargs in ({"alive": 86}, {"alive": -1}, {"day": "2024-12-31"},
                       {"day": (today()+timedelta(days=1)).isoformat()}):
            self.assertEqual(self.visit(**kwargs).status_code, 400)
        self.assertEqual(self.visit().status_code, 201)
        self.assertEqual(self.visit().status_code, 409)
        data = dict(site_id=1, species="Narra", planted_on="2025-01-01", planted=94)
        self.assertEqual(self.client.put("/api/batches/1", json=data, headers=self.headers).status_code, 409)
        data.update(planted=95)
        self.assertEqual(self.client.put("/api/batches/1", json=data, headers=self.headers).status_code, 200)

    def test_create_edit_delete_and_conflicts(self):
        self.login()
        params = dict(site_id=3, species="Banaba", planted_on="2025-01-01", planted=1)
        created = self.client.post("/api/batches", json=params, headers=self.headers)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.client.delete("/api/sites/3", headers=self.headers).status_code, 409)
        self.assertEqual(self.client.delete(f'/api/batches/{created.json["id"]}', headers=self.headers).status_code, 204)
        self.assertEqual(self.client.delete("/api/sites/3", headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get("/api/sites/3").status_code, 404)

    def test_weighted_as_of_and_csv(self):
        self.login()
        self.visit()
        self.visit(batch=2, alive=10, dead=35)
        self.visit(day="2025-03-01", alive=75)
        historical = self.client.get("/api/survival-reports?as_of=2025-02-28").json
        self.assertEqual(historical["summary"]["rate"], 60)
        self.assertEqual(historical["summary"]["unmonitored"], 1)
        self.assertEqual(historical["summary"]["monitored_planted"], 150)
        current = self.client.get("/api/survival-reports").json
        self.assertAlmostEqual(current["summary"]["rate"], 85/150*100)
        self.assertIsNone(self.client.get("/api/survival-reports?as_of=2025-01-01").json["summary"]["rate"])
        csv = self.client.get("/api/survival-reports/export.csv?site_id=1")
        self.assertEqual(csv.status_code, 200)
        self.assertIn(b"Survival Report", csv.data)
        self.assertIn(b"Latest inspection date", csv.data)
        self.assertIn(b"75.00", csv.data)
        self.assertNotIn(b"Molave", csv.data)
        excel = self.client.get("/api/survival-reports/export.xlsx?site_id=1")
        self.assertEqual(excel.status_code, 200)
        self.assertEqual(excel.mimetype, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        workbook = load_workbook(io.BytesIO(excel.data), data_only=True)
        sheet = workbook["Survival Report"]
        self.assertEqual(sheet["A1"].value, "Canopy Tree Planting Program — Survival Report")
        self.assertEqual(sheet["A5"].value, "Batch ID")
        self.assertEqual(sheet["E5"].value, "Latest inspection date")
        self.assertEqual(sheet["E6"].number_format, "yyyy-mm-dd")
        self.assertEqual(sheet["I6"].number_format, "0.00%")
        self.assertEqual(sheet["I6"].value, 0.75)
        self.assertEqual(sheet.freeze_panes, "A6")
        self.assertEqual(sheet.page_setup.orientation, "landscape")
        self.assertGreater(sheet.column_dimensions["C"].width, 20)
        report_page = self.client.get("/reports")
        self.assertEqual(report_page.data.count(b"Download report (.xlsx)"), 1)
        self.assertNotIn(b"Download CSV", report_page.data)
        for path in ("/", "/reports", "/pipeline", "/architecture", "/compare", "/batches/1"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                response.close()

    def test_batch_report_pagination_search_and_sort_preserve_report_scope(self):
        with self.app.app_context():
            db.session.add_all([
                Batch(site_id=1, species="Page Species", planted_on=date(2025, 1, 1), planted=10)
                for _ in range(26)
            ])
            db.session.commit()
        self.login()
        page = self.client.get(
            "/reports?site_id=1&q=Page%20Species&per_page=10&page=2&sort=species&direction=desc"
        )
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Showing 11", page.data)
        self.assertIn(b"of 26 matching batch results", page.data)
        self.assertIn(b"0 of 28 batches monitored", page.data)
        self.assertIn(b"aria-current=\"page\">2", page.data)
        self.assertIn(b"q=page+species", page.data)
        self.assertIn(b"per_page=10", page.data)
        self.assertIn(b"direction=desc", page.data)
        self.assertIn(b"Search batch results", page.data)
        self.assertIn(b"Records per page", page.data)
        print_page = self.client.get(
            "/reports?site_id=1&q=Page%20Species&per_page=10&page=2&sort=species&direction=desc&print=1"
        )
        self.assertIn(b"Canopy Planting Program", print_page.data)
        self.assertIn(b"Survival Report", print_page.data)
        self.assertIn(b"survival-report-hero", print_page.data)
        self.assertIn(b"Showing 1", print_page.data)
        self.assertIn(b"of 26 matching batch results", print_page.data)
        self.assertIn(b"Print full report", print_page.data)
        self.assertEqual(print_page.data.count(b'<tr><td><a href="/batches/'), 26)
        print_styles = self.client.get("/static/style.css?v=canopy-species-period-20261217-1")
        self.addCleanup(print_styles.close)
        self.assertEqual(print_styles.status_code, 200)
        self.assertIn(b"@page { margin: 0; }", print_styles.data)
        self.assertIn(b"body,.app-body { padding: 10mm;", print_styles.data)

    def test_pipeline_mixed_input_and_rerun(self):
        self.login("testmonitor", "monitor-test-only")
        source = b"batch_id,visited_on,alive,dead,notes\n1,2025-04-01,0,100, two   words\n1,2025-04-01,0,0,duplicate\n2,2025-04-01,0,0,private\n1,2025-04-02,101,0,bad count\n"
        def upload():
            return self.client.post("/api/pipeline-runs", headers=self.headers,
                                    data={"file": (io.BytesIO(source), "visits.csv")})
        first = upload()
        self.assertEqual(first.status_code, 201)
        self.assertEqual([stage["records_out"] for stage in first.json["stages"]], [4, 2, 1, 1, 1, 1])
        self.assertEqual(sorted(item["line"] for item in first.json["rejected"]), [3, 4, 5])
        pipeline_page = self.client.get("/pipeline?imported=1")
        for label in (b"Monitoring data pipeline", b"Acquire", b"Validate", b"Clean", b"Process",
                      b"Store", b"REST API", b"Dashboard", b"Survival report", b"Pipeline page",
                      b"/api/visits", b"/api/survival-reports", b"Rejected rows",
                      b"with source line and reason", b"valid", b"invalid batch, date, or counts",
                      b"duplicate batch/date", b"storage conflict", b"1 visit accepted",
                      b"Latest survival rate:"):
            self.assertIn(label, pipeline_page.data)
        diagram = pipeline_page.data.split(b'<svg class="pipeline-svg"', 1)[1].split(b"</svg>", 1)[0]
        self.assertLess(diagram.index(b">Acquire</text>"), diagram.index(b">Validate</text>"))
        self.assertLess(diagram.index(b">Store</text>"), diagram.index(b">REST API</text>"))
        self.assertLess(diagram.index(b">REST API</text>"), diagram.index(b">Dashboard</text>"))
        self.assertEqual(diagram.count(b'class="pipeline-rejection-link"'), 3)
        self.assertIn(b'data-app-notification="Import completed: 1 visit accepted, 3 rejected."', pipeline_page.data)
        self.assertEqual(self.client.get("/api/visits").json[0]["notes"], "two words")
        second = upload()
        self.assertEqual(second.json["stages"][4]["records_out"], 0)
        self.assertEqual(second.json["stages"][4]["already_imported"], 1)
        self.assertEqual(len(self.client.get("/api/pipeline-runs").json), 2)
        self.assertEqual(self.client.get("/api/pipeline-runs/1").status_code, 200)

    def test_pipeline_sample_is_scoped_safe_and_idempotent(self):
        self.login()
        for batch, alive, dead, notes in ((1, 80, 15, "=1+1"), (2, 30, 10, "Field inspection")):
            response = self.client.post(
                "/api/visits", headers=self.headers,
                json=dict(batch_id=batch, visited_on="2025-02-01", alive=alive, dead=dead, notes=notes),
            )
            self.assertEqual(response.status_code, 201)

        sample = self.client.get("/pipeline/sample.csv").data
        rows = list(csv.DictReader(io.StringIO(sample.decode("utf-8-sig"))))
        self.assertEqual([row["batch_id"] for row in rows], ["1", "2"])
        self.assertEqual(rows[0]["notes"], "'=1+1")

        def upload():
            return self.client.post(
                "/api/pipeline-runs", headers=self.headers,
                data={"file": (io.BytesIO(sample), "sample-monitoring.csv")},
            )

        for _ in range(2):
            result = upload()
            self.assertEqual(result.status_code, 201)
            self.assertEqual(result.json["stages"][4]["records_out"], 0)
            self.assertEqual(result.json["stages"][4]["already_imported"], 2)
            self.assertEqual(result.json["rejected"], [])
        self.assertEqual(len(self.client.get("/api/visits").json), 2)

        self.login("testmonitor", "monitor-test-only")
        scoped = self.client.get("/pipeline/sample.csv").data
        scoped_rows = list(csv.DictReader(io.StringIO(scoped.decode("utf-8-sig"))))
        self.assertEqual([row["batch_id"] for row in scoped_rows], ["1"])

    def test_gbif_success_cache_and_failures(self):
        self.login()
        gbif._lookup.cache_clear()
        payload = {"results": [{"key": 42, "scientificName": "Pterocarpus indicus"}]}
        with patch("services.gbif.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as remote:
            for _ in range(2):
                result = self.client.get("/api/species?q=Pterocarpus+indicus")
                self.assertEqual(result.json["results"][0]["gbif_id"], 42)
            remote.assert_called_once()
        for error in (URLError("offline"), HTTPError("https://api.gbif.org", 429, "limited", {}, None)):
            with patch("services.gbif.urlopen", side_effect=error):
                self.assertEqual(self.client.get("/api/species?q=Other").status_code, 503)
        with patch("services.gbif.urlopen", return_value=io.BytesIO(b'{"results":false}')):
            self.assertEqual(self.client.get("/api/species?q=Other").status_code, 503)
        with patch("services.gbif.urlopen", return_value=io.BytesIO(
            b'{"results":[null,{}, {"key":42,"scientificName":"Pterocarpus indicus"}]}')):
            self.assertEqual(self.client.get("/api/species?q=Mixed").json["results"],
                             [{"gbif_id": 42, "scientific_name": "Pterocarpus indicus", "status": ""}])
        with patch("services.gbif.urlopen", return_value=io.BytesIO(b'{"results":[]}')):
            self.assertEqual(self.client.get("/api/species?q=Other").json["results"], [])
