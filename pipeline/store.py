from sqlalchemy.exc import IntegrityError

from models import db
from pipeline.base import PipelineStage


class Store(PipelineStage):
    def run(self, records):
        stored = []
        for line, visit, rate in records:
            try:
                with db.session.begin_nested():
                    db.session.add(visit)
                    db.session.flush()
            except IntegrityError:
                self._context.reject(line, "A conflicting visit was saved before this row could be stored.")
            else:
                stored.append((line, visit, rate))
        return stored
