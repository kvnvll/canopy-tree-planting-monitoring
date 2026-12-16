from sqlalchemy import tuple_
from sqlalchemy.exc import IntegrityError

from models import Visit, db
from pipeline.base import PipelineStage
from services.reports import spreadsheet_text


def same_visit(existing, incoming):
    stored_notes = existing.notes or ""
    normalized_notes = " ".join(stored_notes.split())
    incoming_notes = " ".join((incoming.notes or "").split())
    return (
        existing.batch_id == incoming.batch_id
        and existing.visited_on == incoming.visited_on
        and existing.alive == incoming.alive
        and existing.dead == incoming.dead
        and incoming_notes in (normalized_notes, spreadsheet_text(normalized_notes))
    )


class Store(PipelineStage):
    def run(self, records):
        stored = []
        seen_keys = set()
        keys = list({(visit.batch_id, visit.visited_on) for _, visit, _ in records})
        existing_by_key = {}
        for offset in range(0, len(keys), 400):
            chunk = keys[offset:offset + 400]
            existing = db.session.scalars(
                db.select(Visit).where(tuple_(Visit.batch_id, Visit.visited_on).in_(chunk))
            )
            existing_by_key.update({(visit.batch_id, visit.visited_on): visit for visit in existing})

        for line, visit, rate in records:
            key = (visit.batch_id, visit.visited_on)
            if key in seen_keys:
                self._context.reject(line, "Duplicate batch and visit date in this file.")
                continue
            seen_keys.add(key)
            previous = existing_by_key.get(key)
            if previous is not None:
                if same_visit(previous, visit):
                    self._context.already_imported += 1
                else:
                    self._context.reject(
                        line, "A visit already exists for this batch and date with different counts or notes."
                    )
                continue
            try:
                with db.session.begin_nested():
                    db.session.add(visit)
                    db.session.flush()
            except IntegrityError:
                previous = db.session.scalar(db.select(Visit).where(
                    Visit.batch_id == visit.batch_id, Visit.visited_on == visit.visited_on
                ))
                if previous is not None and same_visit(previous, visit):
                    self._context.already_imported += 1
                else:
                    self._context.reject(line, "A conflicting visit was saved before this row could be stored.")
            else:
                stored.append((line, visit, rate))
        return stored
