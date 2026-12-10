// status.mjs — the state of each program of tools/ and of each skill, and <agent folder>/molagent/status.json.
// Plain Node (ESM, node: modules only), used by the extension at every session start, the tests and a shell.
//
//   node lib/status.mjs show  --config <file> [--pkg <root>]                  the states, as JSON
//   node lib/status.mjs write --config <file> --agent <dir> [--pkg <root>]    write <dir>/molagent/status.json
//
// --config is an effective config (the file $MOLAGENT_EFFECTIVE_CONFIG names); <root> defaults to the package
// that holds this file. The work profile is read from $MOLAGENT_CONFIG, else <dir>/molagent.json. With --agent, the
// last check of the programs where the jobs run (<dir>/molagent/checks/, lib/checkjob.mjs) is folded in.
//
// Nothing here starts a program except one python process per interpreter, which locates the Python packages with
// importlib.util.find_spec and imports none of them. PATH lookups are done in this process. Versions are read by
// init, in a job; status.json keeps the last version it was given.

import { execFile } from "node:child_process";
import { accessSync, constants, mkdirSync, readFileSync, realpathSync, renameSync, rmSync,
         statSync, writeFileSync } from "node:fs";
import { randomBytes } from "node:crypto";
import { dirname, delimiter, isAbsolute, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { listTools, routeOf } from "./tools.mjs";
import { loadPiParser, scanSkills } from "./skills_view.mjs";
import { unsafeKey } from "./keys.mjs";

/** The states of a program. Only missing and broken block a skill. */
export const STATES = ["found", "configured", "missing", "broken", "unchecked"];
export const BLOCKING = new Set(["missing", "broken"]);
/** The version of the status.json contract. */
export const STATUS_VERSION = 1;

/** The package that holds this file. */
export function ownPackage() {
  return dirname(dirname(realpathSync(fileURLToPath(import.meta.url))));
}

const get = (cfg, key) => (unsafeKey(key) ? undefined : key.split(".").reduce((n, k) => (n == null || !Object.hasOwn(Object(n), k) ? undefined : n[k]), cfg));
const str = v => (typeof v === "string" && v !== "" ? v : null);

function isFile(p) { try { return statSync(p).isFile(); } catch { return false; } }
function isDir(p) { try { return statSync(p).isDirectory(); } catch { return false; } }
function isExec(p) {
  try { if (!statSync(p).isFile()) return false; accessSync(p, constants.X_OK); return true; } catch { return false; }
}

/** A command name on PATH, as `which` finds it, without starting it; null when it is not there. */
export function which(name, env = process.env) {
  if (!name || name.includes("/")) return null;
  for (const d of String(env.PATH ?? "").split(delimiter)) {
    if (!d) continue;
    const p = join(d, name);
    if (isExec(p)) return p;
  }
  return null;
}

/** The scheduler whose job this process runs in (lib/job_env.json), or null. */
export function insideJob(pkgRoot, env = process.env) {
  let vars = [];
  for (const root of [pkgRoot, ownPackage()]) {
    try { vars = JSON.parse(readFileSync(join(root, "lib", "job_env.json"), "utf8")).job_vars ?? []; break; } catch { /* next */ }
  }
  for (const j of vars) if (j && env[j.var] && (!j.with || env[j.with] !== undefined)) return j.scheduler;
  return null;
}

/** Does a scheduler answer here (sbatch or squeue on PATH)? */
export function schedulerHere(env = process.env) {
  return which("sbatch", env) !== null || which("squeue", env) !== null;
}

/**
 * Do the jobs run on other machines than this one? Yes when the config submits through a scheduler, the scheduler
 * is reachable here, and this process is not itself inside a job: a login node. Then a program the skills start in
 * their jobs need not be here.
 */
export function jobsElsewhere(cfg, pkgRoot, env = process.env) {
  const mode = get(cfg, "runner.mode") ?? "slurm";
  if (mode === "local" || get(cfg, "cluster.scheduler") === "none") return false;
  return schedulerHere(env) && !insideJob(pkgRoot, env);
}

/** <conda root>/envs/<env> (or the root for "base"), from ligpargen.conda_profile (<root>/etc/profile.d/conda.sh). */
function condaEnvDir(cfg) {
  const profile = str(get(cfg, "ligpargen.conda_profile"));
  if (!profile) return null;
  const root = dirname(dirname(dirname(profile)));
  const env = str(get(cfg, "ligpargen.conda_env")) ?? "ligpargen";
  return { dir: env === "base" ? root : join(root, "envs", env), env };
}

/** The Python module a python-package's check imports ("import numpy; ..." gives numpy). */
export function moduleOf(tool) {
  return /import ([A-Za-z_][A-Za-z0-9_.]*)/.exec(tool.check ?? "")?.[1] ?? tool.id;
}

// The one Python run per interpreter: find_spec locates each module without importing it (a top-level name
// imports nothing). It prints {module: location or null}.
const FIND_SPEC = [
  "import importlib.util, json, sys",
  "out = {}",
  "for m in sys.argv[1:]:",
  "    try:",
  "        s = importlib.util.find_spec(m)",
  "    except Exception:",
  "        s = None",
  "    out[m] = None if s is None else (s.origin if s.origin not in (None, 'namespace') else list(s.submodule_search_locations or [''])[0])",
  "print(json.dumps(out))",
].join("\n");

/** Locate modules in one interpreter: { module: location | null }, or null when the interpreter did not answer. */
export function findSpecs(python, modules, timeoutMs = 10000, env = process.env) {
  return new Promise(res => {
    if (!modules.length) return res({});
    // cwd "/": -c puts the working folder first on sys.path; a folder there named like a package is not it
    execFile(python, ["-c", FIND_SPEC, ...modules], { cwd: "/", env, timeout: timeoutMs, encoding: "utf8" }, (err, out) => {
      if (err) return res(null);
      try { res(JSON.parse(String(out).trim().split("\n").pop())); } catch { res(null); }
    });
  });
}

function entry(tool, extra) {
  const r = routeOf(tool);
  return {
    id: tool.id, name: tool.name || tool.id, kind: tool.kind, licence: tool.licence,
    state: "missing", path: null, module: null, version: null, source: null, checked: null, note: "",
    fix: { config: tool.config[0] ?? null, guide: tool.file },
    // the route's programs and keys that must all be set (tools/<id>.md via and need), for the skills and the doctor
    ...(r.via.length ? { via: r.via } : {}), ...(r.need.length ? { need: r.need } : {}),
    ...(tool.user_pack ? { user_pack: tool.user_pack } : {}),
    ...extra,
  };
}

/** The state of one program (not a Python package), before its route's programs are folded in. */
function programState(tool, cfg, ctx) {
  const r = routeOf(tool);
  const runsInJob = r.runs === "job";
  const away = runsInJob && ctx.elsewhere;   // seen only where the jobs run
  const exe = r.exe;
  const moduleKey = r.module;
  const module = moduleKey ? str(get(cfg, moduleKey)) : null;
  const e = extra => entry(tool, extra);

  // a program the scripts reach only through config keys that must all be set (tools/<id>.md need)
  if (r.need.length) {
    const unset = r.need.filter(([k]) => !str(get(cfg, k))).map(([k]) => k);
    if (unset.length === r.need.length) return e({ state: "missing", note: `not set: ${unset.join(", ")}` });
    if (unset.length) return e({ state: "broken", note: `not set: ${unset.join(", ")}` });
    const absent = r.need.filter(([k, kind]) => !(kind === "dir" ? isDir : isFile)(get(cfg, k)));
    const main = str(get(cfg, r.need[0][0]));
    if (!absent.length) return e({ state: "found", path: main, source: r.need[0][0], checked: ctx.now });
    const what = absent.map(([k]) => `${k} = ${get(cfg, k)}`).join(", ");
    if (away) return e({ state: "configured", path: main, source: r.need[0][0], note: `checked only inside a job: ${what}` });
    return e({ state: "broken", path: main, source: r.need[0][0], note: `does not exist here: ${what}`, checked: ctx.now });
  }

  const absent = [], bare = [];
  for (const key of exe) {
    const v = str(get(cfg, key));
    if (!v) continue;
    if (v.includes("/")) {
      if (isExec(v)) return e({ state: "found", path: v, source: key, checked: ctx.now });
      absent.push([key, v]);
    } else {
      const p = which(v, ctx.env);
      if (p) return e({ state: "found", path: p, source: key, checked: ctx.now });
      bare.push([key, v]);
    }
  }
  // the Python the Pi-Studio daemon manages: after binaries.python, before python3 on PATH
  if (tool.id === "python" && isExec(ctx.env.PI_STUDIO_PYTHON ?? "")) {
    return e({ state: "found", path: ctx.env.PI_STUDIO_PYTHON, source: "PI_STUDIO_PYTHON", checked: ctx.now });
  }
  for (const key of r.files) {
    const v = str(get(cfg, key));
    if (!v) continue;
    if (isFile(v)) return e({ state: "found", path: v, source: key, checked: ctx.now });
    absent.push([key, v]);
  }
  if (r.path) {
    for (const c of tool.commands) {
      const p = which(c, ctx.env);
      if (p) return e({ state: "found", path: p, source: "PATH", checked: ctx.now });
    }
  }
  if (r.condaEnv) {
    const ce = condaEnvDir(cfg);
    for (const c of ce ? tool.commands : []) {
      const p = join(ce.dir, "bin", c);
      if (isExec(p)) return e({ state: "found", path: p, source: `conda env ${ce.env}`, checked: ctx.now });
    }
  }
  if (module && (bare.length || !exe.length)) {
    return e({ state: "configured", module, source: moduleKey, note: "the module is loaded inside the jobs; checked there" });
  }
  if (away) {
    if (absent.length) {
      return e({ state: "configured", path: absent[0][1], source: absent[0][0], note: "checked only inside a job" });
    }
    if (module) return e({ state: "configured", module, source: moduleKey, note: "the module is loaded inside the jobs; checked there" });
    return e({ state: "unchecked", note: "can be seen only where the jobs run, and molagent.json names none" });
  }
  if (absent.length) {
    return e({ state: "broken", path: absent[0][1], source: absent[0][0], checked: ctx.now,
               note: `does not exist here: ${absent.map(([k, v]) => `${k} = ${v}`).join(", ")}` });
  }
  if (module) return e({ state: "configured", module, source: moduleKey, note: "the module is loaded inside the jobs; checked there" });
  const looked = [...bare.map(([, v]) => v), ...(r.path ? tool.commands : [])];
  return e({ state: "missing", checked: ctx.now, note: looked.length ? `not on PATH: ${[...new Set(looked)].join(", ")}` : "nothing set" });
}

/**
 * The state of every program of tools/ on this machine under an effective config:
 * [{ id, name, kind, licence, state, path, module, version, source, checked, note, fix { config, guide } }],
 * sorted by id. opts: env (PATH and the job variables; process.env), now (ISO time), elsewhere (jobsElsewhere),
 * agentDir (also the programs of the user's packs, lib/tools.mjs listTools).
 */
export async function toolStates(pkgRoot, cfg, opts = {}) {
  const env = opts.env ?? process.env;
  const ctx = { env, now: opts.now ?? new Date().toISOString(),
                elsewhere: opts.elsewhere ?? jobsElsewhere(cfg ?? {}, pkgRoot, env) };
  const tools = listTools(pkgRoot, opts.agentDir ?? null);
  const byId = new Map();
  for (const t of tools) if (t.kind !== "python-package") byId.set(t.id, programState(t, cfg ?? {}, ctx));

  // Python packages: in the Python of the program their tools/<id>.md names (interpreter), and for a condaenv package
  // also in the Python of the conda environment its scripts activate. One run per interpreter.
  const pkgs = tools.filter(t => t.kind === "python-package");
  const ce = condaEnvDir(cfg ?? {});
  const envPy = ce && ["python3", "python"].map(n => join(ce.dir, "bin", n)).find(isExec);
  const groups = new Map();
  for (const t of pkgs) {
    const id = routeOf(t).interpreter;
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(t);
  }
  for (const [id, list] of groups) {
    const py = id ? byId.get(id) : null;
    const interp = py && py.state === "found" ? py.path : null;
    const first = interp ? await findSpecs(interp, list.map(moduleOf), 10000, env) : null;
    const again = list.filter(t => routeOf(t).condaEnv && !(first && first[moduleOf(t)]));
    const second = envPy && envPy !== interp && again.length ? await findSpecs(envPy, again.map(moduleOf), 10000, env) : null;
    for (const t of list) {
      const m = moduleOf(t);
      // the key a python-package is found through (tools/<id>.md config: the conda environment), else none
      const e = extra => entry(t, { fix: { config: t.config[0] ?? null, guide: t.file }, checked: ctx.now, ...extra });
      if (first && first[m]) byId.set(t.id, e({ state: "found", path: first[m], source: `python ${interp}` }));
      else if (second && second[m]) byId.set(t.id, e({ state: "found", path: second[m], source: `python ${envPy}` }));
      else if (!interp) byId.set(t.id, e({ state: "missing", note: id ? `no Python to look in (tools/${id}.md)` : "its tools file names no interpreter" }));
      else if (!first) byId.set(t.id, e({ state: "broken", note: `${interp} did not answer` }));
      else byId.set(t.id, e({ state: "missing", note: `not found by ${[interp, ...(second ? [envPy] : [])].join(" or ")}` }));
    }
  }

  // a route that goes through another program: broken when that one is missing or broken
  for (const t of tools) {
    const st = byId.get(t.id);
    const via = routeOf(t).via;
    if (!st || !via.length || BLOCKING.has(st.state)) continue;
    const bad = via.filter(v => BLOCKING.has(byId.get(v)?.state));
    if (bad.length) {
      st.state = "broken";
      st.note = [st.note, `its route needs ${bad.map(v => `${v} (${byId.get(v).state})`).join(", ")}`].filter(Boolean).join("; ");
      st.checked = ctx.now;
    }
  }
  // found, missing and broken were checked here and now; configured and unchecked only where the jobs run
  for (const t of byId.values()) t.checked = ["found", "missing", "broken"].includes(t.state) ? ctx.now : null;
  return [...byId.values()].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
}

/**
 * Each skill's state from its requires line: blocked when a program it requires, or one that program's route goes
 * through, is missing or broken, or that has no tools file. [{ name, field, pack, requires, optional, state,
 * waiting_for, unknown }]; unknown holds the required and optional ids with no tools file: a required one blocks (in
 * waiting_for too: "no tools file for <id>"), an optional one is not checked. An optional program (metadata optional:
 * one mode of the skill needs it) never blocks.
 */
export function skillStates(skills, tools) {
  const byId = new Map(tools.map(t => [t.id, t]));
  return skills.map(s => {
    const waiting = [], unknown = [];
    for (const id of s.requires ?? []) {
      const t = byId.get(id);
      if (!t) { unknown.push(id); waiting.push(id); continue; }
      if (BLOCKING.has(t.state)) waiting.push(id);
      for (const v of t.via ?? []) if (BLOCKING.has(byId.get(v)?.state)) waiting.push(v);
    }
    for (const id of s.optional ?? []) if (!byId.has(id) && !unknown.includes(id)) unknown.push(id);
    const waiting_for = [...new Set(waiting)];
    return { name: s.name, field: s.field, pack: s.pack, requires: s.requires ?? [], optional: s.optional ?? [],
             state: waiting_for.length ? "blocked" : "ready", waiting_for, unknown };
  });
}

/**
 * The skills that need each program: { id: [{ skill, via?, optional? }] }, directly or through a required program's
 * route; optional true when the skill names it (or the program whose route needs it) only as optional.
 */
export function neededBy(skills, tools) {
  const out = Object.fromEntries(tools.map(t => [t.id, []]));
  const viaOf = new Map(tools.map(t => [t.id, t.via ?? routeOf(t).via]));
  const add = (id, n) => { if (out[id] && !out[id].some(x => x.skill === n.skill)) out[id].push(n); };
  for (const s of skills) {
    for (const id of s.requires ?? []) {
      add(id, { skill: s.name });
      for (const v of viaOf.get(id) ?? []) add(v, { skill: s.name, via: id });
    }
    for (const id of s.optional ?? []) {
      add(id, { skill: s.name, optional: true });
      for (const v of viaOf.get(id) ?? []) add(v, { skill: s.name, via: id, optional: true });
    }
  }
  return out;
}

/** The package's version (package.json) and commit (read from .git, no git started). */
export function packageInfo(pkgRoot) {
  let version = null;
  try { version = JSON.parse(readFileSync(join(pkgRoot, "package.json"), "utf8")).version ?? null; } catch { /* none */ }
  return { version, commit: gitCommit(pkgRoot) };
}

function gitCommit(root) {
  try {
    let gitDir = join(root, ".git");
    if (isFile(gitDir)) {
      const m = /^gitdir:\s*(.+)$/m.exec(readFileSync(gitDir, "utf8"));
      if (!m) return null;
      gitDir = isAbsolute(m[1].trim()) ? m[1].trim() : resolve(root, m[1].trim());
    }
    const head = readFileSync(join(gitDir, "HEAD"), "utf8").trim();
    if (/^[0-9a-f]{40}$/.test(head)) return head;
    const ref = /^ref:\s*(.+)$/.exec(head)?.[1];
    if (!ref) return null;
    let common = gitDir;
    if (isFile(join(gitDir, "commondir"))) common = resolve(gitDir, readFileSync(join(gitDir, "commondir"), "utf8").trim());
    for (const d of [gitDir, common]) {
      if (isFile(join(d, ref))) return readFileSync(join(d, ref), "utf8").trim();
    }
    const packed = readFileSync(join(common, "packed-refs"), "utf8");
    for (const ln of packed.split("\n")) {
      const [sha, name] = ln.trim().split(" ");
      if (name === ref) return sha;
    }
  } catch { /* not a git folder */ }
  return null;
}

/**
 * For each tools/<id>.md, by its path: { key: what it holds }, its config keys in order, from its ## Config table.
 * With agentDir, the user's packs' tools files too.
 */
export function keyHelp(pkgRoot, agentDir = null) {
  const out = {};
  for (const t of listTools(pkgRoot, agentDir)) {
    const keys = Object.fromEntries(t.config.map(k => [k, ""]));
    for (const ln of t.sections.config.split("\n")) {
      const m = /^\|\s*`([a-z_]+\.[a-z0-9_]+)`\s*\|\s*([^|]*?)\s*\|/.exec(ln);
      if (m && m[1] in keys) keys[m[1]] = m[2];
    }
    out[t.file] = keys;
  }
  return out;
}

/** <agent folder>/molagent/status.json */
export function statusPath(agentDir) {
  return join(agentDir, "molagent", "status.json");
}

/** The status.json of an agent folder, or null. */
export function readStatus(agentDir) {
  try { return JSON.parse(readFileSync(statusPath(agentDir), "utf8")); } catch { return null; }
}

/**
 * The status.json object (contract "status": 1). tools, from toolStates; skills, from scanSkills (own: "based" or
 * "unknown" for the user's own version of a shipped skill that pi loads, else null; field and pack "" for a skill in no
 * pack); loaded, the names
 * of the skills the work profile names in the skill map (null: every skill; pi loads every skill whatever the profile); profile, the profile's work list or null; previous, the
 * file written before: a tool keeps its last version (and its date) while its path and module stay, and a configured
 * or unchecked tool keeps the date it was last checked inside a job. versions: { id: { version, checked } } read now
 * (init, where the jobs run here); they replace the kept ones.
 */
export function buildStatus({ pkgRoot, tools, skills, loaded = null, work = null, previous = null, time = new Date().toISOString(),
                              versions = null, lastCheck = null }) {
  // a skill of the user's own packs, or in no pack, is named in every work profile
  const mine = new Set(skills.filter(s => s.user_pack || s.field === null).map(s => s.name));
  const isLoaded = n => loaded === null || loaded.includes(n) || mine.has(n);
  const states = skillStates(skills, tools);
  const need = neededBy(skills, tools);
  const prev = new Map((previous?.status === STATUS_VERSION && Array.isArray(previous.tools) ? previous.tools : []).map(t => [t.id, t]));
  return {
    status: STATUS_VERSION,
    time,
    package: packageInfo(pkgRoot),
    profile: work ? { work } : null,
    tools: tools.map(t => {
      const p = prev.get(t.id);
      const same = p && p.path === t.path && p.module === t.module;
      const out = {
        id: t.id, name: t.name, licence: t.licence, state: t.state, path: t.path, module: t.module,
        version: versions?.[t.id] ? versions[t.id].version : t.version ?? (same ? p.version ?? null : null), source: t.source,
        checked: t.checked ?? (same && p.state === t.state ? p.checked ?? null : null),
        needed_by: need[t.id].map(n => ({ skill: n.skill, loaded: isLoaded(n.skill), ...(n.via ? { via: n.via } : {}), ...(n.optional ? { optional: true } : {}) })),
        fix: { config: t.fix.config, guide: t.fix.guide },
        kind: t.kind, note: t.note,
        version_checked: versions?.[t.id] ? versions[t.id].checked : t.version ? t.version_checked ?? t.checked ?? null : same ? p.version_checked ?? null : null,
        ...(t.user_pack ? { user_pack: t.user_pack } : {}),
      };
      return out;
    }),
    // a skill of the user's in no pack: field and pack "" (contract 1: strings)
    skills: states.map((s, i) => ({ name: s.name, field: s.field ?? "", pack: s.pack ?? "", loaded: isLoaded(s.name), state: s.state,
                                    waiting_for: s.waiting_for, own: skills[i].own ?? null,
                                    ...(skills[i].user_pack ? { user_pack: skills[i].user_pack } : {}) })),
    // the last check of the programs where the jobs run (/molagent:init): its date and cluster, used here or why not
    ...(lastCheck ? { last_check: { date: lastCheck.date ?? null, cluster: lastCheck.cluster ?? null, used: Boolean(lastCheck.used),
                                    why: lastCheck.why ?? null } } : {}),
  };
}

/** Write status.json under a temporary name in its folder and rename it into place; returns its path. */
export function writeStatus(agentDir, status) {
  const file = statusPath(agentDir);
  mkdirSync(dirname(file), { recursive: true });
  const tmp = join(dirname(file), `.status.json.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);
  writeFileSync(tmp, JSON.stringify(status, null, 2) + "\n");
  try { renameSync(tmp, file); } catch (e) { rmSync(tmp, { force: true }); throw e; }
  return file;
}

/** The skills a work list names in the skill map, by catalog.json (the always fields and the chosen ones; "everything": all). */
export function loadedByWork(pkgRoot, skills, work) {
  if (!Array.isArray(work)) return null;
  let cat;
  try { cat = JSON.parse(readFileSync(join(pkgRoot, "catalog.json"), "utf8")); } catch { return null; }
  const chosen = (cat.choices ?? []).filter(c => work.includes(c.id));
  if (chosen.some(c => c.all)) return null;
  const want = new Set([...(cat.fields ?? []).filter(f => f.always).map(f => f.id), ...chosen.flatMap(c => c.fields ?? [])]);
  const folders = new Set((cat.fields ?? []).filter(f => want.has(f.id)).map(f => f.folder.split("/").pop()));
  // a skill of the user's own packs, or in no pack, is named in every work profile
  return skills.filter(s => s.user_pack || s.field === null || folders.has(s.field)).map(s => s.name);
}

// ─── command line ─────────────────────────────────────────────────────────────
async function main(argv) {
  const usage = "usage: node lib/status.mjs show --config <file> [--pkg <root>] | write --config <file> --agent <dir> [--pkg <root>]";
  const args = [...argv];
  const opt = name => { const i = args.indexOf(name); if (i < 0) return null; const v = args[i + 1]; args.splice(i, 2); return v ?? ""; };
  const pkg = resolve(opt("--pkg") ?? ownPackage());
  const cfgFile = opt("--config");
  const agent = opt("--agent");
  const cmd = args[0];
  if (args.length !== 1 || !["show", "write"].includes(cmd) || !cfgFile || (cmd === "write" && !agent)) {
    console.error(usage); return 2;
  }
  let cfg;
  try { cfg = JSON.parse(readFileSync(cfgFile, "utf8")); } catch (e) { console.error(`ERROR: ${cfgFile}: ${e.message}`); return 1; }
  const tools = await toolStates(pkg, cfg, { agentDir: agent });
  let lastSeen = null;
  if (agent) {
    // the last check of the programs where the jobs run (/molagent:init, lib/checkjob.mjs), as the session start folds it in
    const cj = await import("./checkjob.mjs");
    const last = cj.lastCheck(agent);
    const sc = last?.result ? cj.sameCluster(last.result, cj.thisMachine()) : null;
    if (last?.result) lastSeen = { date: last.result.ended ?? null, cluster: last.result.cluster ?? null, used: sc.same, why: sc.same ? null : sc.why };
    if (last?.result && sc.same) cj.applyChecks({ result: last.result, toolDefs: listTools(pkg, agent), cfg, states: tools });
    else if (last?.result) console.error(`NOTE: the last check of the programs (${last.result.ended}) is not used: ${sc.why}`);
  }
  await loadPiParser(agent);
  const { skills, problems } = scanSkills(pkg, agent);
  for (const p of problems) console.error(`WARNING: ${p}`);
  let work = null;
  if (agent) {
    const user = process.env.MOLAGENT_CONFIG || join(agent, "molagent.json");
    try { const w = JSON.parse(readFileSync(user, "utf8"))?.profile?.work; if (Array.isArray(w)) work = w; } catch { /* none */ }
  }
  const status = buildStatus({ pkgRoot: pkg, tools, skills, loaded: loadedByWork(pkg, skills, work), work,
                               previous: agent ? readStatus(agent) : null, lastCheck: lastSeen });
  if (cmd === "show") { console.log(JSON.stringify(status, null, 2)); return 0; }
  console.log(writeStatus(agent, status));
  return 0;
}

let asCommand = false;
try {
  asCommand = Boolean(process.argv[1]) &&
    realpathSync(resolve(process.argv[1])) === realpathSync(fileURLToPath(import.meta.url));
} catch { /* imported */ }
if (asCommand) main(process.argv.slice(2)).then(c => { process.exitCode = c; }, e => { console.error(`ERROR: ${e.message}`); process.exitCode = 1; });
