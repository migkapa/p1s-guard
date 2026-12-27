"""P1S print guard.

  python guard.py run              watch the printer
  python guard.py check photo.jpg  ask the AI about one saved photo
  python guard.py snap             take one photo and ask the AI about it
  python guard.py set-code         type in the printer's access code
  python guard.py test-alert       send a test alert to your phone and Mac
"""
import argparse
import getpass
import hashlib
import io
import json
import re
import time
import tomllib
from datetime import datetime
from pathlib import Path

import httpx
from PIL import Image, ImageStat

from chamber import take_photo
from dashboard import Dashboard, ready_providers
from notify import Notifier
from printer import Printer
from vision import Verdict, Vision

HERE = Path(__file__).parent

CHAMBER_VIEW = ("This is the printer's own wide-angle chamber camera, on the left wall near the front, "
                "looking across the bed toward the back right. The gantry and print head fill the top "
                "of the picture and often hide part of the print; that is normal. The build plate itself is dark "
                "with a rough, speckled texture that sparkles under the light; that is the bare plate, not plastic. "
                "Anything smooth, solid or raised on it, even if small or far away, is a printed part.")


class Blind(Exception):
    """The guard could not get a usable look at the print."""


def prepare(raw: bytes, rotate: int = 0) -> bytes:
    """Check the photo is usable, then turn and shrink it."""
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except OSError as e:
        raise Blind(f"camera sent a broken photo ({e})") from e
    if ImageStat.Stat(img.convert("L")).mean[0] < 12:
        raise Blind("photo is almost black; turn the chamber light on")
    img = img.rotate(-rotate, expand=True)
    img.thumbnail((1024, 1024))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=88)
    return out.getvalue()


class Guard:
    def __init__(self, cfg: dict, vision: Vision, notifier: Notifier,
                 printer: Printer | None = None, history: Path = HERE / "history",
                 dashboard: Dashboard | None = None):
        self.ai = cfg["ai"]
        self.provider = self.ai["provider"]
        self.dashboard = dashboard
        self.checking = False
        self.trouble = ""       # why the last check failed, if it did
        self.next_check: float | None = None
        self.last_file: Path | None = None    # newest saved answer
        self.cam, self.g, self.pc = cfg["camera"], cfg["guard"], cfg["printer"]
        self.auto_pause = self.pc["auto_pause"]
        self.vision, self.notifier, self.printer, self.history = vision, notifier, printer, history
        self.bad = 0            # failing pictures in a row
        self.blind = 0          # unusable checks in a row
        self.told_blind = False
        self.alerted_at: float | None = None  # last alert of the current failure
        self.last_hash = ""
        self.last_state: str | None = None

    def capture(self) -> bytes:
        try:
            if self.cam["url"]:
                r = httpx.get(self.cam["url"], timeout=20)
                r.raise_for_status()
                raw = r.content
            else:
                raw = take_photo(self.pc["host"], self.pc["access_code"])
        except (httpx.HTTPError, OSError) as e:
            raise Blind(f"camera not answering ({type(e).__name__}: {e})") from e
        digest = hashlib.sha256(raw).hexdigest()
        if digest == self.last_hash:  # sensor noise makes real photos always differ
            raise Blind("camera is frozen: it sent the same photo twice")
        self.last_hash = digest
        return prepare(raw, self.cam["rotate"])

    def look(self) -> tuple[bytes, Verdict]:
        self.checking = True
        try:
            return self._look()
        finally:
            self.checking = False

    def _look(self) -> tuple[bytes, Verdict]:
        jpeg = self.capture()
        context = "" if self.cam["url"] else CHAMBER_VIEW
        if self.printer and self.last_state == "RUNNING":
            context += f"\nThe printer reports: {self.printer.describe()}"
        try:
            verdict = self.vision.judge(jpeg, context)
            if not self.cam["url"]:
                verdict = self.vision.look_closer(jpeg, verdict)
        except Exception as e:  # any provider error means the same thing: we can't see
            raise Blind(f"AI check failed ({type(e).__name__}: {str(e)[:150]})") from e
        self.last_file = self.save(jpeg, verdict)
        if verdict.status == "unclear":
            raise Blind(f"AI can't see the print: {verdict.reason}")
        return jpeg, verdict

    def save(self, jpeg: bytes, verdict: Verdict) -> Path:
        self.history.mkdir(exist_ok=True)
        stem = self.history / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        stem.with_suffix(".jpg").write_bytes(jpeg)
        note = {**verdict.model_dump(), "at": time.time(), "model": self.vision.model, "alerted": False}
        if self.printer:
            note.update(printer=self.last_state, **self.printer.progress())
        stem.with_suffix(".json").write_text(json.dumps(note, indent=1))
        for old in sorted(self.history.glob("*.jpg"))[:-self.g["keep_photos"]]:
            old.unlink()
            old.with_suffix(".json").unlink(missing_ok=True)
        return stem.with_suffix(".json")

    def check_printer(self) -> bool:
        """Report printer changes. False when there is no print to watch."""
        if not self.printer:
            return True
        state = self.printer.state
        if state != self.last_state:
            print(f"printer: {self.last_state} -> {state}", flush=True)
            # Pausing after our own alert is expected, so it needs no second message.
            if self.last_state == "RUNNING" and self.alerted_at is None:
                if state == "FAILED":
                    self.notifier.send("P1S: print failed", "The printer reports the print failed or was stopped.",
                                       urgent=True)
                elif state == "PAUSE":
                    self.notifier.send("P1S: print paused", "The printer paused. It may need you.", urgent=True)
            if state == "RUNNING":
                self.bad, self.alerted_at = 0, None
            self.last_state = state
        return state in ("RUNNING", None)  # unknown state: keep watching to be safe

    def step(self, asked: bool = False) -> float:
        """Do one check. Returns how many seconds to wait before the next.
        asked: someone pressed the button on the dashboard, so look even between prints."""
        if not self.check_printer():
            self.blind = 0
            if asked:
                try:
                    self.look()  # nothing is printing, so no alert whatever it says
                    self.trouble = ""
                except Blind as e:
                    self.trouble = str(e)
            return min(15, self.g["interval_s"])
        try:
            jpeg, v = self.look()
        except Blind as e:
            self.blind += 1
            self.trouble = str(e)
            print(f"no check ({self.blind}): {e}", flush=True)
            if self.blind >= self.g["blind_after"] and not self.told_blind:
                self.told_blind = self.notifier.send("P1S guard can't see", f"The print is not being watched: {e}")
            return self.g["recheck_s"] if self.bad else self.g["interval_s"]
        if self.told_blind:
            self.notifier.send("P1S guard is back", "The camera and AI checks are working again.")
        self.blind, self.told_blind, self.trouble = 0, False, ""
        print(f"{datetime.now():%H:%M:%S} {v.status} {v.problem} {v.confidence}% {v.reason}", flush=True)

        if v.status != "failing" or v.confidence < self.g["min_confidence"]:
            self.bad, self.alerted_at = 0, None
            return self.g["interval_s"]
        self.bad += 1
        if self.bad < self.g["bad_checks_needed"]:
            return self.g["recheck_s"]
        self.alert(jpeg, v)
        return self.g["interval_s"]

    def alert(self, jpeg: bytes, v: Verdict):
        now = time.monotonic()
        if self.alerted_at is not None and now - self.alerted_at < self.g["remind_every_s"]:
            return
        # Warn first: pausing can take a while, or fail.
        sent = self.notifier.send(f"P1S: {v.problem.replace('_', ' ')}?",
                                  f"{v.reason} ({v.confidence}% sure)", jpeg, urgent=True)
        if sent:  # otherwise try again at the next check
            self.alerted_at = now
            if self.last_file and self.last_file.exists():
                note = json.loads(self.last_file.read_text())
                self.last_file.write_text(json.dumps({**note, "alerted": True}, indent=1))
        if self.printer and self.auto_pause and self.printer.state != "PAUSE":
            if self.printer.pause():
                self.notifier.send("P1S paused", "Resume or stop it from the printer.")
            else:
                self.notifier.send("P1S did NOT pause", "Stop it yourself. Is Developer Mode on?", urgent=True)

    def run(self):
        if self.dashboard:
            self.dashboard.check_requested()  # drop a request left from before we started
            self.use_settings()
            self.dashboard.publish_forever(self.status)
        asked = False
        while True:
            wait = self.step(asked)
            self.next_check = time.time() + wait
            asked = self.rest(wait)

    def rest(self, seconds: float) -> bool:
        """Wait for the next check. True when the dashboard asked for one now."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if self.dashboard:
                self.use_settings()
                if self.dashboard.check_requested():
                    return True
            time.sleep(min(0.5, left))
        return False

    def use_settings(self):
        new = self.dashboard.new_settings()
        if new is None:
            return
        provider = new.pop("provider", self.provider)
        self.g.update(new)
        if provider != self.provider:
            try:
                model = self.ai["model"] if provider == self.ai["provider"] else ""
                self.vision = Vision(provider, model, self.ai["ollama_url"])
                self.provider = provider
            except Exception as e:  # missing key or package: keep the AI that works
                self.trouble = f"can't use {provider}: {type(e).__name__}"
        print(f"settings from the dashboard: {new} {self.provider} ({self.vision.model})", flush=True)

    def status(self) -> dict:
        state = self.printer.state if self.printer else None
        return {
            "printer": state, "printer_linked": bool(self.printer and state is not None),
            "progress": self.printer.progress() if self.printer else None,
            "watching": state in ("RUNNING", None), "checking": self.checking,
            "next_check": self.next_check, "trouble": self.trouble, "bad_in_a_row": self.bad,
            "provider": self.provider, "model": self.vision.model, "providers": ready_providers(),
            "auto_pause": self.auto_pause, "settings": {
                k: self.g[k] for k in ("interval_s", "bad_checks_needed", "min_confidence")},
        }


def load_config(path: Path) -> dict:
    """config.toml on top of the defaults in config.example.toml."""
    cfg = tomllib.loads((HERE / "config.example.toml").read_text())
    for section, values in tomllib.loads(path.read_text()).items():
        unknown = set(values) - set(cfg.get(section, {}))
        if unknown:
            raise SystemExit(f"{path.name}: unknown setting in [{section}]: {', '.join(sorted(unknown))}")
        cfg[section].update(values)
    return cfg


def set_code(path: Path):
    code = getpass.getpass("Printer access code (it stays hidden as you type): ").strip()
    if not re.fullmatch(r"[0-9A-Za-z]+", code):
        raise SystemExit("That doesn't look like an access code: letters and digits only. Nothing saved.")
    text, n = re.subn(r'(?m)^access_code = "[^"]*"', f'access_code = "{code}"', path.read_text())
    if n != 1:
        raise SystemExit(f"No access_code line found in {path.name}. Nothing saved.")
    path.write_text(text)
    print(f"Saved ({len(code)} characters).")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["run", "check", "snap", "set-code", "test-alert"])
    p.add_argument("photo", nargs="?", type=Path)
    p.add_argument("--config", type=Path, default=HERE / "config.toml")
    p.add_argument("--data", type=Path, default=HERE, help="where history/ and state/ are kept")
    a = p.parse_args()
    if not a.config.exists():
        raise SystemExit("config.toml is missing. Run: cp config.example.toml config.toml")
    if a.command == "set-code":
        return set_code(a.config)
    cfg = load_config(a.config)
    notifier = Notifier(**cfg["notify"])

    if a.command == "test-alert":
        ok = notifier.send("P1S guard test", "If you can read this, alerts work.", urgent=True)
        raise SystemExit(0 if ok else "The alert was not delivered.")

    vision = Vision(**cfg["ai"])
    pc = cfg["printer"]
    if a.command == "check":
        if not a.photo:
            p.error("check needs a photo")
        jpeg = prepare(a.photo.read_bytes())
        if cfg["camera"]["url"]:
            verdict = vision.judge(jpeg)
        else:
            verdict = vision.look_closer(jpeg, vision.judge(jpeg, CHAMBER_VIEW))
        print(verdict.model_dump_json(indent=2))
        return
    if not cfg["camera"]["url"] and not (pc["host"] and pc["access_code"]):
        raise SystemExit("Fill in host and access_code under [printer] in config.toml, "
                         "or set a camera url to use another camera.")
    if a.command == "snap":
        try:
            _, v = Guard(cfg, vision, notifier, history=a.data / "history").look()
        except Blind as e:
            raise SystemExit(str(e))
        print(v.model_dump_json(indent=2))
        print("photo saved in", a.data / "history")
        return

    dashboard = Dashboard(a.data / "state")
    if not dashboard.lock():
        raise SystemExit("The guard is already running.")
    printer = Printer(pc["host"], pc["serial"], pc["access_code"]) if pc["host"] and pc["serial"] else None
    if pc["auto_pause"] and not printer:
        raise SystemExit("auto_pause needs host, serial and access_code under [printer]")
    print(f"Watching {cfg['camera']['url'] or 'the P1S camera'} with {cfg['ai']['provider']} ({vision.model})", flush=True)
    if printer:
        time.sleep(3)  # let the first status arrive
    try:
        Guard(cfg, vision, notifier, printer, a.data / "history", dashboard).run()
    except KeyboardInterrupt:
        pass
    finally:
        if printer:
            printer.close()


if __name__ == "__main__":
    main()
