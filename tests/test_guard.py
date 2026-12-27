import io
import random
import tomllib

import httpx
import pytest
from PIL import Image

import guard as g
from vision import Verdict

OK = Verdict(reason="fine", status="ok", problem="none", confidence=95)
BAD = Verdict(reason="loops everywhere", status="failing", problem="spaghetti", confidence=90)
UNSURE = BAD.model_copy(update={"confidence": 40})
UNCLEAR = Verdict(reason="glare", status="unclear", problem="none", confidence=80)


def photo(brightness=120):
    img = Image.effect_noise((64, 48), 20).point(lambda p: max(0, min(255, p - 128 + brightness)))
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG")
    return out.getvalue()


class FakeVision:
    model = "fake"

    def __init__(self):
        self.answers, self.calls = [], 0

    def judge(self, _jpeg, _context=""):
        self.calls += 1
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    def look_closer(self, _jpeg, first):
        return first


class FakeNotifier:
    def __init__(self):
        self.sent, self.works = [], True

    def send(self, title, message, photo=None, urgent=False):
        self.sent.append(title)
        return self.works


class FakePrinter:
    def __init__(self, state="RUNNING", can_pause=True):
        self.state, self.can_pause, self.pauses = state, can_pause, 0

    def describe(self):
        return "layer 5 of 100, 4% done"

    def progress(self):
        return {"file": "cube", "layer": 5, "layers": 100, "percent": 4, "minutes_left": 30}

    def pause(self):
        self.pauses += 1
        if self.can_pause:
            self.state = "PAUSE"
        return self.can_pause


@pytest.fixture
def make(monkeypatch, tmp_path):
    def _make(answers, printer=None, auto_pause=False, frames=None):
        cfg = tomllib.loads((g.HERE / "config.example.toml").read_text())
        cfg["printer"]["auto_pause"] = auto_pause
        cfg["camera"]["url"] = "http://cam/capture"

        def get(url, timeout):
            body = frames.pop(0) if frames else photo()
            if isinstance(body, Exception):
                raise body
            return httpx.Response(200, content=body, request=httpx.Request("GET", url))
        monkeypatch.setattr(g.httpx, "get", get)
        v = FakeVision()
        v.answers = list(answers)
        return g.Guard(cfg, v, FakeNotifier(), printer, tmp_path / "history")
    return _make


def steps(guard, n):
    return [guard.step() for _ in range(n)]


def test_one_bad_photo_does_not_alert(make):
    x = make([BAD, OK, BAD, OK])
    assert steps(x, 4) == [10, 60, 10, 60]
    assert x.notifier.sent == []


def test_two_bad_photos_alert_once_then_remind(make):
    x = make([BAD] * 5)
    steps(x, 4)
    assert x.notifier.sent == ["P1S: spaghetti?"]
    x.alerted_at -= 601
    x.step()
    assert len(x.notifier.sent) == 2


def test_failed_delivery_is_retried(make):
    x = make([BAD] * 3)
    x.notifier.works = False
    steps(x, 3)
    assert len(x.notifier.sent) == 2


def test_unsure_answers_are_ignored(make):
    x = make([UNSURE] * 4)
    steps(x, 4)
    assert x.notifier.sent == []


@pytest.mark.parametrize("answers,frames", [
    ([RuntimeError("quota")] * 6, None),
    ([UNCLEAR] * 6, None),
    ([], [httpx.ConnectError("off")] * 6),
    ([], [photo(0) for _ in range(6)]),
    ([], [b"not a jpeg %d" % i for i in range(6)]),
    ([OK], [photo()] * 1 + [None] * 6),
])
def test_blind_guard_says_so_once(make, answers, frames):
    if frames and frames[-1] is None:      # frozen camera: same picture again and again
        frames = [frames[0]] * 7
    x = make(answers, frames=frames)
    steps(x, 6)
    assert x.notifier.sent == ["P1S guard can't see"]


def test_recovery_message(make):
    x = make([RuntimeError("x")] * 5 + [OK])
    steps(x, 6)
    assert x.notifier.sent == ["P1S guard can't see", "P1S guard is back"]


def test_no_photos_while_idle(make):
    x = make([], printer=FakePrinter("FINISH"))
    steps(x, 3)
    assert x.vision.calls == 0


def test_unknown_printer_state_keeps_watching(make):
    x = make([OK], printer=FakePrinter(None))
    x.step()
    assert x.vision.calls == 1


def test_never_pauses_by_default(make):
    p = FakePrinter()
    steps(make([BAD] * 3, printer=p), 3)
    assert p.pauses == 0


def test_auto_pause(make):
    p = FakePrinter()
    x = make([BAD] * 2, printer=p, auto_pause=True)
    steps(x, 3)
    assert p.pauses == 1
    assert x.notifier.sent == ["P1S: spaghetti?", "P1S paused"]


def test_refused_pause_is_reported(make):
    x = make([BAD] * 2, printer=FakePrinter(can_pause=False), auto_pause=True)
    steps(x, 2)
    assert x.notifier.sent[-1] == "P1S did NOT pause"


@pytest.mark.parametrize("state,title", [("PAUSE", "P1S: print paused"), ("FAILED", "P1S: print failed")])
def test_printer_problems_are_reported(make, state, title):
    p = FakePrinter()
    x = make([OK], printer=p)
    x.step()
    p.state = state
    x.step()
    assert x.notifier.sent == [title]


def test_history_is_trimmed(make):
    x = make([OK] * 5)
    x.g["keep_photos"] = 3
    steps(x, 5)
    assert len(list(x.history.glob("*.jpg"))) == len(list(x.history.glob("*.json"))) == 3


def test_typo_in_config_is_rejected(tmp_path):
    f = tmp_path / "config.toml"
    f.write_text("[guard]\nintervals = 5\n")
    with pytest.raises(SystemExit, match="intervals"):
        g.load_config(f)


def test_set_code_changes_only_that_line(tmp_path, monkeypatch):
    f = tmp_path / "config.toml"
    before = (g.HERE / "config.example.toml").read_text()
    f.write_text(before)
    monkeypatch.setattr(g.getpass, "getpass", lambda _: "12345678")
    g.set_code(f)
    assert f.read_text() == before.replace('access_code = ""', 'access_code = "12345678"')
