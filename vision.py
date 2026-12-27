"""Ask a vision model whether the print in a photo is going wrong."""
import base64
import io
from typing import Literal

import httpx
from PIL import Image, ImageChops, ImageFilter, ImageStat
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

CLOSE_UP_PROMPT = """Close-up from inside a 3D printer. The white and black box at the top is the print head; the nozzle is at its bottom.
The dark smooth panels behind are the printer's walls. A dark speckled surface is the empty bed.
Look only at what is directly below the head.

below_the_head: describe it in one short sentence.
top_of_part: pick one
- solid part reaches the head: a solid part, thick or thin, or a flat first layer, ends just under the head with a clean top
- ragged or leaning part: a part is there but its top is frayed with bits sticking out, or it clearly leans over
- strands or ribbon in the air: thin lines, a curved ribbon or a faint see-through veil of plastic hangs from the head with open space around it
- tangle: a messy nest of loose loops
- nothing visible: no plastic can be seen below the head"""

# Asked only when strands seemed to hang from the head, with a wider picture that always has the head in it. When the
# head is far to the side the close-up misses it, and a curved part and its supports look like a hanging ribbon.
GAP_PROMPT = """Photo from inside a 3D printer. The large white and black box in the upper part is the print head; the nozzle is at its bottom.
The dark smooth panels behind are the printer's walls. White shapes standing on the bed are printed parts and their supports.

under_the_nozzle: what is directly below the bottom of the print head? One short sentence.
gap: pick one
- part right below: the top of a printed part is right under the head, with almost no gap
- loose plastic in the gap: there is open space under the head, and a thin strand, ribbon or faint veil of plastic hangs down through it
- empty gap: open space under the head and nothing hanging in it"""

BED_PROMPT = """Close-up of the bed of a 3D printer, where the nozzle is working. The dark speckled surface is the empty bed; faint curved
lines on it are old scratches. Tall white shapes are finished parts and are fine.
Look for thin, flat, freshly printed plastic lying on the bed, even if it is small, far back or partly hidden behind a tall part.

flat_plastic: where it is and its shape, or "none"
edges: does anything stick up from it, such as curls, flakes, torn bits or crumpled strands? Or is it smooth and flat?
layer: pick one
- clean: flat outlines, a brim, or a low part with neat straight or curved edges
- torn or curled: bits of it are torn, crumpled, peeling up or bunched into small jagged lumps
- tangle: a messy nest of loose loops
- none: no thin flat plastic is visible"""

# Asked only about a close-up that looked torn: supports, first outlines and bare bed can look torn too.
CONFIRM_PROMPT = """Close-up of the bed of a 3D printer. Dark speckled surface: the empty bed. Ignore the print head and the finished smooth parts.

description: describe the lowest, flattest plastic on the bed in one short sentence.
kind: pick the one that fits best
- neat outline: even, continuous lines or bands lying flat, straight or curved, like a drawing on the bed
- ribbed part: a low wall or block with a regular row of ribs, teeth or arches along it; these are supports
- empty bed: only the bed, scratches, specks or printer hardware can be seen
- torn bits: small jagged scraps, flakes or crumpled strands stick up at random from a thin sheet, or the sheet itself is buckled and lifting"""


Status = Literal["ok", "failing", "no_print", "unclear"]
Problem = Literal["none", "spaghetti", "detached", "blob", "layer_shift", "warping", "no_extrusion", "other"]


class Verdict(BaseModel):
    reason: str
    status: Status
    problem: Problem | Literal["torn_layer"]  # torn_layer comes only from the close-ups of the bed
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


class CloseUp(BaseModel):
    """What the model fills in for the close-up under the print head."""
    below_the_head: str
    top_of_part: Literal["solid part reaches the head", "ragged or leaning part", "strands or ribbon in the air",
                         "tangle", "nothing visible"]


# Close-up answers that mean the print has failed. The model gives no confidence here: 80 passes the default limit.
CLOSE_UP_FAILURES = {"strands or ribbon in the air": "no_extrusion", "tangle": "spaghetti",
                     "ragged or leaning part": "detached"}
CLOSE_UP_CONFIDENCE = 80


class Gap(BaseModel):
    """What the model fills in when strands seemed to hang from the head."""
    under_the_nozzle: str
    gap: Literal["part right below", "loose plastic in the gap", "empty gap"]


class BedCloseUp(BaseModel):
    """What the model fills in for each close-up of the bed at nozzle height."""
    flat_plastic: str
    edges: str
    layer: Literal["clean", "torn or curled", "tangle", "none"]


class Confirm(BaseModel):
    """What the model fills in when a bed close-up looked torn."""
    description: str
    kind: Literal["neat outline", "ribbed part", "empty bed", "torn bits"]


BED_FAILURES = {"torn or curled": "torn_layer", "tangle": "spaghetti"}

# Parts of the picture to enlarge: left, top, right, bottom as shares of its size. On a P1S the bed moves down and
# the head stays at the same height, so in the built-in camera's picture the nozzle is always in the same band.
UNDER_HEAD = (.2, .36, .72, 1)
WITH_HEAD = (0, .12, .75, 1)
BED_AREAS = {"middle": (.18, .36, .68, .66), "left": (0, .38, .45, .7), "right": (.55, .38, 1, .7)}


def close_up(jpeg: bytes, area: tuple = UNDER_HEAD, width: int = 1024) -> bytes:
    """Cut out, enlarge and brighten one part of the picture."""
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    w, h = img.size
    img = img.crop((int(w * area[0]), int(h * area[1]), int(w * area[2]), int(h * area[3])))
    img = img.resize((width, round(width * img.height / img.width)), Image.LANCZOS)
    img = img.point([round(255 * (i / 255) ** .7) for i in range(256)] * 3)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


BED_TEXTURE = 2.5  # test photos: hanging strands 1.8 or less, false alarms 3.4 or more


def bed_is_near(close: bytes) -> bool:
    """True when the close-up shows the speckled bed right below the head, not the smooth walls behind a lowered
    bed. Nothing can hang far through the air then, so a "strand" is a scratch or the shiny edge of a low part."""
    img = Image.open(io.BytesIO(close)).convert("L")
    w, h = img.size
    grain = ImageChops.difference(img, img.filter(ImageFilter.GaussianBlur(4)))
    tiles = [ImageStat.Stat(grain.crop((i * w // 10, int(h * .55), (i + 1) * w // 10, int(h * .75)))) for i in range(10)]
    # The 4th lowest of 10 tiles, so a part or debris covering some of them doesn't count as bed.
    return sorted(t.mean[0] + t.median[0] for t in tiles)[3] > BED_TEXTURE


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

    def look_closer(self, jpeg: bytes, first: Verdict) -> Verdict:
        """Close-ups, only for the P1S's own camera. In the whole photo, small models miss filament hanging in the
        air after a tall print snaps, and a small first layer that tore up behind other parts.
        They can only turn a pass into a failure, never the other way round."""
        if first.status == "failing" or self._ask != self._ollama:  # only tested with the local model
            return first
        close = close_up(jpeg)
        c = self._ollama(base64.b64encode(close).decode(), CLOSE_UP_PROMPT, CloseUp)
        seen = f"{first.seen} Close-up: {c.below_the_head} ({c.top_of_part})"
        problem = CLOSE_UP_FAILURES.get(c.top_of_part)
        if problem == "no_extrusion":
            if bed_is_near(close):
                problem = None
            else:
                wide = base64.b64encode(close_up(jpeg, WITH_HEAD, 1200)).decode()
                second = self._ollama(wide, GAP_PROMPT, Gap)
                seen += f" Second opinion: {second.gap}."
                if second.gap != "loose plastic in the gap":
                    problem = None
        if problem:
            return self._failed(problem, c.below_the_head, seen)
        for name, area in BED_AREAS.items():
            tile = base64.b64encode(close_up(jpeg, area, 1400)).decode()
            b = self._ollama(tile, BED_PROMPT, BedCloseUp)
            seen += f" Bed, {name}: {b.layer}."
            problem = BED_FAILURES.get(b.layer)
            reason = b.flat_plastic
            if problem == "torn_layer":
                second = self._ollama(tile, CONFIRM_PROMPT, Confirm)
                seen += f" Second opinion: {second.kind}."
                if second.kind != "torn bits":
                    continue
                reason = second.description
            if problem:
                return self._failed(problem, reason, seen)
        return first.model_copy(update={"seen": seen})

    @staticmethod
    def _failed(problem: str, reason: str, seen: str) -> Verdict:
        return Verdict(reason=reason, status="failing", problem=problem, confidence=CLOSE_UP_CONFIDENCE, seen=seen)

    def _ollama(self, image: str, prompt: str, form: type[BaseModel] = Answer):
        if form is Answer:
            image = enlarge(image)
        r = httpx.post(f"{self.ollama_url}/api/chat", timeout=180, json={
            "model": self.model,
            "stream": False,
            "think": False,
            "keep_alive": "10m",
            "format": form.model_json_schema(),
            "options": {"temperature": 0},
            "messages": [{"role": "user", "content": prompt, "images": [image]}],
        })
        r.raise_for_status()
        return form.model_validate_json(r.json()["message"]["content"])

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
