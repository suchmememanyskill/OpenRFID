"""Exercise the Moonraker subscription handshake over a real Unix socket."""
import contextlib
import json
from pathlib import Path
import queue
import socket
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from controllers import moonraker_controller
from controllers.moonraker_on_property_change import MoonrakerOnPropertyChangeController

TERMINATOR = b"\x03"
WAIT_SECONDS = 2
IDLE = [0, 0, 0, 0]


class FakeMoonraker:
    """The server side of the socket, driven step by step by each test."""

    def __init__(self, path):
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(path)
        self.listener.listen(1)
        self.listener.settimeout(WAIT_SECONDS)
        self.connection = None
        self.buffer = b""

    def accept(self):
        if self.connection is not None:
            self.connection.close()
        self.connection, _ = self.listener.accept()
        self.connection.settimeout(WAIT_SECONDS)
        self.buffer = b""

    def receive(self):
        while TERMINATOR not in self.buffer:
            data = self.connection.recv(4096)
            assert data, "Connection closed while waiting for a request"
            self.buffer += data
        message, self.buffer = self.buffer.split(TERMINATOR, 1)
        return json.loads(message)

    def expect(self, method):
        request = self.receive()
        assert request["method"] == method
        return request

    def expect_silence(self, seconds):
        assert self.buffer == b""
        self.connection.settimeout(seconds)
        with pytest.raises(TimeoutError):
            self.connection.recv(4096)
        self.connection.settimeout(WAIT_SECONDS)

    def send(self, message):
        self.connection.sendall(json.dumps(message).encode() + TERMINATOR)

    def notify(self, method, *params):
        self.send({"jsonrpc": "2.0", "method": method, "params": list(params)})

    def fail(self, request):
        self.send({"id": request["id"], "error": {"code": 503, "message": "Klippy Host not connected"}})

    def reply_info(self, request, state):
        self.send({"id": request["id"], "result": {"klippy_state": state}})

    def reply_subscribed(self, request, value):
        assert request["params"] == {"objects": {"filament_detect": ["state"]}}
        self.send({"id": request["id"], "result": {"status": {"filament_detect": {"state": value}}}})

    def subscribe(self, value=IDLE):
        self.reply_info(self.expect("server.info"), "ready")
        self.reply_subscribed(self.expect("printer.objects.subscribe"), value)

    def close(self):
        if self.connection is not None:
            self.connection.close()
        self.listener.close()


@pytest.fixture
def harness(monkeypatch):
    stopping = threading.Event()

    def sleep(_seconds):
        if stopping.wait(0.01):
            raise SystemExit # Not an Exception, so this ends the otherwise endless controller loop

    monkeypatch.setattr(moonraker_controller, "time", SimpleNamespace(sleep=sleep))
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "RETRY_INTERVAL_SECONDS", 0.05)

    with tempfile.TemporaryDirectory() as directory:
        path = directory + "/moonraker.sock"
        server = FakeMoonraker(path)
        controller = MoonrakerOnPropertyChangeController({
            "__name": "moonraker_on_property_change",
            "moonraker_socket_path": path,
            "track_object": "filament_detect",
            "track_field": "state",
            "get_index_from_field": "array",
            "act_on_value": "1",
        })
        reads = queue.Queue()
        controller.runtime = SimpleNamespace(start_reading_tag=reads.put)

        def run():
            with contextlib.suppress(SystemExit):
                controller.loop()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        try:
            server.accept()
            yield SimpleNamespace(server=server, controller=controller, reads=reads)
        finally:
            stopping.set()
            server.close()
            thread.join(WAIT_SECONDS)
            assert not thread.is_alive()


def assert_detects_tag_on(harness, slot):
    value = list(IDLE)
    value[slot] = 1
    harness.server.notify("notify_status_update", {"filament_detect": {"state": value}}, 1.0)
    assert harness.reads.get(timeout=WAIT_SECONDS) == slot


def test_recovers_when_ready_notification_was_missed(harness):
    # Snapmaker Moonraker 2.2.0 sends notify_klippy_ready about a second before server.info stops reporting
    # "startup". A client connecting in between never gets the notification.
    harness.server.reply_info(harness.server.expect("server.info"), "startup")
    harness.server.reply_info(harness.server.expect("server.info"), "startup")
    harness.server.subscribe()
    assert_detects_tag_on(harness, 2)


def test_ready_notification_subscribes_without_waiting_for_retry(harness, monkeypatch):
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "RETRY_INTERVAL_SECONDS", 60)
    harness.server.reply_info(harness.server.expect("server.info"), "startup")
    harness.server.notify("notify_klippy_ready")
    harness.server.reply_subscribed(harness.server.expect("printer.objects.subscribe"), IDLE)
    assert_detects_tag_on(harness, 0)


def test_late_server_info_response_does_not_cancel_subscribe(harness):
    info = harness.server.expect("server.info")
    harness.server.notify("notify_klippy_ready")
    subscribe = harness.server.expect("printer.objects.subscribe")
    harness.server.reply_info(info, "startup")
    harness.server.expect_silence(0.2)
    harness.server.reply_subscribed(subscribe, IDLE)
    assert_detects_tag_on(harness, 1)


def test_ready_notification_does_not_duplicate_subscribe_in_flight(harness):
    harness.server.reply_info(harness.server.expect("server.info"), "ready")
    subscribe = harness.server.expect("printer.objects.subscribe")
    harness.server.notify("notify_klippy_ready")
    harness.server.expect_silence(0.2)
    harness.server.reply_subscribed(subscribe, [0, 0, 0, 1])
    assert harness.reads.get(timeout=WAIT_SECONDS) == 3
    harness.server.expect_silence(0.2)
    assert harness.reads.empty()


@pytest.mark.parametrize("failure", ["error", "missing_field"])
def test_retries_when_subscribe_is_not_confirmed(harness, failure):
    harness.server.reply_info(harness.server.expect("server.info"), "ready")
    request = harness.server.expect("printer.objects.subscribe")
    if failure == "error":
        harness.server.fail(request)
    else:
        harness.server.send({"id": request["id"], "result": {"status": {}}})
    harness.server.subscribe()
    assert_detects_tag_on(harness, 1)


def test_retries_when_renewed_subscription_fails(harness):
    harness.server.subscribe()
    harness.server.notify("notify_klippy_ready")
    harness.server.fail(harness.server.expect("printer.objects.subscribe"))
    harness.server.subscribe()
    assert_detects_tag_on(harness, 2)


@pytest.mark.parametrize("unanswered", ["server.info", "printer.objects.subscribe"])
def test_reconnects_when_request_times_out(harness, monkeypatch, unanswered):
    # Applies to requests sent from here on, so start with a fresh connection
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "REQUEST_TIMEOUT_SECONDS", 0.2)
    harness.server.accept()
    info = harness.server.expect("server.info")
    if unanswered == "printer.objects.subscribe":
        harness.server.reply_info(info, "ready")
        harness.server.expect(unanswered)

    # Unrelated traffic must not postpone the timeout
    stop = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < stop:
        try:
            harness.server.notify("notify_proc_stat_update", {})
        except OSError:
            break
        time.sleep(0.02)
    else:
        pytest.fail("The controller did not drop the connection")

    harness.server.accept()
    harness.server.subscribe()
    assert_detects_tag_on(harness, 0)


def test_quiet_connection_is_kept_once_subscribed(harness, monkeypatch):
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "REQUEST_TIMEOUT_SECONDS", 0.1)
    harness.server.subscribe()
    harness.server.expect_silence(0.5)
    assert_detects_tag_on(harness, 2)


@pytest.mark.parametrize("notification", ["notify_klippy_disconnected", "notify_klippy_shutdown"])
def test_resubscribes_after_klippy_goes_away(harness, notification):
    harness.server.subscribe()
    harness.server.notify(notification)
    harness.server.reply_info(harness.server.expect("server.info"), "disconnected")
    harness.server.subscribe()
    assert_detects_tag_on(harness, 3)


def wait_for_logs(caplog, text, count=1):
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        records = [record for record in caplog.records if text in record.getMessage()]
        if len(records) >= count:
            return records
        time.sleep(0.01)
    pytest.fail(f"Expected {count}x {text!r} in:\n{caplog.text}")


@pytest.fixture
def quick_alerts(monkeypatch, caplog):
    caplog.set_level("INFO")
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "ALERT_AFTER_SECONDS", 0.3)
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "ALERT_REPEAT_SECONDS", 0.2)


def test_reports_error_until_subscribed(quick_alerts, harness, caplog, monkeypatch):
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "RETRY_INTERVAL_AFTER_ALERT_SECONDS", 0.5)
    started = time.monotonic()
    while not any(record.levelname == "ERROR" for record in caplog.records):
        harness.server.reply_info(harness.server.expect("server.info"), "startup")
        assert time.monotonic() - started < WAIT_SECONDS
    assert time.monotonic() - started >= 0.25

    # Only the slower retries remain, while the error keeps being repeated
    harness.server.reply_info(harness.server.expect("server.info"), "startup")
    harness.server.expect_silence(0.3)
    alerts = wait_for_logs(caplog, "Tag detection is NOT working", 2)
    assert all(record.levelname == "ERROR" for record in alerts)
    assert "Klippy state is startup" in alerts[0].getMessage()
    assert len(wait_for_logs(caplog, "Not subscribed yet")) == 1

    # The ready notification still takes effect immediately
    monkeypatch.setattr(MoonrakerOnPropertyChangeController, "RETRY_INTERVAL_AFTER_ALERT_SECONDS", 60)
    harness.server.notify("notify_klippy_ready")
    while (request := harness.server.receive())["method"] != "printer.objects.subscribe":
        pass
    harness.server.reply_subscribed(request, IDLE)
    wait_for_logs(caplog, "Tag detection is working again")
    assert_detects_tag_on(harness, 1)

    caplog.clear()
    harness.server.expect_silence(0.5)
    assert not caplog.records


def test_reconnecting_does_not_restart_the_error_clock(quick_alerts, harness, caplog):
    for _ in range(5): # Each connection is much shorter than ALERT_AFTER_SECONDS
        harness.server.expect("server.info")
        time.sleep(0.1)
        harness.server.accept()
    wait_for_logs(caplog, "Tag detection is NOT working")


def test_reports_error_when_moonraker_stays_unreachable(quick_alerts, harness, caplog):
    harness.server.subscribe()
    harness.server.close()
    alerts = wait_for_logs(caplog, "Tag detection is NOT working", 2)
    assert "not reachable" in alerts[0].getMessage()


def test_short_interruption_is_not_reported_as_error(harness, caplog):
    caplog.set_level("INFO")
    harness.server.subscribe()
    harness.server.notify("notify_klippy_disconnected")
    harness.server.subscribe()
    assert_detects_tag_on(harness, 0)
    assert "Tag detection is" not in caplog.text


def test_partial_message_is_discarded_on_reconnect(harness):
    harness.server.expect("server.info")
    harness.server.connection.sendall(b'{"jsonrpc": "2.0", "method": "notify_sta')
    harness.server.accept()
    harness.server.subscribe()
    assert_detects_tag_on(harness, 0)
