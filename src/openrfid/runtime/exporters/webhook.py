import json

import jinja2
import requests

from openrfid.core import ProcessedResult, ScanResult
from openrfid.middleware import Rejection
from openrfid.runtime.exporters.exporter import Exporter, ExporterEvent
from openrfid.runtime.reader.rfid_reader import RfidReader


class WebhookExporter(Exporter):
    def __init__(self, config: dict):
        super().__init__(config)
        self.env = jinja2.Environment(undefined=jinja2.ChainableUndefined)
        self.url = config.get("url", None)
        url_template = config.get("url_template", None)
        self.url_template = self.env.from_string(url_template) if url_template else None
        self.method = str(config.get("method", "POST")).upper()
        headers = config.get("headers", {})
        if isinstance(headers, str):
            headers = json.loads(headers)
        if not isinstance(headers, dict) or not all(
            isinstance(value, str) for value in headers.values()
        ):
            raise ValueError("Webhook headers must be a JSON object with string values")
        self.headers = headers
        self.body_json = config.get("body_json", None)
        body_json_template = config.get("body_json_template", None)
        self.body_json_template = (
            self.env.from_string(body_json_template) if body_json_template else None
        )
        self.timeout = float(config.get("timeout", 5.0))

        if not self.url and not self.url_template:
            raise ValueError(
                "WebhookExporter requires either a 'url' or 'url_template' in the configuration"
            )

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
            template_context = context
            if self.url_template or self.body_json_template:
                # The default webhook sends only the processed data.
                template_context = {
                    **context,
                    "raw": accepted.raw.to_dict() if accepted else None,
                }
            if self.url_template:
                url = str(self.url_template.render(template_context))
            elif self.url:
                url = self.url
            else:
                raise ValueError("No URL or URL template provided for webhook export")

            if self.body_json is not None:
                json_data = self.body_json
            elif self.body_json_template:
                body_str = self.body_json_template.render(template_context)
                json_data = json.loads(body_str)
            else:
                json_data = context

            response = requests.request(
                method=self.method,
                url=url,
                json=json_data,
                headers=self.headers,
                timeout=self.timeout,
            )

            response.raise_for_status()
        except Exception as e:
            self.logger.exception(f"Failed to export data via webhook: {e}")
