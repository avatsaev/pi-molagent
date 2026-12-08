// The release checks alone (test/release/check.mjs): each check's line as it ends, then the totals.
// node --experimental-strip-types test/release/run.mjs [<package root>]   (default: this file's package). Exit 1 when a check fails.
import { cpSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const PKG = resolve(process.argv[2] ?? join(fileURLToPath(new URL(".", import.meta.url)), "..", ".."));
const MIRROR = mkdtempSync(join(tmpdir(), "molagent-rel-"));
for (const f of readdirSync(join(PKG, "extension")).filter(f => f.endsWith(".ts"))) {
  const src = readFileSync(join(PKG, "extension", f), "utf8")
    .replace(/from "\.\/([a-z-]+)\.js"/g, 'from "./$1.mts"')
    .replace(/from "\.\.\/lib\/([a-z_]+)\.mjs"/g, (_, n) => `from "${pathToFileURL(join(PKG, "lib", `${n}.mjs`)).href}"`);
  writeFileSync(join(MIRROR, f.replace(/\.ts$/, ".mts")), src);
}
cpSync(join(PKG, "node_modules"), join(MIRROR, "node_modules"), { recursive: true, dereference: false, force: true });
const { loadConfig } = await import(join(MIRROR, "config.mts"));

let pass = 0, fail = 0;
const check = (id, what, fn) => {
  try {
    const detail = fn();
    pass++;
    console.log(`  PASS  ${id}  ${what.slice(0, 110)}${detail ? `\n        → ${String(detail).slice(0, 300)}` : ""}`);
  } catch (err) {
    fail++;
    console.log(`  FAIL  ${id}  ${what.slice(0, 110)}\n        ✗ ${String(err?.message ?? err).slice(0, 900)}`);
  }
};
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
const t0 = Date.now();
try { await (await import("./check.mjs")).run({ check, assert, PKG, MIRROR, loadConfig }); }
catch (e) { check("A240-A263", "the release checks ran", () => { throw e; }); }
rmSync(MIRROR, { recursive: true, force: true });
console.log(`\n  ${pass} passed, ${fail} failed (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
process.exitCode = fail ? 1 : 0;
