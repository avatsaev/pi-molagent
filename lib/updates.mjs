// updates.mjs — <agent folder>/molagent/state.json, and what the first session after a package update does.
// Plain Node (ESM, node: modules only; python3 for skill-feedback's sweep and the log move, git for a hand edit's base).
// The extension (extension/updates.ts) runs atSessionStart at every session start. Nothing here asks.
//
// At the first session after an update (state.json names another package commit):
//   1. skill-feedback's sweep, once: it closes the user's problems the update fixed;
//   2. an own version equal to the shipped skill, or unchanged since it was made while the shipped one changed, goes
//      to the backups: pi uses the shipped one;
//   3. an own version the user edited, whose shipped skill changed, stays in use: named with the switch (use <name>
//      ours | mine, lib/user_skills.mjs), and so is a user's pack's skill or tools file the package now ships too;
//   4. renamed config keys (lib/config_moves.json) move in the user's file, with a dated backup, and their init.json
//      records move with them;
//   5. the CHANGELOG.md entries the user has not seen yet, as one message;
//   6. links in the agent folder (AGENTS.md, skills/*, agents/*) into the package at a path that no longer exists go
//      to the backups.
// Every session start: the backups keep their newest copies (lib/user_skills.mjs pruneBackups); a skill edited by hand
// inside the installed package folder becomes an own version (saveHandEdits); the old problem log moves once to
// <agent folder>/molagent/feedback; a skill that worked on an older package version and fails on this one is named,
// once per skill and version pair (skill_feedback.py history).

import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, realpathSync } from "node:fs";
import { dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { packageInfo, readStatus } from "./status.mjs";
import { checkOwnVersions, packConflicts, scanSkills, userSkillsDir } from "./skills_view.mjs";
import { backupFile, initPath, moveKeyPaths, readConfigFile, readRecord, sameValue, writeAtomic } from "./init.mjs";
import { backupsDir, dropMine, moveTo, ownStates, pruneBackups, saveHandEdits, writeJson } from "./user_skills.mjs";

/** The version of the state.json format. */
export const STATE_VERSION = 1;
/** At most this many CHANGELOG.md entries in the message; the rest are counted and named by the file. */
export const NEWS_MAX = 15;
/** The sweep at the session start waits at most this many seconds for the problem log's lock, then goes on. */
export const SWEEP_LOCK_WAIT_S = 3;
/** ... and the whole sweep at most this long (a hung python), in ms. */
export const SWEEP_TIMEOUT_MS = 30000;
/** The log's move at a session start waits at most this many seconds for the locks of both log folders together, */
export const MOVE_LOCK_WAIT_S = 3;
/** ... and the whole move at most this long, in ms: the lock wait, then the archive, the copy and the checks. */
export const MOVE_TIMEOUT_MS = 120000;
/** The switch a message names: pi runs it when the user asks. */
const SWITCH = "node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use";

export function statePath(agentDir) { return join(agentDir, "molagent", "state.json"); }
export function feedbackDir(agentDir) { return join(agentDir, "molagent", "feedback"); }
export function oldFeedbackDir(agentDir) { return join(agentDir, "skill-feedback"); }

/** The state.json of an agent folder, or null (none, or not this format). */
export function readState(agentDir) {
  return stateFile(agentDir).state;
}

/** { state, unreadable }: state is the state.json, or null; unreadable is true when a file is there but is not one. */
export function stateFile(agentDir) {
  let raw;
  try { raw = readFileSync(statePath(agentDir), "utf8"); } catch { return { state: null, unreadable: false }; }
  try {
    const j = JSON.parse(raw);
    if (j && j.state === STATE_VERSION && isObj(j)) return { state: j, unreadable: false };
  } catch { /* below */ }
  return { state: null, unreadable: true };
}

/** Write state.json under a temporary name and rename it into place. */
export function writeState(agentDir, state) { writeJson(statePath(agentDir), state); }

const isObj = v => !!v && typeof v === "object" && !Array.isArray(v);
const get = (obj, key) => key.split(".").reduce((n, k) => (isObj(n) ? n[k] : undefined), obj);
const has = (obj, key) => {
  let n = obj;
  for (const k of key.split(".")) { if (!isObj(n) || !(k in n)) return false; n = n[k]; }
  return true;
};
const dateOf = d => {
  const p = x => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};
const stampOf = d => {
  const p = x => String(x).padStart(2, "0");
  return `${dateOf(d).replace(/-/g, "")}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
};
const short = c => (c ? String(c).slice(0, 7) : "unknown");
/** JSON with sorted keys, to compare two records whatever their key order. */
const canon = v => JSON.stringify(v, (_k, x) => (isObj(x) ? Object.fromEntries(Object.keys(x).sort().map(k => [k, x[k]])) : x));
const pkgName = p => (p ? `${p.version ?? "?"} (${short(p.commit)})` : "unknown");

/** The user's config file: $MOLAGENT_CONFIG, else <agent folder>/molagent.json (config.ts userConfigPath). */
export function userFileOf(agentDir, env = process.env) {
  return env.MOLAGENT_CONFIG ? resolve(env.MOLAGENT_CONFIG) : join(agentDir, "molagent.json");
}

/** Two package records name another package: by commit when both have one, else by version. */
export function otherPackage(a, b) {
  if (!a || !b) return true;
  if (a.commit && b.commit) return a.commit !== b.commit;
  return (a.version ?? null) !== (b.version ?? null);
}

// ─── CHANGELOG.md ────────────────────────────────────────────────────────────

/**
 * The entries of a CHANGELOG.md: [{ id, release, section, text }]. An entry is a top-level list item with its
 * indented lines, or a paragraph under a heading; release is the "## " heading above it, section the "### " one.
 * The id is the first 16 hex of sha256 of its text with the white space folded, so an entry keeps its id when its
 * release heading changes ([Unreleased] becoming a version).
 */
export function changelogEntries(text) {
  const out = [];
  let release = "", section = "", cur = null, blank = false;
  const end = () => {
    if (cur) {
      const t = cur.lines.join("\n").replace(/\s+$/, "");
      const id = createHash("sha256").update(t.replace(/\s+/g, " ").trim()).digest("hex").slice(0, 16);
      out.push({ id, release: cur.release, section: cur.section, text: t });
    }
    cur = null;
  };
  for (const ln of String(text).replace(/\r/g, "").split("\n")) {
    const h = /^(#{1,6})\s+(.*)$/.exec(ln);
    if (h) {
      end();
      if (h[1].length === 2) { release = h[2].trim(); section = ""; }
      else if (h[1].length >= 3) section = h[2].trim();
      blank = false;
      continue;
    }
    if (ln.trim() === "") { blank = true; if (cur) cur.lines.push(""); continue; }
    const item = /^[-*+] /.test(ln) || /^\d+\. /.test(ln);
    const indented = /^\s/.test(ln);
    if (item || !cur || (blank && !indented)) {
      end();
      if (!release && !section) { blank = false; continue; }   // the file's own title and lead lines
      cur = { release, section, lines: [ln] };
    } else {
      cur.lines.push(ln);
    }
    blank = false;
  }
  end();
  return out;
}

/** The one message of the entries not seen yet, or null when there are none. */
export function newsMessage(entries, pkgRoot) {
  if (!entries.length) return null;
  const shown = entries.slice(0, NEWS_MAX);
  const L = [`What is new in molagent (${entries.length} ${entries.length === 1 ? "entry" : "entries"} you have not seen; ` +
             `all of them in ${join(pkgRoot, "CHANGELOG.md")}):`];
  let at = null;
  for (const e of shown) {
    const head = [e.release, e.section].filter(Boolean).join(", ");
    if (head !== at) { L.push("", head); at = head; }
    L.push(e.text);
  }
  if (entries.length > shown.length) L.push("", `... and ${entries.length - shown.length} more in CHANGELOG.md.`);
  return L.join("\n");
}

// ─── renamed config keys ─────────────────────────────────────────────────────

/** lib/config_moves.json: [{ old, new, since }], checked; throws on a malformed table. */
export function readMoves(pkgRoot) {
  const j = JSON.parse(readFileSync(join(pkgRoot, "lib", "config_moves.json"), "utf8"));
  return checkMoves(j);
}
export function checkMoves(j) {
  const key = /^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*$/;
  if (!isObj(j) || j.moves !== 1 || !Array.isArray(j.keys)) throw new Error('config_moves.json is not {"moves": 1, "keys": [...]}');
  for (const m of j.keys) {
    if (!isObj(m) || !key.test(m.old ?? "") || !key.test(m.new ?? "") || typeof m.since !== "string" || m.old === m.new ||
        m.new.startsWith(m.old + ".") || m.old.startsWith(m.new + ".")) {
      throw new Error(`config_moves.json: ${JSON.stringify(m)} is not {old, new, since} of two distinct keys`);
    }
  }
  return j.keys;
}

/**
 * Move the renamed keys of a table in the user's file: { moved: [{ old, new, since }], both: [...], backup, error }.
 * A key moves when the file has the old one and not the new one; with both, nothing moves and it is named in both.
 * The file is rewritten by init's text-keeping writer after a dated backup (equal to the file byte for byte), and
 * checked to hold every value it held, the moved ones under their new names. Each init.json record of a moved key
 * (the key itself, or one under it) moves to the new name. A file that is absent or not plain JSON is left alone
 * (with an empty table it is not read).
 */
export function applyMoves({ agentDir, file, table, now = new Date() }) {
  const out = { moved: [], both: [], backup: null, error: null, file };
  if (!table.length) return out;
  const cur = readConfigFile(file);
  if (cur.error) { out.error = `${file} is not changed: ${cur.error}`; return out; }
  if (cur.raw === null) return out;
  const todo = [];
  for (const m of table) {
    if (!has(cur.obj, m.old)) continue;
    if (has(cur.obj, m.new)) out.both.push(m); else todo.push(m);
  }
  if (!todo.length) return out;
  const want = JSON.parse(cur.raw);
  for (const m of todo) {
    const v = get(want, m.old);
    const segs = m.old.split(".");
    delete segs.slice(0, -1).reduce((n, k) => n[k], want)[segs[segs.length - 1]];
    const ns = m.new.split(".");
    let n = want;
    for (const k of ns.slice(0, -1)) { if (!isObj(n[k])) n[k] = {}; n = n[k]; }
    n[ns[ns.length - 1]] = v;
  }
  let text;
  try { text = moveKeyPaths(cur.raw, todo); JSON.parse(text); }
  catch (e) { out.error = `${file} is not changed: ${e?.message ?? e}`; return out; }
  if (!sameValue(JSON.parse(text), want)) { out.error = `${file} is not changed: the moved file would not hold every value`; return out; }
  out.backup = backupFile(agentDir, file, cur.raw, "molagent", stampOf(now));
  writeAtomic(file, text);
  // the records of init.json move with their keys
  const rec = readRecord(agentDir);
  const f = rec.files?.[file];
  if (f && isObj(f.keys)) {
    let changed = false;
    for (const m of todo) {
      for (const k of Object.keys(f.keys)) {
        if (k !== m.old && !k.startsWith(m.old + ".")) continue;
        f.keys[m.new + k.slice(m.old.length)] = f.keys[k];
        delete f.keys[k];
        changed = true;
      }
    }
    if (changed) writeAtomic(initPath(agentDir), JSON.stringify(rec, null, 2) + "\n");
  }
  out.moved = todo;
  return out;
}

// ─── links into the package that no longer exist ─────────────────────────────

/** Paths of the package that moved: the old path (relative to the package), what replaced it, and why. */
export const REPLACED = [
  { old: "steering/AGENTS.md", new: "AGENTS.md", why: "molagent puts it into every session itself" },
];

/** The paths in the agent folder that may be links into the package: AGENTS.md, skills/* and agents/*. */
function linkPlaces(agentDir) {
  const links = [join(agentDir, "AGENTS.md")];
  for (const d of ["skills", "agents"]) {
    try { for (const n of readdirSync(join(agentDir, d)).sort()) links.push(join(agentDir, d, n)); } catch { /* none */ }
  }
  return links;
}

/** The package's folder as given and as its real path. */
function packageRoots(pkgRoot) {
  const roots = [resolve(pkgRoot)];
  try { const r = realpathSync(pkgRoot); if (!roots.includes(r)) roots.push(r); } catch { /* as given */ }
  return roots;
}

/**
 * The links of linkPlaces whose target is a path in the package, whether it exists or not:
 * [{ link, target, abs, root }].
 */
export function packageLinks(pkgRoot, agentDir) {
  const roots = packageRoots(pkgRoot);
  const out = [];
  for (const link of linkPlaces(agentDir)) {
    let target;
    try { if (!lstatSync(link).isSymbolicLink()) continue; target = readlinkSync(link); } catch { continue; }
    const abs = resolve(dirname(link), target);
    const root = roots.find(r => abs.startsWith(r + sep));
    if (root) out.push({ link, target, abs, root });
  }
  return out;
}

/**
 * The links in the agent folder, AGENTS.md, skills/* and agents/*, that point into the package at a path that does
 * not exist: [{ link, target, rel, replaced (a path in the package, or null), why }].
 */
export function brokenLinks(pkgRoot, agentDir) {
  const shipped = new Map(scanSkills(pkgRoot).skills.map(s => [s.name, s.dir]));
  const out = [];
  for (const { link, target, abs, root } of packageLinks(pkgRoot, agentDir)) {
    if (existsSync(abs)) continue;
    const rel = relative(root, abs).split(sep).join("/");
    let replaced = null, why = "nothing in the package replaced it";
    const r = REPLACED.find(x => x.old === rel);
    const m = /^(?:skills|packs\/[^/]+\/[^/]+)\/([a-z0-9]+(?:-[a-z0-9]+)*)(\/.*)?$/.exec(rel);
    if (r) { replaced = join(pkgRoot, r.new); why = r.why; }
    else if (m && shipped.has(m[1])) {
      replaced = shipped.get(m[1]) + (m[2] ?? "");
      why = "the skill moved there, and molagent loads it itself";
    }
    out.push({ link, target, rel, replaced, why });
  }
  return out;
}

/** Remove a link: it moves to <agent folder>/molagent/backups/links/<name>.<stamp>. */
export function removeLink(agentDir, link, now = new Date()) {
  const dir = join(backupsDir(agentDir), "links");
  mkdirSync(dir, { recursive: true });
  let at = join(dir, `${link.split(sep).pop()}.${stampOf(now)}`);
  for (let n = 2; existsSync(at) || isLink(at); n++) at = join(dir, `${link.split(sep).pop()}.${stampOf(now)}-${n}`);
  moveTo(link, at);
  return at;
}
function isLink(p) { try { return lstatSync(p).isSymbolicLink(); } catch { return false; } }

// ─── skill-feedback ──────────────────────────────────────────────────────────

/**
 * Run skill_feedback.py with the agent folder of this session: { code, out, err, error }. Every call molagent itself makes
 * (the sweep, history, move, the question after a skill's work: worked, add, seen, and the run count: run) runs the shipped script, never
 * the user's own version of skill-feedback, whose options or format may differ; the model's own calls, through the
 * skill, use the version in use.
 */
export function runFeedback(pkgRoot, agentDir, args, { env = process.env, python = "python3", timeoutMs = 120000 } = {}) {
  python = python ?? "python3";
  const sk = scanSkills(pkgRoot).skills.find(s => s.name === "skill-feedback");
  if (!sk) return { code: null, out: "", err: "", error: null, none: true };
  const script = join(sk.dir, "scripts", "skill_feedback.py");
  const r = spawnSync(python, [script, ...args], { cwd: agentDir, encoding: "utf8", timeout: timeoutMs,
                                                    env: { ...env, PI_CODING_AGENT_DIR: agentDir, MOLAGENT_PKG_ROOT: pkgRoot } });
  if (r.error) return { code: null, out: r.stdout ?? "", err: r.stderr ?? "", error: r.error.message };
  return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "", error: null };
}

/** runFeedback without waiting: the same script and environment; a promise of the same result. */
export function runFeedbackAsync(pkgRoot, agentDir, args, { env = process.env, python = "python3", timeoutMs = 120000 } = {}) {
  python = python ?? "python3";
  const sk = scanSkills(pkgRoot).skills.find(s => s.name === "skill-feedback");
  if (!sk) return Promise.resolve({ code: null, out: "", err: "", error: null, none: true });
  const script = join(sk.dir, "scripts", "skill_feedback.py");
  return new Promise(res => {
    let out = "", err = "", done = false;
    const end = r => { if (!done) { done = true; clearTimeout(timer); res(r); } };
    const child = spawn(python, [script, ...args], { cwd: agentDir, stdio: ["ignore", "pipe", "pipe"],
                                                     env: { ...env, PI_CODING_AGENT_DIR: agentDir, MOLAGENT_PKG_ROOT: pkgRoot } });
    const timer = setTimeout(() => { child.kill(); end({ code: null, out, err, error: `no answer in ${timeoutMs} ms` }); }, timeoutMs);
    timer.unref?.();
    child.stdout.on("data", d => { out += d; });
    child.stderr.on("data", d => { err += d; });
    child.on("error", e => end({ code: null, out, err, error: e.message }));
    child.on("close", code => end({ code, out, err, error: null }));
  });
}

/**
 * The sweep, as a record for state.json ({ state, closed, due, exit? }) and a message (null when it closed nothing
 * and found nothing to say). It waits at most SWEEP_LOCK_WAIT_S for the log's lock (skill_feedback.py --lock-wait):
 * when another process holds it, the sweep did not run, and due stays true, so the next session start tries again.
 */
export function sweepOnce(pkgRoot, agentDir, opts = {}) {
  const r = runFeedback(pkgRoot, agentDir, ["sweep", "--package", pkgRoot, "--lock-wait", String(opts.lockWait ?? SWEEP_LOCK_WAIT_S)],
                        { timeoutMs: SWEEP_TIMEOUT_MS, ...opts });
  if (r.none) return { rec: { state: "NO_SKILL", closed: 0, due: false }, msg: null };
  const closed = r.out.split("\n").filter(l => l.startsWith("CLOSED "));
  const st = /STATE=([A-Z_]+)/.exec(r.out)?.[1] ?? null;
  const locked = r.code === 2 && /another command has held/.test(r.err);
  const state = r.error ? "FAILED" : locked ? "LOCKED" : r.code === 0 && st ? st : st && r.code === 7 ? st : "FAILED";
  const rec = { state, closed: closed.length, due: state !== "SWEPT", ...(r.code !== 0 ? { exit: r.code } : {}) };
  let msg = null;
  if (locked) {
    // the lock skill_feedback.py names: the one of the folder it reads (the old folder until the move)
    const held = /another command has held (.+) for [\d.]+ s/.exec(r.err)?.[1] ?? `${logDirOf(agentDir, opts.env ?? process.env) ?? feedbackDir(agentDir)}.lock`;
    msg = `The sweep of your problem log (skill-feedback) did not run: another process holds ${held}. ` +
          "The next session start tries again.";
  } else if (r.error || (r.code !== 0 && r.code !== 7)) {
    msg = `The sweep of your problem log (skill-feedback) did not run: ${r.error ?? (r.err.trim().split("\n").pop() || `exit ${r.code}`)}. ` +
          "The next session start tries again.";
  } else if (r.code === 7) {
    msg = `Your problem log holds records of an old layout, so the sweep did not run: ${(/NEXT=(.*)$/m.exec(r.out)?.[1] ?? "skill_feedback.py migrate").trim()} moves them. ` +
          "The next session start tries again.";
  } else if (closed.length) {
    msg = [`The update fixed ${closed.length === 1 ? "one" : closed.length} of your logged problems, now closed (skill-feedback):`,
           ...closed.map(l => `- ${l.slice(7)}`)].join("\n");
  }
  return { rec, msg };
}

// ─── likely regressions: worked on the old version, fails on this one ──────────

/** $MOLAGENT_FEEDBACK_DIR with ~ expanded, or null when unset. */
function feedbackEnv(env) {
  return env.MOLAGENT_FEEDBACK_DIR ? env.MOLAGENT_FEEDBACK_DIR.replace(/^~(?=\/|$)/, env.HOME ?? "~") : null;
}

/**
 * The folder skill_feedback.py reads: $MOLAGENT_FEEDBACK_DIR, else the new place, else the old one while only it
 * exists; null when $MOLAGENT_FEEDBACK_DIR is a relative path, which skill_feedback.py refuses.
 */
export function logDirOf(agentDir, env = process.env) {
  const fd = feedbackEnv(env);
  if (fd) return isAbsolute(fd) ? resolve(fd) : null;
  const nw = feedbackDir(agentDir), old = oldFeedbackDir(agentDir);
  return existsSync(old) && !existsSync(nw) && !isLink(nw) ? old : nw;
}

/**
 * The skills that worked on an older package version and fail on this one, by skill_feedback.py history (run only
 * when the log holds a worked.md or a runs.md): [{ skill, worked, failed }] (the two versions), [] when none or when it fails.
 */
export function regressions(pkgRoot, agentDir, { env = process.env, python } = {}) {
  const dir = logDirOf(agentDir, env);
  if (!dir) return [];
  let any = false;
  try { any = readdirSync(dir).some(n => existsSync(join(dir, n, "worked.md")) || existsSync(join(dir, n, "runs.md"))); } catch { /* no log */ }
  if (!any) return [];
  const r = runFeedback(pkgRoot, agentDir, ["history", "--package", pkgRoot], { env, python, timeoutMs: 10000 });
  if (r.code !== 0) return [];
  return [...r.out.matchAll(/^REGRESSION (\S+) WORKED=(\S+) FAILED=(\S+)$/gm)].map(m => ({ skill: m[1], worked: m[2], failed: m[3] }));
}

// ─── the user's versions while the package's is newer ─────────────────────────

/** The skill names of the user's packs that the package ships too, chosen for or not. */
function packConflictNames(pkgRoot, agentDir) {
  try { return packConflicts(pkgRoot, agentDir).flatMap(c => c.skills); } catch { return []; }
}

/**
 * The shipped skills pi uses the user's version of while the package's changed since: [{ name, dir, how }]. how: "own"
 * (an own version, the shipped one changed since its base and since the user's last "use <name> mine"; unedited
 * ones are moved by settle first), "unknown" (an own version of unknown base), or "pack <field>/<pack>" (a pack's
 * skill not chosen for).
 */
export function newerShipped(pkgRoot, agentDir) {
  const out = [];
  let packs = [];
  try { packs = packConflicts(pkgRoot, agentDir); } catch { packs = []; }
  const inPacks = new Set(packConflictNames(pkgRoot, agentDir));
  for (const o of ownStates(pkgRoot, agentDir)) {
    if (inPacks.has(o.name)) continue;
    if (o.state === "changed") out.push({ name: o.name, dir: o.dir, how: "own" });
    else if (o.state === "unknown") out.push({ name: o.name, dir: o.dir, how: "unknown" });
  }
  for (const c of packs) for (const n of c.skills.filter(x => c.pending.includes(x))) {
    out.push({ name: n, dir: join(userSkillsDir(agentDir), n), how: `pack ${c.field}/${c.pack}` });
  }
  return out.sort((x, y) => (x.name < y.name ? -1 : x.name > y.name ? 1 : 0));
}

/** The message lines of newerShipped(), or [] when none. */
export function newerLines(newer) {
  if (!newer.length) return [];
  return [`pi uses your own ${newer.length === 1 ? "version" : "versions"} of ${newer.length === 1 ? "a skill whose package version" : "skills whose package versions"} changed:`,
          ...newer.map(n => `- ${n.name}: ${n.dir}${n.how === "unknown" ? " (made by hand: no record of the version it came from)" : n.how.startsWith("pack ") ? ` (your pack ${n.how.slice(5)})` : ""}`),
          `To use the package's: ${SWITCH} <name> ours (yours goes to ${"<agent folder>/molagent/your-versions/<name>"}). ` +
          `To keep yours and hear no more of it until the package's changes again: ${SWITCH} <name> mine. Then /reload.`];
}

/**
 * At the first session after an update: an own version equal to the shipped one, or unchanged since it was made while
 * the shipped one changed, goes to the backups; links into the package at a path that no longer exists go to the
 * backups. Returns { dropped: [{ name, backup, why }], links: [{ link, backup, replaced, why }] }.
 */
export function settle(pkgRoot, agentDir, now = new Date()) {
  const res = { dropped: [], links: [], failed: [] };
  const inPacks = new Set(packConflictNames(pkgRoot, agentDir));
  for (const o of ownStates(pkgRoot, agentDir)) {
    if (inPacks.has(o.name)) continue;
    // an unedited copy the user chose with use <name> mine (base.kept) stays
    const why = o.state === "equal" ? "the same as the package's"
      : o.state === "changed" && o.edited === false && !o.base?.kept ? "unchanged since you made it" : null;
    if (!why) continue;
    try { res.dropped.push({ name: o.name, backup: dropMine(agentDir, o.name, now).backup, why }); }
    catch (e) { res.failed.push({ path: o.dir, error: e?.message ?? String(e) }); }
  }
  for (const l of brokenLinks(pkgRoot, agentDir)) {
    try { res.links.push({ link: l.link, backup: removeLink(agentDir, l.link, now), replaced: l.replaced, why: l.why }); }
    catch (e) { res.failed.push({ path: l.link, error: e?.message ?? String(e) }); }
  }
  return res;
}

/** The record files (<skill>/open/*.md, <skill>/done/*.md) under a log folder. */
export function logRecords(dir) {
  let n = 0;
  try {
    for (const s of readdirSync(dir)) for (const place of ["open", "done"]) {
      try { n += readdirSync(join(dir, s, place)).filter(f => f.endsWith(".md")).length; } catch { /* none */ }
    }
  } catch { /* no folder */ }
  return n;
}

/** The own versions pi does not load (their file and pi's reason): the shipped skill is used instead. */
export function brokenOwn(pkgRoot, agentDir) {
  return checkOwnVersions(agentDir, scanSkills(pkgRoot).skills.map(s => s.name)).broken;
}
function brokenOwnText(broken) {
  if (!broken.length) return null;
  return [`${broken.length === 1 ? "Your own version of a shipped skill does" : "Your own versions of shipped skills do"} not load in pi, ` +
          "so molagent uses the shipped one until you correct it:",
          ...broken.map(b => `- ${b.name}: ${b.file}: ${b.reason}`)].join("\n");
}

/**
 * What /molagent:doctor names about own versions and the session start: [lines], [] when nothing. The own versions pi
 * does not load, and a sweep of the problem log that is due (it did not run at the first session after an update).
 */
export function updateNotes(pkgRoot, agentDir) {
  const L = [];
  for (const b of brokenOwn(pkgRoot, agentDir)) L.push(`Own version of ${b.name} not loaded by pi (the shipped one is used): ${b.file}: ${b.reason}.`);
  for (const n of newerShipped(pkgRoot, agentDir)) {
    L.push(`pi uses your version of ${n.name} (${n.dir}); the package's changed since. The package's: ${SWITCH} ${n.name} ours; yours, named no more: ${SWITCH} ${n.name} mine.`);
  }
  const st = readState(agentDir);
  if (st?.sweep?.due) {
    L.push(`The sweep of your problem log is due since ${st.sweep.time ?? "the last update"} (last try: ${st.sweep.state}): ` +
           "the next session start runs it; it closes the problems the update fixed.");
  }
  return L;
}

// ─── the session start ───────────────────────────────────────────────────────

/**
 * What shows that an agent folder was used by a package before state.json: [paths], [] when none. Its molagent.json,
 * the old problem log (<agent folder>/skill-feedback), a link of linkPlaces into the package.
 */
export function earlierUse(pkgRoot, agentDir) {
  const why = [];
  const cfg = join(agentDir, "molagent.json"), old = oldFeedbackDir(agentDir);
  if (existsSync(cfg)) why.push(cfg);
  if (existsSync(old) || isLink(old)) why.push(old);
  for (const l of packageLinks(pkgRoot, agentDir)) why.push(`the link ${l.link}`);
  return why;
}

/** The date of the last /molagent:init (init.json), or null. */
function initDate(agentDir) {
  try {
    const j = JSON.parse(readFileSync(initPath(agentDir), "utf8"));
    const times = Object.values(j?.files ?? {}).map(f => f?.time).filter(t => typeof t === "string").sort();
    return times.length ? dateOf(new Date(times[times.length - 1])) : null;
  } catch { return null; }
}
function onboardingDate(file) {
  try { const d = JSON.parse(readFileSync(file, "utf8"))?.profile?.date; return typeof d === "string" ? d : null; } catch { return null; }
}

/**
 * The session start's part, before the config is loaded: { kind, from, to, text, state, moves, sweep, settled, saved,
 * moved, newer, pruned }.
 * kind "same" (the package last seen: nothing runs), "update" (another package commit than state.json's, or with no
 * state.json, than status.json's; or neither file in an agent folder used before, by a package before state.json:
 * earlierUse) or "first" (neither file and no earlier use: the first session with this agent folder). "update" and
 * "first" run the sweep, the config moves and settle(), and name newerShipped(); "update" shows the
 * CHANGELOG.md entries not seen yet (with no record of the version before: those of the newest release heading),
 * "first" marks them seen without showing them.
 * text is the one message to show, or null when there is nothing to say. Nothing here asks.
 * o: pkgRoot, agentDir, env, now, python, table (the moves; default lib/config_moves.json).
 */
export function atSessionStart(o) {
  const { pkgRoot, agentDir } = o;
  const env = o.env ?? process.env, now = o.now ?? new Date();
  const sf = stateFile(agentDir);
  const prev = sf.state;
  const pkg = packageInfo(pkgRoot);
  const userFile = userFileOf(agentDir, env);
  const status = prev ? null : readStatus(agentDir);
  const seenPkg = prev?.package ?? status?.package ?? null;
  // With no readable state.json, a status.json of this very package means nothing changed since its session: "same".
  const earlier = seenPkg ? [] : earlierUse(pkgRoot, agentDir);
  const kind = seenPkg && !otherPackage(seenPkg, pkg) ? "same" : seenPkg || earlier.length ? "update" : "first";
  const entriesNow = () => { try { return changelogEntries(readFileSync(join(pkgRoot, "CHANGELOG.md"), "utf8")); } catch { return []; } };
  const state = {
    state: STATE_VERSION,
    package: { version: pkg.version, commit: pkg.commit },
    onboarding: onboardingDate(userFile),
    init: initDate(agentDir),
    update: kind === "update" ? dateOf(now) : prev?.update ?? null,
    changelog: Array.isArray(prev?.changelog) ? prev.changelog : prev ? [] : kind === "same" ? entriesNow().map(e => e.id) : [],
    ...(prev?.sweep ? { sweep: prev.sweep } : {}),
    ...(prev?.feedback_dir_named ? { feedback_dir_named: prev.feedback_dir_named } : {}),
    ...(Array.isArray(prev?.regressions) ? { regressions: prev.regressions } : {}),
  };
  const res = { kind, from: seenPkg, to: pkg, text: null, state, moves: null, sweep: null, settled: null, saved: [], moved: null,
                newer: [], pruned: [], notes: [], backup: null };
  // an unreadable state.json is kept before it is written again
  if (sf.unreadable) {
    const dir = backupsDir(agentDir);
    mkdirSync(dir, { recursive: true });
    let at = join(dir, `state.${stampOf(now)}.json`);
    for (let n = 2; existsSync(at); n++) at = join(dir, `state.${stampOf(now)}-${n}.json`);
    copyFileSync(statePath(agentDir), at);
    res.backup = at;
  }
  const T = [];
  const sweep = () => {
    const sw = sweepOnce(pkgRoot, agentDir, { env, python: o.python });
    state.sweep = { commit: pkg.commit, time: now.toISOString(), ...sw.rec };
    res.sweep = sw;
    if (sw.msg) T.push(sw.msg);
  };
  // every session: hand edits in the package folder saved, the own versions pi does not load, the old log moved once
  // (or, while $MOLAGENT_FEEDBACK_DIR is set, named once), the backups kept to their newest copies
  const always = () => {
    try { res.saved = saveHandEdits(pkgRoot, agentDir, now); } catch { res.saved = []; }
    if (res.saved.length) {
      T.push([`${res.saved.length === 1 ? "A skill was" : "Skills were"} edited inside the package folder, which the next update resets; ` +
              `molagent copied ${res.saved.length === 1 ? "it" : "them"} as your own ${res.saved.length === 1 ? "version" : "versions"}, which pi uses after /reload:`,
              ...res.saved.map(x => `- ${x.name}: ${x.dir}`)].join("\n"));
    }
    try { res.pruned = pruneBackups(agentDir); } catch { res.pruned = []; }
    const b = brokenOwnText(brokenOwn(pkgRoot, agentDir));
    if (b) T.push(b);
    const fd = env.MOLAGENT_FEEDBACK_DIR, old = oldFeedbackDir(agentDir);
    if (fd && !logDirOf(agentDir, env)) {
      if (state.feedback_dir_named !== `relative ${fd}`) {
        T.push(`$MOLAGENT_FEEDBACK_DIR is ${fd}, a relative path, so skill-feedback refuses to read or write the problem log: ` +
               "set it to an absolute path (or ~/...), the same folder wherever a command runs.");
        state.feedback_dir_named = `relative ${fd}`;
      }
      return;
    }
    const n = fd ? logRecords(old) : 0;
    const note = fd ? `${fd} ${old}` : null;
    if (n && state.feedback_dir_named !== note) {
      T.push(resolve(fd) === resolve(old)
        ? `Your problem log is in ${old}, where $MOLAGENT_FEEDBACK_DIR points (${n} records); molagent does not move it while that is set.`
        : `$MOLAGENT_FEEDBACK_DIR is set, so skill-feedback reads its log in ${fd}; the old folder ${old} still holds ${n} records, ` +
          "which it does not read and molagent does not move.");
      state.feedback_dir_named = note;
    }
    regressionsNote();
    if (!fd && existsSync(old) && !isLink(old)) moveLog();
  };
  // the problem log moves once from <agent folder>/skill-feedback to <agent folder>/molagent/feedback
  const moveLog = () => {
    const r = runFeedback(pkgRoot, agentDir, ["move", "--lock-wait", String(o.moveLockWait ?? MOVE_LOCK_WAIT_S)],
                          { env, python: o.python, timeoutMs: o.moveTimeoutMs ?? MOVE_TIMEOUT_MS });
    if (r.none) return;
    const line = /^STATE=.*$/m.exec(r.out)?.[0] ?? "";
    res.moved = { ok: r.code === 0 && line.startsWith("STATE=MOVED"), line };
    T.push(res.moved.ok
      ? `Your problem log moved to ${feedbackDir(agentDir)} (a backup archive is in ${backupsDir(agentDir)}).`
      : `Your problem log was not moved from ${oldFeedbackDir(agentDir)}: ${(r.error ?? r.err.trim().split("\n").pop().replace(/: run the command again\.?$/, "")) || line || `exit ${r.code}`}. ` +
        "The next session start tries again.");
  };
  // a skill that worked on the old version and fails on this one: named once per skill and version pair
  const regressionsNote = () => {
    const named = state.regressions ?? [];
    const regs = regressions(pkgRoot, agentDir, { env, python: o.python }).filter(x => !named.includes(`${x.skill} ${x.worked} ${x.failed}`));
    if (regs.length) {
      T.push([`Likely ${regs.length === 1 ? "regression" : "regressions"} (skill-feedback history): ${regs.length === 1 ? "a skill" : "skills"} that worked on an older version and failed on this one:`,
              ...regs.map(x => `- ${x.skill}: worked on ${x.worked}, failed on ${x.failed}`)].join("\n"));
      state.regressions = [...named, ...regs.map(x => `${x.skill} ${x.worked} ${x.failed}`)];
    }
  };
  if (kind === "same") {
    if (prev?.sweep?.due) sweep();   // the sweep of the last update did not run: try again
    always();
    if (!prev || canon(state) !== canon(prev)) writeState(agentDir, state);
    if (T.length) res.text = T.map((x, i) => (i ? x : `molagent: ${x}`)).join("\n\n");
    return res;
  }
  T.push(kind === "update" && seenPkg
    ? `molagent: the first session after the update from ${pkgName(seenPkg)} to ${pkgName(pkg)}.`
    : kind === "update"
    ? `molagent: the first session after the update to ${pkgName(pkg)}. This agent folder was used with an earlier ` +
      `version, which left no record of itself (it has ${earlier.join(", ")}).`
    : `molagent: the first session of this agent folder with molagent ${pkgName(pkg)}.`);

  // 1. the sweep, once (again at later session starts while it is due)
  sweep();

  // 4. renamed config keys
  let table = o.table;
  if (!table) {
    try { table = readMoves(pkgRoot); }
    catch (e) { table = []; T.push(`The table of renamed config keys could not be read (${e?.message ?? e}); no key was moved.`); }
  }
  const mv = applyMoves({ agentDir, file: userFile, table, now });
  res.moves = mv;
  if (mv.error) T.push(`Renamed config keys: ${mv.error}`);
  if (mv.moved.length) {
    T.push([`Renamed config keys, moved in ${userFile} (the file as it was is in ${mv.backup}):`,
            ...mv.moved.map(m => `- ${m.old} is now ${m.new} (since ${m.since})`)].join("\n"));
  }
  if (mv.both.length) {
    T.push([`Renamed config keys that ${userFile} has under both names, so neither moved; the old one is not read:`,
            ...mv.both.map(m => `- ${m.old} (now ${m.new}, since ${m.since})`)].join("\n"));
  }

  // 5. what is new
  const entries = entriesNow();
  const seen = new Set(state.changelog);
  // with no record of the version before, the entries of the newest release heading are the news
  const unseen = entries.filter(e => !seen.has(e.id) && (seenPkg || e.release === entries[0].release));
  if (kind === "update") { const n = newsMessage(unseen, pkgRoot); if (n) T.push(n); }
  state.changelog = [...new Set([...state.changelog, ...entries.map(e => e.id)])];

  // 2, 3, 6: own versions, the user's packs, links
  const st2 = settle(pkgRoot, agentDir, now);
  res.settled = st2;
  if (st2.dropped.length) {
    T.push([`pi uses the package's new ${st2.dropped.length === 1 ? "version" : "versions"} of ${st2.dropped.map(d => d.name).join(", ")}; ` +
            `your ${st2.dropped.length === 1 ? "copy is" : "copies are"} in the backups:`,
            ...st2.dropped.map(d => `- ${d.name}: ${d.why}; ${d.backup}`)].join("\n"));
  }
  if (st2.links.length) {
    T.push([`Links into the package at a path that no longer exists went to the backups:`,
            ...st2.links.map(l => `- ${l.link}${l.replaced ? `: ${l.replaced} replaced it (${l.why})` : ""}; ${l.backup}`)].join("\n"));
  }
  if (st2.failed.length) {
    T.push([`These could not be moved to the backups and stay as they are (pi uses what is there):`,
            ...st2.failed.map(f => `- ${f.path}: ${f.error}`)].join("\n"));
  }
  always();
  res.newer = newerShipped(pkgRoot, agentDir);
  const nl = newerLines(res.newer);
  if (nl.length) T.push(nl.join("\n"));
  let packs = [];
  try { packs = packConflicts(pkgRoot, agentDir); } catch { packs = []; }
  for (const c of packs) {
    const tools = c.tools.filter(n => c.pending.includes(n));
    if (!tools.length) continue;
    T.push(`Your pack ${c.field}/${c.pack} (${c.dir}) has the tools ${tools.length === 1 ? "file" : "files"} of ${tools.join(", ")}, which the package now ships too: ` +
           `molagent uses the package's and still accepts your config keys. Yours instead: ${SWITCH} <id> mine; the package's, named no more: ${SWITCH} <id> ours.`);
  }
  res.text = T.length > 1 ? T.join("\n\n") : null;
  writeState(agentDir, state);
  return res;
}
