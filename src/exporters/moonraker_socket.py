import asyncio
import itertools
import json
import jinja2
from exporters.exporter import Exporter
from filament.generic import GenericFilament
from reader.scan_result import ScanResult
from reader.rfid_reader import RfidReader

# Moonraker's unix socket protocol is JSON-RPC 2.0 with every message terminated by ETX
MESSAGE_TERMINATOR = b"\x03"

class MoonrakerSocketExporter(Exporter):
    """Exports data by calling a JSON-RPC method over the Moonraker unix socket."""
    def __init__(self, config : dict):
        super().__init__(config)
        self.env = jinja2.Environment()
        self.socket_path = str(config["moonraker_socket_path"])
        self.rpc_method = str(config["rpc_method"])
        self.params_json = config.get("params_json", None)
        params_json_template = config.get("params_json_template", None)
        self.params_json_template = self.env.from_string(params_json_template) if params_json_template else None
        self.timeout = float(config.get("timeout", 5.0))
        self._ids = itertools.count(1)

    def export_data(self, scan: ScanResult|None, filament: GenericFilament|None, reader : RfidReader):
        context = {
            "scan": scan.to_dict() if scan else None,
            "filament": filament.to_dict() if filament else None,
            "reader": {
                "name": reader.name,
                "slot": reader.slot
            }
        }

        try:
            if self.params_json:
                params = self.params_json
            elif self.params_json_template:
                params = json.loads(self.params_json_template.render(context))
            else:
                params = None

            asyncio.run(asyncio.wait_for(self._call(params), self.timeout))
        except Exception as e:
            self.logger.exception(f"Failed to export data via moonraker socket: {e}")

    async def _call(self, params):
        request = {"jsonrpc": "2.0", "method": self.rpc_method, "id": next(self._ids)}
        if params is not None:
            request["params"] = params

        reader, writer = await asyncio.open_unix_connection(self.socket_path)
        try:
            writer.write(json.dumps(request).encode("utf-8") + MESSAGE_TERMINATOR)
            await writer.drain()

            # Moonraker may interleave notifications, so wait for the matching response
            while True:
                data = await reader.readuntil(MESSAGE_TERMINATOR)
                message = json.loads(data[:-1].decode("utf-8"))
                if message.get("id") != request["id"]:
                    continue
                if "error" in message:
                    raise RuntimeError(f"Moonraker returned an error for '{self.rpc_method}': {message['error']}")
                return message.get("result")
        finally:
            writer.close()
            await writer.wait_closed()
