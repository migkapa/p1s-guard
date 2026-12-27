"use client";
import { useEffect, useState } from "react";
import type { Status } from "@/lib/types";

const STATES: Record<string, string> = {
  RUNNING: "Printing", PAUSE: "Paused", FINISH: "Finished", FAILED: "Failed or stopped", IDLE: "Idle", PREPARE: "Getting ready", SLICING: "Getting ready",
};
const AI: Record<string, string> = { ollama: "On this Mac", anthropic: "Claude", openai: "OpenAI", google: "Gemini" };

function left(minutes: number): string {
  const h = Math.floor(minutes / 60);
  return h ? `${h} h ${minutes % 60} min` : `${minutes} min`;
}

/** The printer's status, drawn like the P1S's own little screen. */
export function Panel({ status, down }: { status: Status | null; down: boolean }) {
  const [now, setNow] = useState(0);
  useEffect(() => {
    const tick = () => setNow(Date.now() / 1000);
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, []);

  const p = status?.progress;
  const rows: [string, string][] = [];
  if (status && !down) {
    rows.push(["Printer", STATES[status.printer ?? ""] ?? status.printer ?? "Not connected"]);
    if (p?.file) rows.push(["File", p.file]);
    if (p?.layers) rows.push(["Layer", `${p.layer ?? 0} of ${p.layers}`]);
    if (status.printer === "RUNNING" && p?.minutes_left != null) rows.push(["Time left", left(p.minutes_left)]);
    const wait = Math.max(0, Math.round((status.next_check ?? 0) - now));
    if (status.watching) rows.push(["Next check", status.checking ? "Now" : `${wait} s`]);
    rows.push(["AI", `${AI[status.provider ?? ""] ?? status.provider} (${status.model})`]);
  }
  return (
    <section className="panel" aria-label="Printer">
      {rows.length ? (
        <dl>
          {rows.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd title={v}>{v}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p>No signal</p>
      )}
      {!down && p?.percent != null && (
        <div className="bar" role="progressbar" aria-label="Print progress" aria-valuenow={p.percent} aria-valuemin={0} aria-valuemax={100}>
          <span style={{ width: `${p.percent}%` }} />
        </div>
      )}
    </section>
  );
}
