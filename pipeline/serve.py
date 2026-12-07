from pipeline.base import PipelineStage
from services.reports import generate


class Serve(PipelineStage):
    def run(self, records):
        self._context.summary = generate(self._context.actor, {})["summary"]
        return records
