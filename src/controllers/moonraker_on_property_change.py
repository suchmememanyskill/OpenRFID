from controllers.controller import Controller
import itertools
import socket
import json
import time
import os

from controllers.moonraker_controller import MoonrakerController
from runtime import Runtime

METHOD_SERVER_INFO = "server.info"
METHOD_SUBSCRIBE = "printer.objects.subscribe"

class MoonrakerOnPropertyChangeController(MoonrakerController):
    RETRY_INTERVAL_SECONDS = 2.0
    REQUEST_TIMEOUT_SECONDS = 10.0

    # Never give up, as nothing would restart us. Instead report an error after a while, repeat it, and retry slower.
    ALERT_AFTER_SECONDS = 60.0
    ALERT_REPEAT_SECONDS = 600.0
    RETRY_INTERVAL_AFTER_ALERT_SECONDS = 10.0

    def __init__(self, config: dict):
        super().__init__(config)
        self.runtime : Runtime
        self.track_object = str(config["track_object"])
        self.track_field = str(config["track_field"])
        self.get_index_from_field = str(config["get_index_from_field"])
        self.act_on_value = config.get("act_on_value", None)
        self.current_value = None

        # notify_klippy_ready can be missed: Moonraker may send it just before we connect, while server.info still
        # reports "startup". So keep querying until a subscription is confirmed, with one request in flight at a time.
        self.request_ids = itertools.count(1)
        self.subscribed = False
        self.pending_method : str|None = None
        self.pending_id : int|None = None
        self.pending_deadline = 0.0
        self.next_query_at = 0.0
        self.last_retry_reason : str|None = None

        self.unsubscribed_since : float|None = None # Keeps running across reconnects
        self.next_alert_at = 0.0
        self.alerted = False
        self.mark_unsubscribed()

        # Array: Compare the arrays from old and new, all different indexes are taken as slots

        if self.get_index_from_field not in ["array"]:
            raise ValueError(f"Invalid field type: {self.get_index_from_field}")

    def on_connect(self):
        self.current_value = None
        self.reset_subscription()

    def on_disconnect(self):
        self.mark_unsubscribed()
        self.last_retry_reason = "Moonraker is not reachable or not responding"
        self.alert_if_due()

    def mark_unsubscribed(self):
        self.subscribed = False
        if self.unsubscribed_since is None:
            self.unsubscribed_since = time.monotonic()
            self.next_alert_at = self.unsubscribed_since + self.ALERT_AFTER_SECONDS

    def mark_subscribed(self):
        if self.alerted:
            self.logger.warning(f"Tag detection is working again after {time.monotonic() - self.unsubscribed_since:.0f} seconds")

        self.subscribed = True
        self.unsubscribed_since = None
        self.alerted = False
        self.last_retry_reason = None

    def alert_if_due(self):
        now = time.monotonic()
        if self.unsubscribed_since is None or now < self.next_alert_at:
            return

        self.logger.error(f"Tag detection is NOT working: not subscribed to Moonraker for {now - self.unsubscribed_since:.0f} seconds, still retrying ({self.last_retry_reason})")
        self.alerted = True
        self.next_alert_at = now + self.ALERT_REPEAT_SECONDS

    def reset_subscription(self):
        """Start over: query the server state on the next process_timers() call."""
        self.mark_unsubscribed()
        self.pending_method = None
        self.pending_id = None
        self.next_query_at = time.monotonic()

    def retry_later(self, reason: str):
        self.pending_method = None
        self.pending_id = None
        self.next_query_at = time.monotonic() + (self.RETRY_INTERVAL_AFTER_ALERT_SECONDS if self.alerted else self.RETRY_INTERVAL_SECONDS)

        if reason != self.last_retry_reason: # Only log changes, this can repeat for as long as Klippy is down
            self.logger.info(f"Not subscribed yet, will keep retrying: {reason}")
            self.last_retry_reason = reason

    def process_timers(self) -> float|None:
        if self.subscribed:
            return None

        self.alert_if_due()

        if self.pending_method is None and time.monotonic() >= self.next_query_at:
            self.send_server_query()

        now = time.monotonic()
        if self.pending_method is None:
            wake_at = self.next_query_at
        elif now < self.pending_deadline:
            wake_at = self.pending_deadline
        else:
            raise TimeoutError(f"No response to {self.pending_method} within {self.REQUEST_TIMEOUT_SECONDS} seconds")

        return max(0.0, min(wake_at, self.next_alert_at) - now)

    def on_message(self, message: dict):
        #self.logger.debug(f"Received message: {message}")
        if message is None:
            return
        
        if "id" in message:
            if self.pending_id is None or message["id"] != self.pending_id:
                return # Not ours, or a late response to a request that has been superseded

            if self.pending_method == METHOD_SERVER_INFO:
                self.handle_server_info(message)
            else:
                self.handle_subscribe_response(message)
        elif "method" in message:
            if message["method"] == "notify_klippy_disconnected" or message["method"] == "notify_klippy_shutdown":
                self.logger.warning("Klippy disconnected, resetting state")
                self.current_value = None
                self.reset_subscription()
            elif message["method"] == "notify_klippy_ready":
                if self.pending_method != METHOD_SUBSCRIBE:
                    self.logger.debug("Klippy is ready, sending subscribe command...")
                    self.send_subscribe_command()
            elif message["method"] == "notify_status_update":
                params = message.get("params", {})
                objects = params[0] if len(params) > 0 else {}
                tracked_object = objects.get(self.track_object, {})
                tracked_field = tracked_object.get(self.track_field, None)
                self.logger.debug(f"Received status update: {tracked_field}")
                self.handle_diff(tracked_field)

    def handle_server_info(self, message: dict):
        if "error" in message:
            self.retry_later(f"{METHOD_SERVER_INFO} failed: {message['error']}")
            return

        klippy_state = message.get("result", {}).get("klippy_state", None)
        if klippy_state != "ready":
            self.retry_later(f"Klippy state is {klippy_state}")
            return

        self.logger.debug("Klippy is ready, sending subscribe command...")
        self.send_subscribe_command()

    def handle_subscribe_response(self, message: dict):
        if "error" in message:
            self.retry_later(f"{METHOD_SUBSCRIBE} failed: {message['error']}")
            return

        status = message.get("result", {}).get("status", {})
        tracked_field = status.get(self.track_object, {}).get(self.track_field, None)
        if tracked_field is None:
            self.retry_later(f"{self.track_object}.{self.track_field} is not available")
            return

        self.pending_method = None
        self.pending_id = None
        self.mark_subscribed()

        self.current_value = None
        self.handle_diff(tracked_field)
        self.current_value = tracked_field
        self.logger.info(f"Initial value for tracked field set to: {self.current_value}")

    def send_request(self, method: str, params: dict|None = None):
        """Send a request and make it the pending one, superseding any earlier request."""
        self.pending_method = method
        self.pending_id = next(self.request_ids)
        self.pending_deadline = time.monotonic() + self.REQUEST_TIMEOUT_SECONDS

        message = {
            "jsonrpc": "2.0",
            "method": method,
            "id": self.pending_id
        }

        if params is not None:
            message["params"] = params

        self.send_message(message)

    def send_server_query(self):
        self.send_request(METHOD_SERVER_INFO)

    def send_subscribe_command(self):
        self.mark_unsubscribed() # Until confirmed, also when renewing an existing subscription
        self.send_request(METHOD_SUBSCRIBE, {
            "objects": {
                self.track_object: [self.track_field]
            }
        })

    def handle_diff(self, new):
        # TODO : This could be better
        if self.get_index_from_field == "array":
            if self.current_value is not None:
                if self.current_value == new and self.act_on_value is None:
                    return
                
                if not isinstance(new, list) or not isinstance(self.current_value, list):
                    self.logger.error("Expected array value for field but got non-array")
                    return
                
                if len(new) != len(self.current_value):
                    self.logger.warning("Array length changed, resetting state")
                    self.current_value = new
                    return
            
            changed_slots = []
            
            for i in range(len(new)):
                if (self.current_value is None or new[i] != self.current_value[i]) and (self.act_on_value is None or str(new[i]) == self.act_on_value):
                    changed_slots.append(i)

            for changed_slot in changed_slots:
                self.runtime.start_reading_tag(changed_slot)

        self.current_value = new