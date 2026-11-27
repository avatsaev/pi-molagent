// Permanent checks of the skills: one per fixed problem, so a fix cannot come back unnoticed.
//   node test/skills/run.mjs              every skill
//   node test/skills/run.mjs <skill>...   the named skills
import { readdirSync, existsSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const HERE = dirname(fileURLToPath(import.meta.url));
const wanted = process.argv.slice(2);
const skills = readdirSync(HERE, { withFileTypes: true })
  .filter(d => d.isDirectory() && existsSync(join(HERE, d.name, "check.mjs")))
  .map(d => d.name)
  .filter(s => wanted.length === 0 || wanted.includes(s))
  .sort();
const unknown = wanted.filter(s => !skills.includes(s));
if (unknown.length) {
  console.log(`no checks for: ${unknown.join(", ")}`);
  process.exit(2);
}
let failed = 0;
for (const s of skills) {
  console.log(`${s}`);
  const r = spawnSync(process.execPath, [join(HERE, s, "check.mjs")], { encoding: "utf8" });
  process.stdout.write(r.stdout ?? "");
  process.stderr.write(r.stderr ?? "");
  if (r.status !== 0) failed++;
}
console.log(`${skills.length - failed} of ${skills.length} skills passed`);
process.exit(failed ? 1 : 0);
