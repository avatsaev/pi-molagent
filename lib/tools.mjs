// tools.mjs — the list of outside programs the skills use: one tools/<id>.md per program.
// Plain Node (ESM, node: modules only), used by init, doctor, status.json, the tests and a shell.
//
//   node lib/tools.mjs list  [--pkg <root>]   every program, as JSON
//   node lib/tools.mjs check [--pkg <root>]   the format problems, one line each; exit 1 if any
//
// <root> defaults to the package that holds this file.

import { execFile } from "node:child_process";
import { existsSync, readFileSync, readdirSync, realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const TOOLS = "tools";
/** The frontmatter keys, in their order. */
export const KEYS = ["id", "name", "kind", "licence", "config", "commands", "modules", "conda", "check", "version"];
/** The body sections, in their order. */
export const SECTIONS = ["Find", "Check", "Install", "Config"];
export const KINDS = ["program", "python-package", "container-runtime"];
export const LICENCES = ["free", "free-registration", "commercial"];
const ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const LISTS = ["config", "commands", "modules"];

/** The package that holds this file. */
export function ownPackage() {
  return dirname(dirname(realpathSync(fileURLToPath(import.meta.url))));
}

/** "none" or an empty value is an empty list; else the words. */
const words = v => (v === "" || v === "none") ? [] : v.split(/\s+/).filter(Boolean);

/**
 * One tools/<id>.md read as it is: the frontmatter lines in order, the text before the first section, and the
 * sections in order. Nothing is checked here.
 */
function parse(text) {
  const lines = text.replace(/\r/g, "").split("\n");
  const fm = [];          // [{ key, value, line }]
  const bad = [];         // frontmatter lines that are not "key: value"
  let i = 0;
  let closed = false;
  if (lines[0] === "---") {
    for (i = 1; i < lines.length; i++) {
      const ln = lines[i];
      if (ln === "---") { closed = true; i++; break; }
      const m = /^([A-Za-z_][A-Za-z0-9_-]*):(?: (.*))?$/.exec(ln);
      if (m) fm.push({ key: m[1], value: (m[2] ?? "").trim(), line: i + 1 });
      else if (ln.trim() !== "") bad.push({ text: ln, line: i + 1 });
    }
  }
  const opened = lines[0] === "---";
  const sections = [];    // [{ title, text, line }]
  const before = [];
  let fence = false;
  for (; opened && closed && i < lines.length; i++) {
    const ln = lines[i];
    if (/^```/.test(ln)) fence = !fence;
    const h = !fence && /^## (.+?)\s*$/.exec(ln);
    if (h) { sections.push({ title: h[1], lines: [], line: i + 1 }); continue; }
    if (sections.length) sections[sections.length - 1].lines.push(ln);
    else before.push(ln);
  }
  for (const s of sections) s.text = s.lines.join("\n").trim();
  return { opened, closed, fm, bad, before: before.join("\n").trim(), sections };
}

/** The ids of tools/, sorted: one per <id>.md file. */
function files(pkgRoot) {
  const dir = join(pkgRoot, TOOLS);
  if (!existsSync(dir)) return [];
  return readdirSync(dir, { withFileTypes: true })
    .filter(e => e.isFile() && e.name.endsWith(".md")).map(e => e.name).sort();
}

/**
 * Every tools/<id>.md of the package, sorted by id:
 * [{ id, name, kind, licence, config[], commands[], modules[], conda, check, version,
 *    sections { find, check, install, config }, file }].
 * conda is null for "none". A file with format problems is still listed as far as it reads; checkTools names them.
 */
export function listTools(pkgRoot) {
  const out = [];
  for (const name of files(pkgRoot)) {
    const file = join(pkgRoot, TOOLS, name);
    const p = parse(readFileSync(file, "utf8"));
    const v = {};
    for (const { key, value } of p.fm) if (KEYS.includes(key) && !(key in v)) v[key] = value;
    const sec = {};
    for (const s of p.sections) {
      const k = s.title.toLowerCase();
      if (SECTIONS.map(t => t.toLowerCase()).includes(k) && !(k in sec)) sec[k] = s.text;
    }
    const tool = { id: v.id ?? name.slice(0, -3) };
    for (const k of KEYS.slice(1)) {
      if (LISTS.includes(k)) tool[k] = words(v[k] ?? "");
      else if (k === "conda") tool[k] = (v[k] === undefined || v[k] === "none" || v[k] === "") ? null : v[k];
      else tool[k] = v[k] ?? "";
    }
    tool.sections = { find: sec.find ?? "", check: sec.check ?? "", install: sec.install ?? "", config: sec.config ?? "" };
    tool.file = file;
    out.push(tool);
  }
  return out.sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/** The format problems of tools/, one line each ("tools/<file>: <problem>"); [] when there are none. */
export function checkTools(pkgRoot) {
  const problems = [];
  const names = files(pkgRoot);
  if (!names.length) return [`${TOOLS}/: no <id>.md file`];
  const seen = new Map();
  for (const name of names) {
    const say = msg => problems.push(`${TOOLS}/${name}: ${msg}`);
    const p = parse(readFileSync(join(pkgRoot, TOOLS, name), "utf8"));
    if (!p.opened) { say("does not start with a --- frontmatter line"); continue; }
    if (!p.closed) { say("the frontmatter has no closing --- line"); continue; }
    for (const b of p.bad) say(`line ${b.line}: not a flat "key: value" line: ${b.text.trim()}`);
    const v = {};
    const order = [];
    for (const { key, value, line } of p.fm) {
      if (!KEYS.includes(key)) { say(`line ${line}: unknown key ${key}`); continue; }
      if (key in v) { say(`line ${line}: key ${key} given twice`); continue; }
      v[key] = value;
      order.push(key);
    }
    for (const k of KEYS) if (!(k in v)) say(`missing key ${k}`);
    const want = KEYS.filter(k => k in v);
    if (order.join(" ") !== want.join(" ")) say(`keys out of order: ${order.join(" ")}; the order is ${KEYS.join(" ")}`);
    for (const k of KEYS) if (k in v && v[k] === "") say(`key ${k} has no value (write none where nothing applies)`);

    const id = name.slice(0, -3);
    if (!ID.test(id)) say("the file name is not lowercase letters, digits and hyphens");
    if ("id" in v && v.id !== id) say(`id ${v.id} is not the file name ${id}`);
    if ("id" in v) {
      if (seen.has(v.id)) say(`id ${v.id} is also the id of ${seen.get(v.id)}`);
      else seen.set(v.id, name);
    }
    if ("kind" in v && v.kind && !KINDS.includes(v.kind)) say(`kind ${v.kind} is not one of ${KINDS.join(", ")}`);
    if ("licence" in v && v.licence && !LICENCES.includes(v.licence)) {
      say(`licence ${v.licence} is not one of ${LICENCES.join(", ")}`);
    }
    for (const w of words(v.config ?? "")) {
      if (!/^[a-z_]+\.[a-z0-9_]+$/.test(w)) say(`config entry ${w} is not a molagent.json key such as binaries.lammps`);
    }
    if (v.kind === "python-package") {
      for (const w of words(v.config ?? "")) if (!/^ligpargen\.conda_(env|profile)$/.test(w)) say(`a python-package names only the conda keys it is found through (ligpargen.conda_env, ligpargen.conda_profile), not ${w}`);
      if (v.commands && v.commands !== "none") say("a python-package has commands none");
      if (v.check && !/^python3 -c "import [A-Za-z_][A-Za-z0-9_.]*; print\([A-Za-z_][A-Za-z0-9_.]*\.__version__\)"$/.test(v.check)) {
        say('the check of a python-package is python3 -c "import <module>; print(<module>.__version__)"');
      }
    } else if (v.kind && KINDS.includes(v.kind)) {
      if (v.commands === "none") say(`a ${v.kind} names at least one command`);
      if (v.check && !v.check.includes("{exe}")) say("the check of a program has no {exe}");
    }
    if (v.version) {
      let groups = -1;
      try {
        groups = new RegExp("(?:" + v.version + ")|").exec("").length - 1;
      } catch (err) {
        say(`the version pattern does not compile: ${err.message}`);
      }
      if (groups === 0) say("the version pattern has no group");
    }

    if (p.before) say("text before the first section");
    const titles = p.sections.map(s => s.title);
    for (const t of titles) if (!SECTIONS.includes(t)) say(`extra section ## ${t}`);
    for (const t of SECTIONS) {
      const n = titles.filter(x => x === t).length;
      if (n === 0) say(`missing section ## ${t}`);
      if (n > 1) say(`section ## ${t} given ${n} times`);
    }
    const known = titles.filter(t => SECTIONS.includes(t));
    const unique = known.filter((t, i) => known.indexOf(t) === i);
    if (unique.join(" ") !== SECTIONS.filter(t => unique.includes(t)).join(" ")) {
      say(`sections out of order: ${unique.join(", ")}; the order is ${SECTIONS.join(", ")}`);
    }
    for (const s of p.sections) if (SECTIONS.includes(s.title) && !s.text) say(`section ## ${s.title} is empty`);
    const cfg = p.sections.find(s => s.title === "Config");
    if (cfg) {
      for (const w of words(v.config ?? "")) if (!cfg.text.includes("`" + w + "`")) say(`## Config does not describe ${w}`);
    }
  }
  return problems;
}

/** A tool's check as a shell command for one executable: {exe} becomes the single-quoted path. */
export function checkCommand(tool, exe) {
  const q = "'" + String(exe).replace(/'/g, "'\\''") + "'";
  return tool.check.split("{exe}").join(q);
}

/** The version a check printed: the first group of the tool's version pattern, or null. */
export function readVersion(tool, output) {
  const m = new RegExp(tool.version, "m").exec(output ?? "");
  return m ? m[1] : null;
}

/**
 * Run a tool's check for one executable and read its version: { version, output, error }. Only where the jobs run on
 * this machine (init on a laptop or a workstation): on a login node the versions are read inside a job.
 */
export function readToolVersion(tool, exe, { env = process.env, timeoutMs = 10000 } = {}) {
  return new Promise(res => {
    const cmd = tool.kind === "python-package" ? tool.check : checkCommand(tool, exe);
    execFile("/bin/sh", ["-c", cmd], { cwd: "/", env, timeout: timeoutMs, encoding: "utf8", maxBuffer: 4 * 1024 * 1024 }, (err, out, errText) => {
      const output = `${out ?? ""}${errText ?? ""}`;
      res({ version: readVersion(tool, output), output, error: err && !output ? String(err.message ?? err) : null });
    });
  });
}

function main(argv) {
  const args = argv.slice(2);
  const cmd = args[0];
  const i = args.indexOf("--pkg");
  const pkg = i >= 0 ? args[i + 1] : ownPackage();
  if (!pkg || !["list", "check"].includes(cmd) || args.length !== (i >= 0 ? 3 : 1)) {
    process.stderr.write("usage: node lib/tools.mjs list|check [--pkg <root>]\n");
    return 2;
  }
  if (cmd === "list") {
    process.stdout.write(JSON.stringify(listTools(pkg), null, 1) + "\n");
    return 0;
  }
  const problems = checkTools(pkg);
  for (const p of problems) process.stdout.write(p + "\n");
  process.stdout.write(`${listTools(pkg).length} files, ${problems.length} problems\n`);
  return problems.length ? 1 : 0;
}

/** True when this file is the script node was started with; false on any error (argv[1] may be no real file). */
function isCommandLine() {
  try {
    return Boolean(process.argv[1]) && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return false;
  }
}

if (isCommandLine()) {
  process.exitCode = main(process.argv);
}
