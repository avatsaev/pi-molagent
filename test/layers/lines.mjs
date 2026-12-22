// A skill's line in molagent's lists (A284): oneLine of lib/skill_map.mjs shows a description up to its first break,
// cut at ONE_LINE characters. Every skill of the package has an opening that fits whole, and the skill standard gives
// the same length. Run from test/acceptance.mjs with its check and assert.
import { readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { pathToFileURL } from "node:url";

export async function run({ check, assert, PKG }) {
  const SM = await import(pathToFileURL(join(PKG, "lib", "skill_map.mjs")).href);
  const walk = d => readdirSync(d, { withFileTypes: true }).flatMap(e =>
    e.isDirectory() ? (e.name === "node_modules" ? [] : walk(join(d, e.name))) : e.name === "SKILL.md" ? [join(d, e.name)] : []);
  const skills = walk(join(PKG, "packs"));
  const cut = skills.map(f => ({ f, line: SM.oneLine((readFileSync(f, "utf8").match(/^description:\s*(.*)$/m) ?? [])[1]) }))
    .filter(s => !s.line || s.line.endsWith("…"));
  const standard = readFileSync(join(PKG, "packs", "molagent", "skills", "skill-standard", "references", "standard.md"), "utf8");
  check("A284", "every skill of the package shows its whole opening in molagent's lists (no line cut at ONE_LINE), and the skill standard gives that length", () => {
    assert(skills.length >= 40, `the skills: ${skills.length}`);
    assert(!cut.length, cut.map(s => `${relative(PKG, s.f)}: ${s.line || "(no description)"}`).join(" | "));
    assert(standard.includes(`at most ${SM.ONE_LINE} characters what the skill does`), `references/standard.md does not give ${SM.ONE_LINE} characters for a description's opening`);
    return `${skills.length} skills, each line whole; the standard gives ${SM.ONE_LINE} characters`;
  });
}
