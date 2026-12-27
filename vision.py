"""Ask a vision model whether the print in a photo is going wrong."""
import base64
import io
from typing import Literal

import httpx
from PIL import Image
from pydantic import BaseModel, Field

DEFAULT_MODELS = {
    "ollama": "gemma4:12b",
    "anthropic": "claude-opus-5-6",  # claude-haiku-5-5 is about 40x cheaper
    "openai": "gpt-6-luna",
    "google": "gemini-3.8-flash",
}

PROMPT = """You are watching a Bambu Lab P1S 3D printer through a low-quality camera.
Decide whether the print is failing and should be stopped.

status:
- failing: clear, visible evidence that the print is ruined or could damage the printer
- ok: a print is visible and nothing is clearly wrong
- no_print: the bed is empty, or nothing is being printed
- unclear: the bed or print cannot be seen well enough to judge

Failures (problem):
- spaghetti: loose tangled loops of plastic not forming a part
- detached: the part has come off the bed, tipped over or is being dragged
- blob: a lump of plastic has built up around the nozzle
- layer_shift: upper layers are clearly offset sideways from the lower ones
- warping: corners have clearly lifted off the bed
- no_extrusion: the head is printing in the air above an unfinished part
- other: another clear failure

These are normal, not failures: supports (including tree supports), brims, skirts, the purge line,
the prime tower, infill, a few thin strings, purge waste away from the part, motion blur,
reflections, and the head hiding part of the print. Use problem "none" unless status is failing.

First describe, then judge:
- on_the_bed: every smooth, solid or raised shape on the bed, on the left and right side, even if small or far away
- loose_plastic: any loose loops, curls or tangled strings, or "none"

confidence: 0-100, how sure you are of the status.
reason: one short plain sentence describing what you see."""


Status = Literal["ok", "failing", "no_print", "unclear"]
Problem = Literal["none", "spaghetti", "detached", "blob", "layer_shift", "warping", "no_extrusion", "other"]


class Verdict(BaseModel):
    reason: str
    status: Status
    problem: Problem
    confidence: int
    seen: str = ""  # what the model listed before judging


class Answer(BaseModel):
    """What the model fills in. Describing first makes small local models far more accurate."""
    on_the_bed: str
    loose_plastic: str
    reason: str
    status: Status
    problem: Problem
    confidence: int = Field(description="0 to 100")

    def verdict(self) -> Verdict:
        return Verdict(reason=self.reason, status=self.status, problem=self.problem, confidence=self.confidence,
                       seen=f"On the bed: {self.on_the_bed} Loose plastic: {self.loose_plastic}")


def enlarge(image: str) -> str:
    """Double the photo's size: gemma4 judges small, far-away parts better that way."""
    img = Image.open(io.BytesIO(base64.b64decode(image)))
    out = io.BytesIO()
    img.resize((img.width * 2, img.height * 2), Image.LANCZOS).save(out, "JPEG", quality=90)
    return base64.b64encode(out.getvalue()).decode()


class Vision:
    def __init__(self, provider: str, model: str = "", ollama_url: str = "http://localhost:11434"):
        if provider not in DEFAULT_MODELS:
            raise ValueError(f"unknown AI provider {provider!r}; use one of {', '.join(DEFAULT_MODELS)}")
        self.model = model or DEFAULT_MODELS[provider]
        self.ollama_url = ollama_url.rstrip("/")
        self._ask = getattr(self, f"_{provider}")
        if provider == "anthropic":
            import anthropic
            self.client = anthropic.Anthropic(timeout=60)
        elif provider == "openai":
            import openai
            self.client = openai.OpenAI(timeout=60)
        elif provider == "google":
            from google import genai
            self.client = genai.Client()

    def judge(self, jpeg: bytes, context: str = "") -> Verdict:
        prompt = PROMPT + (f"\n\n{context}" if context else "")
        return self._ask(base64.b64encode(jpeg).decode(), prompt).verdict()

    def _ollama(self, image: str, prompt: str) -> Answer:
        r = httpx.post(f"{self.ollama_url}/api/chat", timeout=180, json={
            "model": self.model,
            "stream": False,
            "think": False,
            "keep_alive": "10m",
            "format": Answer.model_json_schema(),
            "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt, "images": [enlarge(image)]}],
        })
        r.raise_for_status()
        return Answer.model_validate_json(r.json()["message"]["content"])

    def _anthropic(self, image: str, prompt: str) -> Answer:
        r = self.client.messages.parse(
            model=self.model,
            max_tokens=4000,
            output_config={"effort": "low"},
            output_format=Answer,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {
                    "type": "base64", "media_type": "image/jpeg", "data": image}},
                {"type": "text", "text": prompt},
            ]}],
        )
        if r.stop_reason != "end_turn":
            raise RuntimeError(f"no usable answer: {r.stop_reason}")
        return r.parsed_output

    def _openai(self, image: str, prompt: str) -> Answer:
        r = self.client.responses.parse(
            model=self.model,
            store=False,
            reasoning={"effort": "low"},
            text_format=Answer,
            input=[{"role": "user", "content": [
                {"type": "input_text", "text": prompt},
                {"type": "input_image", "image_url": f"data:image/jpeg;base64,{image}",
                 "detail": "high"},
            ]}],
        )
        if r.output_parsed is None:
            raise RuntimeError("no usable answer")
        return r.output_parsed

    def _google(self, image: str, prompt: str) -> Answer:
        r = self.client.interactions.create(
            model=self.model,
            store=False,
            input=[
                {"type": "text", "text": prompt},
                {"type": "image", "data": image, "mime_type": "image/jpeg"},
            ],
            response_format={"type": "text", "mime_type": "application/json",
                             "schema": Answer.model_json_schema()},
        )
        return Answer.model_validate_json(r.output_text)
