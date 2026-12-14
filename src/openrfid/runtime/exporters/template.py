import json
from abc import abstractmethod

import jinja2

from openrfid.core import ProcessedResult, ScanResult
from openrfid.middleware import Rejection
from openrfid.runtime.exporters.exporter import Exporter, ExporterEvent
from openrfid.runtime.reader.rfid_reader import RfidReader


class TemplateExporter(Exporter):
    def __init__(self, config: dict):
        super().__init__(config)
        self.env = jinja2.Environment(undefined=jinja2.ChainableUndefined)

        self.timeout = float(config.get("timeout", 5.0))

    def template(self, key: str) -> jinja2.Template | None:
        source = self.config.get(key)
        return self.env.from_string(source) if source else None

    @staticmethod
    def render_json(template: jinja2.Template, context: dict):
        return json.loads(template.render(context))

    def export_data(
        self,
        scan: ScanResult | None,
        result: ProcessedResult | Rejection | None,
        reader: RfidReader,
        *,
        event: ExporterEvent,
    ):
        accepted = result if isinstance(result, ProcessedResult) else None
        context = {
            "raw": accepted.raw.to_dict() if accepted else None,
            "scan": scan.to_dict() if scan else None,
            "filament": accepted.filament.to_dict() if accepted else None,
            "parse": {
                "format": accepted.format_name,
                "source_processor": accepted.source_processor,
            }
            if accepted
            else None,
            "event": event.value,
            "reader": {"name": reader.name, "slot": reader.slot},
        }

        if isinstance(result, Rejection):
            context["rejection"] = {"code": result.code, "message": result.message}

        try:
            self.send(context)
        except Exception:
            self.logger.exception("Failed to export %s", event.value)

    @abstractmethod
    def send(self, context: dict) -> None:
        """Render and deliver one event. The context is private to this call."""
        raise NotImplementedError
