// The update tests alone (test/updates/p6.mjs, which runs p6_fix.mjs): each check's line as it ends, then the totals.
// node test/updates/run.mjs [<package root>]   (default: this file's package). Exit 1 when a check fails.
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PKG = resolve(process.argv[2] ?? join(fileURLToPath(new URL(".", import.meta.url)), "..", ".."));
let pass = 0, fail = 0;
const check = (id, what, fn) => {
  try {
    const detail = fn();
    pass++;
    console.log(`  PASS  ${id}  ${what.slice(0, 110)}${detail ? `\n        → ${String(detail).slice(0, 300)}` : ""}`);
  } catch (err) {
    fail++;
    console.log(`  FAIL  ${id}  ${what.slice(0, 110)}\n        ✗ ${String(err?.message ?? err).slice(0, 600)}`);
  }
};
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
const t0 = Date.now();
try { await (await import("./p6.mjs")).run({ check, assert, PKG, renderDoctorReport: null }); }
catch (e) { check("A120-A137", "the update tests ran", () => { throw e; }); }
console.log(`\n  ${pass} passed, ${fail} failed (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
process.exitCode = fail ? 1 : 0;
