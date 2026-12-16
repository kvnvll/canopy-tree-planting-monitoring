import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from models import PipelineRun, User, db
from pipeline.acquire import Acquire
from pipeline.clean import Clean
from pipeline.process import Process
from pipeline.serve import Serve
from pipeline.store import Store
from pipeline.validate import Validate


class ImportContext:
    def __init__(self, source, actor):
        self.source = source
        self.actor = actor
        self.rejected = []
        self.stages = []
        self.summary = {}
        self.already_imported = 0

    def reject(self, line, reason):
        self.rejected.append(dict(line=line, reason=reason))


def import_visits(source, actor):
    context = ImportContext(source, actor)
    started = datetime.now(timezone.utc)
    records = [source]
    for stage in (Acquire, Validate, Clean, Process, Store, Serve):
        records = stage(context).execute(records)
    next(stage for stage in context.stages if stage["stage"] == "Store")[
        "already_imported"] = context.already_imported
    run = PipelineRun(actor_id=actor.id, started=started, stages=context.stages,
                      rejected=context.rejected, summary=context.summary)
    db.session.add(run)
    db.session.commit()
    return run


def main():
    from app import create_app

    parser = argparse.ArgumentParser(description="Import monitoring observations.")
    parser.add_argument("file", nargs="?", default="data/raw/monitoring.csv", type=Path)
    parser.add_argument("--actor", default="admin01", help="Existing account for this trusted local operation")
    args = parser.parse_args()
    app = create_app()
    with app.app_context():
        actor = db.session.scalar(db.select(User).filter_by(username=args.actor))
        if actor is None:
            parser.error("Account not found. Run python -m scripts.seed first.")
        try:
            with args.file.open("rb") as source:
                run = import_visits(source, actor)
            output = json.dumps(dict(stages=run.stages, rejected=run.rejected, summary=run.summary), indent=2)
            Path("data/processed/latest-run.json").write_text(output + "\n", encoding="utf-8")
            print(output)
        except OSError as exc:
            parser.error(str(exc))


if __name__ == "__main__":
    main()
