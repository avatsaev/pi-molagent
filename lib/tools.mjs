// tools.mjs — the list of outside programs the skills use: one tools/<id>.md per program.
// Plain Node (ESM, node: modules only), used by init, doctor, status.json, the tests and a shell.
//
//   node lib/tools.mjs list  [--pkg <root>] [--agent <dir>]   every program, as JSON
//   node lib/tools.mjs check [--pkg <root>] [--agent <dir>]   the format problems, one line each; exit 1 if any
//
// <root> defaults to the package that holds this file; with --agent, the user's packs of that agent folder too.

import { execFile } from "node:child_process";
import { existsSync, readFileSync, readdirSync, realpathSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const TOOLS = "tools";
/** The frontmatter keys every file has, in their order. */
export const KEYS = ["id", "name", "kind", "licence", "config", "commands", "modules", "conda", "check", "version"];
/**
 * The keys of a program's route, after them, each optional (absent: its default):
 *   runs         job: the skills start it inside their batch jobs, so on a login node it need not be here; here (default)
 *   exe          the config keys that name it, in the order they are tried: a value with "/" is its file, a bare value a
 *                command on PATH; <key>:file is a file that must exist (not run). Default: the config keys not ending in
 *                _module. A config key ending in _module is always the module that provides it.
 *   need         <key>:file or <key>:dir, keys that must all be set, read by the scripts as they are (default none)
 *   via          the programs its configured route goes through: broken when one of them is missing or broken
 *   path         no: its commands are not looked for on PATH (default yes)
 *   condaenv     yes: also looked for in the conda environment of ligpargen.conda_profile and ligpargen.conda_env
 *   interpreter  a python-package: the program whose Python it is looked for in (default python, the skills' Python)
 */
export const ROUTE_KEYS = ["runs", "exe", "need", "via", "path", "condaenv", "interpreter"];
/** The body sections, in their order. */
export const SECTIONS = ["Find", "Check", "Install", "Config"];
export const KINDS = ["program", "python-package", "container-runtime"];
export const LICENCES = ["free", "free-registration", "commercial"];
const ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const LISTS = ["config", "commands", "modules"];
const ALL_KEYS = [...KEYS, ...ROUTE_KEYS];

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

/** The <id>.md file names of a tools folder, sorted. */
function mdFiles(dir) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir, { withFileTypes: true })
    .filter(e => e.isFile() && e.name.endsWith(".md")).map(e => e.name).sort();
}
/** The ids of tools/, sorted: one per <id>.md file. */
function files(pkgRoot) {
  return mdFiles(join(pkgRoot, TOOLS));
}

// ─── the user's own packs ─────────────────────────────────────────────────────
// <agent folder>/molagent/packs/<field>/<pack>/ with pack.json ({"pack": 1, "field", "name", "skills": [names]}) and
// tools/<id>.md, one per program, in the format of the package's tools/. The pack's skills live in
// <agent folder>/skills/<name>/, which pi loads by itself. No update of the package writes there.

export const PACK_FILE = "pack.json";
/** <agent folder>/molagent/packs */
export function userPacksDir(agentDir) {
  return join(agentDir, "molagent", "packs");
}

/**
 * The user's packs: [{ field, pack, dir, manifest, problems }], by field and pack. A folder counts as a pack when it
 * holds pack.json; manifest is the parsed file (null when it does not parse), problems what is wrong with it.
 */
export function userPacks(agentDir) {
  if (!agentDir) return [];
  const root = userPacksDir(agentDir);
  const isDir = p => { try { return statSync(p).isDirectory(); } catch { return false; } };
  const dirs = d => (isDir(d) ? readdirSync(d).filter(n => !n.startsWith(".") && isDir(join(d, n))).sort() : []);
  const out = [];
  for (const field of dirs(root)) {
    for (const pack of dirs(join(root, field))) {
      const dir = join(root, field, pack);
      const file = join(dir, PACK_FILE);
      if (!existsSync(file)) continue;
      const problems = [];
      let manifest = null;
      try { manifest = JSON.parse(readFileSync(file, "utf8")); } catch (e) { problems.push(`${file}: does not parse (${e.message})`); }
      if (manifest !== null && (typeof manifest !== "object" || Array.isArray(manifest))) { problems.push(`${file}: not a JSON object`); manifest = null; }
      if (manifest) {
        if (manifest.pack !== 1) problems.push(`${file}: "pack" is not 1`);
        if (manifest.field !== field) problems.push(`${file}: field ${JSON.stringify(manifest.field ?? null)} is not the folder name ${field}`);
        if (manifest.name !== pack) problems.push(`${file}: name ${JSON.stringify(manifest.name ?? null)} is not the folder name ${pack}`);
        if (!Array.isArray(manifest.skills) || manifest.skills.some(n => typeof n !== "string" || !ID.test(n))) {
          problems.push(`${file}: skills is not a list of skill names`);
        }
      }
      out.push({ field, pack, dir, manifest, problems });
    }
  }
  return out;
}

/** One tools/<id>.md as listTools gives it. */
export function readTool(file, name) {
  const p = parse(readFileSync(file, "utf8"));
  const v = {};
  for (const { key, value } of p.fm) if (ALL_KEYS.includes(key) && !(key in v)) v[key] = value;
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
  tool.route = makeRoute(tool.config, v);
  tool.sections = { find: sec.find ?? "", check: sec.check ?? "", install: sec.install ?? "", config: sec.config ?? "" };
  tool.file = file;
  return tool;
}

/**
 * A tool's route, from the route keys of its frontmatter (raw values, a key absent: its default). config: the
 * tool's config keys. { runs: "job"|"here", exe: [keys], files: [keys], module: key|null, need: [[key, "file"|"dir"]],
 * via: [ids], path: bool, condaEnv: bool, interpreter: id|null }.
 */
function makeRoute(config, v = {}) {
  const exe = [], files = [];
  for (const w of v.exe === undefined ? config.filter(k => !k.endsWith("_module")) : words(v.exe)) {
    const [k, kind] = w.split(":");
    (kind === "file" ? files : exe).push(k);
  }
  return {
    runs: v.runs === "job" ? "job" : "here",
    exe, files,
    module: config.find(k => k.endsWith("_module")) ?? null,
    need: words(v.need ?? "").map(w => { const [k, kind] = w.split(":"); return [k, kind === "dir" ? "dir" : "file"]; }),
    via: words(v.via ?? ""),
    path: v.path !== "no",
    condaEnv: v.condaenv === "yes",
    interpreter: v.interpreter && v.interpreter !== "none" ? v.interpreter : v.kind === "python-package" ? "python" : null,
  };
}

/** The route of a tool of listTools (its route), or of a tool-like object { id, config } with the defaults. */
export function routeOf(tool) {
  return tool?.route ?? makeRoute(tool?.config ?? []);
}

/**
 * Every tools/<id>.md of the package, sorted by id:
 * [{ id, name, kind, licence, config[], commands[], modules[], conda, check, version, route,
 *    sections { find, check, install, config }, file }].
 * conda is null for "none". A file with format problems is still listed as far as it reads; checkTools names them.
 * With agentDir, also the tools/<id>.md files of the user's packs (userPacks), each with user_pack "<field>/<pack>";
 * a user's file whose id is a shipped one, or one an earlier pack has, is left out (checkUserTools names it).
 */
export function listTools(pkgRoot, agentDir = null) {
  const out = [];
  for (const name of files(pkgRoot)) out.push(readTool(join(pkgRoot, TOOLS, name), name));
  const ids = new Set(out.map(t => t.id));
  for (const up of userPacks(agentDir)) {
    for (const name of mdFiles(join(up.dir, TOOLS))) {
      let tool;
      try { tool = readTool(join(up.dir, TOOLS, name), name); } catch { continue; }
      if (ids.has(tool.id)) continue;
      ids.add(tool.id);
      out.push({ ...tool, user_pack: `${up.field}/${up.pack}` });
    }
  }
  return out.sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/**
 * The format problems of one tools/<id>.md text, each as text (the caller puts the file in front).
 * ids: the ids of every tool known (for via and interpreter).
 */
function fileProblems(name, text, ids, seen = null) {
  const problems = [];
  const say = msg => problems.push(msg);
  const p = parse(text);
  if (!p.opened) { say("does not start with a --- frontmatter line"); return problems; }
  if (!p.closed) { say("the frontmatter has no closing --- line"); return problems; }
  for (const b of p.bad) say(`line ${b.line}: not a flat "key: value" line: ${b.text.trim()}`);
  const v = {};
  const order = [];
  for (const { key, value, line } of p.fm) {
    if (!ALL_KEYS.includes(key)) { say(`line ${line}: unknown key ${key}`); continue; }
    if (key in v) { say(`line ${line}: key ${key} given twice`); continue; }
    v[key] = value;
    order.push(key);
  }
  for (const k of KEYS) if (!(k in v)) say(`missing key ${k}`);
  const want = ALL_KEYS.filter(k => k in v);
  if (order.join(" ") !== want.join(" ")) say(`keys out of order: ${order.join(" ")}; the order is ${want.join(" ")}`);
  for (const k of ALL_KEYS) if (k in v && v[k] === "") say(`key ${k} has no value (write none where nothing applies)`);

  const id = name.slice(0, -3);
  if (!ID.test(id)) say("the file name is not lowercase letters, digits and hyphens");
  if ("id" in v && v.id !== id) say(`id ${v.id} is not the file name ${id}`);
  if (seen && "id" in v) {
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
    for (const k of ["runs", "exe", "need", "path"]) if (k in v) say(`a python-package has no ${k} key`);
  } else if (v.kind && KINDS.includes(v.kind)) {
    if (v.commands === "none") say(`a ${v.kind} names at least one command`);
    if (v.check && !v.check.includes("{exe}")) say("the check of a program has no {exe}");
    if ("interpreter" in v) say(`a ${v.kind} has no interpreter key`);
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
  // the route keys
  const cfg = words(v.config ?? "");
  if ("runs" in v && v.runs && !["job", "here"].includes(v.runs)) say(`runs ${v.runs} is not job or here`);
  for (const k of ["path", "condaenv"]) if (k in v && v[k] && !["yes", "no"].includes(v[k])) say(`${k} ${v[k]} is not yes or no`);
  for (const w of "exe" in v ? words(v.exe) : []) {
    const [key, kind] = w.split(":");
    if (!cfg.includes(key)) say(`exe entry ${key} is not a key of the config line`);
    else if (key.endsWith("_module")) say(`exe entry ${key} is a module key (a key ending in _module is the module)`);
    if (w.includes(":") && kind !== "file") say(`exe entry ${w}: the only kind is :file`);
  }
  for (const w of "need" in v ? words(v.need) : []) {
    const [key, kind] = w.split(":");
    if (!cfg.includes(key)) say(`need entry ${key} is not a key of the config line`);
    if (!["file", "dir"].includes(kind)) say(`need entry ${w} is not <key>:file or <key>:dir`);
  }
  for (const w of "via" in v ? words(v.via) : []) {
    if (w === id) say("via names the program itself");
    else if (ids && !ids.has(w)) say(`via ${w} is not a program of tools/`);
  }
  if (v.interpreter && v.interpreter !== "none" && ids && !ids.has(v.interpreter)) say(`interpreter ${v.interpreter} is not a program of tools/`);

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
  const sec = p.sections.find(s => s.title === "Config");
  if (sec) {
    for (const w of cfg) if (!sec.text.includes("`" + w + "`")) say(`## Config does not describe ${w}`);
  }
  return problems;
}

/** The format problems of one tools file's text, as for tools/ (ids: the ids of every tool known). */
export function toolTextProblems(name, text, ids) {
  return fileProblems(name, text, ids);
}

/** The ids the frontmatter of a file gives, or the file name's. */
function idOf(dir, name) {
  try { return parse(readFileSync(join(dir, name), "utf8")).fm.find(f => f.key === "id")?.value || name.slice(0, -3); } catch { return name.slice(0, -3); }
}

/** The format problems of tools/, one line each ("tools/<file>: <problem>"); [] when there are none. */
export function checkTools(pkgRoot) {
  const problems = [];
  const names = files(pkgRoot);
  if (!names.length) return [`${TOOLS}/: no <id>.md file`];
  const dir = join(pkgRoot, TOOLS);
  const ids = new Set(names.map(n => idOf(dir, n)));
  const seen = new Map();
  for (const name of names) {
    const text = readFileSync(join(dir, name), "utf8");
    problems.push(...fileProblems(name, text, ids, seen).map(m => `${TOOLS}/${name}: ${m}`));
  }
  return problems;
}

/**
 * The problems of the user's packs (userPacks), one line each with the file's full path: pack.json; each tools/<id>.md
 * in the package's format; refused: an id the package has, or one an earlier pack has; config keys that are not
 * binaries.<id> or binaries.<id>_<word>, or that a shipped program has. [] when there are none.
 */
export function checkUserTools(pkgRoot, agentDir) {
  const problems = [];
  const shipped = listTools(pkgRoot);
  const shippedIds = new Set(shipped.map(t => t.id));
  const shippedKeys = new Set(shipped.flatMap(t => t.config));
  const packs = userPacks(agentDir);
  const all = new Set(shippedIds);
  for (const up of packs) for (const n of mdFiles(join(up.dir, TOOLS))) all.add(idOf(join(up.dir, TOOLS), n));
  const seen = new Map();
  for (const up of packs) {
    problems.push(...up.problems);
    const dir = join(up.dir, TOOLS);
    for (const name of mdFiles(dir)) {
      const file = join(dir, name);
      const text = readFileSync(file, "utf8");
      const id = idOf(dir, name);
      if (shippedIds.has(id)) { problems.push(`${file}: refused: the package has tools/${id}.md; a user's pack cannot replace a shipped program`); continue; }
      if (seen.has(id)) { problems.push(`${file}: refused: ${seen.get(id)} has the id ${id} already`); continue; }
      seen.set(id, file);
      for (const m of fileProblems(name, text, all)) problems.push(`${file}: ${m}`);
      const cfg = words(parse(text).fm.find(f => f.key === "config")?.value ?? "");
      for (const k of cfg) {
        if (shippedKeys.has(k)) problems.push(`${file}: config key ${k} is a shipped program's`);
        else if (k !== `binaries.${id.replace(/-/g, "_")}` && !k.startsWith(`binaries.${id.replace(/-/g, "_")}_`)) {
          problems.push(`${file}: config key ${k} is not binaries.${id.replace(/-/g, "_")} or binaries.${id.replace(/-/g, "_")}_<word>`);
        }
      }
    }
  }
  return problems;
}

/**
 * The config keys of the user's programs that molagent.json takes: { section: [names] } (today only binaries), from
 * the tools files listTools takes, each key of the form checkUserTools allows.
 */
export function userConfigKeys(pkgRoot, agentDir) {
  const out = {};
  const shippedKeys = new Set(listTools(pkgRoot).flatMap(t => t.config));
  for (const t of listTools(pkgRoot, agentDir)) {
    if (!t.user_pack) continue;
    const base = `binaries.${t.id.replace(/-/g, "_")}`;
    for (const k of t.config) {
      if (shippedKeys.has(k) || !(k === base || k.startsWith(base + "_"))) continue;
      const [sec, name] = k.split(".");
      (out[sec] ??= []).includes(name) || out[sec].push(name);
    }
  }
  return out;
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
  const cmd = args.shift();
  const opts = {};
  while (args.length && ["--pkg", "--agent"].includes(args[0]) && args[1]) { opts[args[0]] = args[1]; args.splice(0, 2); }
  const pkg = opts["--pkg"] ?? ownPackage();
  const agent = opts["--agent"] ?? null;
  if (!["list", "check"].includes(cmd) || args.length) {
    process.stderr.write("usage: node lib/tools.mjs list|check [--pkg <root>] [--agent <dir>]\n");
    return 2;
  }
  if (cmd === "list") {
    process.stdout.write(JSON.stringify(listTools(pkg, agent), null, 1) + "\n");
    return 0;
  }
  const problems = [...checkTools(pkg), ...(agent ? checkUserTools(pkg, agent) : [])];
  for (const p of problems) process.stdout.write(p + "\n");
  process.stdout.write(`${listTools(pkg, agent).length} files, ${problems.length} problems\n`);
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
