"""Send alerts to the phone (ntfy) and to this Mac."""
import subprocess
import sys

import httpx


class Notifier:
    def __init__(self, mac: bool = True, ntfy_url: str = "https://ntfy.sh", ntfy_topic: str = ""):
        self.mac = mac and sys.platform == "darwin"
        self.ntfy = f"{ntfy_url.rstrip('/')}/{ntfy_topic}" if ntfy_topic else ""

    def send(self, title: str, message: str, photo: bytes | None = None, urgent: bool = False) -> bool:
        """Returns True if the phone alert went out (or, with no phone set up, the Mac one)."""
        print(f"ALERT {title}: {message}", flush=True)
        mac_ok = self._mac(title, message) if self.mac else False
        return self._phone(title, message, photo, urgent) if self.ntfy else mac_ok

    def _mac(self, title: str, message: str) -> bool:
        # Text goes in as arguments so nothing from the AI's answer is run as script.
        script = ('on run argv\ndisplay notification (item 2 of argv) '
                  'with title (item 1 of argv) sound name "Sosumi"\nend run')
        try:
            return subprocess.run(["osascript", "-e", script, title, message],
                                  timeout=10, capture_output=True).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _phone(self, title: str, message: str, photo: bytes | None, urgent: bool) -> bool:
        params = {"title": title, "priority": "5" if urgent else "3",
                  "tags": "rotating_light" if urgent else "printer"}
        try:
            if photo:
                r = httpx.put(self.ntfy, content=photo, timeout=20,
                              params={**params, "message": message, "filename": "print.jpg"})
                if r.is_success:
                    return True
                print(f"ntfy refused the photo ({r.status_code}); sending text only")
            r = httpx.post(self.ntfy, content=message.encode(), params=params, timeout=20)
            r.raise_for_status()
            return True
        except httpx.HTTPError as e:
            print(f"phone alert failed: {e}", flush=True)
            return False
