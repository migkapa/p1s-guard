// Reads and writes the files the Python guard shares with this app.
// config.toml, which holds the printer's access code, is never opened here.
import { copyFile, mkdir, readFile, readdir, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import type { Check, Feedback, Settings, Status } from "./types.ts";

const root = () => process.env.GUARD_DIR ?? path.resolve(process.cwd(), "..");
const file = (...parts: string[]) => path.join(/* turbopackIgnore: true */ root(), ...parts);

export const isId = (id: string) => /^\d{8}-\d{6}-\d{6}$/.test(id);
const FEEDBACK: Feedback[] = ["right", "false_alarm", "missed"];
export const isFeedback = (v: unknown): v is Feedback => FEEDBACK.includes(v as Feedback);

const LIMITS = { interval_s: [20, 600], bad_checks_needed: [1, 5], min_confidence: [40, 95] } as const;
const PROVIDERS = ["ollama", "anthropic", "openai", "google"];

async function readJson(p: string): Promise<Record<string, unknown> | null> {
  try {
    const v = JSON.parse(await readFile(p, "utf8"));
    return v && typeof v === "object" && !Array.isArray(v) ? v : null;
  } catch {
    return null; // missing, or caught halfway through being written
  }
}

async function writeWhole(p: string, text: string) {
  await mkdir(path.dirname(p), { recursive: true });
  const tmp = `${p}.${process.pid}.${Math.random().toString(36).slice(2)}.tmp`;
  await writeFile(tmp, text);
  await rename(tmp, p);
}

export async function getStatus(): Promise<Status> {
  const s = await readJson(file("state", "status.json"));
  const fresh = typeof s?.updated === "number" && Date.now() / 1000 - s.updated < 10;
  return s && fresh ? ({ ...s, running: true } as Status) : { running: false };
}

function idTime(id: string): number {
  const [, y, mo, d, h, mi, s] = id.match(/^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)/)!.map(Number);
  return new Date(y, mo - 1, d, h, mi, s).getTime() / 1000;
}

async function names(folder: string): Promise<string[]> {
  try {
    return (await readdir(file(folder))).filter((n) => n.endsWith(".json")).map((n) => n.slice(0, -5)).filter(isId);
  } catch {
    return [];
  }
}

export async function getChecks(limit = 60): Promise<{ checks: Check[]; notable: Check[] }> {
  const marked = new Set(await names("feedback"));
  const ids = [...new Set([...(await names("history")), ...marked])].sort().reverse();
  const all = await Promise.all(
    ids.map(async (id): Promise<Check | null> => {
      const saved = marked.has(id) ? await readJson(file("feedback", `${id}.json`)) : null;
      const c = (await readJson(file("history", `${id}.json`))) ?? saved;
      if (!c || typeof c.status !== "string") return null;
      return { at: idTime(id), ...c, id, feedback: saved?.feedback } as Check;
    }),
  );
  const good = all.filter((c) => c !== null);
  return {
    checks: good.slice(0, limit),
    notable: good.filter((c) => c.status === "failing" || c.alerted || c.feedback).slice(0, 40),
  };
}

export async function getPhoto(id: string): Promise<Buffer | null> {
  if (!isId(id)) return null;
  for (const folder of ["history", "feedback"]) {
    try {
      return await readFile(file(folder, `${id}.jpg`));
    } catch {}
  }
  return null;
}

/** Keeps a copy of the photo with your answer, because history/ drops old photos. */
export async function setFeedback(id: string, feedback: Feedback): Promise<boolean> {
  if (!isId(id)) return false;
  const saved = file("feedback", `${id}.json`);
  const check = (await readJson(file("history", `${id}.json`))) ?? (await readJson(saved));
  if (!check) return false;
  await mkdir(file("feedback"), { recursive: true });
  await copyFile(file("history", `${id}.jpg`), file("feedback", `${id}.jpg`)).catch(() => {});
  await writeWhole(saved, JSON.stringify({ ...check, feedback }, null, 1));
  return true;
}

export async function clearFeedback(id: string) {
  if (!isId(id)) return;
  // The photo stays if history/ no longer has it; otherwise only our own copy goes.
  if (await readJson(file("history", `${id}.json`))) {
    await rm(file("feedback", `${id}.json`), { force: true });
    await rm(file("feedback", `${id}.jpg`), { force: true });
    return;
  }
  const saved = await readJson(file("feedback", `${id}.json`));
  if (saved) await writeWhole(file("feedback", `${id}.json`), JSON.stringify({ ...saved, feedback: undefined }));
}

export function parseSettings(v: unknown): Settings | null {
  if (!v || typeof v !== "object") return null;
  const o = v as Record<string, unknown>;
  for (const [k, [low, high]] of Object.entries(LIMITS)) {
    const n = o[k];
    if (!Number.isInteger(n) || (n as number) < low || (n as number) > high) return null;
  }
  if (!PROVIDERS.includes(o.provider as string)) return null;
  const { interval_s, bad_checks_needed, min_confidence, provider } = o as Settings;
  return { interval_s, bad_checks_needed, min_confidence, provider };
}

export const saveSettings = (s: Settings) => writeWhole(file("state", "settings.json"), JSON.stringify(s, null, 1));
export const askForCheck = () => writeWhole(file("state", "check-now"), "");
