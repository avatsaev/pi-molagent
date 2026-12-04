// checkjob.mjs — the check of the programs where the jobs run (PLAN step 4): on a login node, one short batch job on a
// compute node after the user's yes; where the jobs run on this machine, the same checks here. Plain Node (ESM, node:
// modules only), used by /molagent:init (lib/init.mjs), the session start (extension/startchecks.ts), lib/status.mjs's
// command line and the tests.
//
// The folder of a check: <agent folder>/molagent/checks/<stamp>/ with plan.json (what to check), check.sh (the job
// script), job.out (its output) and result.json (lib/check_job.py's, written by rename). Only the last check is kept.
// A result applies to a program only while the config still names the place it checked, so a later edit of
// molagent.json is never judged by an old check. Nothing here runs a check on a login node: there the checks run only
// inside the job; lib/check_job.py refuses a login node too.

import { execFile } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { hostname } from "node:os";
import { randomBytes } from "node:crypto";
import { BLOCKING, ROUTES } from "./status.mjs";
import { unsafeKey } from "./keys.mjs";

export const CHECK_VERSION = 1;
/** The check job's size: 1 core, this many minutes at most (lib/check_job.py stops starting checks after 200 s). */
export const CHECK_MINUTES = 5;
/**
 * How long init waits for the check job, in seconds: the job's probe takes up to 50 s and its checks about a minute
 * (a module load, LAMMPS's info command, three Python imports), so a job that starts at once ends in about 2 minutes; init waits a
 * minute more for the queue. A job that has not ended by then is read at the next session start.
 */
export const WAIT_S = 180;

const isObj = v => !!v && typeof v === "object" && !Array.isArray(v);
const get = (obj, key) => (unsafeKey(key) ? undefined : key.split(".").reduce((n, k) => (isObj(n) && Object.hasOwn(n, k) ? n[k] : undefined), obj));
const str = v => (typeof v === "string" && v !== "" ? v : null);
function same(a, b) {
  const ka = Object.keys(a ?? {}).sort(), kb = Object.keys(b ?? {}).sort();
  return ka.length === kb.length && ka.every((k, i) => k === kb[i] && a[k] === b[k]);
}

export function checksDir(agentDir) { return join(agentDir, "molagent", "checks"); }

/**
 * Where the checks of this machine run: "job" (a login node of a SLURM site: in a batch job, after a yes), "here"
 * (the jobs run on this machine, or this process is itself inside a job), or "none" (a scheduler molagent does not
 * submit to).
 */
export function checkWhere(probe) {
  const kind = probe?.scheduler?.kind ?? "none";
  const role = probe?.node_role?.value ?? "unknown";
  if (probe?.job?.kind) return "here";
  // no scheduler command on PATH, but a sign of one (lib/job_env.json scheduler_signs): no check on this machine
  if ((!kind || kind === "none") && schedulerSigns(probe).length) return "signs";
  if (!kind || kind === "none") return "here";
  if (role === "compute") return "here";
  return kind === "slurm" ? "job" : "none";
}

/** The signs of a scheduler outside PATH the probe found (scheduler.outside_path): [{ scheduler, sign }]. */
export function schedulerSigns(probe) {
  const s = probe?.scheduler?.outside_path;
  return Array.isArray(s) ? s.filter(x => x && x.sign) : [];
}

// ─── the cluster a check belongs to ─────────────────────────────────────────

/** The cluster as the probe names it (scheduler.cluster), else the login host. */
export function probeCluster(probe) {
  return probe?.scheduler?.cluster || probe?.host?.short || probe?.host?.full || null;
}

/**
 * This machine, cheaply (the session start runs no command): { cluster, host }. cluster: the ClusterName of SLURM's
 * config ($SLURM_CONF, else /etc/slurm/slurm.conf), as scontrol show config names it; host: the short host name.
 */
export function thisMachine(env = process.env) {
  let cluster = null;
  for (const f of [env.SLURM_CONF, "/etc/slurm/slurm.conf", "/etc/slurm-llnl/slurm.conf"].filter(Boolean)) {
    try {
      const m = /^\s*ClusterName\s*=\s*(\S+)/im.exec(readFileSync(f, "utf8").slice(0, 1 << 20));
      if (m) { cluster = m[1]; break; }
    } catch { /* the next one */ }
  }
  return { cluster, host: hostname().split(".")[0] || null };
}

/**
 * Does a check's result belong to this machine's cluster? { same, why }. A result names its cluster (the probe's,
 * else the login host); one that names none, or another, is not folded in.
 */
export function sameCluster(result, here) {
  const c = result?.cluster ?? null;
  if (!c) return { same: false, why: "it names no cluster (an older check)" };
  if (c === here?.cluster || c === here?.host) return { same: true };
  return { same: false, why: `it was made on the cluster ${c}, and this is ${here?.cluster ?? here?.host ?? "a machine of unknown name"}` };
}

// ─── the places of a program ────────────────────────────────────────────────

/** <conda root>/envs/<env> from a conda.sh path (<root>/etc/profile.d/conda.sh) and an environment name. */
function envDir(profile, env) {
  if (!profile) return null;
  const root = dirname(dirname(dirname(profile)));
  const name = env || "ligpargen";
  return name === "base" ? root : join(root, "envs", name);
}

/**
 * The check of one place of a program, from the keys that name it (val(key) gives a key's value): { set, kind,
 * modules, exe, commands, files, conda } or null when no key is set. set: the keys and values of the place.
 */
export function placeCheck(tool, val) {
  const r = ROUTES[tool.id] ?? {};
  if (tool.kind === "python-package") return null;
  const set = {};
  if (r.need) {
    for (const [k] of r.need) if (str(val(k))) set[k] = val(k);
    if (!Object.keys(set).length) return null;
    return { set, kind: "files", files: r.need.filter(([k]) => set[k]).map(([k, kind]) => ({ key: k, path: set[k], kind })) };
  }
  const exeKeys = r.exe ?? tool.config.filter(k => !k.endsWith("_module"));
  const moduleKey = r.module ?? (r.exe ? null : tool.config.find(k => k.endsWith("_module")) ?? null);
  const exeKey = exeKeys.find(k => str(val(k)));
  if (exeKey) set[exeKey] = val(exeKey);
  const mod = moduleKey ? str(val(moduleKey)) : null;
  if (mod) set[moduleKey] = mod;
  if (!exeKey && !mod && r.files) {
    for (const k of r.files) if (str(val(k))) set[k] = val(k);
    if (!Object.keys(set).length) return null;
    return { set, kind: "files", files: r.files.filter(k => set[k]).map(k => ({ key: k, path: set[k], kind: "file" })) };
  }
  if (!exeKey && !mod && r.condaEnv && str(val("ligpargen.conda_profile"))) {
    set["ligpargen.conda_profile"] = val("ligpargen.conda_profile");
    if (str(val("ligpargen.conda_env"))) set["ligpargen.conda_env"] = val("ligpargen.conda_env");
    const d = envDir(set["ligpargen.conda_profile"], set["ligpargen.conda_env"]);
    return { set, kind: "program", modules: [], exe: null, commands: tool.commands.map(c => join(d, "bin", c)) };
  }
  if (!Object.keys(set).length) return null;
  return { set, kind: "program", modules: mod ? [mod] : [], exe: exeKey ? set[exeKey] : null, commands: tool.commands };
}

/** The module key of a program, or null. */
function moduleKeyOf(tool) {
  const r = ROUTES[tool.id] ?? {};
  return r.module ?? (r.exe ? null : tool.config.find(k => k.endsWith("_module")) ?? null);
}

/** The Pythons a Python package is looked for in, as lib/status.mjs looks: the skills' Python, then the conda one. */
function pythonsOf(tool, cfg, pythonPath) {
  const out = [{ python: pythonPath || str(get(cfg, "binaries.python")) || "python3", set: {}, from: "python" }];
  if (ROUTES[tool.id]?.condaEnv && str(get(cfg, "ligpargen.conda_profile"))) {
    const set = { "ligpargen.conda_profile": get(cfg, "ligpargen.conda_profile") };
    if (str(get(cfg, "ligpargen.conda_env"))) set["ligpargen.conda_env"] = get(cfg, "ligpargen.conda_env");
    out.push({ python: join(envDir(set["ligpargen.conda_profile"], set["ligpargen.conda_env"]), "bin", "python"), set, from: "conda env" });
  }
  return out;
}

// ─── the LAMMPS styles the skills and the user's inputs use ─────────────────

export function readStyles(pkgRoot) {
  return JSON.parse(readFileSync(join(pkgRoot, "lib", "lammps_styles.json"), "utf8"));
}

const SCAN_EXT = /\.(py|sh|in|tmpl|lmp|txt|bash)$/;
function filesUnder(dir, depth = 4, out = []) {
  let entries = [];
  try { entries = readdirSync(dir, { withFileTypes: true }); } catch { return out; }
  for (const e of entries) {
    if (e.name.startsWith(".") || e.name === "__pycache__" || e.name === "node_modules") continue;
    const p = join(dir, e.name);
    if (e.isDirectory() && depth > 0) filesUnder(p, depth - 1, out);
    else if (e.isFile() && (SCAN_EXT.test(e.name) || e.name.startsWith("in."))) out.push(p);
  }
  return out;
}

/**
 * The styles a list of skills writes into LAMMPS inputs: the lines of their scripts and templates that start with a
 * style command (atom_style, pair_style, ...), kept when lib/lammps_styles.json knows the style (the rest is prose:
 * its not_styles). [{ kind, name, package, from: [{file, line}] }] by kind and name; unknown: the anchored lines of
 * the skills that are neither a known style nor a not_styles line (a test keeps it empty).
 */
export function skillStyles(pkgRoot, skills) {
  const T = readStyles(pkgRoot);
  const cmd = Object.keys(T.commands).join("|");
  const re = new RegExp(`^\\s*(?:[fbru]{0,2}["'])?(${cmd})\\s+([A-Za-z][A-Za-z0-9/._-]*)`);
  const out = new Map(), unknown = [];
  for (const s of skills) {
    for (const f of filesUnder(s.dir)) {
      let text;
      try { if (statSync(f).size > 512 * 1024) continue; text = readFileSync(f, "utf8"); } catch { continue; }
      text.split("\n").forEach((ln, i) => {
        const m = re.exec(ln);
        if (!m) return;
        const kind = T.commands[m[1]], name = m[2];
        if (T.not_styles.includes(`${m[1]} ${name}`)) return;
        const pkg = T.styles[kind]?.[name];
        const src = { file: f.slice(pkgRoot.length + 1), line: i + 1, skill: s.name };
        if (pkg === undefined) { unknown.push({ ...src, text: ln.trim() }); return; }
        const k = `${kind} ${name}`;
        if (!out.has(k)) out.set(k, { kind, name, package: pkg, from: [] });
        const e = out.get(k);
        if (e.from.length < 3) e.from.push(src);
      });
    }
  }
  return { styles: [...out.values()].sort((a, b) => (`${a.kind} ${a.name}` < `${b.kind} ${b.name}` ? -1 : 1)), unknown };
}

/** The styles of the user's LAMMPS inputs (lib/jobscripts.py's lammps_inputs), merged into a skills' list. */
export function withInputStyles(pkgRoot, styles, ev) {
  const T = readStyles(pkgRoot);
  const out = new Map(styles.map(s => [`${s.kind} ${s.name}`, { ...s, from: [...s.from] }]));
  for (const inp of ev?.lammps_inputs ?? []) {
    for (const st of inp.styles ?? []) {
      const kind = T.commands[st.command];
      if (!kind || /^hybrid/.test(st.name) || st.name === "none") continue;
      const k = `${kind} ${st.name}`;
      if (!out.has(k)) out.set(k, { kind, name: st.name, package: T.styles[kind]?.[st.name] ?? null, from: [] });
      const e = out.get(k);
      if (e.from.length < 3) e.from.push({ file: inp.file, line: st.line, input: true });
    }
  }
  return [...out.values()];
}

// ─── the plan, the script, the submission ───────────────────────────────────

/**
 * The checks of the programs the loaded skills need. needed: [{ tool, skills }] (lib/init.mjs neededPrograms);
 * cfg: the effective config with the answers given so far; offered: { id: [{ set }] } more places to check (init's
 * candidates); states: the login node's states (a found python gives the Python the packages are imported in);
 * styles: the LAMMPS styles to compare with its build.
 */
export function buildPlan({ needed, cfg, offered = {}, states = [], styles = [], probeModules = [], probe = true, cluster = null, pkg = null }) {
  const byId = new Map(states.map(t => [t.id, t]));
  const py = byId.get("python");
  const pythonPath = py?.state === "found" ? py.path : null;
  const checks = [], discover = [];
  const val = key => get(cfg, key);
  for (const { tool } of needed) {
    const base = { tool: tool.id, check: tool.check, version: tool.version };
    const lmp = tool.id === "lammps" ? { lammps_help: true, styles } : {};
    if (tool.kind === "python-package") {
      const mod = /import ([A-Za-z_][A-Za-z0-9_.]*)/.exec(tool.check ?? "")?.[1] ?? tool.id;
      for (const p of pythonsOf(tool, cfg, pythonPath)) {
        checks.push({ tool: tool.id, kind: "import", from: p.from, label: `import ${mod} in ${p.python}`, set: p.set, python: p.python, module: mod });
      }
      // the conda environments init found for it: the import in each one's Python (init offers only those that pass)
      for (const c of offered[tool.id] ?? []) {
        const prof = str(c.set?.["ligpargen.conda_profile"]);
        if (!prof) continue;
        const py = join(envDir(prof, c.set["ligpargen.conda_env"]), "bin", "python");
        if (checks.some(x => x.tool === tool.id && x.python === py && same(x.set, c.set))) continue;
        checks.push({ tool: tool.id, kind: "import", from: "candidate", label: `import ${mod} in ${py}`, set: c.set, python: py, module: mod });
      }
      continue;
    }
    const seen = [];
    const add = (pc, from, label) => {
      if (!pc || seen.some(s => same(s, pc.set))) return;
      seen.push(pc.set);
      checks.push({ ...base, ...lmp, ...pc, from, label });
    };
    const pcCfg = placeCheck(tool, val);
    add(pcCfg, "config", pcCfg ? `the place the config names (${Object.entries(pcCfg.set).map(([k, v]) => `${k} = ${v}`).join(", ")})` : "");
    for (const c of offered[tool.id] ?? []) add(placeCheck(tool, k => c.set[k]), "candidate", c.label ?? "a place init found");
    const r = ROUTES[tool.id] ?? {};
    if (r.path !== false && tool.commands.length && !r.need) {
      add({ set: {}, kind: "program", modules: [], exe: null, commands: tool.commands }, "path", `${tool.commands.join(" or ")} on PATH`);
    }
    const mk = moduleKeyOf(tool);
    if (mk && tool.modules.length) {
      const exeKey = (r.exe ?? [])[0];
      const bare = exeKey && str(val(exeKey)) && !val(exeKey).includes("/") ? val(exeKey) : null;
      discover.push({ ...base, ...lmp, module_key: mk, exe: bare, ...(bare ? { exe_key: exeKey } : {}), prefixes: tool.modules, commands: tool.commands });
    }
  }
  const modules = [...new Set([...probeModules, ...needed.flatMap(n => n.tool.modules)])];
  return { check_job: CHECK_VERSION, probe, probe_modules: modules, checks, discover, cluster, package: pkg };
}

/**
 * The job script: one core, CHECK_MINUTES minutes, its output in its folder; the partition always (lib/partitions.mjs
 * jobPartition), the account and qos when set.
 */
export function jobScript({ dir, pkgRoot, account, partition, qos, python = "python3" }) {
  if (!partition) throw new Error("the check job needs a partition");
  const q = s => `'${String(s).replace(/'/g, "'\\''")}'`;
  const L = ["#!/bin/bash", "#SBATCH --job-name=molagent-check"];
  if (account) L.push(`#SBATCH --account=${account}`);
  L.push(`#SBATCH --partition=${partition}`);
  if (qos) L.push(`#SBATCH --qos=${qos}`);
  L.push("#SBATCH --nodes=1", "#SBATCH --ntasks=1", `#SBATCH --time=00:${String(CHECK_MINUTES).padStart(2, "0")}:00`,
         `#SBATCH --output=${join(dir, "job.out")}`, `#SBATCH --chdir=${dir}`,
         "# molagent:init: the check of the programs on a compute node (lib/check_job.py). It runs lib/probe.py and each",
         "# program's check of tools/<id>.md, and writes only into this folder.",
         `${python} -B -I ${q(join(pkgRoot, "lib", "check_job.py"))} ${q(join(dir, "plan.json"))}`, "");
  return L.join("\n");
}

/** A new check folder (the older ones removed: only the last check is kept), with plan.json and check.sh. */
export function writeCheck(agentDir, stamp, plan, script) {
  const root = checksDir(agentDir);
  mkdirSync(root, { recursive: true });
  for (const e of readdirSync(root, { withFileTypes: true })) {
    if (e.isDirectory() && e.name !== stamp) rmSync(join(root, e.name), { recursive: true, force: true });
  }
  const dir = join(root, stamp);
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "plan.json"), JSON.stringify(plan, null, 1) + "\n");
  if (script !== null) writeFileSync(join(dir, "check.sh"), script, { mode: 0o755 });
  return dir;
}

function run(cmd, args, { cwd, env, timeoutMs = 60000 } = {}) {
  return new Promise(res => {
    execFile(cmd, args, { cwd, env, timeout: timeoutMs, encoding: "utf8", maxBuffer: 8 * 1024 * 1024 }, (err, out, errText) => {
      res({ code: err ? (typeof err.code === "number" ? err.code : 1) : 0, out: String(out ?? ""), err: String(errText ?? ""), error: err && err.code === "ENOENT" ? `${cmd} not found` : null });
    });
  });
}

/** Submit check.sh with the submitter (runner.slurm.submitter): { id } or { error }. */
export async function submitCheck({ submitter = "sbatch", dir, env = process.env }) {
  const r = await run(submitter, [join(dir, "check.sh")], { cwd: dir, env });
  if (r.error) return { error: r.error };
  const id = /Submitted batch job (\d+)/.exec(r.out)?.[1] ?? /^(\d+)\s*$/m.exec(r.out)?.[1];
  if (r.code !== 0 || !id) return { error: `${submitter} answered: ${(r.err || r.out).trim().split("\n").slice(-2).join(" | ") || `exit ${r.code}`}` };
  writeFileSync(join(dir, "job_id"), id + "\n");
  return { id };
}

/**
 * Cancel the last check's job when it is still queued or running (a new check removes its folder): { id, state,
 * cancelled, text } or null when there is none to cancel.
 */
export async function cancelPrevious(agentDir, env = process.env) {
  const last = lastCheck(agentDir);
  if (!last?.jobId || last.result) return null;
  const st = await jobState(last.jobId, env);
  if (!st) return null;
  const r = await run("scancel", [last.jobId], { env, timeoutMs: 15000 });
  const ok = r.code === 0 && !r.error;
  return { id: last.jobId, state: st, cancelled: ok,
           text: ok ? `the check job ${last.jobId} of the last init (${st}) is cancelled (scancel ${last.jobId}), as its folder is replaced`
                    : `the check job ${last.jobId} of the last init (${st}) could not be cancelled (${r.error ?? ((r.err || r.out).trim() || `exit ${r.code}`)}); cancel it by hand` };
}

/** The job's state from squeue: null when it is no longer listed, undefined when squeue is not here. */
export async function jobState(id, env = process.env) {
  const r = await run("squeue", ["-h", "-j", id, "-o", "%T"], { env, timeoutMs: 15000 });
  if (r.error) return undefined;
  if (r.code !== 0) return null;
  return r.out.trim().split("\n")[0] || null;
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

/**
 * Wait for result.json, waitS seconds at most: { state: "ended" | "failed" | "waiting", result, seconds, queue }.
 * failed: the job left the queue without a result (its output's last lines in why).
 */
export async function waitForResult({ dir, id, waitS = WAIT_S, env = process.env, pollMs = 2000 }) {
  const t0 = Date.now();
  let queue = null, gone = 0;
  for (;;) {
    const res = readResult(dir);
    if (res) return { state: res.refused ? "failed" : "ended", result: res, seconds: Math.round((Date.now() - t0) / 1000), queue };
    const elapsed = (Date.now() - t0) / 1000;
    if (elapsed >= waitS) return { state: "waiting", result: null, seconds: Math.round(elapsed), queue };
    const st = id ? await jobState(id, env) : undefined;
    if (st) { queue = st; gone = 0; }
    else if (st === null && (queue !== null || elapsed > 20)) {
      gone++;
      if (gone >= 3) {
        const why = outTail(dir);
        return { state: "failed", result: null, seconds: Math.round(elapsed), queue, why };
      }
    }
    await sleep(pollMs);
  }
}

function outTail(dir) {
  try { return readFileSync(join(dir, "job.out"), "utf8").trim().split("\n").slice(-3).join(" | ") || "no output"; } catch { return "no output"; }
}

/** result.json of a check folder, or null. */
export function readResult(dir) {
  try { const r = JSON.parse(readFileSync(join(dir, "result.json"), "utf8")); return r && r.check_job === CHECK_VERSION ? r : null; } catch { return null; }
}

/** The last check: { dir, stamp, plan, result, announced, jobId } or null. */
export function lastCheck(agentDir) {
  const root = checksDir(agentDir);
  let names = [];
  try { names = readdirSync(root, { withFileTypes: true }).filter(e => e.isDirectory()).map(e => e.name).sort(); } catch { return null; }
  if (!names.length) return null;
  const stamp = names[names.length - 1], dir = join(root, stamp);
  let plan = null;
  try { plan = JSON.parse(readFileSync(join(dir, "plan.json"), "utf8")); } catch { /* none */ }
  let jobId = null;
  try { jobId = readFileSync(join(dir, "job_id"), "utf8").trim() || null; } catch { /* none */ }
  return { dir, stamp, plan, result: readResult(dir), announced: existsSync(join(dir, "announced")), jobId };
}

export function markAnnounced(dir) {
  try { writeFileSync(join(dir, "announced"), new Date().toISOString() + "\n"); } catch { /* the next start says it again */ }
}

/** Run the checks here (the jobs run on this machine): lib/check_job.py on the plan, without its probe. */
export async function runHere({ pkgRoot, dir, python = "python3", env = process.env }) {
  const r = await run(python, ["-B", "-I", join(pkgRoot, "lib", "check_job.py"), join(dir, "plan.json")], { cwd: "/", env, timeoutMs: 300000 });
  return { result: readResult(dir), error: r.code !== 0 ? (r.err || r.out).trim().split("\n").pop() : null };
}

// ─── the states the check gives ─────────────────────────────────────────────

const where = res => (res.where === "job" ? `on ${res.host} (job ${res.job?.id ?? "?"}, ${res.ended})` : `here (${res.host}, ${res.ended})`);

/**
 * The checks of a result that belong to the config as it is now, for each program: { id: check }. A program's check
 * is the one of the place its keys name now; with none of its keys set, its PATH check; a Python package's, the one in
 * the Python its state was found in (or the skills' Python).
 */
export function matchingChecks(result, toolDefs, cfg, states) {
  const out = {};
  const byId = new Map(states.map(t => [t.id, t]));
  for (const def of toolDefs) {
    const cs = (result?.checks ?? []).filter(c => c.tool === def.id);
    if (!cs.length) continue;
    if (def.kind === "python-package") {
      const st = byId.get(def.id);
      const interp = /^python (.+)$/.exec(st?.source ?? "")?.[1] ?? null;
      const c = (interp && cs.find(c => c.python === interp)) ?? cs.find(c => c.from === "python");
      if (c) out[def.id] = c;
      continue;
    }
    const pc = placeCheck(def, k => get(cfg, k));
    const want = pc ? pc.set : {};
    const c = cs.find(c => same(c.set, want) && (pc ? c.from !== "path" : c.from === "path"));
    if (c) out[def.id] = c;
  }
  return out;
}

/**
 * Fold a check's result into the states (lib/status.mjs toolStates) for the config as it is now: a program whose
 * place passed its check is found (path, version, where and the date); one whose check failed is broken, with the
 * reason. Then a route through a broken program breaks too. Returns the changes: [{ id, before, after, why }].
 */
export function applyChecks({ result, toolDefs, cfg, states }) {
  if (!result || result.refused) return [];
  const m = matchingChecks(result, toolDefs, cfg, states);
  const changes = [];
  for (const t of states) {
    const c = m[t.id];
    if (!c) continue;
    const before = { state: t.state, path: t.path, module: t.module, version: t.version ?? null, note: t.note };
    const mk = moduleKeyOf(toolDefs.find(d => d.id === t.id) ?? { id: t.id, config: [] });
    if (c.ok) {
      t.state = "found";
      t.path = c.exe ?? t.path;
      if (mk && c.set?.[mk]) t.module = c.set[mk];
      t.version = c.version ?? t.version ?? null;
      t.checked = result.ended;
      t.version_checked = result.ended;
      t.note = `checked ${where(result)}${c.build?.packages ? `; its build lists ${c.build.packages.length} packages` : ""}`;
    } else {
      t.state = "broken";
      if (c.exe && !t.path) t.path = c.exe;
      t.checked = result.ended;
      // the modules the job found working for it, and the key that picks one
      const mods = mk ? [...new Set((result.checks ?? []).filter(x => x.tool === t.id && x.ok && x.from === "module" && x.set?.[mk]).map(x => x.set[mk]))] : [];
      t.note = `${c.why ?? "its check failed"} (checked ${where(result)})${mods.length ? `; the job found the module${mods.length > 1 ? "s" : ""} ${mods.join(", ")}: set ${mk}` : ""}`;
    }
    t.checked_where = result.where === "job" ? "job" : "here";
    const after = { state: t.state, path: t.path, module: t.module, version: t.version ?? null, note: t.note };
    if (before.state !== after.state || before.version !== after.version || before.path !== after.path) changes.push({ id: t.id, before, after });
  }
  // a route that goes through a program the check found broken
  const byId = new Map(states.map(t => [t.id, t]));
  for (const [id, r] of Object.entries(ROUTES)) {
    const t = byId.get(id);
    if (!t || !r.via || BLOCKING.has(t.state)) continue;
    const bad = r.via.filter(v => BLOCKING.has(byId.get(v)?.state));
    if (bad.length) {
      const before = { state: t.state, note: t.note };
      t.state = "broken";
      t.note = [t.note, `its route needs ${bad.map(v => `${v} (${byId.get(v).state})`).join(", ")}`].filter(Boolean).join("; ");
      changes.push({ id, before, after: { state: t.state, note: t.note } });
    }
  }
  return changes;
}

/** A change in plain words, for the chat. */
export function changeText(c) {
  const v = c.after.version ? `, version ${c.after.version}` : "";
  return `${c.id}: ${c.before.state} becomes ${c.after.state}${v}${c.after.state === "broken" ? ` (${c.after.note})` : ""}`;
}

/** The places a check found working that the config does not name yet (the program question offers them). */
export function foundPlaces(result, toolId) {
  return (result?.checks ?? []).filter(c => c.tool === toolId && c.ok && c.kind === "program" && Object.keys(c.set ?? {}).length);
}

/** Write a JSON file by rename (the pending open items). */
export function writeJsonAtomic(file, obj) {
  mkdirSync(dirname(file), { recursive: true });
  const tmp = join(dirname(file), `.${file.split("/").pop()}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);
  writeFileSync(tmp, JSON.stringify(obj, null, 1) + "\n");
  renameSync(tmp, file);
}
