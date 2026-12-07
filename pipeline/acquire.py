import csv
from io import TextIOWrapper

from pipeline.base import PipelineStage
from services.rules import RuleError

REQUIRED = {"batch_id", "visited_on", "alive", "dead"}


class Acquire(PipelineStage):
    def run(self, records):
        rows = []
        try:
            with TextIOWrapper(self._context.source, encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream, strict=True)
                if not REQUIRED.issubset(reader.fieldnames or ()):
                    raise RuleError("CSV requires batch_id, visited_on, alive and dead headers.")
                if len(set(reader.fieldnames)) != len(reader.fieldnames):
                    raise RuleError("CSV contains duplicate headers.")
                while True:
                    line = reader.line_num + 1
                    if (row := next(reader, None)) is None:
                        break
                    if len(rows) >= 5000:
                        raise RuleError("Import at most 5,000 rows per file.")
                    rows.append((line, row))
        except (UnicodeError, csv.Error, OSError) as exc:
            self._context.reject(getattr(locals().get("reader"), "line_num", 1), f"Cannot read CSV: {exc}")
        except RuleError as exc:
            self._context.reject(1, str(exc))
        else:
            return rows
        return []
