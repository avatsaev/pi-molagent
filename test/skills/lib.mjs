// Shared helpers for the permanent checks of the skills (test/skills/<skill>/check.mjs).
import { spawnSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

export const PKG = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const results = [];

export function check(id, what, fn) {
  try {
    const detail = fn();
    results.push({ id, what, ok: true, detail: detail ?? "" });
  } catch (err) {
    results.push({ id, what, ok: false, detail: err.message });
  }
}

export const assert = (cond, msg) => { if (!cond) throw new Error(msg); };

/** Run a command; returns { code, out, err }. */
export function run(cmd, args, env = {}) {
  const r = spawnSync(cmd, args, { encoding: "utf8", env: { ...process.env, ...env }, timeout: 120000 });
  return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" };
}

export const tempDir = (tag) => mkdtempSync(join(tmpdir(), `molagent-${tag}-`));

export function report() {
  for (const r of results) {
    console.log(`  ${r.ok ? "PASS" : "FAIL"}  ${r.id}  ${r.what}${r.ok ? "" : "  -- " + r.detail}`);
  }
  const failed = results.filter(r => !r.ok).length;
  console.log(`  ${results.length - failed} passed, ${failed} failed`);
  process.exitCode = failed ? 1 : 0;
}
