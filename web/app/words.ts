import type { Check, Status } from "@/lib/types";

const PROBLEMS: Record<string, string> = {
  spaghetti: "Spaghetti", detached: "Part came loose", blob: "Blob on the nozzle", layer_shift: "Layers shifted",
  warping: "Corners lifting", torn_layer: "Torn layer", no_extrusion: "Printing in the air", other: "Looks wrong", none: "Looks wrong",
};

export function problemName(c: Check): string {
  if (c.status === "failing") return PROBLEMS[c.problem] ?? "Looks wrong";
  return { ok: "Looks fine", no_print: "No print seen", unclear: "Can't tell" }[c.status];
}

export function clock(at: number): string {
  const d = new Date(at * 1000);
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (d.toDateString() === new Date().toDateString()) return time;
  return `${d.toLocaleDateString([], { month: "short", day: "numeric" })}, ${time}`;
}

export type Tone = "calm" | "good" | "bad" | "warn";

export function headline(s: Status | null, newest: Check | undefined, lost: boolean): { title: string; detail: string; tone: Tone } {
  if (lost) return { tone: "warn", title: "Can't reach the Mac", detail: "Check that it's awake and you're on the home Wi-Fi." };
  if (!s) return { tone: "calm", title: "Connecting", detail: "Asking the guard what it sees." };
  if (!s.running) return { tone: "warn", title: "The guard is not running", detail: "Your print isn't being watched. Start the guard on the Mac." };
  if (s.trouble) return { tone: "warn", title: s.watching ? "The guard can't see the print" : "The last photo didn't work", detail: s.trouble };
  if (s.watching && !s.printer_linked)
    return { tone: "warn", title: "No word from the printer", detail: "The guard is still checking photos. Is the printer on?" };
  if (s.watching) {
    const recent = newest && Date.now() / 1000 - newest.at < 900 ? newest : undefined;
    if (recent?.status === "failing" && recent.confidence >= (s.settings?.min_confidence ?? 0))
      return { tone: "bad", title: "This print looks wrong", detail: "Look at the photo. To stop it, use Bambu Handy or the printer." };
    if (recent?.status === "ok") return { tone: "good", title: "The print looks fine", detail: "You'll get an alert if that changes." };
    if (recent?.status === "no_print")
      return { tone: "calm", title: "Watching, but the AI doesn't see a part", detail: "That's common with thin first layers. Look at the photo yourself until it does." };
    return { tone: "good", title: "Watching the print", detail: "You'll get an alert if something looks wrong." };
  }
  if (s.printer === "PAUSE") return { tone: "warn", title: "The print is paused", detail: "The guard starts again when printing does." };
  if (s.printer === "FAILED") return { tone: "bad", title: "The last print failed or was stopped", detail: "The guard starts again with the next print." };
  if (s.printer === "PREPARE" || s.printer === "SLICING") return { tone: "calm", title: "Getting ready to print", detail: "The guard starts when printing does." };
  return { tone: "calm", title: "Nothing is printing", detail: "The guard starts by itself with your next print." };
}
