"""The chamber camera against a stand-in that speaks the P1S's protocol over TLS."""
import socket
import ssl
import struct
import subprocess
import threading
import tomllib
from types import SimpleNamespace

import pytest

import guard as g
from chamber import take_photo
from test_guard import OK, FakeNotifier, FakeVision, photo


@pytest.fixture
def camera(tmp_path):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=T",
                    "-keyout", "k.pem", "-out", "c.pem"], cwd=tmp_path, check=True, capture_output=True)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")
    srv = socket.create_server(("127.0.0.1", 0))
    cam = SimpleNamespace(port=srv.getsockname()[1], photos=[photo(60), photo(140)])

    def serve():
        while True:
            try:
                raw, _ = srv.accept()
            except OSError:
                return
            try:
                with ctx.wrap_socket(raw, server_side=True) as s:
                    login = b""
                    while len(login) < 80:
                        login += s.recv(80 - len(login))
                    size, kind, _, _, user, code = struct.unpack("<IIII32s32s", login)
                    if (size, kind, user.rstrip(b"\0"), code.rstrip(b"\0")) != (0x40, 0x3000, b"bblp", b"12345678"):
                        continue
                    for p in cam.photos:
                        s.sendall(struct.pack("<IIII", len(p), 0, 1, 0) + p)
            except OSError:
                pass
    threading.Thread(target=serve, daemon=True).start()
    yield cam
    srv.close()


def test_skips_the_waiting_photo(camera):
    assert take_photo("127.0.0.1", "12345678", camera.port) == camera.photos[1]


def test_wrong_code_says_so(camera):
    with pytest.raises(OSError, match="access code"):
        take_photo("127.0.0.1", "wrong", camera.port, timeout=3)


@pytest.mark.parametrize("bad", [b"not a photo", b""])
def test_garbage_is_refused(camera, bad):
    camera.photos = [bad, bad]
    with pytest.raises(OSError):
        take_photo("127.0.0.1", "12345678", camera.port, timeout=3)


def test_guard_uses_it_when_no_url_is_set(camera, monkeypatch, tmp_path):
    cfg = tomllib.loads((g.HERE / "config.example.toml").read_text())
    assert cfg["camera"]["url"] == ""
    cfg["printer"].update(host="127.0.0.1", access_code="12345678")
    monkeypatch.setattr(g, "take_photo", lambda h, c: take_photo(h, c, camera.port))
    v = FakeVision()
    v.answers = [OK]
    x = g.Guard(cfg, v, FakeNotifier(), None, tmp_path / "history")
    assert x.step() == 60
    assert v.calls == 1 and x.blind == 0


def test_printer_switched_off_counts_as_blind(monkeypatch, tmp_path):
    cfg = tomllib.loads((g.HERE / "config.example.toml").read_text())
    cfg["printer"].update(host="127.0.0.1", access_code="x")
    monkeypatch.setattr(g, "take_photo", lambda h, c: take_photo(h, c, 1))
    x = g.Guard(cfg, FakeVision(), FakeNotifier(), None, tmp_path / "history")
    x.step()
    assert x.blind == 1
