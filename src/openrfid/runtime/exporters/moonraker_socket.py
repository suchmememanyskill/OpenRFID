import asyncio
import itertools
import json

from openrfid.runtime.moonraker import MESSAGE_TERMINATOR, encode_message

from .template import TemplateExporter


class MoonrakerSocketExporter(TemplateExporter):
    """Call a Moonraker JSON-RPC method over a local Unix socket."""

    def __init__(self, config: dict):
        super().__init__(config)
        self.socket_path = str(config["moonraker_socket_path"])
        self.rpc_method = str(config["rpc_method"])
        self.params_json = config.get("params_json")
        if isinstance(self.params_json, str):
            self.params_json = json.loads(self.params_json)
        self._validate_params(self.params_json)
        self.params_json_template = self.template("params_json_template")
        self._ids = itertools.count(1)

    @staticmethod
    def _validate_params(params):
        if params is not None and not isinstance(params, (dict, list)):
            raise ValueError("JSON-RPC parameters must be an object or array")

    def send(self, context: dict) -> None:
        params = self.params_json
        if params is None and self.params_json_template:
            params = self.render_json(self.params_json_template, context)
            self._validate_params(params)
        asyncio.run(self._call(params))

    async def _call(self, params):
        request = {"jsonrpc": "2.0", "method": self.rpc_method, "id": next(self._ids)}
        if params is not None:
            request["params"] = params

        # Interleaved notifications must not restart the response timeout.
        async with asyncio.timeout(self.timeout):
            reader, writer = await asyncio.open_unix_connection(self.socket_path)
            try:
                writer.write(encode_message(request))
                await writer.drain()
                while True:
                    data = await reader.readuntil(MESSAGE_TERMINATOR)
                    message = json.loads(data[:-1])
                    if message.get("id") != request["id"]:
                        continue
                    if "error" in message:
                        raise RuntimeError(
                            f"Moonraker {self.rpc_method}: {message['error']}"
                        )
                    return message.get("result")
            finally:
                writer.close()
                await writer.wait_closed()
