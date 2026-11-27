// Shared helpers for the permanent checks of the skills (test/skills/<skill>/check.mjs).
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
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

/** Tiny fixtures shared by the checks: test/skills/fixtures/<name>. */
export const fixture = (name) => join(PKG, "test", "skills", "fixtures", name);

/** Atoms { id, name, x, y, z, type, resid, q } and bonds { a, b, order } of a mol2 file. */
export function readMol2(path) {
  const atoms = [], bonds = [];
  let sec = "";
  for (const raw of readFileSync(path, "utf8").split("\n")) {
    const line = raw.replace(/\r$/, "");
    if (line.startsWith("@<TRIPOS>")) { sec = line.slice(9).trim(); continue; }
    const p = line.trim().split(/\s+/);
    if (sec === "ATOM" && p.length >= 6) {
      atoms.push({ id: +p[0], name: p[1], x: +p[2], y: +p[3], z: +p[4], type: p[5],
                   resid: p.length > 6 ? +p[6] : 1, q: p.length > 8 ? +p[8] : null });
    } else if (sec === "BOND" && p.length >= 4) {
      bonds.push({ a: +p[1], b: +p[2], order: p[3] });
    }
  }
  return { atoms, bonds };
}

const sub = (p, q) => [p.x - q.x, p.y - q.y, p.z - q.z];
const dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
export const dist = (p, q) => Math.sqrt(dot(sub(p, q), sub(p, q)));
/** Angle p-q-r in degrees. */
export function angle(p, q, r) {
  const u = sub(p, q), v = sub(r, q);
  return Math.acos(Math.max(-1, Math.min(1, dot(u, v) / Math.sqrt(dot(u, u) * dot(v, v))))) * 180 / Math.PI;
}
/** Signed volume of (a - c, b - c, d - c): its sign tells the configuration at c. */
export function volume(c, a, b, d) {
  const u = sub(a, c), v = sub(b, c), w = sub(d, c);
  return u[0] * (v[1] * w[2] - v[2] * w[1]) - u[1] * (v[0] * w[2] - v[2] * w[0]) + u[2] * (v[0] * w[1] - v[1] * w[0]);
}

export function report() {
  for (const r of results) {
    console.log(`  ${r.ok ? "PASS" : "FAIL"}  ${r.id}  ${r.what}${r.ok ? "" : "  -- " + r.detail}`);
  }
  const failed = results.filter(r => !r.ok).length;
  console.log(`  ${results.length - failed} passed, ${failed} failed`);
  process.exitCode = failed ? 1 : 0;
}
