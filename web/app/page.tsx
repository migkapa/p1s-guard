"use client";
import { useCallback, useEffect, useState } from "react";
import type { Check, Feedback, Status } from "@/lib/types";
import { Layers } from "./layers";
import { Panel } from "./panel";
import { SettingsForm } from "./settings-form";
import { clock, headline, problemName } from "./words";

async function send(url: string, method: string, body?: unknown) {
  const r = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) throw new Error((await r.json().catch(() => null))?.error ?? "That didn't work. Try again.");
}

export default function Page() {
  const [status, setStatus] = useState<Status | null>(null);
  const [checks, setChecks] = useState<Check[]>([]);
  const [notable, setNotable] = useState<Check[]>([]);
  const [picked, setPicked] = useState<string | null>(null); // null follows the newest photo
  const [lost, setLost] = useState(false);
  const [message, setMessage] = useState("");
  const [asked, setAsked] = useState<{ newest?: string; trouble?: string; at: number } | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [s, c] = await Promise.all(
        ["/api/status", "/api/checks"].map(async (u) => {
          const r = await fetch(u, { cache: "no-store", signal: AbortSignal.timeout(8000) });
          if (!r.ok) throw new Error();
          return r.json();
        }),
      );
      setStatus(s);
      setChecks(c.checks);
      setNotable(c.notable);
      setLost(false);
    } catch {
      setLost(true);
    }
  }, []);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    let over = false;
    let first = true; // load once even in a background tab, then only while visible
    const loop = async () => {
      if (first || !document.hidden) await refresh();
      first = false;
      if (!over) timer = setTimeout(loop, 3000);
    };
    loop();
    const back = () => !document.hidden && refresh();
    document.addEventListener("visibilitychange", back);
    return () => {
      over = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", back);
    };
  }, [refresh]);

  const newest = checks[0];
  useEffect(() => {
    if (!asked) return;
    const old = Date.now() - asked.at;
    const answered = newest?.id !== asked.newest || (old > 4000 && !!status?.trouble && !status.checking);
    if (answered || old > 200_000) setAsked(null);
  }, [asked, newest, status]);

  const shown = [...checks, ...notable].find((c) => c.id === picked) ?? newest;
  const old = shown && shown.id !== newest?.id;
  const down = lost || status?.running === false;

  const act = async (work: () => Promise<void>) => {
    setMessage("");
    try {
      await work();
      await refresh();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "That didn't work. Try again.");
    }
  };
  const answer = (c: Check, f: Feedback) =>
    act(() => send(`/api/checks/${c.id}/feedback`, c.feedback === f ? "DELETE" : "PUT", { feedback: f }));
  const checkNow = () =>
    act(async () => {
      await send("/api/check-now", "POST");
      setPicked(null);
      setAsked({ newest: newest?.id, trouble: status?.trouble, at: Date.now() });
    });

  const head = headline(status, newest, lost);
  const busy = !!asked || !!status?.checking;

  return (
    <main>
      <header className={`headline ${head.tone}`} aria-live="polite">
        <h1>{head.title}</h1>
        <p>{head.detail}</p>
      </header>

      <section className="view" aria-label="Photo and past checks">
        <figure>
          {shown ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={`/api/photos/${shown.id}`} alt={`Inside the printer at ${clock(shown.at)}. ${shown.reason}`} />
          ) : (
            <div className="empty">{status ? "No photos yet. Take the first one below." : ""}</div>
          )}
        </figure>
        <Layers checks={checks} selected={shown?.id} onPick={(id) => setPicked(id === newest?.id ? null : id)} />
      </section>

      <section className="under">
        <div className="verdict">
          {shown && (
            <>
              <p className="when">
                {clock(shown.at)}
                {shown.layer ? `, layer ${shown.layer} of ${shown.layers}` : ""}
                {old && <button className="link" onClick={() => setPicked(null)}>Back to the latest photo</button>}
              </p>
              <p className="reason">{shown.reason}</p>
              {shown.seen && <p className="seen">{shown.seen}</p>}
              <p className="sure">
                <span className={`chip ${shown.status}`}>{problemName(shown)}</span> {shown.confidence}% sure
                {shown.alerted ? ", alert sent" : ""}
              </p>
              <div className="answers" role="group" aria-label="Was the AI right?">
                <button aria-pressed={shown.feedback === "right"} onClick={() => answer(shown, "right")}>
                  That&rsquo;s right
                </button>
                {shown.status === "failing" ? (
                  <button aria-pressed={shown.feedback === "false_alarm"} onClick={() => answer(shown, "false_alarm")}>
                    False alarm
                  </button>
                ) : (
                  <button aria-pressed={shown.feedback === "missed"} onClick={() => answer(shown, "missed")}>
                    Missed a problem
                  </button>
                )}
              </div>
            </>
          )}
          <button className="main" onClick={checkNow} disabled={busy || down || !status}>
            {busy ? "Checking the photo…" : "Take a photo now"}
          </button>
          {message && <p className="error" role="alert">{message}</p>}
        </div>
        <Panel status={status} down={down} />
      </section>

      <section className="notable">
        <h2>Problems and your answers</h2>
        {notable.length ? (
          <ul>
            {notable.map((c) => (
              <li key={c.id}>
                <button
                  aria-current={shown?.id === c.id}
                  onClick={() => {
                    setPicked(c.id);
                    window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
                  }}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={`/api/photos/${c.id}`} alt="" loading="lazy" />
                  <strong>{problemName(c)}</strong>
                  <span>{clock(c.at)}</span>
                  {c.feedback && (
                    <span>You said: {{ right: "that's right", false_alarm: "false alarm", missed: "missed a problem" }[c.feedback]}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p>Nothing yet. Checks that look like a failure, and checks you answer, are kept here.</p>
        )}
      </section>

      {status?.settings && !down && <SettingsForm status={status} save={(s) => send("/api/settings", "PUT", s)} />}
    </main>
  );
}
