"""Local MQTT link to the P1S: read its status and, if allowed, pause it."""
import json
import ssl
import threading
import time

import paho.mqtt.client as mqtt

FULL_STATUS_EVERY_S = 600  # the P1 series lags if asked more often than every 5 minutes
STALE_AFTER_S = 1200


class Printer:
    def __init__(self, host: str, serial: str, access_code: str, port: int = 8883):
        self.topic = f"device/{serial}"
        self.status: dict = {}
        self.updated = 0.0
        self._asked = 0.0
        self._lock = threading.Lock()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.username_pw_set("bblp", access_code)
        # The printer's certificate is not signed by a public authority, so it is not checked.
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.check_hostname = False
        tls.verify_mode = ssl.CERT_NONE
        tls.maximum_version = ssl.TLSVersion.TLSv1_2  # some printer firmware hangs on 1.3
        self.client.tls_set_context(tls)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.connect_async(host, port, keepalive=30)
        self.client.loop_start()

    def _on_connect(self, client, _userdata, _flags, reason, _props):
        if reason.is_failure:
            print(f"printer refused the connection: {reason} (check the access code)")
            return
        client.subscribe(f"{self.topic}/report")
        self._ask_full_status()

    def _ask_full_status(self):
        self._asked = time.monotonic()
        self._send({"pushing": {"sequence_id": "0", "command": "pushall",
                                "version": 1, "push_target": 1}})

    def _on_message(self, _client, _userdata, msg):
        try:
            report = json.loads(msg.payload).get("print")
        except (ValueError, AttributeError):
            return
        # Command replies share this topic; only status reports describe the printer.
        if isinstance(report, dict) and report.get("command", "push_status") == "push_status":
            with self._lock:
                self.status.update(report)  # the P1S sends only what changed
                self.updated = time.monotonic()

    def _send(self, payload: dict):
        return self.client.publish(f"{self.topic}/request", json.dumps(payload), qos=1)

    @property
    def state(self) -> str | None:
        """RUNNING, PAUSE, FINISH, FAILED, IDLE... or None when we don't know."""
        if self.client.is_connected() and time.monotonic() - self._asked > FULL_STATUS_EVERY_S:
            self._ask_full_status()
        with self._lock:
            if not self.updated or time.monotonic() - self.updated > STALE_AFTER_S:
                return None
            return self.status.get("gcode_state")

    def describe(self) -> str:
        with self._lock:
            s = self.status
            return (f"layer {s.get('layer_num', '?')} of {s.get('total_layer_num', '?')}, "
                    f"{s.get('mc_percent', '?')}% done")

    def progress(self) -> dict:
        with self._lock:
            s = self.status
            return {"file": s.get("subtask_name") or None, "layer": s.get("layer_num"),
                    "layers": s.get("total_layer_num"), "percent": s.get("mc_percent"),
                    "minutes_left": s.get("mc_remaining_time")}

    def pause(self, timeout: float = 20) -> bool:
        """Ask for a pause. True only once the printer itself reports it has paused."""
        self._send({"print": {"sequence_id": "0", "command": "pause", "param": ""}})
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.state == "PAUSE":
                return True
            time.sleep(0.2)
        return False

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()
