"""Send each cloud provider's request to a local stand-in and check what goes out."""
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

import vision
from vision import Verdict, Vision

ANSWER = '{"on_the_bed":"a cube","loose_plastic":"loops","reason":"tangled loops","status":"failing","problem":"spaghetti","confidence":91}'
REPLIES = {
    "anthropic": {"id": "m", "type": "message", "role": "assistant", "model": "x", "stop_reason": "end_turn",
                  "stop_sequence": None, "content": [{"type": "text", "text": ANSWER}],
                  "usage": {"input_tokens": 1, "output_tokens": 1}},
    "openai": {"id": "r", "object": "response", "created_at": 0, "model": "x", "status": "completed",
               "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
               "output": [{"type": "message", "id": "o", "role": "assistant", "status": "completed",
                           "content": [{"type": "output_text", "text": ANSWER, "annotations": []}]}]},
    "google": {"id": "i", "object": "interaction", "status": "completed", "model": "x",
               "created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z",
               "steps": [{"type": "model_output", "content": [{"type": "text", "text": ANSWER}]}]},
}


@pytest.mark.parametrize("provider", REPLIES)
def test_cloud_request(provider, monkeypatch):
    pytest.importorskip({"google": "google.genai"}.get(provider, provider))  # optional extras
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = json.dumps(REPLIES[provider]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *_):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    for name in ("ANTHROPIC", "OPENAI", "GEMINI"):
        monkeypatch.setenv(f"{name}_API_KEY", "test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", url)
    monkeypatch.setenv("OPENAI_BASE_URL", url)
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", url)
    try:
        v = Vision(provider).judge(b"jpegbytes", "layer 3 of 9")
    finally:
        srv.shutdown()
    assert (v.status, v.problem, v.confidence) == ("failing", "spaghetti", 91)
    assert "a cube" in v.seen and "loops" in v.seen
    sent = json.dumps(seen["body"])
    assert "anBlZ2J5dGVz" in sent      # the photo, base64
    assert "layer 3 of 9" in sent
    assert sent.index('"on_the_bed"') < sent.index('"confidence"')      # the answer schema


def closer(monkeypatch, top, first_status="ok", photo=None):
    """Run the close-up with a canned Ollama answer. Returns the result and the requests sent."""
    sent = []

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": json.dumps({"below_the_head": "a ribbon", "top_of_part": top})}}

    def post(_url, json, **_):
        sent.append(json)
        return Reply()

    monkeypatch.setattr(vision.httpx, "post", post)
    out = io.BytesIO()
    (photo or Image.new("RGB", (1024, 576), "grey")).save(out, "JPEG")
    first = Verdict(reason="fine", status=first_status, problem="none", confidence=90, seen="On the bed: a cube")
    return Vision("ollama").look_closer(out.getvalue(), first), sent


@pytest.mark.parametrize("top,problem", vision.CLOSE_UP_FAILURES.items())
def test_close_up_finds_failure(monkeypatch, top, problem):
    v, sent = closer(monkeypatch, top)
    assert (v.status, v.problem, v.reason) == ("failing", problem, "a ribbon")
    assert "a cube" in v.seen and top in v.seen
    assert "top_of_part" in sent[0]["format"]["properties"]


@pytest.mark.parametrize("top", ["solid part reaches the head", "nothing visible"])
def test_close_up_keeps_first_answer(monkeypatch, top):
    v, _ = closer(monkeypatch, top)
    assert (v.status, v.problem, v.confidence) == ("ok", "none", 90)


def test_close_up_skipped_when_already_failing(monkeypatch):
    v, sent = closer(monkeypatch, "solid part reaches the head", "failing")
    assert v.status == "failing" and not sent


def test_strand_ignored_when_bed_is_right_below(monkeypatch):
    speckled = Image.effect_noise((1024, 576), 60).convert("RGB")
    v, _ = closer(monkeypatch, "strands or ribbon in the air", photo=speckled)
    assert v.status == "ok"
    v, _ = closer(monkeypatch, "tangle", photo=speckled)
    assert v.problem == "spaghetti"
