import io
import unittest
from datetime import date

from app import create_app
from models import Batch, Site, User, Visit, db
from pipeline.acquire import Acquire
from pipeline.clean import Clean
from pipeline.process import Process
from pipeline.run import ImportContext
from pipeline.serve import Serve
from pipeline.store import Store
from pipeline.validate import Validate

VISIT_DATE = date(2025, 2, 1)
HEADER = b"batch_id,visited_on,alive,dead\n"


class AcquireTests(unittest.TestCase):
    def acquire(self, csv):
        source = io.BytesIO(csv)
        context = ImportContext(source, None)
        return context, Acquire(context).execute([source])

    def test_positive_preserves_csv_line_and_columns(self):
        context, rows = self.acquire(HEADER + b"1,2025-02-01,80,15\n")
        self.assertEqual(rows, [(2, {"batch_id": "1", "visited_on": "2025-02-01", "alive": "80", "dead": "15"})])
        self.assertEqual(context.stages[0]["status"], "done")

    def test_negative_rejects_missing_headers(self):
        context, rows = self.acquire(b"batch_id,alive\n1,80\n")
        self.assertEqual(rows, [])
        self.assertEqual(context.rejected, [{"line": 1, "reason": "CSV requires batch_id, visited_on, alive and dead headers."}])

    def test_boundary_accepts_maximum_rows_and_rejects_one_more(self):
        row = b"1,2025-02-01,80,15\n"
        _, allowed = self.acquire(HEADER + row * 5000)
        self.assertEqual(len(allowed), 5000)
        context, excessive = self.acquire(HEADER + row * 5001)
        self.assertEqual(excessive, [])
        self.assertEqual(context.rejected[0]["reason"], "Import at most 5,000 rows per file.")


class DatabaseStagesTests(unittest.TestCase):
    def setUp(self):
        app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"})
        app_context = app.app_context()
        app_context.push()
        self.addCleanup(db.engine.dispose)
        self.addCleanup(app_context.pop)
        self.actor = User(username="stage-monitor", role="monitor", password_hash="unused")
        db.session.add(self.actor)
        db.session.flush()
        self.own = self.make_batch("Assigned grove", self.actor.id)
        self.other = self.make_batch("Other grove", None)
        db.session.commit()
        self.context = ImportContext(None, self.actor)

    def make_batch(self, name, monitor_id):
        site = Site(name=name, municipality="Lingayen", barangay="Demo", monitor_id=monitor_id)
        batch = Batch(site=site, species="Narra", planted_on=date(2025, 1, 1), planted=100)
        db.session.add(batch)
        db.session.flush()
        return batch

    def raw(self, **overrides):
        return dict(batch_id=str(self.own.id), visited_on=VISIT_DATE.isoformat(), alive="80", dead="15") | overrides

    def values(self, **overrides):
        return dict(batch_id=self.own.id, visited_on=VISIT_DATE, alive=80, dead=15, notes="") | overrides

    def visit(self, **overrides):
        return Visit(**self.values(**overrides), reporter_id=self.actor.id)

    def test_validate_positive_parses_assigned_row(self):
        rows = Validate(self.context).execute([(2, self.raw())])
        self.assertEqual(rows, [(2, self.own, self.values())])

    def test_validate_negative_rejects_invalid_counts_and_scope(self):
        rows = Validate(self.context).execute([(2, self.raw(alive="86")), (3, self.raw(batch_id=str(self.other.id)))])
        self.assertEqual(rows, [])
        self.assertEqual([row["line"] for row in self.context.rejected], [2, 3])

    def test_validate_boundary_accepts_planting_date_and_exact_total(self):
        rows = Validate(self.context).execute([(2, self.raw(visited_on="2025-01-01", alive="0", dead="100"))])
        self.assertEqual(rows[0][2], self.values(visited_on=date(2025, 1, 1), alive=0, dead=100))

    def test_clean_positive_normalizes_whitespace(self):
        clean = Clean(self.context).execute([(2, self.own, self.values(notes="  field\t visit "))])
        self.assertEqual(clean[0][2]["notes"], "field visit")

    def test_clean_negative_rejects_repeated_batch_and_date(self):
        clean = Clean(self.context).execute([(2, self.own, self.values()), (3, self.own, self.values(alive=75))])
        self.assertEqual([row[0] for row in clean], [2])
        self.assertEqual(self.context.rejected, [{"line": 3, "reason": "Duplicate batch and visit date in this file."}])

    def test_clean_boundary_preserves_distinct_batches_on_same_date(self):
        clean = Clean(self.context).execute([(2, self.own, self.values()),
                                            (3, self.other, self.values(batch_id=self.other.id))])
        self.assertEqual([row[0] for row in clean], [2, 3])
        self.assertFalse(self.context.rejected)

    def test_process_positive_builds_visit_and_calculates_survival(self):
        [(line, visit, rate)] = Process(self.context).execute([(2, self.own, self.values())])
        self.assertEqual((line, visit.batch_id, visit.reporter_id, visit.alive, visit.dead, rate),
                         (2, self.own.id, self.actor.id, 80, 15, 80))
        self.assertIsNone(visit.id)

    def test_process_negative_fails_on_broken_validated_input_contract(self):
        values = self.values()
        del values["alive"]
        with self.assertRaisesRegex(KeyError, "alive"):
            Process(self.context).execute([(2, self.own, values)])
        self.assertEqual(db.session.scalar(db.select(db.func.count(Visit.id))), 0)

    def test_process_boundary_accepts_zero_and_full_survival(self):
        rows = Process(self.context).execute([
            (2, self.own, self.values(alive=0, dead=100)),
            (3, self.own, self.values(alive=100, dead=0)),
        ])
        self.assertEqual([row[2] for row in rows], [0, 100])
        self.assertEqual(Process(self.context).execute([]), [])

    def test_store_positive_persists_visit(self):
        visit = self.visit()
        stored = Store(self.context).execute([(2, visit, 80)])
        db.session.commit()
        self.assertEqual(stored[0][1].unaccounted, 5)
        self.assertEqual(db.session.get(Visit, visit.id).alive, 80)

    def test_store_negative_rejects_duplicate_and_preserves_original(self):
        db.session.add(self.visit())
        db.session.commit()
        self.assertEqual(Store(self.context).execute([(3, self.visit(alive=70), 70)]), [])
        self.assertEqual(self.context.rejected[0]["line"], 3)
        self.assertEqual(db.session.scalar(db.select(Visit.alive)), 80)

    def test_store_boundary_accepts_empty_input_without_writes(self):
        self.assertEqual(Store(self.context).execute([]), [])
        self.assertEqual(db.session.scalar(db.select(db.func.count(Visit.id))), 0)
        self.assertEqual(self.context.stages[0]["status"], "done")

    def test_serve_positive_summarizes_the_latest_stored_visit(self):
        latest = self.visit()
        db.session.add_all([self.visit(visited_on=date(2025, 1, 15), alive=90, dead=5), latest])
        db.session.commit()
        records = [(2, latest, 80)]
        self.assertIs(Serve(self.context).execute(records), records)
        self.assertEqual(self.context.summary["rate"], 80)
        self.assertEqual(self.context.summary["monitored_planted"], 100)

    def test_serve_negative_excludes_an_unassigned_monitored_batch(self):
        db.session.add(self.visit(batch_id=self.other.id))
        db.session.commit()
        Serve(self.context).execute([])
        self.assertEqual(self.context.summary["batches"], 1)
        self.assertEqual(self.context.summary["monitored"], 0)
        self.assertIsNone(self.context.summary["rate"])

    def test_serve_boundary_reports_no_rate_for_empty_scope(self):
        self.own.site.monitor_id = None
        db.session.commit()
        Serve(self.context).execute([])
        self.assertEqual(self.context.summary, {
            "batches": 0, "monitored": 0, "unmonitored": 0, "alive": 0,
            "monitored_planted": 0, "rate": None, "coverage": None,
            "sites": 0, "planted": 0, "dead": 0, "unaccounted": 0,
        })
