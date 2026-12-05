import asyncio
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from exporters.moonraker_socket import MoonrakerSocketExporter


def run_fake_moonraker(path, replies, received):
    ready = threading.Event()

    async def handle(reader, writer):
        request = json.loads((await reader.readuntil(b"\x03"))[:-1])
        received.append(request)
        # A notification precedes the response and must be skipped
        for message in ({"jsonrpc": "2.0", "method": "notify_proc_stat_update", "params": []},
                        {"jsonrpc": "2.0", "id": request["id"], **replies}):
            writer.write(json.dumps(message).encode() + b"\x03")
        await writer.drain()
        writer.close()

    async def serve():
        server = await asyncio.start_unix_server(handle, path)
        ready.set()
        async with server:
            await asyncio.sleep(2)

    thread = threading.Thread(target=lambda: asyncio.run(serve()), daemon=True)
    thread.start()
    assert ready.wait(2)


def make_exporter(path):
    return MoonrakerSocketExporter({
        "__name": "test", "event": "tag_read", "moonraker_socket_path": path,
        "rpc_method": "printer.filament_detect.set",
        "params_json_template": '{"channel":{{ reader.slot }},"info":{}}',
    })


def test_calls_rpc_method_over_unix_socket():
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "moonraker.sock")
        received = []
        run_fake_moonraker(path, {"result": "ok"}, received)
        make_exporter(path).export_data(None, None, SimpleNamespace(name="r", slot=2))
        assert received[0]["method"] == "printer.filament_detect.set"
        assert received[0]["params"] == {"channel": 2, "info": {}}


def test_rpc_error_is_reported_not_raised(caplog):
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, "moonraker.sock")
        run_fake_moonraker(path, {"error": {"code": -32601, "message": "Method not found"}}, [])
        make_exporter(path).export_data(None, None, SimpleNamespace(name="r", slot=0))
        assert "Method not found" in caplog.text
