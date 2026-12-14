import json

import requests

from .template import TemplateExporter


class WebhookExporter(TemplateExporter):
    def __init__(self, config: dict):
        super().__init__(config)
        self.url = config.get("url")
        self.url_template = self.template("url_template")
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
        self.body_json_template = self.template("body_json_template")

        if not self.url and not self.url_template:
            raise ValueError(
                "WebhookExporter requires either a 'url' or 'url_template' in the configuration"
            )

    def send(self, context: dict) -> None:
        url = self.url_template.render(context) if self.url_template else self.url
        if self.body_json is not None:
            json_data = self.body_json
        elif self.body_json_template:
            json_data = self.render_json(self.body_json_template, context)
        else:
            # Raw data is available only to templates.
            json_data = {key: value for key, value in context.items() if key != "raw"}

        response = requests.request(
            method=self.method,
            url=url,
            json=json_data,
            headers=self.headers,
            timeout=self.timeout,
        )
        response.raise_for_status()
