// user_skills.mjs — the user's own versions of shipped skills: the folder hash, "make it mine", what the first session
// after an update does with each own version, the versions put aside, and the backups.
// Plain Node (ESM, node: modules only), used by skill-standard's step, the extension and the tests.
//
//   node lib/user_skills.mjs mine <name> [--from <folder>] [--agent <dir>] [--pkg <root>]
//                                                   make an own version of a shipped skill (of <folder>, a changed copy)
//   node lib/user_skills.mjs use <name> ours|mine [--agent <dir>] [--pkg <root>]
//                                                   use the package's skill (yours set aside) or yours
//   node lib/user_skills.mjs hash <folder>                                the folder's hash
//   node lib/user_skills.mjs list [--agent <dir>] [--pkg <root>]          the own versions and their state, as JSON
//
// <dir> defaults to pi's agent folder ($PI_CODING_AGENT_DIR, else ~/.pi/agent), <root> to the package that holds
// this file.
//
// An own version is <agent folder>/skills/<name>/ with .molagent-base.json (the shipped folder's hash when it was
// made). A folder there of a shipped name with no .molagent-base.json is an own version of unknown base. pi uses the
// own version in place of the shipped skill. "use <name> ours" sets it aside in
// <agent folder>/molagent/your-versions/<name>/, where pi does not load it; "use <name> mine" brings it back.

import { createHash, randomBytes } from "node:crypto";
import { spawnSync } from "node:child_process";
import { chmodSync, cpSync, existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, realpathSync,
         renameSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { basename, dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { BASE_FILE, LOCAL, loadPiParser, ownPackage, ownVersions, scanSkills, userSkillsDir } from "./skills_view.mjs";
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
export function backupsDir(agentDir) { return join(agentDir, "molagent", "backups"); }
export function yoursDir(agentDir) { return join(agentDir, "molagent", "your-versions"); }
/** The record of a version set aside, in its folder. */
export const ASIDE_FILE = ".molagent-aside.json";
/** How many backups of each item are kept. */
export const BACKUPS_KEPT = 5;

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
      if (!rel && (n === BASE_FILE || n === ASIDE_FILE)) continue;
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
 * function for the shipped folder and an own version (its .molagent-base.json left out). dir itself may
 * be a link to the folder (a shipped skill may be one): it is followed, the links inside are not.
 */
export function hashFolder(dir, rename = null) {
  const h = createHash("sha256");
  const entries = [...folderEntries(dir)].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  for (const [r, e] of entries) {
    // a local version is hashed under the shipped name: its SKILL.md's name line read back as <name>
    const data = rename && r === "SKILL.md" && e.type === "f" ? Buffer.from(renameSkill(e.data.toString("utf8"), rename.from, rename.to)) : e.data;
    const body = e.type === "f" ? createHash("sha256").update(data).digest("hex") : String(e.data);
    h.update(`${e.type} ${e.exec ? "x" : "-"} ${r}\0${body}\n`);
  }
  return `sha256:${h.digest("hex")}`;
}

/**
 * A SKILL.md's text with the frontmatter's name line `name: <from>` as `name: <to>`; the rest as it is. Only the first
 * name line of the frontmatter (between the first two --- lines) changes.
 */
export function renameSkill(text, from, to) {
  const m = /^(---\r?\n)([\s\S]*?)(\r?\n---(?:\r?\n|$))/.exec(text);
  if (!m) return text;
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`^name:[ \\t]*(["']?)${esc(from)}\\1[ \\t]*$`, "m");
  if (!re.test(m[2])) return text;
  return m[1] + m[2].replace(re, `name: ${to}`) + m[3] + text.slice(m[0].length);
}

/**
 * The folder of the user's version of a shipped skill: <agent folder>/skills/<name>, else
 * <agent folder>/skills/<name>-local; first the one with a SKILL.md, then one that is there at all (a folder or a
 * link); else null.
 */
export function ownDirOf(agentDir, name) {
  const ds = [name, `${name}${LOCAL}`].map(n => join(userSkillsDir(agentDir), n));
  return ds.find(d => existsSync(join(d, "SKILL.md"))) ?? ds.find(d => existsSync(d) || isLink(d)) ?? null;
}

/** The hash of an own version's folder as the shipped skill's: a local version's name line read as <name>. */
export function ownHash(dir, name) {
  return basename(dir) === `${name}${LOCAL}` ? hashFolder(dir, { from: `${name}${LOCAL}`, to: name }) : hashFolder(dir);
}

/** The shipped skill of a name (scanSkills of the package alone), or null. */
export function shippedSkill(pkgRoot, name) {
  return scanSkills(pkgRoot).skills.find(s => s.name === name) ?? null;
}

const tmpName = (dir, name) => join(dir, `.${name}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);

/**
 * Copy a folder to dest through a temporary folder next to it, then rename it into place; dest must not exist.
 * A src that is itself a link (a shipped skill folder may be one) is followed: dest is a real folder with its
 * content. Links inside it are copied as links.
 */
function copyInto(src, dest, extra = null) {
  mkdirSync(dirname(dest), { recursive: true });
  const tmp = tmpName(dirname(dest), dest.split(sep).pop());
  src = realpathSync(src);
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

/** The .molagent-base.json of an own version made now from a shipped skill (hash: the shipped folder's, or null). */
function baseRecord(pkgRoot, skill, hash, now) {
  const p = packageInfo(pkgRoot);
  return { base: BASE_VERSION, name: skill.name, package: { version: p.version, commit: p.commit },
           shipped: relative(pkgRoot, skill.dir).split(sep).join("/"), hash, date: stamps(now).date };
}

/** Move a folder, file or link; across file systems a copy (links kept as links), then the original removed. */
export function moveTo(from, to) {
  try { renameSync(from, to); }
  catch (e) {
    if (e?.code !== "EXDEV") throw e;
    cpSync(from, to, { recursive: true, verbatimSymlinks: true, errorOnExist: true, force: false });
    rmSync(from, { recursive: true, force: true });
  }
}

/** Move a folder (or link) to <agent folder>/molagent/backups/<sub>/<name>.<stamp>[-n]; returns the new path. */
export function toBackups(agentDir, path, name, now, sub = "skills") {
  const dir = join(backupsDir(agentDir), sub);
  mkdirSync(dir, { recursive: true });
  const { stamp } = stamps(now);
  let at = join(dir, `${name}.${stamp}`);
  for (let n = 2; existsSync(at); n++) at = join(dir, `${name}.${stamp}-${n}`);
  moveTo(path, at);
  return at;
}

/**
 * Make it mine: copy the shipped skill to <agent folder>/skills/<name>-local/ (a local version: its SKILL.md names it
 * <name>-local) with .molagent-base.json (package commit, hash of the shipped folder, date). from: a changed copy of
 * the skill (skill-standard's working copy) to copy in place of the shipped folder; the base is the shipped folder all
 * the same, or baseHash when given (the committed folder of a shipped skill edited in place). Returns
 * { state: "MINE", dir, hash } or { state: "NO_SKILL" | "ALREADY" } (an own version is there, under either name).
 */
export function makeMine(pkgRoot, agentDir, name, now = new Date(), from = null, baseHash = null) {
  const skill = shippedSkill(pkgRoot, name);
  if (!skill) return { state: "NO_SKILL", name, pkg: pkgRoot };
  if (from && !existsSync(join(from, "SKILL.md"))) throw new Error(`${from} holds no SKILL.md`);
  const had = ownDirOf(agentDir, name);
  if (had) return { state: "ALREADY", name, dir: had, based: existsSync(join(had, BASE_FILE)) };
  const local = `${name}${LOCAL}`;
  const dir = join(userSkillsDir(agentDir), local);
  const hash = baseHash ?? hashFolder(skill.dir);
  const rec = baseRecord(pkgRoot, skill, hash, now);
  const src = from ? resolve(from) : skill.dir;
  copyInto(src, dir, tmp => {
    writeFileSync(join(tmp, BASE_FILE), JSON.stringify(rec, null, 2) + "\n");
    const md = join(tmp, "SKILL.md"), text = readFileSync(md, "utf8"), named = renameSkill(text, name, local);
    if (named === text) throw new Error(`${join(src, "SKILL.md")}: no frontmatter line name: ${name}`);
    writeFileSync(md, named);
  });
  if (ownHash(dir, name) !== (from ? hashFolder(src) : hash)) throw new Error(`the own version ${dir} is not the same as ${src}`);
  return { state: "MINE", name, dir, hash, shipped: skill.dir, local };
}

function isLink(p) { try { return lstatSync(p).isSymbolicLink(); } catch { return false; } }

/**
 * Each own version of a shipped skill and its state: [{ name, dir, kind "based" | "unknown", base (the
 * .molagent-base.json or null), shipped, shippedHash, ownHash, edited, state }].
 * state: "equal" (the same as the shipped one now), "changed" (the shipped one changed since the base and since the
 * user chose theirs again), "current" (the shipped one is the base, or the one the user chose theirs against),
 * "unknown" (no .molagent-base.json). edited: the own version differs from its base (false for no base: unknown).
 */
export function ownStates(pkgRoot, agentDir) {
  const shipped = scanSkills(pkgRoot).skills;
  const own = ownVersions(agentDir, shipped.map(s => s.name));
  const out = [];
  for (const s of shipped) {
    const o = own.get(s.name);
    if (!o) continue;
    const shippedHash = hashFolder(s.dir), ownHash = o.local ? hashFolder(o.dir, { from: o.local, to: s.name }) : hashFolder(o.dir);
    const b = o.base;
    let state;
    if (ownHash === shippedHash) state = "equal";
    else if (!b || (!b.hash && !b.kept)) state = "unknown";
    else if (b.hash === shippedHash || b.kept?.hash === shippedHash) state = "current";
    else state = "changed";
    out.push({ name: s.name, dir: o.dir, kind: b?.hash ? "based" : "unknown", base: b, shipped: s.dir, shippedHash, ownHash,
               edited: b?.hash ? ownHash !== b.hash : null, state });
  }
  return out;
}

/**
 * Keep mine: the own version stays in use; its .molagent-base.json records the shipped hash it was kept against (a
 * copy of unknown base gets one, with hash null).
 */
export function keepMine(pkgRoot, agentDir, name, now = new Date()) {
  const dir = ownDirOf(agentDir, name) ?? join(userSkillsDir(agentDir), name);
  const file = join(dir, BASE_FILE);
  const skill = shippedSkill(pkgRoot, name);
  let b;
  try { b = JSON.parse(readFileSync(file, "utf8")); } catch { b = baseRecord(pkgRoot, skill, null, now); }
  const p = packageInfo(pkgRoot);
  b.kept = { hash: hashFolder(skill.dir), commit: p.commit, date: stamps(now).date };
  writeJson(file, b);
  return { state: "KEPT", name, dir };
}

/** Drop the own version: it goes to <agent folder>/molagent/backups/skills/, and pi loads the shipped skill again. */
export function dropMine(agentDir, name, now = new Date()) {
  const dir = ownDirOf(agentDir, name) ?? join(userSkillsDir(agentDir), name);
  const backup = toBackups(agentDir, dir, basename(dir), now);
  return { state: "DROPPED", name, backup };
}

/**
 * Set the own version aside: <agent folder>/skills/<name> moves to <agent folder>/molagent/your-versions/<name>, with
 * .molagent-aside.json { name, date, package (the version in use then) }; pi loads the shipped skill. A version set
 * aside before under that name goes to the backups first.
 */
export function setAside(pkgRoot, agentDir, name, now = new Date()) {
  const from = ownDirOf(agentDir, name) ?? join(userSkillsDir(agentDir), name), folder = basename(from);
  const at = join(yoursDir(agentDir), folder);
  const older = existsSync(at) ? toBackups(agentDir, at, folder, now, "your-versions") : null;
  mkdirSync(yoursDir(agentDir), { recursive: true });
  moveTo(from, at);
  const p = packageInfo(pkgRoot);
  writeJson(join(at, ASIDE_FILE), { name, date: stamps(now).date, package: { version: p.version, commit: p.commit } });
  return { state: "ASIDE", name, dir: at, older };
}

/** The versions set aside: [{ name, dir, date }], by name. */
export function asideVersions(agentDir) {
  const out = [];
  let names = [];
  try { names = readdirSync(yoursDir(agentDir)).sort(); } catch { return out; }
  for (const n of names) {
    const dir = join(yoursDir(agentDir), n);
    try { if (!lstatSync(dir).isDirectory()) continue; } catch { continue; }
    let rec = {};
    try { rec = JSON.parse(readFileSync(join(dir, ASIDE_FILE), "utf8")); } catch { /* no record */ }
    out.push({ name: n, dir, date: rec.date ?? null });
  }
  return out;
}

/**
 * The user's switch for a shipped skill. "ours": the own version in <agent folder>/skills/<name> is set aside, pi uses
 * the shipped one ({ state: "OURS", dir, older } or "ALREADY_OURS"). "mine": the version set aside comes back, and the
 * own version is kept against the shipped one now, so the newer-package note stops until it changes again
 * ({ state: "MINE", dir, back: true when it came back } or "NONE": neither is there). "NO_SKILL": no shipped skill.
 */
export function useVersion(pkgRoot, agentDir, name, which, now = new Date()) {
  if (which === "package") which = "ours";
  if (which === "local") which = "mine";
  if (which !== "ours" && which !== "mine") throw new Error(`${which}: ours or mine (package or local)`);
  if (!shippedSkill(pkgRoot, name)) return { state: "NO_SKILL", name };
  const used = ownDirOf(agentDir, name);
  const inUse = Boolean(used) && existsSync(join(used, "SKILL.md"));
  if (which === "ours") return inUse ? { ...setAside(pkgRoot, agentDir, name, now), state: "OURS" } : { state: "ALREADY_OURS", name };
  let back = false, dir = used;
  if (!inUse) {
    // the version set aside: <name>-local (a local version) first, then <name>
    const folder = [`${name}${LOCAL}`, name].find(n => existsSync(join(yoursDir(agentDir), n, "SKILL.md")));
    if (!folder) return { state: "NONE", name };
    const aside = join(yoursDir(agentDir), folder);
    dir = join(userSkillsDir(agentDir), folder);
    if (existsSync(dir) || isLink(dir)) toBackups(agentDir, dir, folder, now);
    rmSync(join(aside, ASIDE_FILE), { force: true });
    mkdirSync(userSkillsDir(agentDir), { recursive: true });
    moveTo(aside, dir);
    back = true;
  }
  keepMine(pkgRoot, agentDir, name, now);
  return { state: "MINE", name, dir, back };
}

/**
 * Keep the newest BACKUPS_KEPT backups of each item in <agent folder>/molagent/backups and its subfolders (an item:
 * the name before .<YYYYMMDD-HHMMSS>[-n]); the older ones are deleted. Returns the paths deleted.
 */
export function pruneBackups(agentDir, keep = BACKUPS_KEPT) {
  const gone = [];
  const walk = dir => {
    let names = [];
    try { names = readdirSync(dir); } catch { return; }
    const items = new Map();
    for (const n of names) {
      const m = /^(.+)\.(\d{8}-\d{6})(?:-(\d+))?(\.[A-Za-z0-9.]+)?$/.exec(n);
      if (!m) { try { if (lstatSync(join(dir, n)).isDirectory()) walk(join(dir, n)); } catch { /* gone */ } continue; }
      const key = `${m[1]}${m[4] ?? ""}`;
      if (!items.has(key)) items.set(key, []);
      items.get(key).push({ n, order: `${m[2]}-${String(m[3] ?? 1).padStart(4, "0")}` });
    }
    for (const list of items.values()) {
      list.sort((a, b) => (a.order < b.order ? 1 : a.order > b.order ? -1 : 0));
      for (const x of list.slice(keep)) { rmSync(join(dir, x.n), { recursive: true, force: true }); gone.push(join(dir, x.n)); }
    }
  };
  walk(backupsDir(agentDir));
  return gone;
}

/**
 * A shipped skill edited by hand inside the package folder pi installed (pi's update resets that folder, so the edit
 * would be lost): with no own version yet, copied as one to <agent folder>/skills/<name>/, its base the committed
 * folder. Only for a package that is a git checkout inside the agent folder; tracked files only (git status).
 * Returns [{ name, dir }] of the copies made.
 */
export function saveHandEdits(pkgRoot, agentDir, now = new Date()) {
  let root, agent;
  try { root = realpathSync(pkgRoot); agent = realpathSync(agentDir); } catch { return []; }
  if (!root.startsWith(agent + sep) || !existsSync(join(root, ".git"))) return [];
  if (existsSync(join(dirname(root), `.${basename(root)}.pi-update-incomplete`))) return [];   // pi's update is under way
  const st = spawnSync("git", ["--no-optional-locks", "-C", root, "status", "--porcelain=v1", "-z", "--untracked-files=no"],
                       { encoding: "utf8", timeout: 20000 });
  if (st.status !== 0 || !st.stdout) return [];
  const changed = st.stdout.split("\0").filter(Boolean).map(l => l.slice(3));
  const skills = scanSkills(root).skills.map(s => ({ ...s, rel: relative(root, s.dir).split(sep).join("/") }));
  const made = [];
  for (const s of skills) {
    if (!changed.some(f => f.startsWith(s.rel + "/"))) continue;
    if (ownDirOf(agentDir, s.name)) continue;
    const tmp = join(tmpdir(), `molagent-base-${process.pid}-${randomBytes(4).toString("hex")}`);
    try {
      mkdirSync(tmp, { recursive: true });
      const tar = spawnSync("git", ["-C", root, "archive", "--format=tar", "HEAD", s.rel], { timeout: 20000, maxBuffer: 256 * 1024 * 1024 });
      if (tar.status !== 0) continue;
      if (spawnSync("tar", ["-x", "-C", tmp], { input: tar.stdout, timeout: 20000 }).status !== 0) continue;
      const r = makeMine(root, agentDir, s.name, now, s.dir, hashFolder(join(tmp, s.rel)));
      if (r.state === "MINE") made.push({ name: s.name, dir: r.dir });
    } catch { /* left as it is */ }
    finally { rmSync(tmp, { recursive: true, force: true }); }
  }
  return made;
}

// ─── command line ─────────────────────────────────────────────────────────────
async function main(argv) {
  const usage = "usage: node lib/user_skills.mjs mine <name> [--from <folder>] [--agent <dir>] [--pkg <root>] | " +
                "use <name> ours|mine|package|local [--agent <dir>] [--pkg <root>] | hash <folder> | list [--agent <dir>] [--pkg <root>]";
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
      console.log(`STATE=MINE NAME=${r.name} DIR=${r.dir} HASH=${r.hash}`);
      return 0;
    }
    if (args[0] === "use" && args.length === 3 && ["ours", "mine", "package", "local"].includes(args[2])) {
      const name = args[1], which = { package: "ours", local: "mine" }[args[2]] ?? args[2];
      const { choosePackName } = await import("./tools.mjs");
      const pack = choosePackName(agent, name, which);   // a user's pack with that name: the choice goes in its pack.json
      const r = useVersion(pkg, agent, name, which);
      if ((r.state === "NO_SKILL" || r.state === "NONE") && !pack) {
        console.log(`STATE=${r.state} NAME=${name}: ${r.state === "NONE" ? "no version of yours under that name" : "the package ships no skill of that name"}`);
        return 3;
      }
      const parts = [`STATE=${which.toUpperCase()}`, `NAME=${name}`];
      if (r.state === "OURS") parts.push(`ASIDE=${r.dir}`);
      if (r.state === "MINE") parts.push(`DIR=${r.dir}`);
      if (pack) parts.push(`PACK=${pack}`);
      console.log(`${parts.join(" ")}; run /reload, so pi uses it`);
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
if (asCommand) loadPiParser().then(async () => { process.exitCode = await main(process.argv.slice(2)); });
