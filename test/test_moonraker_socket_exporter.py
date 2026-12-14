import json
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from openrfid.core import Filament, Material, ParseResult, ScanResult, TagType
from openrfid.middleware import Rejection, normalize_material, process_result
from openrfid.runtime.cli import create_configurable_entity
from openrfid.runtime.exporters.exporter import ExporterEvent

READER = SimpleNamespace(name="r", slot=2)


def make_exporter(path, **settings):
    return create_configurable_entity(
        "moonraker_socket_exporter report",
        {
            "events": "tag_read, tag_rejected, tag_not_present",
            "moonraker_socket_path": path,
            "rpc_method": "printer.filament_detect.set",
            **settings,
        },
    )


def reply_once(server, reply):
    conn, _ = server.accept()
    with conn:
        conn.settimeout(2)
        data = bytearray()
        while not data.endswith(b"\x03"):
            chunk = conn.recv(4096)
            assert chunk
            data.extend(chunk)
        request = json.loads(data[:-1])
        conn.sendall(b'{"method":"notify_status_update"}\x03{"id":999,"result":0}\x03')
        response = {"jsonrpc": "2.0", "id": request["id"], **reply}
        conn.sendall(json.dumps(response).encode() + b"\x03")
        return request


@pytest.mark.parametrize("error", [False, True])
def test_socket_request_and_matching_response(error, caplog):
    reply = (
        {"error": {"code": -32601, "message": "Method not found"}}
        if error
        else {"result": "ok"}
    )
    scan = ScanResult(TagType.MifareUltralight, b"1234", b"", b"", b"")
    parsed = ParseResult(Filament(Material("PLA+")), scan, "filaman", "inventory")
    result = process_result(parsed, [normalize_material])
    with (
        tempfile.TemporaryDirectory() as directory,
        socket.socket(socket.AF_UNIX) as server,
    ):
        path = directory + "/moonraker.sock"
        server.bind(path)
        server.listen(1)
        server.settimeout(2)
        exporter = make_exporter(
            path,
            params_json_template="""{
            "channel": {{ reader.slot }}, "type": {{ filament.material.type | tojson }},
            "original": {{ raw.material.type | tojson }}, "format": {{ parse.format | tojson }},
            "bed": {{ filament.printing.bed.target_c | default(0) }}
        }""",
        )
        with ThreadPoolExecutor(max_workers=1) as pool:
            received = pool.submit(reply_once, server, reply)
            exporter.export_data(scan, result, READER, event=ExporterEvent.TAG_READ)
            request = received.result()
    assert request == {
        "id": 1,
        "jsonrpc": "2.0",
        "method": "printer.filament_detect.set",
        "params": {
            "channel": 2,
            "type": "PLA",
            "original": "PLA+",
            "format": "filaman",
            "bed": 0,
        },
    }
    assert ("Method not found" in caplog.text) == error
    if not error:
        assert not caplog.records


def test_rejection_template():
    exporter = make_exporter(
        "unused",
        params_json_template="[{{ event | tojson }}, {{ rejection.code | tojson }}]",
    )
    exporter._call = AsyncMock()
    exporter.export_data(
        None,
        Rejection("unsupported", "Unknown"),
        READER,
        event=ExporterEvent.TAG_REJECTED,
    )
    exporter._call.assert_awaited_once_with(["tag_rejected", "unsupported"])


@pytest.mark.parametrize(
    "params, expected",
    [(None, None), ("{}", {}), ([], []), ('{"value":0}', {"value": 0})],
)
def test_static_params(params, expected):
    exporter = make_exporter("unused", params_json=params)
    exporter._call = AsyncMock()
    exporter.export_data(None, None, READER, event=ExporterEvent.TAG_NOT_PRESENT)
    exporter._call.assert_awaited_once_with(expected)


def test_socket_timeout_is_logged(caplog):
    with (
        tempfile.TemporaryDirectory() as directory,
        socket.socket(socket.AF_UNIX) as server,
    ):
        path = directory + "/moonraker.sock"
        server.bind(path)
        server.listen(1)
        exporter = make_exporter(path, timeout=0.05)
        exporter.export_data(None, None, READER, event=ExporterEvent.TAG_NOT_PRESENT)
    assert "TimeoutError" in caplog.text
