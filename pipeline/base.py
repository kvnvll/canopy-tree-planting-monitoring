from abc import ABC, abstractmethod
from time import perf_counter


class PipelineStage(ABC):
    def __init__(self, context):
        self._context = context
        self.__name = type(self).__name__

    @abstractmethod
    def run(self, records):
        """Return records for the next stage."""

    def execute(self, records):
        started = perf_counter()
        rejected_before = len(self._context.rejected)
        result = self.run(records)
        errors = len(self._context.rejected) - rejected_before
        status = "done"
        if errors:
            status = "done with rejections" if result else "failed"
        self._context.stages.append(dict(stage=self.__name, status=status,
                                         records_in=len(records), records_out=len(result),
                                         errors=errors, milliseconds=round((perf_counter()-started)*1000, 3)))
        return result
