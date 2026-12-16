from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from openrfid.core import Filament, Material, ParseResult, ScanResult, TagType
from openrfid.middleware import RequireMaterial
from openrfid.runtime import service
from openrfid.runtime.config import config_manager
from openrfid.runtime.reader.mifare_ultralight_reader import MifareUltralightReader
from openrfid.runtime.exporters.exporter import ExporterEvent


@pytest.mark.parametrize("event", list(ExporterEvent))
def test_request_during_export_is_kept(monkeypatch, event):
    runtime = make_runtime(monkeypatch, make_reader())
    runtime.config = SimpleNamespace(
        auto_read_mode=False, read_retries=3, read_interval_seconds=0,
        middleware=(RequireMaterial({"PLA"}),),
    )
    runtime.start_reading_tag(0)
    scan = ScanResult(TagType.MifareUltralight, b"1234", b"", b"", b"")
    decoded = None
    if event == ExporterEvent.TAG_NOT_PRESENT:
        scan = None
    elif event != ExporterEvent.TAG_PARSE_ERROR:
        label = "PLA" if event == ExporterEvent.TAG_READ else "PETG"
        decoded = ParseResult(Filament(Material(label)), scan, "openspool", "reader")
    runtime.process_reader_single = lambda reader, last_uid: (scan, decoded, False)

    exporter = Mock()
    exporter.export_data.side_effect = lambda *args, **kwargs: runtime.start_reading_tag(0)
    runtime.exporters = [exporter]
    runtime.tick()

    exporter.export_data.assert_called_once()
    assert exporter.export_data.call_args.kwargs["event"] == event
    exporter.export_data.side_effect = None
    runtime.tick()
    runtime.tick()
    assert exporter.export_data.call_count == 2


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


def make_reader(slot=0, enabled=True, kind=MifareUltralightReader):
    reader = Mock(spec=kind, slot=slot, enabled=enabled)
    reader.session.side_effect = lambda: kind.session(reader)
    reader.name = f"reader{slot}"
    reader.type = service.TYPE_RFID_READER
    reader.scan.return_value = None
    return reader


def make_runtime(monkeypatch, *readers):
    monkeypatch.setattr(config_manager, "LOADED_MODULES", list(readers))
    runtime = service.Runtime()
    runtime.exporters = [Mock()]
    return runtime


def test_requests_follow_enabled_slots(monkeypatch):
    first, disabled, last = make_reader(0), make_reader(1, False), make_reader(3)
    runtime = make_runtime(monkeypatch, last, disabled, first)
    for slot in (1, 2, 0):
        runtime.start_reading_tag(slot)
    runtime.tick()
    first.scan.assert_called_once()
    last.scan.assert_not_called()
    disabled.scan.assert_not_called()
    runtime.start_reading_tag(3)
    runtime.tick()
    last.scan.assert_called_once()


@pytest.mark.parametrize("slots", [(0, 0), (-1,)])
def test_invalid_slots(monkeypatch, slots):
    with pytest.raises(ValueError, match="reader slot"):
        make_runtime(monkeypatch, *map(make_reader, slots))


def scan(uid=b"1234", kind=TagType.MifareUltralight):
    return ScanResult(kind, uid, b"", b"", b"")


@pytest.fixture(params=[TagType.MifareClassic1k, TagType.MifareUltralight])
def card_reader(request, monkeypatch):
    classic = request.param == TagType.MifareClassic1k
    reader = make_reader(kind=service.MifareClassicReader if classic else MifareUltralightReader)
    runtime = make_runtime(monkeypatch, reader)
    runtime.mifare_classic_processors = [Mock()]
    read = reader.read_mifare_classic if classic else reader.read_mifare_ultralight
    return runtime, reader, read, scan(kind=request.param)


@pytest.mark.parametrize("change", ["uid", "type", "lost"])
def test_rescan_must_match(card_reader, change):
    runtime, reader, read, original = card_reader
    other = (TagType.MifareClassic1k if original.tag_type == TagType.MifareUltralight
             else TagType.MifareUltralight)
    second = {"uid": scan(b"5678", original.tag_type), "type": scan(kind=other), "lost": None}
    reader.scan.side_effect = [original, second[change]]
    assert runtime.process_reader_single(reader) == (original, None, True)
    read.assert_not_called()
    assert reader.end_session.call_count == 2


@pytest.mark.parametrize("stage", ["scan", "rescan", "read"])
def test_session_cleanup_on_error(card_reader, stage):
    runtime, reader, read, original = card_reader
    reader.scan.side_effect = {
        "scan": [OSError()], "rescan": [original, OSError()], "read": [original, original],
    }[stage]
    read.side_effect = OSError()
    with pytest.raises(OSError):
        runtime.process_reader_single(reader)
    assert reader.start_session.call_count == reader.end_session.call_count == (1 if stage == "scan" else 2)


def test_auto_read_debounces_removal_and_allows_reinsertion(monkeypatch):
    reader = make_reader()
    runtime = make_runtime(monkeypatch, reader)
    runtime.config.auto_read_mode = True
    tag = scan()
    reader.scan.side_effect = [
        None, tag, tag, None, tag, None, OSError(), None, None, None, tag, tag,
    ]
    processor = Mock()
    processor.parse.return_value = ParseResult(Filament(Material("PLA")), tag, "test", "test")
    runtime.mifare_ultralight_processors = [processor]
    export = runtime.exporters[0].export_data
    for expected in [0, 1, 1, 1, 1, 1, 1, 2, 2, 3]:
        runtime.tick()
        assert export.call_count == expected
    assert [call.kwargs["event"].value for call in export.call_args_list] == [
        "tag_read", "tag_not_present", "tag_read",
    ]
    assert processor.parse.call_count == 2


@pytest.mark.parametrize("fallback", [False, True])
def test_parser_bug_keeps_scan_and_allows_fallback(monkeypatch, caplog, fallback):
    reader = make_reader()
    runtime = make_runtime(monkeypatch, reader)
    reader.scan.return_value = tag = scan()
    broken = Mock()
    broken.parse.side_effect = OverflowError()
    runtime.mifare_ultralight_processors = [
        service.ConfiguredParser({"__name": "broken"}, broken)
    ]
    if fallback:
        good = Mock()
        good.parse.return_value = ParseResult(Filament(Material("PLA")), tag, "test", "test")
        runtime.mifare_ultralight_processors.append(good)
    runtime.start_reading_tag(0)
    runtime.tick()
    call = runtime.exporters[0].export_data.call_args
    assert call.args[0] == tag
    assert call.kwargs["event"].value == ("tag_read" if fallback else "tag_parse_error")
    assert "OverflowError" in caplog.text


def test_request_during_read_gets_fresh_retry_budget(monkeypatch):
    reader = make_reader()
    runtime = make_runtime(monkeypatch, reader)
    runtime.config.read_retries = 3

    def request_again():
        runtime.start_reading_tag(0)
        runtime.start_reading_tag(0)
        return None

    reader.scan.side_effect = request_again
    runtime.start_reading_tag(0)
    runtime.tick()
    reader.scan.side_effect = None
    runtime.tick()
    runtime.tick()
    runtime.exporters[0].export_data.assert_not_called()
    runtime.tick()
    runtime.tick()
    runtime.exporters[0].export_data.assert_called_once()
    assert reader.scan.call_count == 4


def test_request_during_successful_read_survives(monkeypatch):
    reader = make_reader()
    runtime = make_runtime(monkeypatch, reader)
    reader.scan.return_value = tag = scan()
    processor = Mock()
    processor.parse.return_value = ParseResult(Filament(Material("PLA")), tag, "test", "test")
    runtime.mifare_ultralight_processors = [processor]
    reader.read_mifare_ultralight.side_effect = lambda _: (runtime.start_reading_tag(0) or b"data")
    runtime.start_reading_tag(0)
    runtime.tick()
    reader.read_mifare_ultralight.side_effect = None
    runtime.tick()
    runtime.tick()
    assert runtime.exporters[0].export_data.call_count == 2
