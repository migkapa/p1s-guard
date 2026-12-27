"""Files shared with the web dashboard, all in state/.

status.json    guard -> web   what the guard is doing, rewritten every 2 seconds
settings.json  web -> guard   settings changed on the page; they win over config.toml
check-now      web -> guard   asks for a photo right away
"""
import fcntl
import importlib.util
import json
import os
import threading
import time
from pathlib import Path

LIMITS = {"interval_s": (20, 600), "bad_checks_needed": (1, 5), "min_confidence": (40, 95)}
KEYS = {"anthropic": ("ANTHROPIC_API_KEY",), "openai": ("OPENAI_API_KEY",),
        "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY")}
MODULES = {"anthropic": "anthropic", "openai": "openai", "google": "google.genai"}


def ready_providers() -> list[str]:
    """AI providers this Mac can use now: package installed and key set."""
    def installed(name):
        try:
            return importlib.util.find_spec(name) is not None
        except ModuleNotFoundError:
            return False
    return ["ollama"] + [p for p, keys in KEYS.items()
                         if any(os.environ.get(k) for k in keys) and installed(MODULES[p])]


class Dashboard:
    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.settings_seen = None
        self._lock_file = None

    def lock(self) -> bool:
        """False when another guard already uses this folder."""
        self._lock_file = open(self.folder / "guard.lock", "w")
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def publish(self, status: dict):
        tmp = self.folder / "status.json.tmp"
        tmp.write_text(json.dumps({**status, "updated": time.time()}))
        tmp.replace(self.folder / "status.json")

    def publish_forever(self, get_status):
        def loop():
            while True:
                try:
                    self.publish(get_status())
                except OSError as e:
                    print(f"dashboard not updated: {e}", flush=True)
                time.sleep(2)
        threading.Thread(target=loop, daemon=True).start()

    def new_settings(self) -> dict | None:
        """Valid settings when the file changed since the last call, else None."""
        path = self.folder / "settings.json"
        try:
            seen = path.stat().st_mtime_ns
            if seen == self.settings_seen:
                return None
            self.settings_seen = seen
            raw = json.loads(path.read_text())
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            print(f"dashboard settings ignored: {e}", flush=True)
            return None
        if not isinstance(raw, dict):
            return None
        good = {k: raw[k] for k, (low, high) in LIMITS.items()
                if type(raw.get(k)) is int and low <= raw[k] <= high}
        if raw.get("provider") in ("ollama", *KEYS):
            good["provider"] = raw["provider"]
        return good

    def check_requested(self) -> bool:
        try:
            (self.folder / "check-now").unlink()
            return True
        except FileNotFoundError:
            return False
