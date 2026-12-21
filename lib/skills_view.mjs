// skills_view.mjs — the package's skills, and the view: one link per skill, <view>/<name> -> its folder.
// Plain Node (ESM, node: modules only), used by the extension, the tests and a shell.
//
//   node lib/skills_view.mjs list [--pkg <root>] [--agent <dir>]             every skill, as JSON
//   node lib/skills_view.mjs build <viewDir> [--pkg <root>] [--agent <dir>]  write the view; prints what it did, as JSON
//
// <root> defaults to the package that holds this file. With --agent, the user's own versions of shipped skills
// (<dir>/skills/<name>) take the place of the shipped ones.

import { createHash, randomBytes } from "node:crypto";
import { existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, realpathSync,
         renameSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir, userInfo } from "node:os";
import { dirname, join, relative, isAbsolute, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { keptOf, shippedOf, userPacks, userToolFiles } from "./tools.mjs";

export const PACKS = "packs";
/** The log's fixed name for the problems with the rules (skill-feedback): no skill takes it. */
export const RULES = "rules";
/** Why a skill named rules is left out: the line's end after its file. */
const RULES_LEFT_OUT = `${RULES} is the log's name for the problems with the rules, which no skill takes; left out`;
const TMP = /^\.[a-z0-9-]+\.tmp-/;
const TMP_STALE_MS = 10 * 60 * 1000;   // a temporary entry this old was left by a build that crashed

/** The package that holds this file. */
export function ownPackage() {
  return dirname(dirname(realpathSync(fileURLToPath(import.meta.url))));
}

/** A YAML scalar as YAML reads it: 'x' (with '' for '), "x" (with \ escapes), or plain (a # after a space starts a comment). */
function scalar(v) {
  v = v.trim();
  if (/^'.*'$/.test(v) && v.length >= 2) return v.slice(1, -1).replace(/''/g, "'");
  if (/^".*"$/.test(v) && v.length >= 2) { try { return JSON.parse(v); } catch { return v.slice(1, -1); } }
  return v.replace(/\s+#.*$/, "");
}

/**
 * name, description, metadata.requires and metadata.optional of a SKILL.md frontmatter, read line by line (the package's
 * own skills). requires: the programs the skill needs; optional: the programs only one of its modes needs.
 */
function frontmatter(text) {
  const lines = text.replace(/\r/g, "").split("\n");
  if (lines[0] !== "---") return {};
  const out = {};
  let block = null;
  for (const ln of lines.slice(1)) {
    if (ln === "---") break;
    const top = /^([A-Za-z-]+):\s*(.*)$/.exec(ln);
    if (top) {
      block = top[2] === "" ? top[1] : null;
      if (top[1] === "name") out.name = scalar(top[2]);
      if (top[1] === "description") out.description = scalar(top[2]);
      continue;
    }
    const sub = /^\s+([A-Za-z-]+):\s*(.*)$/.exec(ln);
    if (sub && block === "metadata" && (sub[1] === "requires" || sub[1] === "optional")) out[sub[1]] = scalar(sub[2]).split(/\s+/).filter(Boolean);
  }
  return out;
}

/**
 * Every packs/<field>/<pack>/<skill>/SKILL.md of the package: { skills, problems }. skills holds
 * { name, dir, field, pack, requires }, sorted by name. The name is the frontmatter name and must
 * equal the folder name; of two skills of one name the first in sorted path order stays. A skill
 * that breaks either rule, or whose SKILL.md cannot be read, is left out with a message in problems.
 * With agentDir, a skill the user has an own version of (ownVersions) has that version's folder and requires line,
 * its package folder in shipped, and own "based" (made by "make it mine") or "unknown" (copied by hand); and each skill
 * a pack.json of the user's packs names (lib/tools.mjs userPacks), at <agentDir>/skills/<name> when pi loads it, with
 * the pack's field and name and user_pack "<field>/<pack>". A user's pack never takes a shipped name: a folder of a
 * shipped name in <agentDir>/skills is an own version of that skill. Each other folder of <agentDir>/skills that pi
 * loads under its folder name and that no pack.json names is a skill in no pack: field and pack null, no user_pack. A
 * pack.json that does not parse names no skill and has a message in problems. The name rules (RULES), in a pack.json
 * or as a folder, is left out with a message in problems; so is a folder whose frontmatter name is another. Only
 * folders of <agentDir>/skills count: the skills of other packages are not listed.
 */
export function scanSkills(pkgRoot, agentDir = null) {
  const root = join(pkgRoot, PACKS);
  // folders, and links to folders, so a field, pack or skill may be a symlink
  const isDir = p => { try { return statSync(p).isDirectory(); } catch { return false; } };
  const dirs = d => isDir(d) ? readdirSync(d).filter(n => !n.startsWith(".") && isDir(join(d, n))).sort() : [];
  const found = [];
  for (const field of dirs(root)) {
    for (const pack of dirs(join(root, field))) {
      for (const folder of dirs(join(root, field, pack))) {
        const dir = join(root, field, pack, folder);
        if (existsSync(join(dir, "SKILL.md"))) found.push({ dir, field, pack, folder });
      }
    }
  }
  found.sort((a, b) => (a.dir < b.dir ? -1 : a.dir > b.dir ? 1 : 0));
  const skills = [], seen = new Map(), problems = [];
  for (const { dir, field, pack, folder } of found) {
    const md = join(dir, "SKILL.md");
    let fm;
    try { fm = frontmatter(readFileSync(md, "utf8")); } catch (e) { problems.push(`${md}: not read (${e.message}); left out`); continue; }
    if (fm.name !== folder) {
      problems.push(`${md}: name ${JSON.stringify(fm.name ?? null)} is not the folder name ${JSON.stringify(folder)}; left out`);
      continue;
    }
    if (seen.has(folder)) {
      problems.push(`two skills named ${folder}: ${seen.get(folder)} stays, ${dir} is left out`);
      continue;
    }
    seen.set(folder, dir);
    skills.push({ name: folder, dir, field, pack, requires: fm.requires ?? [], optional: fm.optional ?? [] });
  }
  skills.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  if (agentDir) {
    const own = ownVersions(agentDir, skills.map(s => s.name));
    for (const s of skills) {
      const o = own.get(s.name);
      if (o) Object.assign(s, { shipped: s.dir, dir: o.dir, requires: o.requires, optional: o.optional ?? [], own: o.base ? "based" : "unknown" },
                           o.local ? { local: o.local } : {});
    }
    const taken = new Map(skills.map(s => [s.name, null]));
    const shipped = new Set(skills.map(s => s.name));
    let packs = [], packsRead = true;
    try { packs = userPacks(agentDir); }
    catch (e) { packsRead = false; problems.push(`the user's packs could not be read (${e.message}); they and the skills in no pack are left out`); }
    for (const up of packs) {
      try {
        const file = join(up.dir, "pack.json");
        if (up.manifest === null) { problems.push(`${up.problems[0] ?? `${file}: not read`}; the skill folders it names count as in no pack`); continue; }
        for (const name of Array.isArray(up.manifest?.skills) ? up.manifest.skills : []) {
          if (typeof name !== "string" || !name) continue;
          if (name === RULES) { problems.push(`${file} names ${RULES}: ${RULES_LEFT_OUT}`); continue; }
          const dir = join(userSkillsDir(agentDir), name);
          if (taken.has(name) && taken.get(name) === null) {
            // a skill the package ships too: the user's, when the user chose it (use <name> mine); the package's, when
            // the user chose that (use <name> ours)
            if (shippedOf(up).includes(name)) continue;
            const s = skills.find(x => x.name === name);
            const c = keptOf(up).includes(name) ? piSkillCheck(dir, name) : null;
            if (c?.skill && c.ok) {
              Object.assign(s, { shipped: s.shipped ?? s.dir, dir, field: up.field, pack: up.pack, requires: c.requires, optional: c.optional ?? [],
                                 user_pack: `${up.field}/${up.pack}` });
              delete s.own;
              taken.set(name, file);
              continue;
            }
            problems.push(existsSync(join(dir, "SKILL.md"))
              ? `${file} names ${name}, which the package ships too: pi loads ${dir} as your own version of it, not as a skill of this pack (node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use ${name} mine: as this pack's; use ${name} ours: the package's)`
              : `${file} names ${name}, a shipped skill, and ${dir} is not there; left out of the pack`);
            continue;
          }
          if (taken.has(name)) { problems.push(`${file} names ${name}, which ${taken.get(name)} names already; left out`); continue; }
          const c = piSkillCheck(dir, name);
          if (!c.skill) { problems.push(`${file} names ${name}, but ${join(dir, "SKILL.md")} is no skill of that name; left out`); continue; }
          if (!c.ok) { problems.push(`${join(dir, "SKILL.md")}: ${c.reason}; left out`); continue; }
          taken.set(name, file);
          skills.push({ name, dir, field: up.field, pack: up.pack, requires: c.requires, optional: c.optional ?? [], user_pack: `${up.field}/${up.pack}` });
        }
      } catch (e) { problems.push(`${up.dir}: not read (${e.message}); its skills are left out`); }
    }
    if (packsRead) {
      // a skill of the user's in no pack: a folder of <agentDir>/skills that no pack.json names, that is no shipped
      // skill and no local version of one, and that pi loads under its folder name
      const named = new Set(packs.flatMap(up => (Array.isArray(up.manifest?.skills) ? up.manifest.skills : []).filter(n => typeof n === "string")));
      const userDirs = dirs(userSkillsDir(agentDir));
      for (const name of userDirs) {
        if (named.has(name) || shipped.has(name) || (name.endsWith(LOCAL) && shipped.has(name.slice(0, -LOCAL.length)))) continue;
        const dir = join(userSkillsDir(agentDir), name), md = join(dir, "SKILL.md");
        if (!existsSync(md)) continue;
        if (name === RULES) { problems.push(`${md}: ${RULES_LEFT_OUT}`); continue; }
        const c = piSkillCheck(dir, name);
        if (!c.skill) {
          // pi loads a skill under its frontmatter name; when another skill pi loads has that name too (a shipped
          // one, or the folder of <agentDir>/skills of that name that declares it), pi keeps the first it finds
          const as = c.declared ? piSkillCheck(dir, c.declared) : null;
          const userOther = as?.ok && userDirs.includes(c.declared) ? join(userSkillsDir(agentDir), c.declared) : null;
          const other = !as?.ok ? null
            : userOther && piSkillCheck(userOther, c.declared).ok ? userOther
            : shipped.has(c.declared) ? (s => s.shipped ?? s.dir)(skills.find(s => s.name === c.declared))
            : null;
          if (other) {
            problems.push(`${md}: its frontmatter name ${JSON.stringify(c.declared)} is also the name of ${other}: pi keeps the first it finds of two skills of one name; make its frontmatter name the folder name ${JSON.stringify(name)}`);
            continue;
          }
          // molagent links and logs a skill under its folder name
          problems.push(as?.ok
            ? `${md}: pi loads it as the skill ${JSON.stringify(c.declared)}, its frontmatter name; molagent links a skill under its folder name ${JSON.stringify(name)} only, so it has no $MOLAGENT_SKILLS path and no log; make the two names the same`
            : `${md}: its frontmatter name is not the folder name ${JSON.stringify(name)}; left out`);
          continue;
        }
        if (!c.ok) { problems.push(`${md}: ${c.reason}; left out`); continue; }
        skills.push({ name, dir, field: null, pack: null, requires: c.requires, optional: c.optional ?? [] });
      }
    }
    skills.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  }
  return { skills, problems };
}

/**
 * What the package ships now that a user's pack has too: [{ field, pack, dir, file, tools, skills, names, pending,
 * kept }]. tools: the ids of the pack's tools files the package has (lib/tools.mjs userToolFiles conflict or kept);
 * skills: the names in pack.json of shipped skills whose folder <agentDir>/skills/<name> is there; pending: the names
 * the user has not chosen for yet, kept: those the user chose to keep (pack.json kept); a name the user chose the
 * package's for (pack.json shipped) is in none of them.
 */
export function packConflicts(pkgRoot, agentDir) {
  if (!agentDir) return [];
  const shipped = new Set(scanSkills(pkgRoot).skills.map(s => s.name));
  let tf = [];
  try { tf = userToolFiles(pkgRoot, agentDir).files; } catch { tf = []; }
  const out = [];
  for (const up of userPacks(agentDir)) {
    const tools = tf.filter(e => e.up.dir === up.dir && (e.state === "conflict" || e.state === "kept")).map(e => e.id);
    const skills = (Array.isArray(up.manifest?.skills) ? up.manifest.skills : [])
      .filter(n => typeof n === "string" && shipped.has(n) && existsSync(join(userSkillsDir(agentDir), n, "SKILL.md")));
    const names = [...new Set([...tools, ...skills])].sort();
    if (!names.length) continue;
    const kept = keptOf(up), chosen = shippedOf(up);
    if (names.every(n => chosen.includes(n))) continue;
    out.push({ field: up.field, pack: up.pack, dir: up.dir, file: join(up.dir, "pack.json"), tools, skills, names,
               pending: names.filter(n => !kept.includes(n) && !chosen.includes(n)), kept: names.filter(n => kept.includes(n)) });
  }
  return out;
}

/** The skills of scanSkills, without its problems. */
export function listSkills(pkgRoot, agentDir = null) {
  return scanSkills(pkgRoot, agentDir).skills;
}

/** The file in an own version that names its base: the package commit and the hash of the shipped folder. */
export const BASE_FILE = ".molagent-base.json";

/** The suffix of a local version's folder and name: <agent folder>/skills/<name>-local is the user's version of <name>. */
export const LOCAL = "-local";

/** <agentDir>/skills, the user's own skills, which pi loads before the package's. */
export function userSkillsDir(agentDir) {
  return join(agentDir, "skills");
}

// pi's own frontmatter parser (its utils/frontmatter.js, the yaml package, exported from the package index), so an
// own version counts exactly when pi loads it. The extension sets the one of the pi it runs in; elsewhere (the tests,
// the command lines) loadPiParser() imports it from the package's peer dependency @earendil-works/pi-coding-agent.
let piParse = null;
/** Use this parser (pi's parseFrontmatter) to check the user's own versions. */
export function setFrontmatterParser(fn) { piParse = typeof fn === "function" ? fn : null; }
/** Import pi's parseFrontmatter when none is set (with agentDir: only when it has a skills folder); true when one is set. */
export async function loadPiParser(agentDir = null) {
  if (piParse) return true;
  if (agentDir && !existsSync(userSkillsDir(agentDir))) return false;
  try { setFrontmatterParser((await import("@earendil-works/pi-coding-agent")).parseFrontmatter); } catch { /* not installed */ }
  return Boolean(piParse);
}

/**
 * Would pi load <dir>/SKILL.md as the skill <name>? pi's rule (core/skills.js loadSkillFromFile): a frontmatter that
 * does not parse, or a missing or empty description, gives no skill; the name is the frontmatter's, else the
 * folder's. Returns { skill: false } when the file is absent, { skill: false, declared } when it names another skill
 * (declared: that name), { skill: true, ok: false, reason } when pi would not load it, { skill: true, ok: true,
 * requires } when it would.
 */
export function piSkillCheck(dir, name) {
  let text;
  try { text = readFileSync(join(dir, "SKILL.md"), "utf8"); } catch { return { skill: false }; }
  if (!piParse) {
    const fm = frontmatter(text);
    if (fm.name !== undefined && fm.name !== "" && fm.name !== name) return { skill: false, declared: fm.name };
    if (!fm.description) return { skill: true, ok: false, reason: "its frontmatter has no description, so pi does not load it (checked without pi's parser)" };
    return { skill: true, ok: true, requires: fm.requires ?? [], optional: fm.optional ?? [] };
  }
  let fm;
  try { fm = piParse(text).frontmatter ?? {}; }
  catch (e) { return { skill: true, ok: false, reason: `pi cannot parse its frontmatter (${String(e?.message ?? e).split("\n")[0]}), so pi does not load it` }; }
  if (!fm || typeof fm !== "object") fm = {};
  if (typeof fm.name === "string" && fm.name !== "" && fm.name !== name) return { skill: false, declared: fm.name };
  if (typeof fm.description !== "string" || fm.description.trim() === "") {
    return { skill: true, ok: false, reason: "its frontmatter has no description, or an empty one, so pi does not load it" };
  }
  const ids = r => (typeof r === "string" ? r.split(/\s+/).filter(Boolean) : Array.isArray(r) ? r.map(String) : []);
  const meta = fm.metadata && typeof fm.metadata === "object" ? fm.metadata : {};
  return { skill: true, ok: true, requires: ids(meta.requires), optional: ids(meta.optional) };
}

/**
 * The user's own versions of the named skills: <agentDir>/skills/<name>/SKILL.md that pi loads as <name>, else
 * <agentDir>/skills/<name>-local/SKILL.md that pi loads as <name>-local (a local version: local holds that name)
 * (piSkillCheck). { own: Map name -> { dir, requires, base, local? }, broken: [{ name, dir, file, reason }] }: base is the
 * parsed .molagent-base.json, or null when there is none or it does not parse (an own version of unknown base);
 * broken holds the own versions pi would not load, for which the shipped skill stays in use.
 */
export function checkOwnVersions(agentDir, names) {
  const own = new Map(), broken = [];
  if (!agentDir) return { own, broken };
  const root = userSkillsDir(agentDir);
  for (const name of names) {
    let dir = join(root, name), local = null;
    let c = piSkillCheck(dir, name);
    if (!c.skill) {
      local = `${name}${LOCAL}`;
      dir = join(root, local);
      c = piSkillCheck(dir, local);
    }
    if (!c.skill) continue;
    if (!c.ok) { broken.push({ name, dir, file: join(dir, "SKILL.md"), reason: c.reason }); continue; }
    let base = null;
    try { const b = JSON.parse(readFileSync(join(dir, BASE_FILE), "utf8")); if (b && typeof b === "object" && !Array.isArray(b)) base = b; } catch { /* none */ }
    own.set(name, local ? { dir, requires: c.requires, optional: c.optional ?? [], base, local }
                        : { dir, requires: c.requires, optional: c.optional ?? [], base });
  }
  return { own, broken };
}

/** The own versions pi loads (checkOwnVersions's own). */
export function ownVersions(agentDir, names) {
  return checkOwnVersions(agentDir, names).own;
}

/**
 * The view's place for a package: <agentDir>/molagent/active-skills when the package sits inside
 * the agent folder (the installed package), else active-skills-<first 8 hex of sha256(package root)>.
 */
export function viewDirFor(agentDir, pkgRoot) {
  const real = p => { try { return realpathSync(p); } catch { return resolve(p); } };
  const pkg = real(pkgRoot), agent = real(agentDir);
  const rel = relative(agent, pkg);
  const inside = rel !== "" && !rel.startsWith("..") && !isAbsolute(rel);
  const name = inside ? "active-skills"
    : `active-skills-${createHash("sha256").update(pkg).digest("hex").slice(0, 8)}`;
  return join(agentDir, "molagent", name);
}

/**
 * The view's place when the agent folder cannot hold it: <tmp>/molagent-views-<user>/<the same name>.
 * The user's folder is made 0700 and must be this user's and writable by no one else.
 */
export function tempViewDir(agentDir, pkgRoot) {
  const user = (() => { try { return userInfo().username; } catch { return String(process.getuid?.() ?? "user"); } })();
  return join(tmpdir(), `molagent-views-${user}`, viewDirFor(agentDir, pkgRoot).split(/[\\/]/).pop());
}

/**
 * Build the view in its place (viewDirFor), else in the user's temporary folder (tempViewDir).
 * Returns { view, place: "agent" | "temp" | null, built, errors }: view is null when neither place
 * could hold it, and errors holds "<place>: <reason>" for each place that failed.
 */
export function ensureView(agentDir, pkgRoot) {
  const errors = [];
  const at = viewDirFor(agentDir, pkgRoot);
  try { return { view: at, place: "agent", built: buildView(at, pkgRoot, agentDir), errors }; }
  catch (e) { errors.push(`${at}: ${e.message}`); }
  const tmp = tempViewDir(agentDir, pkgRoot);
  try {
    const own = dirname(tmp);
    mkdirSync(own, { recursive: true, mode: 0o700 });
    const st = lstatSync(own);
    if (!st.isDirectory() || (process.getuid && st.uid !== process.getuid()) || (st.mode & 0o022)) {
      throw new Error(`${own} is not a folder of this user that only this user can write`);
    }
    return { view: tmp, place: "temp", built: buildView(tmp, pkgRoot, agentDir), errors };
  } catch (e) { errors.push(`${tmp}: ${e.message}`); }
  return { view: null, place: null, built: null, errors };
}

/** The file in a view that names the package it belongs to (its real path, one line). */
export const OWNER = ".package";

/**
 * Write the view: viewDir/<name> -> the skill's folder, one link per listed skill (a local version also as
 * viewDir/<name>-local), and viewDir/.package naming the package. Each entry is written under a temporary name and renamed
 * into place. Links of names no longer listed are removed; anything else in viewDir is left alone
 * and reported. With agentDir, a skill the user has an own version of links to that version.
 * Returns { viewDir, links, written, removed, foreign, problems } (problems: scanSkills's).
 */
export function buildView(viewDir, pkgRoot, agentDir = null) {
  const { skills, problems } = scanSkills(pkgRoot, agentDir);
  mkdirSync(viewDir, { recursive: true });
  const written = [], removed = [], foreign = [];
  const links = skills.flatMap(s => (s.local ? [{ name: s.name, dir: s.dir }, { name: s.local, dir: s.dir }] : [{ name: s.name, dir: s.dir }]));
  const names = new Set(links.map(s => s.name));
  for (const s of links) {
    const at = join(viewDir, s.name);
    let st = null;
    try { st = lstatSync(at); } catch { /* absent */ }
    if (st && !st.isSymbolicLink()) { foreign.push(s.name); continue; }
    if (st && readlinkSync(at) === s.dir) continue;
    const tmp = join(viewDir, `.${s.name}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);
    symlinkSync(s.dir, tmp, "dir");
    try { renameSync(tmp, at); } catch (e) { rmSync(tmp, { force: true }); throw e; }
    written.push(s.name);
  }
  const owner = realpathSync(pkgRoot) + "\n";
  let had = null;
  try { had = readFileSync(join(viewDir, OWNER), "utf8"); } catch { /* absent */ }
  if (had !== owner) {
    const tmp = join(viewDir, `${OWNER}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);
    writeFileSync(tmp, owner);
    try { renameSync(tmp, join(viewDir, OWNER)); } catch (e) { rmSync(tmp, { force: true }); throw e; }
  }
  for (const e of readdirSync(viewDir, { withFileTypes: true })) {
    if (TMP.test(e.name)) {
      // another build's entry in flight, unless it is old: then a crashed build left it
      try {
        const at = join(viewDir, e.name);
        if (Date.now() - lstatSync(at).mtimeMs > TMP_STALE_MS) { rmSync(at, { force: true }); removed.push(e.name); }
      } catch { /* gone meanwhile */ }
      continue;
    }
    if (names.has(e.name) || e.name === OWNER) continue;
    if (e.isSymbolicLink()) {
      rmSync(join(viewDir, e.name), { force: true });
      removed.push(e.name);
    } else {
      foreign.push(e.name);
    }
  }
  return { viewDir, links: skills.length, written, removed, foreign: foreign.sort(), problems };
}

// ─── command line ─────────────────────────────────────────────────────────────
function main(argv) {
  const usage = "usage: node lib/skills_view.mjs list [--pkg <root>] [--agent <dir>] | build <viewDir> [--pkg <root>] [--agent <dir>]";
  const args = [...argv];
  let pkg = ownPackage(), agent = null;
  for (const [flag, set] of [["--pkg", v => { pkg = v; }], ["--agent", v => { agent = v; }]]) {
    const i = args.indexOf(flag);
    if (i < 0) continue;
    if (!args[i + 1]) { console.error(usage); return 2; }
    set(resolve(args[i + 1]));
    args.splice(i, 2);
  }
  try {
    if (args[0] === "list" && args.length === 1) {
      const { skills, problems } = scanSkills(pkg, agent);
      for (const p of problems) console.error(`WARNING: ${p}`);
      console.log(JSON.stringify(skills, null, 2));
      return 0;
    }
    if (args[0] === "build" && args.length === 2) {
      const r = buildView(resolve(args[1]), pkg, agent);
      for (const p of r.problems) console.error(`WARNING: ${p}`);
      console.log(JSON.stringify(r, null, 2));
      return 0;
    }
  } catch (e) {
    console.error(`ERROR: ${e.message}`);
    return 1;
  }
  console.error(usage);
  return 2;
}

// Run as a command only when this file is the script node was given. The test never throws: an
// unusual process.argv (pi's compiled binary, a path that does not exist) only means "imported".
let asCommand = false;
try {
  asCommand = Boolean(process.argv[1]) &&
    realpathSync(resolve(process.argv[1])) === realpathSync(fileURLToPath(import.meta.url));
} catch { /* imported */ }
if (asCommand) loadPiParser().then(() => { process.exitCode = main(process.argv.slice(2)); });
