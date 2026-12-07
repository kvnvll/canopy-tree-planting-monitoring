import unittest
from datetime import date
from unittest.mock import patch

from app import create_app
from models import Batch, SeedBatch, Site, User, Visit, db
from scripts.seed import seed
from services.reports import generate


class SeedTests(unittest.TestCase):
    def setUp(self):
        app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"})
        context = app.app_context()
        context.push()
        self.addCleanup(db.engine.dispose)
        self.addCleanup(context.pop)
        environment = patch.dict("os.environ", {
            "DEMO_ADMIN_PASSWORD": "test-admin-password", "DEMO_MONITOR_PASSWORD": "test-monitor-password",
        })
        environment.start()
        self.addCleanup(environment.stop)
        # The test is about record identity, not password hashing cost.
        hasher = patch("scripts.seed.generate_password_hash", return_value="unused-test-hash")
        hasher.start()
        self.addCleanup(hasher.stop)
        today = patch("scripts.seed.today", return_value=date(2026, 1, 1))
        today.start()
        self.addCleanup(today.stop)

    def assert_seed_rerun_preserves_batch(self, simulate_legacy):
        seed()
        batch = db.session.get(Batch, 1)
        batch.remarks = "Field notes edited during verification"
        if simulate_legacy:
            db.session.execute(db.delete(SeedBatch))
        else:
            batch.site.name = "Edited demo grove"
        db.session.commit()
        admin = db.session.scalar(db.select(User).filter_by(username="admin01"))
        filters = {"as_of": "2025-07-15"}
        before = generate(admin, filters)
        seed()
        self.assertEqual(db.session.scalar(db.select(db.func.count(Batch.id))), 20)
        self.assertEqual(db.session.scalar(db.select(db.func.count(Site.id))), 21)
        self.assertEqual(db.session.scalar(db.select(db.func.count(Visit.id))), 38)
        self.assertEqual(db.session.scalar(db.select(db.func.count(SeedBatch.key))), 20)
        self.assertEqual(db.session.get(Batch, 1).remarks, "Field notes edited during verification")
        self.assertEqual(generate(admin, filters), before)

    def test_reseed_preserves_edits_and_report(self):
        self.assert_seed_rerun_preserves_batch(simulate_legacy=False)

    def test_adopt_legacy_batch_with_edited_remarks(self):
        self.assert_seed_rerun_preserves_batch(simulate_legacy=True)

    def test_reseed_does_not_recreate_deleted_batch(self):
        seed()
        db.session.delete(db.session.get(Batch, 20))
        db.session.commit()
        seed()
        self.assertEqual(db.session.scalar(db.select(db.func.count(Batch.id))), 19)
        self.assertIsNone(db.session.get(SeedBatch, "cs26-demo-batch-20").batch_id)

    def test_legacy_grove_with_no_exact_match_stops_without_creating_batch(self):
        seed()
        db.session.execute(db.delete(SeedBatch))
        db.session.get(Batch, 1).species = "Corrected species"
        db.session.commit()
        with self.assertRaisesRegex(SystemExit, "existing grove has no matching original batch"):
            seed()
        db.session.rollback()
        self.assertEqual(db.session.scalar(db.select(db.func.count(Batch.id))), 20)
        self.assertEqual(db.session.get(Batch, 1).species, "Corrected species")

