"""Printer link against a real MQTT broker with TLS, with a small stand-in for the P1S."""
import json
import shutil
import socket
import ssl
import subprocess
import time

import paho.mqtt.client as mqtt
import pytest

from printer import Printer

pytestmark = pytest.mark.skipif(not shutil.which("mosquitto") and not shutil.which("/opt/homebrew/sbin/mosquitto"),
                                reason="mosquitto not installed")
BROKER = shutil.which("mosquitto") or "/opt/homebrew/sbin/mosquitto"


def wait(cond, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def broker(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=TESTSERIAL", "-keyout", "key.pem", "-out", "cert.pem"],
                   cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["mosquitto_passwd", "-b", "-c", "pw", "bblp", "12345678"], cwd=tmp_path, check=True,
                   capture_output=True)
    (tmp_path / "m.conf").write_text(
        f"listener {port} 127.0.0.1\nallow_anonymous false\npassword_file {tmp_path}/pw\n"
        f"certfile {tmp_path}/cert.pem\nkeyfile {tmp_path}/key.pem\n")
    proc = subprocess.Popen([BROKER, "-c", "m.conf"], cwd=tmp_path,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def up():
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) == 0
    assert wait(up)
    yield port
    proc.terminate()
    proc.wait()


@pytest.fixture
def p1s(broker):
    """Answers pushall with a full report, and pause only when obeys is True."""
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    c.obeys = True
    c.username_pw_set("bblp", "12345678")
    c.tls_set(cert_reqs=ssl.CERT_NONE)
    c.tls_insecure_set(True)

    def report(**fields):
        c.publish("device/TESTSERIAL/report", json.dumps({"print": {"command": "push_status", **fields}}))

    def on_message(_c, _u, msg):
        m = json.loads(msg.payload)
        if m.get("pushing", {}).get("command") == "pushall":
            report(gcode_state="RUNNING", layer_num=7, total_layer_num=90, mc_percent=12)
        elif m.get("print", {}).get("command") == "pause":
            c.publish("device/TESTSERIAL/report", json.dumps(
                {"print": {"command": "pause", "result": "success" if c.obeys else "failed"}}))
            if c.obeys:
                report(gcode_state="PAUSE")
    ready = []
    c.on_message = on_message
    c.on_connect = lambda *_: c.subscribe("device/TESTSERIAL/request")
    c.on_subscribe = lambda *_: ready.append(1)
    c.report = report
    c.connect("127.0.0.1", broker)
    c.loop_start()
    assert wait(lambda: ready)
    yield c
    c.disconnect()
    c.loop_stop()


def test_reads_partial_updates_and_pauses(broker, p1s):
    p = Printer("127.0.0.1", "TESTSERIAL", "12345678", broker)
    try:
        assert wait(lambda: p.state == "RUNNING")
        p1s.report(layer_num=8)
        assert wait(lambda: "layer 8 of 90, 12%" in p.describe())
        assert p.pause()
        assert p.state == "PAUSE"
    finally:
        p.close()


def test_refused_pause_returns_false(broker, p1s):
    p1s.obeys = False
    p = Printer("127.0.0.1", "TESTSERIAL", "12345678", broker)
    try:
        assert wait(lambda: p.state == "RUNNING")
        assert p.pause(timeout=1) is False
    finally:
        p.close()


def test_wrong_access_code_gives_no_state(broker, p1s):
    p = Printer("127.0.0.1", "TESTSERIAL", "wrong", broker)
    try:
        time.sleep(1)
        assert p.state is None
    finally:
        p.close()
