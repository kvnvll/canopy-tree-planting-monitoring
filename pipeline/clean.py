from pipeline.base import PipelineStage


class Clean(PipelineStage):
    def run(self, records):
        seen, clean = set(), []
        for line, batch, values in records:
            key = (batch.id, values["visited_on"])
            if key in seen:
                self._context.reject(line, "Duplicate batch and visit date in this file.")
                continue
            seen.add(key)
            values["notes"] = " ".join(values["notes"].split())
            clean.append((line, batch, values))
        return clean
