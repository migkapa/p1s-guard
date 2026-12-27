"use client";
import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import type { Check } from "@/lib/types";
import { clock, problemName } from "./words";

/** Past checks as printed layers: newest on top, wider when the AI was surer. */
export function Layers({ checks, selected, onPick }: { checks: Check[]; selected?: string; onPick: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  if (!checks.length) return <div className="layers" aria-hidden />;
  const index = Math.max(0, checks.findIndex((c) => c.id === selected));
  const current = checks[index];

  const pickAt = (e: PointerEvent) => {
    const rows = [...box.current!.children] as HTMLElement[];
    const hit = rows.findIndex((r) => e.clientY <= r.getBoundingClientRect().bottom);
    onPick(checks[hit < 0 ? rows.length - 1 : hit].id);
  };
  const onKey = (e: KeyboardEvent) => {
    const to = { ArrowDown: index + 1, ArrowLeft: index + 1, ArrowUp: index - 1, ArrowRight: index - 1, Home: checks.length - 1, End: 0 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    onPick(checks[Math.min(checks.length - 1, Math.max(0, to))].id);
  };

  return (
    <div
      ref={box}
      className="layers"
      role="slider"
      tabIndex={0}
      aria-orientation="vertical"
      aria-label="Past checks, newest at the top"
      aria-valuemin={1}
      aria-valuemax={checks.length}
      aria-valuenow={checks.length - index}
      aria-valuetext={`${clock(current.at)}, ${problemName(current)}`}
      onKeyDown={onKey}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        pickAt(e);
      }}
      onPointerMove={(e) => e.buttons && pickAt(e)}
    >
      {checks.map((c, i) => (
        <i key={c.id} className={`${c.status} ${i === index ? "on" : ""}`}>
          <b style={{ width: `${Math.max(25, c.confidence)}%` }} />
        </i>
      ))}
    </div>
  );
}
