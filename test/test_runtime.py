from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from openrfid.core import Filament, Material, ParseResult, ScanResult, TagType
from openrfid.middleware import RequireMaterial
from openrfid.runtime import service
from openrfid.runtime.exporters.exporter import ExporterEvent


@pytest.mark.parametrize("event", list(ExporterEvent))
def test_request_during_export_is_kept(monkeypatch, event):
    runtime = service.Runtime.__new__(service.Runtime)
    runtime.config = SimpleNamespace(
        auto_read_mode=False, read_retries=3, read_interval_seconds=0,
        middleware=(RequireMaterial({"PLA"}),),
    )
    runtime.rfid_readers = [SimpleNamespace(name="slot0")]
    runtime.read_retries_left = [1]
    scan = ScanResult(TagType.MifareUltralight, b"1234", b"", b"", b"")
    decoded = None
    if event == ExporterEvent.TAG_NOT_PRESENT:
        scan = None
    elif event != ExporterEvent.TAG_PARSE_ERROR:
        label = "PLA" if event == ExporterEvent.TAG_READ else "PETG"
        decoded = ParseResult(Filament(Material(label)), scan, "openspool", "reader")
    runtime.process_reader_single = lambda reader: (scan, decoded, False)

    exporter = Mock()
    exporter.export_data.side_effect = lambda *args, **kwargs: runtime.start_reading_tag(0)
    runtime.exporters = [exporter]
    monkeypatch.setattr(service, "time", SimpleNamespace(sleep=Mock(side_effect=StopIteration)))
    with pytest.raises(StopIteration):
        runtime.loop()

    exporter.export_data.assert_called_once()
    assert exporter.export_data.call_args.kwargs["event"] == event
    assert runtime.read_retries_left == [3]


@pytest.mark.parametrize("suffix", ["ini", "cfg", "json"])
def test_webhook_settings_from_file(tmp_path, monkeypatch, suffix):
    from openrfid.runtime import cli
    from openrfid.runtime.config import config_manager

    path = tmp_path / f"webhook.{suffix}"
    if suffix == "json":
        path.write_text('''{"webhook_exporter report": {
            "event": "tag_read", "url": "https://example.test",
            "headers": {"X-Source": "RFID"}, "body_json": "plain string"
        }}''')
    else:
        path.write_text("""[webhook_exporter report]
event = tag_read
url = https://example.test
headers = {"X-Source": "RFID"}
body_json = {"enabled": true}
""")
    monkeypatch.setattr(config_manager, "LOADED_MODULES", [])
    monkeypatch.setattr("sys.argv", ["openrfid", str(path)])
    runtimes = []
    monkeypatch.setattr(service.Runtime, "loop", lambda runtime: runtimes.append(runtime))
    cli.main()
    exporter, = runtimes[0].exporters
    assert exporter.headers == {"X-Source": "RFID"}
    assert exporter.body_json == ("plain string" if suffix == "json" else {"enabled": True})


@pytest.mark.parametrize("headers", ["{", "[]", '{"X-Source": 1}'])
def test_invalid_webhook_headers_fail_at_configuration(headers):
    from openrfid.runtime.exporters.webhook import WebhookExporter

    with pytest.raises(ValueError):
        WebhookExporter({"__name": "report", "event": "tag_read", "url": "https://example.test", "headers": headers})
