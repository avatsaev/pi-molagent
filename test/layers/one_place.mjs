// One fact, one place (A282): no sentence of 8 words or more of the package's rule files (AGENTS.md, a pack's README,
// a pack's references/) stands in a second file the AI reads as instructions (those, every SKILL.md and a skill's
// references/). The files a script reads (a skill's data/), examples/ and tests/ are left out; so is the mark molagent
// fills with a pack's skills. Exact repeats only, after markdown marks, case and spacing are evened out: a rule said
// again in other words is not found. Run from test/acceptance.mjs with its check and assert.
import { readFileSync, readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { pathToFileURL } from "node:url";

const MIN_WORDS = 8;

/** The sentences of a text of MIN_WORDS words or more, evened out. */
export function sentences(text) {
  return text.replace(/[`*_#>|]/g, " ").toLowerCase().split(/(?<=[.!?;:])\s+|\n+/)
    .map(s => s.replace(/\s+/g, " ").trim().replace(/^[-. ]+|[-. ]+$/g, ""))
    .filter(s => s.split(" ").length >= MIN_WORDS);
}

/** The package's instruction files: [{ path, rule }], rule true for AGENTS.md and a pack's README or references/. */
export function instructionFiles(pkg) {
  const walk = d => readdirSync(d, { withFileTypes: true }).flatMap(e =>
    e.isDirectory() ? (["examples", "tests", "data", "node_modules"].includes(e.name) ? [] : walk(join(d, e.name))) : [join(d, e.name)]);
  const md = walk(join(pkg, "packs")).filter(f => f.endsWith(".md"));
  const isRule = f => { const p = relative(pkg, f).split(sep); return p.length === 4 && p[3] === "README.md" || p.length === 5 && p[3] === "references"; };
  return [{ path: join(pkg, "AGENTS.md"), rule: true }, ...md.map(f => ({ path: f, rule: isRule(f) }))];
}

/** The sentences of a rule file that stand in another instruction file: [{ sentence, files }]. */
export function repeats(pkg, mark) {
  const files = instructionFiles(pkg), seen = new Map(), skip = new Set(sentences(mark));
  for (const f of files) {
    for (const s of new Set(sentences(readFileSync(f.path, "utf8")))) {
      if (skip.has(s)) continue;
      if (!seen.has(s)) seen.set(s, []);
      seen.get(s).push(f);
    }
  }
  return [...seen].filter(([, fs]) => fs.length > 1 && fs.some(f => f.rule))
    .map(([s, fs]) => ({ sentence: s, files: fs.map(f => relative(pkg, f.path)) }));
}

export async function run({ check, assert, PKG }) {
  const LY = await import(pathToFileURL(join(PKG, "lib", "layers.mjs")).href);
  const found = repeats(PKG, LY.SKILLS_MARK);
  const n = instructionFiles(PKG), rules = n.filter(f => f.rule).length;
  check("A282", "one fact, one place: no sentence of 8 words or more of AGENTS.md, a pack's README or a pack's references/ stands in a second instruction file of the package (those, every SKILL.md, a skill's references/); the mark molagent fills is left out", () => {
    assert(rules >= 11 && n.length > rules, `the files: ${rules} rule files of ${n.length}`);
    assert(!found.length, found.map(r => `"${r.sentence.slice(0, 120)}" in ${r.files.join(", ")}`).join(" | "));
    return `${rules} rule files and ${n.length - rules} skill files: no sentence of a rule file stands twice`;
  });
}
