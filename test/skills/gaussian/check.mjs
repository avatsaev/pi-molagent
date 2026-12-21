// the gaussian pack: the skills its README routes to exist under their folder names; every line the README and its
// references/ quote is in its source; every references/ file it names exists; the README ends with the mark molagent
// fills with the pack's skills.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { PKG, check, assert, report, skillDir, skillNames } from "../lib.mjs";
import { listSkills } from "../../../lib/skills_view.mjs";

const NAME = "gaussian";
const DIR = join(PKG, "packs", "quantum-chemistry", NAME);
const refs = existsSync(join(DIR, "references")) ? readdirSync(join(DIR, "references")).filter(f => f.endsWith(".md")).sort() : [];
const texts = Object.fromEntries([["README.md", readFileSync(join(DIR, "README.md"), "utf8")],
  ...refs.map(f => [`references/${f}`, readFileSync(join(DIR, "references", f), "utf8")])]);
const all = Object.values(texts).join("\n");

// Every line the skill quotes, with its source: a file of the package, or the documentation page that was read.
// SELF: the README's own command; check gaussian-4 holds the keys it reads to the config schema.
const KNOW = "steering/knowledge/gaussian.md", SELF = "README.md";
const SCAN = "packs/quantum-chemistry/gaussian/gaussian-scan/scripts/scan_workflow.py";
const PARSE = "packs/quantum-chemistry/gaussian/gaussian-parse-output/scripts/parse_output.py";
const TOOLS = "tools/gaussian.md";
const QUOTED = [
  ...["%oldchk=previous.chk", "%chk=new.chk", "%nprocshared=32", "%mem=50GB", "#p <route> Geom=Checkpoint Guess=Read",
      "D 2 5 6 9 S 36 10.000"].map(t => ({ t, src: KNOW, block: true })),
  { t: "python3 -c 'import json, os; b = json.load(open(os.environ[\"MOLAGENT_EFFECTIVE_CONFIG\"])).get(\"binaries\", {}); print(\"binaries.gaussian_module =\", b.get(\"gaussian_module\")); print(\"binaries.gaussian =\", b.get(\"gaussian\"))'", src: SELF, block: true },
  { t: "SCF Done:", src: KNOW },
  { t: "Optimization completed", src: KNOW },
  { t: "Normal termination of Gaussian", src: PARSE },
  { t: "Error termination", src: PARSE },
  { t: "Wanted a floating point number as input.", src: SCAN },
  { t: "Permission denied", src: TOOLS },
  { t: "g16: command not found", src: TOOLS },
  { t: "Gaussian 16", src: TOOLS },
  { t: "Geom=AllCheck", src: "https://gaussian.com/geom/" },
  { t: "Opt=Restart", src: "https://gaussian.com/opt/" },
  { t: "Opt=ModRedundant", src: "https://gaussian.com/opt/" },
];

/** The lines of the code blocks of a markdown text. */
function blockLines(text) {
  const out = [];
  let indent = -1;
  for (const ln of text.split("\n")) {
    const fence = /^( *)```/.exec(ln);
    if (fence) { indent = indent < 0 ? fence[1].length : -1; continue; }
    if (indent >= 0 && ln.trim()) out.push(ln.slice(Math.min(indent, ln.length - ln.trimStart().length)));
  }
  return out;
}

/** The names a routing table gives: the first word of each cell of its "skill" or "use instead" column. */
function routed(text) {
  const names = new Set();
  let col = -1;
  for (const ln of text.split("\n")) {
    const s = ln.trim();
    if (!s.startsWith("|")) { col = -1; continue; }
    const cells = s.slice(1, -1).split("|").map(c => c.trim());
    if (/^:?-{3,}/.test(cells[0])) continue;
    const h = cells.findIndex(c => c === "skill" || c === "use instead");
    if (h >= 0 && col < 0) { col = h; continue; }
    if (col >= 0) {
      const m = /^`?([a-z][a-z0-9]*(?:-[a-z0-9]+)+)\b/.exec(cells[col] ?? "");
      if (m && !/^(?:tools|references|the|none)\b/.test(m[1])) names.add(m[1]);
    }
  }
  return [...names];
}

check("gaussian-1", "every skill the routing tables name exists, spelled as its folder, and the README ends with the mark of the pack's skills", () => {
  const known = new Set(skillNames());
  const names = [...new Set(Object.values(texts).flatMap(routed))];
  const bad = names.filter(n => !known.has(n) || basename(skillDir(n)) !== n ||
    !new RegExp(`^name: ${n}$`, "m").test(readFileSync(join(skillDir(n), "SKILL.md"), "utf8")));
  assert(bad.length === 0, `not a skill folder of that name: ${bad.join(", ")}`);
  for (const [, s, f] of all.matchAll(/\$MOLAGENT_SKILLS\/([a-z0-9-]+)\/([\w./-]*\w)/g)) {
    assert(known.has(s) && existsSync(join(skillDir(s), f)), `path not found: $MOLAGENT_SKILLS/${s}/${f}`);
  }
  const MARK = "<the skills of this pack, with what each does, added by molagent when this file is read>";
  assert(texts["README.md"].trimEnd().endsWith(MARK), "the README does not end with the mark of the pack's skills");
  const pack = listSkills(PKG).filter(s => s.field === "quantum-chemistry" && s.pack === NAME).map(s => s.name);
  assert(pack.length >= 17, `pack: ${pack.join(", ")}`);
  return `${names.length} skills named; the mark at the end; ${pack.length} skills in the pack`;
});

check("gaussian-2", "every line of a code block is a quoted line with a source; every quoted line is in the skill and in its source file", () => {
  const listed = new Set(QUOTED.filter(q => q.block).map(q => q.t));
  const lines = Object.values(texts).flatMap(blockLines);
  const unlisted = lines.filter(l => !listed.has(l));
  assert(unlisted.length === 0, `code lines with no source: ${unlisted.map(l => JSON.stringify(l)).join("; ")}`);
  const notInSkill = QUOTED.filter(q => !all.includes(q.t)).map(q => q.t);
  assert(notInSkill.length === 0, `listed but not in the skill: ${notInSkill.join("; ")}`);
  let files = 0, gone = 0, docs = 0;
  const notInSource = [];
  for (const q of QUOTED) {
    if (q.src.startsWith("https://")) { docs++; continue; }
    const p = q.src === SELF ? join(DIR, SELF) : join(PKG, q.src);
    if (!existsSync(p)) { gone++; continue; }
    files++;
    // a code line char for char; an inline quote may wrap across lines in its source
    const text = readFileSync(p, "utf8"), flat = s => s.replace(/\s+/g, " ");
    if (!(q.block ? text.includes(q.t) : flat(text).includes(flat(q.t)))) notInSource.push(`${q.t} (${q.src})`);
  }
  assert(notInSource.length === 0, `not in its source: ${notInSource.join("; ")}`);
  return `${lines.length} code lines; ${QUOTED.length} quoted: ${files} found in their source file, ${docs} from a documentation page, ${gone} whose source file is gone`;
});

check("gaussian-3", "every references/ file the README names exists, and every file there is named", () => {
  const named = [...new Set([...texts["README.md"].matchAll(/references\/([\w.-]+\.md)/g)].map(m => m[1]))].sort();
  const missing = named.filter(f => !refs.includes(f)), unnamed = refs.filter(f => !named.includes(f));
  assert(missing.length === 0 && unnamed.length === 0, `named, no file: ${missing.join(", ")}; file, not named: ${unnamed.join(", ")}`);
  return `${named.length} files: ${named.join(", ")}`;
});

check("gaussian-4", "no frontmatter (a README; Gaussian is reached only inside the batch job, env-check.ts); tools/gaussian.md exists; the config keys it names are in the schema", () => {
  assert(!texts["README.md"].startsWith("---"), "the README has a frontmatter: pi would take it for a skill");
  assert(existsSync(join(PKG, "tools", "gaussian.md")), "no tools/gaussian.md");
  const schema = readFileSync(join(PKG, "extension", "config.ts"), "utf8");
  const keys = [...new Set([...all.matchAll(/`((?:binaries|cluster|runner)\.[a-z_]+)(?:\.\*)?`/g)].map(m => m[1]))];
  const bad = keys.filter(k => !new RegExp(`\\b${k.split(".")[1]}:`).test(schema));
  assert(keys.includes("binaries.gaussian_module") && bad.length === 0, `keys not in extension/config.ts: ${bad.join(", ")}`);
  return `no frontmatter; ${keys.length} keys: ${keys.join(", ")}`;
});

report();
