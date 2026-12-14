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
