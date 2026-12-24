// tools.mjs — the list of outside programs the skills use: one tools/<id>.md per program.
// Plain Node (ESM, node: modules only), used by init, doctor, status.json, the tests and a shell.
//
//   node lib/tools.mjs list  [--pkg <root>] [--agent <dir>]   every program, as JSON
//   node lib/tools.mjs check [--pkg <root>] [--agent <dir>]   the format problems, one line each; exit 1 if any
//
// <root> defaults to the package that holds this file; with --agent, the user's packs of that agent folder too.

import { execFile } from "node:child_process";
import { existsSync, readFileSync, readdirSync, realpathSync, renameSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { UNSAFE_SEGMENTS } from "./keys.mjs";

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
/**
 * The binaries keys of the package's config schema (extension/config.ts BinariesSchema; A163 checks that the two
 * agree). Each is the package's: no tools file of the user's may name one.
 */
export const SHIPPED_BINARIES = ["vmd", "lammps", "lammps_module", "lammps_fallback", "gaussian", "gaussian_module", "gaussian_root",
                                 "vasp", "vasp_module", "apptainer", "python"];
/** A check line of a user's program: {exe} and plain arguments, so it starts the program and nothing else. */
const USER_CHECK = /^\{exe\}( [A-Za-z0-9_.,:=\/+@%^-]+)*$/;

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
  const out = [];
  for (const field of packDirs(root)) {
    for (const pack of packDirs(join(root, field))) {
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
        for (const k of ["kept", "shipped"]) {
          if (manifest[k] !== undefined && (!Array.isArray(manifest[k]) || manifest[k].some(n => typeof n !== "string"))) {
            problems.push(`${file}: ${k} is not a list of names`);
          }
        }
      }
      out.push({ field, pack, dir, manifest, problems });
    }
  }
  return out;
}

/** The folders of a folder, sorted, links to folders too; [] when it cannot be read. */
function packDirs(d) {
  const isDir = p => { try { return statSync(p).isDirectory(); } catch { return false; } };
  try { return isDir(d) ? readdirSync(d).filter(n => !n.startsWith(".") && isDir(join(d, n))).sort() : []; } catch { return []; }
}

/**
 * The folders <agent folder>/molagent/packs/<field>/<pack>/ without pack.json: not packs, so never read. A folder of a
 * package's pack (pkgRoot/packs/<field>/<pack>) is none of them: it holds the user's own README.md of that pack.
 */
export function strayPackDirs(agentDir, pkgRoot = null) {
  if (!agentDir) return [];
  const root = userPacksDir(agentDir);
  const out = [];
  for (const field of packDirs(root)) for (const pack of packDirs(join(root, field))) {
    if (pkgRoot && packDirs(join(pkgRoot, "packs", field)).includes(pack)) continue;
    if (!existsSync(join(root, field, pack, PACK_FILE))) out.push(join(root, field, pack));
  }
  return out;
}

/** pack.json's kept: the ids and skill names the package ships too that the user chose to keep (use <name> mine). */
export function keptOf(up) {
  return Array.isArray(up?.manifest?.kept) ? up.manifest.kept.filter(n => typeof n === "string") : [];
}
/** pack.json's shipped: the ids and skill names the package ships too that the user chose the package's for (use <name> ours). */
export function shippedOf(up) {
  return Array.isArray(up?.manifest?.shipped) ? up.manifest.shipped.filter(n => typeof n === "string") : [];
}

/**
 * The user's switch for a name a pack of theirs has (a tools file tools/<name>.md, or a skill its pack.json lists):
 * "mine" puts it in pack.json's kept, "ours" in its shipped (each out of the other list). Returns "<field>/<pack>"
 * of each pack changed, joined with ",", or null when no pack has the name.
 */
export function choosePackName(agentDir, name, which) {
  const changed = [];
  for (const up of userPacks(agentDir)) {
    if (!up.manifest) continue;
    const has = (Array.isArray(up.manifest.skills) && up.manifest.skills.includes(name)) || existsSync(join(up.dir, "tools", `${name}.md`));
    if (!has) continue;
    const kept = keptOf(up).filter(n => n !== name), shipped = shippedOf(up).filter(n => n !== name);
    (which === "mine" ? kept : shipped).push(name);
    const m = { ...up.manifest, kept: kept.sort(), shipped: shipped.sort() };
    if (!m.kept.length) delete m.kept;
    if (!m.shipped.length) delete m.shipped;
    const file = join(up.dir, PACK_FILE), tmp = `${file}.tmp-${process.pid}`;
    writeFileSync(tmp, JSON.stringify(m, null, 2) + "\n");
    renameSync(tmp, file);
    changed.push(`${up.field}/${up.pack}`);
  }
  return changed.length ? changed.join(",") : null;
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

/** The package's own tools/<id>.md files, read. */
function shippedTools(pkgRoot) {
  return files(pkgRoot).map(name => readTool(join(pkgRoot, TOOLS, name), name));
}

/**
 * Every tools/<id>.md of the package, sorted by id:
 * [{ id, name, kind, licence, config[], commands[], modules[], conda, check, version, route,
 *    sections { find, check, install, config }, file }].
 * conda is null for "none". A file with format problems is still listed as far as it reads; checkTools names them.
 * With agentDir, also the tools files of the user's packs that userToolFiles takes ("used"), each with user_pack
 * "<field>/<pack>", and a user's file the user chose to keep over a shipped one of its id ("kept") in its place; a
 * pack that cannot be read is left out, never the package's own files.
 */
export function listTools(pkgRoot, agentDir = null) {
  const out = shippedTools(pkgRoot);
  if (agentDir) {
    let mine = [];
    try { mine = userToolFiles(pkgRoot, agentDir, out).files; } catch { mine = []; }
    for (const e of mine) {
      if (e.state !== "used" && e.state !== "kept") continue;
      if (e.state === "kept") { const i = out.findIndex(t => t.id === e.id); if (i >= 0) out.splice(i, 1); }
      out.push({ ...e.tool, user_pack: `${e.up.field}/${e.up.pack}` });
    }
  }
  return out.sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
}

/**
 * Each tools/<id>.md of the user's packs, judged once: { files: [{ up, file, name, id, tool, state, why }], problems }.
 * state: "used"; "conflict" (the package ships tools/<id>.md too, and the user has not chosen yet (use <id> mine|ours):
 * the package's is used, the file's config keys stay accepted); "kept" (the user chose to keep it over the package's);
 * "shipped" (the user chose the package's: it is used, the file's config keys stay accepted);
 * "refused", with why: a file that cannot be read or is not in the format of tools/, an id that differs from a shipped
 * one only in case or is no safe key segment (lib/keys.mjs), an id an earlier pack has, a config key that is not
 * binaries.<id> or binaries.<id>_<word> or that the package has (its schema's binaries keys, its tools files' keys),
 * a check that is not {exe} and plain arguments. A pack whose tools folder cannot be read is named in problems.
 */
export function userToolFiles(pkgRoot, agentDir, shipped = null) {
  const files_ = [], problems = [];
  if (!agentDir) return { files: files_, problems };
  const ship = shipped ?? shippedTools(pkgRoot);
  const shippedIds = new Map(ship.map(t => [t.id.toLowerCase(), t]));
  const shippedKeys = new Set([...ship.flatMap(t => t.config), ...SHIPPED_BINARIES.map(k => `binaries.${k}`)]);
  const entries = [];
  for (const up of userPacks(agentDir)) {
    const dir = join(up.dir, TOOLS);
    let names;
    try { names = mdFiles(dir); }
    catch (e) { problems.push(`${dir}: not read (${e.code ?? e.message}); the programs of ${up.field}/${up.pack} are left out`); continue; }
    for (const name of names) {
      const file = join(dir, name);
      let text = null, why = null;
      try { text = readFileSync(file, "utf8"); } catch (e) { why = `not read (${e.code ?? e.message})`; }
      entries.push({ up, file, name, text, why, id: text === null ? name.slice(0, -3) : idOfText(text, name) });
    }
  }
  const all = new Set([...ship.map(t => t.id), ...entries.map(e => e.id)]);
  const seen = new Map();
  for (const e of entries) {
    const refuse = why => { files_.push({ ...e, state: "refused", why }); };
    if (e.why) { refuse(e.why); continue; }
    const id = e.id;
    const base = `binaries.${id.replace(/-/g, "_")}`;
    const same = shippedIds.get(id.toLowerCase());
    if (UNSAFE_SEGMENTS.includes(id) || UNSAFE_SEGMENTS.includes(id.replace(/-/g, "_")) || !ID.test(id)) {
      refuse(`the id ${id} is not lowercase letters, digits and single hyphens, or is a word molagent never uses as a key (${UNSAFE_SEGMENTS.join(", ")})`); continue;
    }
    if (same && same.id !== id) { refuse(`the id ${id} is the package's ${same.id} in other letters`); continue; }
    if (seen.has(id)) { refuse(`${seen.get(id)} has the id ${id} already`); continue; }
    const fp = fileProblems(e.name, e.text, all);
    const cfg = words(parse(e.text).fm.find(f => f.key === "config")?.value ?? "");
    for (const k of cfg) {
      if (same && same.config.includes(k)) continue;
      if (shippedKeys.has(k)) fp.push(`config key ${k} is the package's`);
      else if (!(k === base || (k.startsWith(base) && /^_[a-z0-9]+(_[a-z0-9]+)*$/.test(k.slice(base.length))))) fp.push(`config key ${k} is not ${base} or ${base}_<word>`);
    }
    const check = parse(e.text).fm.find(f => f.key === "check")?.value ?? "";
    if (!USER_CHECK.test(check)) fp.push(`check ${check}: a program of your own pack is checked by {exe} and plain arguments only (no ; | & $ \` > < ( ) or quotes)`);
    if (fp.length) { refuse(fp.join("; ")); continue; }
    seen.set(id, e.file);
    let tool;
    try { tool = readTool(e.file, e.name); } catch (err) { refuse(`not read (${err.message})`); continue; }
    files_.push({ ...e, tool, state: same ? (keptOf(e.up).includes(id) ? "kept" : shippedOf(e.up).includes(id) ? "shipped" : "conflict") : "used", why: null });
  }
  return { files: files_, problems };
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

/** The id a tools file's frontmatter gives, or its file name's. */
function idOfText(text, name) {
  try { return parse(text).fm.find(f => f.key === "id")?.value || name.slice(0, -3); } catch { return name.slice(0, -3); }
}

/**
 * The problems of the user's packs, one line each with the full path: pack.json; each tools/<id>.md that
 * userToolFiles refuses, with why; a tools file the package now ships too, until the user chooses (use <id> mine|ours);
 * a pack folder without pack.json; a pack that cannot be read. [] when there are none.
 */
export function checkUserTools(pkgRoot, agentDir) {
  const problems = [];
  let packs = [];
  try { packs = userPacks(agentDir); } catch (e) { return [`${userPacksDir(agentDir)}: not read (${e.message})`]; }
  for (const up of packs) problems.push(...up.problems);
  let r = { files: [], problems: [] };
  try { r = userToolFiles(pkgRoot, agentDir); } catch (e) { problems.push(`${userPacksDir(agentDir)}: not read (${e.message})`); }
  problems.push(...r.problems);
  for (const e of r.files) {
    if (e.state === "refused") problems.push(`${e.file}: refused: ${e.why}`);
    if (e.state === "conflict") {
      problems.push(`${e.file}: the package ships tools/${e.id}.md too; the package's is used and your keys stay accepted. Yours instead: node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use ${e.id} mine; the package's, named no more: use ${e.id} ours`);
    }
  }
  for (const d of strayPackDirs(agentDir, pkgRoot)) {
    problems.push(`${d}: no ${PACK_FILE}, so it is no pack: its tools files are not read, and their config keys are unknown keys`);
  }
  return problems;
}

/**
 * The config keys of the user's programs that molagent.json takes: { section: [names] } (today only binaries), from
 * the tools files userToolFiles takes, keeps or holds until the user's choice (a pack that cannot be read gives none);
 * never a key of the package's.
 */
export function userConfigKeys(pkgRoot, agentDir) {
  const out = {};
  let r = { files: [] };
  try { r = userToolFiles(pkgRoot, agentDir); } catch { return out; }
  const shippedKeys = new Set(SHIPPED_BINARIES.map(k => `binaries.${k}`));
  for (const e of r.files) {
    if (e.state === "refused") continue;
    for (const k of e.tool.config) {
      if (shippedKeys.has(k)) continue;
      const [sec, name] = k.split(".");
      (out[sec] ??= []).includes(name) || out[sec].push(name);
    }
  }
  return out;
}

/** The problem of a user's check line, or null: {exe} and plain arguments only. */
export function userCheckProblem(check) {
  return USER_CHECK.test(String(check ?? "")) ? null : "the check is {exe} and plain arguments only (no ; | & $ ` > < ( ) quotes or newline)";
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
