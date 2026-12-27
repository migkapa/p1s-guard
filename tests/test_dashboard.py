import json

import guard as g
from dashboard import Dashboard
from test_guard import BAD, OK, FakePrinter, make  # noqa: F401


def test_only_valid_settings_are_used_and_only_once(tmp_path):
    d = Dashboard(tmp_path)
    assert d.new_settings() is None
    (tmp_path / "settings.json").write_text(json.dumps(
        {"interval_s": 120, "min_confidence": 5, "bad_checks_needed": True, "provider": "evil", "host": "x"}))
    assert d.new_settings() == {"interval_s": 120}
    assert d.new_settings() is None
    (tmp_path / "settings.json").write_text("{broken")
    assert d.new_settings() is None


def test_settings_change_the_running_guard(make, tmp_path):  # noqa: F811
    x = make([OK])
    x.dashboard = Dashboard(tmp_path / "state")
    (tmp_path / "state/settings.json").write_text('{"interval_s": 300}')
    x.use_settings()
    assert x.step() == 300


def test_missing_key_keeps_the_working_ai(make, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(g, "Vision", lambda *a: (_ for _ in ()).throw(RuntimeError("no key")))
    x = make([OK])
    x.dashboard = Dashboard(tmp_path / "state")
    (tmp_path / "state/settings.json").write_text('{"provider": "openai"}')
    x.use_settings()
    assert x.provider == "ollama" and "openai" in x.trouble
    x.step()
    assert x.trouble == ""


def test_button_works_between_prints_without_alerting(make, tmp_path):  # noqa: F811
    x = make([BAD, BAD], FakePrinter("FINISH"))
    x.dashboard = Dashboard(tmp_path / "state")
    x.step()
    assert x.vision.calls == 0
    (tmp_path / "state/check-now").touch()
    assert x.rest(5) is True
    x.step(asked=True)
    x.step(asked=True)
    assert x.vision.calls == 2 and x.notifier.sent == []


def test_alert_is_marked_on_the_saved_check(make):  # noqa: F811
    x = make([BAD, BAD], FakePrinter())
    x.step(), x.step()
    notes = [json.loads(p.read_text()) for p in sorted(x.history.glob("*.json"))]
    assert [n["alerted"] for n in notes] == [False, True]
    assert notes[1]["layer"] == 5 and notes[1]["printer"] == "RUNNING"


def test_status_is_complete_json_and_a_second_guard_is_refused(make, tmp_path):  # noqa: F811
    x = make([OK], FakePrinter())
    d = Dashboard(tmp_path / "state")
    d.publish(x.status())
    s = json.loads((tmp_path / "state/status.json").read_text())
    assert s["watching"] and s["progress"]["layers"] == 100 and s["updated"] > 0
    assert "access_code" not in json.dumps(s)
    assert d.lock() and not Dashboard(tmp_path / "state").lock()
