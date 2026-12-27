"use client";
import { useState, type FormEvent } from "react";
import type { Settings, Status } from "@/lib/types";

const AI: [string, string][] = [
  ["ollama", "On this Mac (free)"], ["anthropic", "Claude"], ["openai", "OpenAI"], ["google", "Gemini"],
];
const EVERY: [number, string][] = [[30, "30 seconds"], [60, "1 minute"], [120, "2 minutes"], [300, "5 minutes"]];

export function SettingsForm({ status, save }: { status: Status; save: (s: Settings) => Promise<void> }) {
  const current: Settings = { ...status.settings!, provider: status.provider! };
  const [draft, setDraft] = useState<Settings | null>(null); // null shows what the guard uses now
  const [note, setNote] = useState("");
  const v = draft ?? current;
  const set = (change: Partial<Settings>) => {
    setNote("");
    setDraft({ ...v, ...change });
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await save(v);
      setNote("Changes saved. The guard uses them from its next check.");
      setTimeout(() => setDraft((d) => (d === v ? null : d)), 4000); // by then the guard has picked them up
    } catch (err) {
      setNote(err instanceof Error ? err.message : "Not saved. Try again.");
    }
  };
  const every = EVERY.some(([s]) => s === v.interval_s) ? EVERY : [...EVERY, [v.interval_s, `${v.interval_s} seconds`] as [number, string]];

  return (
    <details className="settings">
      <summary>Settings</summary>
      <form onSubmit={submit}>
        <label>
          Take a photo every
          <select value={v.interval_s} onChange={(e) => set({ interval_s: +e.target.value })}>
            {every.map(([s, t]) => <option key={s} value={s}>{t}</option>)}
          </select>
        </label>
        <label>
          Bad photos in a row before an alert
          <select value={v.bad_checks_needed} onChange={(e) => set({ bad_checks_needed: +e.target.value })}>
            {[1, 2, 3, 4, 5].map((n) => <option key={n}>{n}</option>)}
          </select>
        </label>
        <label>
          <span>How sure the AI must be: <output>{v.min_confidence}%</output></span>
          <input type="range" min={40} max={95} step={5} value={v.min_confidence} onChange={(e) => set({ min_confidence: +e.target.value })} />
          <small>Lower catches more problems. Higher gives fewer false alarms.</small>
        </label>
        <label>
          Who looks at the photos
          <select value={v.provider} onChange={(e) => set({ provider: e.target.value })}>
            {AI.map(([id, name]) => {
              const ready = status.providers?.includes(id);
              return <option key={id} value={id} disabled={!ready}>{name}{ready ? "" : " (needs an API key on the Mac)"}</option>;
            })}
          </select>
          {v.provider !== "ollama" && <small>Every photo is sent to this company, and each check costs money.</small>}
        </label>
        <button className="main" disabled={!draft}>Save changes</button>
        <p role="status">{note}</p>
      </form>
    </details>
  );
}
