from models import Batch, db
from pipeline.base import PipelineStage
from services.rules import RuleError, find, integer, lock_batches, visible, visit_values


class Validate(PipelineStage):
    def run(self, records):
        if db.engine.dialect.name == "postgresql":
            batch_ids = set()
            for _, row in records:
                try:
                    batch_ids.add(integer(row.get("batch_id"), "Batch ID", 1))
                except RuleError:
                    continue
            authorized = visible(Batch, self._context.actor).where(Batch.id.in_(batch_ids))
            lock_batches(list(db.session.scalars(authorized.with_only_columns(Batch.id))))
        valid = []
        for line, row in records:
            try:
                if None in row:
                    raise RuleError("Row has extra columns.")
                batch = find(Batch, integer(row.get("batch_id"), "Batch ID", 1), self._context.actor)
                values = visit_values(row, batch, allow_existing=True)
            except RuleError as exc:
                self._context.reject(line, str(exc))
                continue
            valid.append((line, batch, values))
        return valid
