import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { beforeEach, test } from "node:test";
import { isHomeHost, isOwnPage } from "./hosts.ts";
import * as s from "./store.ts";

const ID = "20261226-140632-627789";
let dir: string;
const put = (p: string, v: unknown) => {
  mkdirSync(path.dirname(path.join(dir, p)), { recursive: true });
  writeFileSync(path.join(dir, p), typeof v === "string" ? v : JSON.stringify(v));
};
beforeEach(() => {
  dir = mkdtempSync(path.join(tmpdir(), "guard-"));
  process.env.GUARD_DIR = dir;
  put(`history/${ID}.json`, { status: "ok", problem: "none", confidence: 90, reason: "fine" });
  put(`history/${ID}.jpg`, "photo");
});

test("an old status means the guard is not running", async () => {
  assert.deepEqual(await s.getStatus(), { running: false });
  put("state/status.json", { updated: Date.now() / 1000 - 60, printer: "RUNNING" });
  assert.deepEqual(await s.getStatus(), { running: false });
  put("state/status.json", { updated: Date.now() / 1000, printer: "RUNNING" });
  assert.equal((await s.getStatus()).running, true);
});

test("photo names can't reach other files", async () => {
  put("config.toml", "secret");
  assert.equal(await s.getPhoto("../config.toml"), null);
  assert.equal(await s.getPhoto(`../history/${ID}`), null);
  assert.equal(String(await s.getPhoto(ID)), "photo");
});

test("a half-written check is skipped", async () => {
  put("history/20261226-150000-000000.json", '{"status": "o');
  assert.deepEqual((await s.getChecks()).checks.map((c) => c.id), [ID]);
});

test("an answer survives the guard dropping the old photo", async () => {
  assert.equal(await s.setFeedback(ID, "missed"), true);
  rmSync(path.join(dir, "history"), { recursive: true });
  const { notable } = await s.getChecks();
  assert.equal(notable[0].feedback, "missed");
  assert.equal(String(await s.getPhoto(ID)), "photo");
  await s.clearFeedback(ID);
  assert.equal(String(await s.getPhoto(ID)), "photo", "the only copy is kept");
});

test("taking an answer back removes only our copy", async () => {
  await s.setFeedback(ID, "right");
  await s.clearFeedback(ID);
  assert.equal(existsSync(path.join(dir, "feedback", `${ID}.jpg`)), false);
  assert.equal(String(await s.getPhoto(ID)), "photo");
  assert.equal(await s.setFeedback("20200101-000000-000000", "right"), false);
});

test("settings are checked", () => {
  const good = { interval_s: 60, bad_checks_needed: 2, min_confidence: 70, provider: "ollama" };
  assert.deepEqual(s.parseSettings({ ...good, access_code: "x" }), good);
  for (const bad of [null, {}, { ...good, interval_s: 1 }, { ...good, min_confidence: "70" }, { ...good, provider: "x" }])
    assert.equal(s.parseSettings(bad), null);
});

test("only home addresses and this page are accepted", () => {
  for (const h of ["localhost:3100", "192.168.1.50:3100", "my-mac.local:3100", "[::1]:3100"]) assert.ok(isHomeHost(h), h);
  for (const h of [null, "evil.com", "evil.com:3100", "local", "192.168.1.50.evil.com"]) assert.ok(!isHomeHost(h), String(h));
  assert.ok(isOwnPage("http://my-mac.local:3100", "my-mac.local:3100"));
  assert.ok(!isOwnPage("http://evil.com", "my-mac.local:3100"));
  assert.ok(!isOwnPage(null, "my-mac.local:3100"));
});
