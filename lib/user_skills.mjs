// user_skills.mjs — the user's own versions of shipped skills: the folder hash, "make it mine", and what the first
// session after an update offers for each own version (keep, take, merge, drop).
// Plain Node (ESM, node: modules only; git for a merge), used by skill-standard's step, the extension and the tests.
//
//   node lib/user_skills.mjs mine <name> [--from <folder>] [--agent <dir>] [--pkg <root>]
//                                                   make an own version of a shipped skill (of <folder>, a changed copy)
//   node lib/user_skills.mjs hash <folder>                                the folder's hash
//   node lib/user_skills.mjs list [--agent <dir>] [--pkg <root>]          the own versions and their state, as JSON
//
// <dir> defaults to pi's agent folder ($PI_CODING_AGENT_DIR, else ~/.pi/agent), <root> to the package that holds
// this file.
//
// An own version is <agent folder>/skills/<name>/ with .molagent-base.json; the shipped folder it was made from is
// kept in <agent folder>/molagent/bases/<name>/, so a merge never needs the package's git history. A folder there of
// a shipped name with no .molagent-base.json is an own version of unknown base: never merged.

import { createHash, randomBytes } from "node:crypto";
import { spawnSync } from "node:child_process";
import { chmodSync, cpSync, existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, realpathSync,
         renameSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { BASE_FILE, ownPackage, ownVersions, scanSkills, userSkillsDir } from "./skills_view.mjs";
import { packageInfo } from "./status.mjs";

/** The version of the .molagent-base.json format. */
export const BASE_VERSION = 1;
/** Left out of a folder's hash and of a merge: what running a skill's scripts writes into it. */
const SKIP_DIRS = new Set(["__pycache__", ".pytest_cache"]);
const SKIP_FILE = n => n.endsWith(".pyc") || n === ".DS_Store";

/** pi's agent folder, as pi takes it: $PI_CODING_AGENT_DIR (~ expanded), else ~/.pi/agent. */
export function agentDirOf(env = process.env) {
  const d = env.PI_CODING_AGENT_DIR;
  if (!d) return join(homedir(), ".pi", "agent");
  return d === "~" ? homedir() : d.startsWith("~/") ? join(homedir(), d.slice(2)) : resolve(d);
}
export function basesDir(agentDir) { return join(agentDir, "molagent", "bases"); }
export function backupsDir(agentDir) { return join(agentDir, "molagent", "backups"); }
export function mergesDir(agentDir) { return join(agentDir, "molagent", "merges"); }

/** A local date, YYYY-MM-DD, and a time stamp, YYYYMMDD-HHMMSS. */
function stamps(d = new Date()) {
  const p = x => String(x).padStart(2, "0");
  const date = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  return { date, stamp: `${date.replace(/-/g, "")}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}` };
}

/**
 * The entries of a skill folder: Map relative path (with /) -> { type "f" | "l", data (Buffer, or the link's
 * target), exec }. Folders count only through what they hold (as in git); .molagent-base.json at the top,
 * __pycache__ and .pytest_cache folders, .pyc files and .DS_Store are left out.
 */
export function folderEntries(dir) {
  const out = new Map();
  const walk = (abs, rel) => {
    for (const n of readdirSync(abs).sort()) {
      const a = join(abs, n), r = rel ? `${rel}/${n}` : n;
      if (!rel && n === BASE_FILE) continue;
      const st = lstatSync(a);
      if (st.isSymbolicLink()) { out.set(r, { type: "l", data: readlinkSync(a), exec: false }); continue; }
      if (st.isDirectory()) { if (!SKIP_DIRS.has(n)) walk(a, r); continue; }
      if (!st.isFile() || SKIP_FILE(n)) continue;
      out.set(r, { type: "f", data: readFileSync(a), exec: (st.mode & 0o111) !== 0 });
    }
  };
  walk(dir, "");
  return out;
}

/**
 * The hash of a skill folder, "sha256:<hex>": sha256 over one line per entry in sorted path order,
 * "f <x|-> <path>\0<sha256 of the bytes>" for a file (x: executable), "l - <path>\0<target>" for a link. The same
 * function for the shipped folder, an own version (its .molagent-base.json left out) and a kept base.
 */
export function hashFolder(dir) {
  const h = createHash("sha256");
  const entries = [...folderEntries(dir)].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  for (const [r, e] of entries) {
    const body = e.type === "f" ? createHash("sha256").update(e.data).digest("hex") : String(e.data);
    h.update(`${e.type} ${e.exec ? "x" : "-"} ${r}\0${body}\n`);
  }
  return `sha256:${h.digest("hex")}`;
}

/** The shipped skill of a name (scanSkills of the package alone), or null. */
export function shippedSkill(pkgRoot, name) {
  return scanSkills(pkgRoot).skills.find(s => s.name === name) ?? null;
}

const tmpName = (dir, name) => join(dir, `.${name}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);

/** Copy a folder to dest through a temporary folder next to it, then rename it into place; dest must not exist. */
function copyInto(src, dest, extra = null) {
  mkdirSync(dirname(dest), { recursive: true });
  const tmp = tmpName(dirname(dest), dest.split(sep).pop());
  try {
    cpSync(src, tmp, { recursive: true, verbatimSymlinks: true, preserveTimestamps: true,
                       filter: s => !SKIP_DIRS.has(s.split(sep).pop()) && !SKIP_FILE(s.split(sep).pop()) });
    if (extra) extra(tmp);
    renameSync(tmp, dest);
  } catch (e) { rmSync(tmp, { recursive: true, force: true }); throw e; }
}

/** Write a JSON file under a temporary name and rename it into place. */
export function writeJson(file, obj) {
  mkdirSync(dirname(file), { recursive: true });
  const tmp = tmpName(dirname(file), file.split(sep).pop());
  writeFileSync(tmp, JSON.stringify(obj, null, 2) + "\n");
  try { renameSync(tmp, file); } catch (e) { rmSync(tmp, { force: true }); throw e; }
}

/** The .molagent-base.json of an own version made now from a shipped skill. */
function baseRecord(pkgRoot, skill, hash, now) {
  const p = packageInfo(pkgRoot);
  return { base: BASE_VERSION, name: skill.name, package: { version: p.version, commit: p.commit },
           shipped: relative(pkgRoot, skill.dir).split(sep).join("/"), hash, date: stamps(now).date };
}

/** Replace <agent folder>/molagent/bases/<name> with a copy of the shipped folder; returns its path. */
function keepBase(agentDir, skill) {
  const at = join(basesDir(agentDir), skill.name);
  const old = existsSync(at) ? tmpName(basesDir(agentDir), `${skill.name}.old`) : null;
  if (old) renameSync(at, old);
  try { copyInto(skill.dir, at); } catch (e) { if (old) renameSync(old, at); throw e; }
  if (old) rmSync(old, { recursive: true, force: true });
  return at;
}

/** Move a folder (or link) to <agent folder>/molagent/backups/skills/<name>.<stamp>[-n]; returns the new path. */
function toBackups(agentDir, path, name, now) {
  const dir = join(backupsDir(agentDir), "skills");
  mkdirSync(dir, { recursive: true });
  const { stamp } = stamps(now);
  let at = join(dir, `${name}.${stamp}`);
  for (let n = 2; existsSync(at); n++) at = join(dir, `${name}.${stamp}-${n}`);
  renameSync(path, at);
  return at;
}

/**
 * Make it mine: copy the shipped skill to <agent folder>/skills/<name>/ with .molagent-base.json (package commit,
 * hash of the shipped folder, date), and keep the shipped folder as it is now in <agent folder>/molagent/bases/<name>/.
 * from: a changed copy of the skill (skill-standard's working copy) to copy in place of the shipped folder; the base
 * is the shipped folder all the same. Returns { state: "MINE", dir, base, hash } or { state: "NO_SKILL" | "ALREADY" }.
 */
export function makeMine(pkgRoot, agentDir, name, now = new Date(), from = null) {
  const skill = shippedSkill(pkgRoot, name);
  if (!skill) return { state: "NO_SKILL", name, pkg: pkgRoot };
  if (from && !existsSync(join(from, "SKILL.md"))) throw new Error(`${from} holds no SKILL.md`);
  const dir = join(userSkillsDir(agentDir), name);
  if (existsSync(dir) || isLink(dir)) return { state: "ALREADY", name, dir, based: existsSync(join(dir, BASE_FILE)) };
  const hash = hashFolder(skill.dir);
  const rec = baseRecord(pkgRoot, skill, hash, now);
  const base = keepBase(agentDir, skill);
  const src = from ? resolve(from) : skill.dir;
  copyInto(src, dir, tmp => writeFileSync(join(tmp, BASE_FILE), JSON.stringify(rec, null, 2) + "\n"));
  for (const [what, d, want, of] of [["the own version", dir, from ? hashFolder(src) : hash, src], ["the kept base", base, hash, skill.dir]]) {
    if (hashFolder(d) !== want) throw new Error(`${what} ${d} is not the same as ${of}`);
  }
  return { state: "MINE", name, dir, base, hash, shipped: skill.dir };
}

function isLink(p) { try { return lstatSync(p).isSymbolicLink(); } catch { return false; } }

/**
 * Each own version of a shipped skill and what the first session after an update offers for it:
 * [{ name, dir, kind "based" | "unknown", base (the .molagent-base.json or null), shipped, shippedHash, ownHash,
 *    baseDir (the kept base, when its hash is the recorded one), state }].
 * state: "equal" (the same as the shipped one now: offer to drop), "changed" (the shipped one changed since the base
 * and the user has not kept theirs against this one: keep, take or merge), "current" (the shipped one is the base,
 * or the one the user kept theirs against: nothing to ask), "unknown" (no .molagent-base.json: named, never merged).
 */
export function ownStates(pkgRoot, agentDir) {
  const shipped = scanSkills(pkgRoot).skills;
  const own = ownVersions(agentDir, shipped.map(s => s.name));
  const out = [];
  for (const s of shipped) {
    const o = own.get(s.name);
    if (!o) continue;
    const shippedHash = hashFolder(s.dir), ownHash = hashFolder(o.dir);
    const b = o.base;
    const kept = join(basesDir(agentDir), s.name);
    const baseDir = b && existsSync(kept) && hashFolder(kept) === b.hash ? kept : null;
    let state;
    if (ownHash === shippedHash) state = "equal";
    else if (!b) state = "unknown";
    else if (b.hash === shippedHash || b.kept?.hash === shippedHash) state = "current";
    else state = "changed";
    out.push({ name: s.name, dir: o.dir, kind: b ? "based" : "unknown", base: b, shipped: s.dir, shippedHash, ownHash,
               baseDir, state });
  }
  return out;
}

/** Keep mine: the own version stays; its .molagent-base.json records the shipped hash it was kept against. */
export function keepMine(pkgRoot, agentDir, name, now = new Date()) {
  const dir = join(userSkillsDir(agentDir), name);
  const file = join(dir, BASE_FILE);
  const b = JSON.parse(readFileSync(file, "utf8"));
  const skill = shippedSkill(pkgRoot, name);
  const p = packageInfo(pkgRoot);
  b.kept = { hash: hashFolder(skill.dir), commit: p.commit, date: stamps(now).date };
  writeJson(file, b);
  return { state: "KEPT", name, dir };
}

/**
 * Take the new one: the own version goes to <agent folder>/molagent/backups/skills/, a copy of the shipped folder
 * with a new .molagent-base.json takes its place, and the kept base becomes the shipped folder.
 */
export function takeNew(pkgRoot, agentDir, name, now = new Date()) {
  const dir = join(userSkillsDir(agentDir), name);
  const skill = shippedSkill(pkgRoot, name);
  const hash = hashFolder(skill.dir);
  const rec = baseRecord(pkgRoot, skill, hash, now);
  const staged = tmpName(userSkillsDir(agentDir), `${name}.new`);
  copyInto(skill.dir, staged, tmp => writeFileSync(join(tmp, BASE_FILE), JSON.stringify(rec, null, 2) + "\n"));
  const backup = toBackups(agentDir, dir, name, now);
  renameSync(staged, dir);
  keepBase(agentDir, skill);
  return { state: "TAKEN", name, dir, backup };
}

/** Drop the own version: it goes to <agent folder>/molagent/backups/skills/, its kept base is removed. */
export function dropMine(agentDir, name, now = new Date()) {
  const dir = join(userSkillsDir(agentDir), name);
  const backup = toBackups(agentDir, dir, name, now);
  rmSync(join(basesDir(agentDir), name), { recursive: true, force: true });
  return { state: "DROPPED", name, backup };
}

const same = (a, b) => (!a && !b) || (a && b && a.type === b.type && (a.type === "l" ? a.data === b.data : a.data.equals(b.data)));
const sameExec = (a, b) => same(a, b) && (!a || a.exec === b.exec);
const binary = e => e && (e.type === "l" || e.data.includes(0));

/** git merge-file of three texts: { text, conflicts } (conflicts: the line numbers of each <<<<<<< in text). */
function mergeFile(mine, base, theirs, work) {
  const f = n => join(work, n);
  writeFileSync(f("mine"), mine); writeFileSync(f("base"), base); writeFileSync(f("new"), theirs);
  const r = spawnSync("git", ["merge-file", "-p", "-L", "mine", "-L", "base", "-L", "new", f("mine"), f("base"), f("new")],
                      { maxBuffer: 64 * 1024 * 1024 });
  if (r.error) throw new Error(`git merge-file could not run (${r.error.message}): a merge needs git`);
  if (r.status === null || r.status < 0 || r.status > 127) throw new Error(`git merge-file failed: ${String(r.stderr)}`);
  const text = r.stdout;
  const lines = [];
  text.toString("utf8").split("\n").forEach((l, i) => { if (l.startsWith("<<<<<<< mine")) lines.push(i + 1); });
  return { text, conflicts: lines };
}

/**
 * Merge: per file, the own version's change and the shipped change since the kept base, with git merge-file and the
 * kept base as base. With no conflict the merged folder becomes the own version (the old one goes to backups) and its
 * base the shipped folder now. With a conflict nothing of the own version changes: the merged files, with conflict
 * markers in the files that conflict, are written to <agent folder>/molagent/merges/<name>.<stamp>/.
 * Returns { state: "MERGED", dir, backup, files } or { state: "CONFLICT", conflicts: [{ file, lines, why }], folder }
 * or { state: "NO_BASE" } when the kept base is missing or not the recorded one.
 */
export function mergeMine(pkgRoot, agentDir, name, now = new Date()) {
  const st = ownStates(pkgRoot, agentDir).find(s => s.name === name);
  if (!st || !st.baseDir) return { state: "NO_BASE", name };
  const B = folderEntries(st.baseDir), M = folderEntries(st.dir), N = folderEntries(st.shipped);
  const work = tmpName(mergesDir(agentDir), `${name}.work`);
  mkdirSync(work, { recursive: true });
  const result = new Map(), conflicts = [], files = [];
  try {
    for (const r of [...new Set([...B.keys(), ...M.keys(), ...N.keys()])].sort()) {
      const b = B.get(r), m = M.get(r), n = N.get(r);
      if (sameExec(m, n)) { if (m) result.set(r, m); continue; }
      if (same(b, m) && (!b || b.exec === m.exec)) { if (n) result.set(r, n); files.push({ file: r, how: n ? "new" : "removed" }); continue; }
      if (same(b, n) && (!b || b.exec === n.exec)) { if (m) result.set(r, m); continue; }
      // both changed it, differently
      if (!m || !n) { conflicts.push({ file: r, lines: [], why: !m ? "you removed it, the new version changed it" : "the new version removed it, you changed it" }); if (m) result.set(r, m); continue; }
      if (binary(m) || binary(n) || binary(b)) { conflicts.push({ file: r, lines: [], why: "both changed it and it is not text" }); result.set(r, m); continue; }
      const mf = mergeFile(m.data, b ? b.data : Buffer.alloc(0), n.data, work);
      result.set(r, { type: "f", data: mf.text, exec: m.exec });
      if (mf.conflicts.length) conflicts.push({ file: r, lines: mf.conflicts, why: "both changed the same lines" });
      else files.push({ file: r, how: "merged" });
    }
  } finally {
    rmSync(work, { recursive: true, force: true });
    // a clean merge leaves no empty merges folder behind
    try { if (!readdirSync(mergesDir(agentDir)).length) rmSync(mergesDir(agentDir), { recursive: true }); } catch { /* not there */ }
  }
  const write = dest => {
    for (const [r, e] of result) {
      const at = join(dest, ...r.split("/"));
      mkdirSync(dirname(at), { recursive: true });
      if (e.type === "l") symlinkSync(e.data, at); else { writeFileSync(at, e.data); if (e.exec) chmodSync(at, 0o755); }
    }
  };
  const { stamp } = stamps(now);
  if (conflicts.length) {
    let folder = join(mergesDir(agentDir), `${name}.${stamp}`);
    for (let k = 2; existsSync(folder); k++) folder = join(mergesDir(agentDir), `${name}.${stamp}-${k}`);
    mkdirSync(folder, { recursive: true });
    write(folder);
    return { state: "CONFLICT", name, dir: st.dir, conflicts, folder };
  }
  const skill = shippedSkill(pkgRoot, name);
  const rec = { ...baseRecord(pkgRoot, skill, st.shippedHash, now), merged: { from: st.base.hash, date: stamps(now).date } };
  const staged = tmpName(userSkillsDir(agentDir), `${name}.merged`);
  mkdirSync(staged, { recursive: true });
  try { write(staged); writeFileSync(join(staged, BASE_FILE), JSON.stringify(rec, null, 2) + "\n"); }
  catch (e) { rmSync(staged, { recursive: true, force: true }); throw e; }
  const backup = toBackups(agentDir, st.dir, name, now);
  renameSync(staged, st.dir);
  keepBase(agentDir, skill);
  return { state: "MERGED", name, dir: st.dir, backup, files };
}

// ─── command line ─────────────────────────────────────────────────────────────
function main(argv) {
  const usage = "usage: node lib/user_skills.mjs mine <name> [--from <folder>] [--agent <dir>] [--pkg <root>] | hash <folder> | list [--agent <dir>] [--pkg <root>]";
  const args = [...argv];
  let pkg = ownPackage(), agent = agentDirOf(), from = null;
  for (const [flag, set] of [["--pkg", v => { pkg = v; }], ["--agent", v => { agent = v; }], ["--from", v => { from = v; }]]) {
    const i = args.indexOf(flag);
    if (i < 0) continue;
    if (!args[i + 1]) { console.error(usage); return 2; }
    set(resolve(args[i + 1]));
    args.splice(i, 2);
  }
  try {
    if (args[0] === "hash" && args.length === 2) { console.log(hashFolder(resolve(args[1]))); return 0; }
    if (args[0] === "list" && args.length === 1) {
      console.log(JSON.stringify(ownStates(pkg, agent).map(({ name, dir, kind, state, base }) => ({ name, dir, kind, state, base })), null, 2));
      return 0;
    }
    if (args[0] === "mine" && args.length === 2) {
      const r = makeMine(pkg, agent, args[1], new Date(), from);
      if (r.state === "NO_SKILL") { console.log(`STATE=NO_SKILL NAME=${r.name} PACKAGE=${pkg}`); return 3; }
      if (r.state === "ALREADY") {
        console.log(`STATE=ALREADY_MINE NAME=${r.name} DIR=${r.dir} BASE=${r.based ? "recorded" : "unknown"}`);
        return 4;
      }
      console.log(`STATE=MINE NAME=${r.name} DIR=${r.dir} BASE=${r.base} HASH=${r.hash}`);
      return 0;
    }
  } catch (e) {
    console.error(`ERROR: ${e.message}`);
    return 1;
  }
  console.error(usage);
  return 2;
}

let asCommand = false;
try {
  asCommand = Boolean(process.argv[1]) &&
    realpathSync(resolve(process.argv[1])) === realpathSync(fileURLToPath(import.meta.url));
} catch { /* imported */ }
if (asCommand) process.exitCode = main(process.argv.slice(2));
