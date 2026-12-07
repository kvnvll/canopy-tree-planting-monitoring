from models import Visit
from pipeline.base import PipelineStage
from services.reports import percentage


class Process(PipelineStage):
    def run(self, records):
        return [(line, Visit(**values, reporter_id=self._context.actor.id),
                 percentage(values["alive"], batch.planted)) for line, batch, values in records]
