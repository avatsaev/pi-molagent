// init.mjs — /molagent:init: measure the machine, read the user's job scripts, find the programs the loaded skills
// need, ask only what was not found or is a choice, show the changes against the user's file, write them after a yes
// with a dated backup, and record where each written value came from (<agent folder>/molagent/init.json).
// Plain Node (ESM, node: modules only). The extension (extension/init.ts) gives it the dialogs, the chat and the
// config loader; the tests give it scripted ones.
//
// Init invents nothing: a value neither found nor answered stays unset. The questions are data:
// lib/init_questions.json. The probe is lib/probe.py, the job-script reader lib/jobscripts.py; both are
// standard-library Python. MOLAGENT_INIT_REPLAY=<record folder> replays a recorded probe (lib/probe.py --replay) and
// looks nothing up on this machine: the tests use it. A replay says so in step 1, in the list of changes and in the
// confirm, and init.json records its values as {kind: "replay", folder}; a later init that measures this machine
// refreshes them as measured values and says so.

import { execFile } from "node:child_process";
import { accessSync, constants, copyFileSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, statSync,
         writeFileSync } from "node:fs";
import { randomBytes } from "node:crypto";
import { dirname, join, resolve } from "node:path";
import { homedir } from "node:os";
import { listTools, readToolVersion, routeOf } from "./tools.mjs";
import { BLOCKING, buildStatus, keyHelp, loadedByWork, packageInfo, readStatus, skillStates, toolStates,
         writeStatus } from "./status.mjs";
import { scanSkills } from "./skills_view.mjs";
import { CHECK_MINUTES, WAIT_S, applyChecks, buildPlan, cancelPrevious, checkWhere, checksDir, jobScript, jobState,
         markAnnounced, matchingChecks, probeCluster, runHere, schedulerSigns, skillStyles, submitCheck, waitForResult,
         withInputStyles, writeCheck } from "./checkjob.mjs";
import { isAvoided, jobPartition } from "./partitions.mjs";
import { describeDryRun, dryRun } from "./dryrun.mjs";
import { ITEMS_MAX, openItems, openItemsText, writeAllItems, writePending } from "./openitems.mjs";
import { assertSafeKey, unsafeKey } from "./keys.mjs";

export const INIT_VERSION = 1;
export const SITE_README = "Put here the job scripts that worked for you on this machine (any file name), and " +
  "documents from your site about running jobs (rules, limits, example job headers). /molagent:init reads them: the " +
  "scheduler lines, the module lines, and the line that starts each program. Nothing here is changed or sent anywhere.\n";
/** The home scan's limits, as lib/jobscripts.py applies them. */
export const HOME_SCAN = { depth: 4, max_kb: 256, head_kb: 4 };

// ─── small helpers ───────────────────────────────────────────────────────────

const isObj = v => !!v && typeof v === "object" && !Array.isArray(v);
// a key with a segment __proto__, prototype or constructor (lib/keys.mjs) is never read (undefined) nor written (throws)
const get = (obj, key) => (unsafeKey(key) ? undefined : key.split(".").reduce((n, k) => (isObj(n) && Object.hasOwn(n, k) ? n[k] : undefined), obj));
const has = (obj, key) => {
  if (unsafeKey(key)) return false;
  let n = obj;
  for (const k of key.split(".")) { if (!isObj(n) || !Object.hasOwn(n, k)) return false; n = n[k]; }
  return true;
};
function setIn(obj, key, value) {
  assertSafeKey(key);
  const segs = key.split(".");
  let n = obj;
  for (const s of segs.slice(0, -1)) { if (!isObj(n[s])) n[s] = {}; n = n[s]; }
  n[segs[segs.length - 1]] = value;
}
/**
 * Where a dotted key's path goes through a value that is not an object (null, a string, a number, a list), so the key
 * cannot be written inside it: { at, value }, or null when the path is clear.
 */
export function blockedPath(obj, key) {
  assertSafeKey(key);
  const segs = key.split(".");
  let n = obj;
  for (let i = 0; i < segs.length - 1; i++) {
    if (!isObj(n) || !Object.hasOwn(n, segs[i])) return null;
    n = n[segs[i]];
    if (!isObj(n)) return { at: segs.slice(0, i + 1).join("."), value: n };
  }
  return null;
}
/** Equal as JSON values, the order of an object's keys aside. */
export function sameValue(a, b) {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => sameValue(x, b[i]));
  }
  if (isObj(a) && isObj(b)) {
    const ka = Object.keys(a), kb = Object.keys(b);
    return ka.length === kb.length && ka.every(k => k in b && sameValue(a[k], b[k]));
  }
  return false;
}
const show = v => JSON.stringify(v);
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const list = xs => xs.length ? xs.join(", ") : "none";
function isExec(p) {
  try { if (!statSync(p).isFile()) return false; accessSync(p, constants.X_OK); return true; } catch { return false; }
}
function isFile(p) { try { return statSync(p).isFile(); } catch { return false; } }

/** A local date, YYYY-MM-DD, and a local time stamp, YYYYMMDD-HHMMSS (onboarding's). */
export function stamps(d = new Date()) {
  const p = x => String(x).padStart(2, "0");
  const date = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  return { date, stamp: `${date.replace(/-/g, "")}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}` };
}

/** A config file as it is now: absent ({raw: null, obj: {}}), a JSON object with its text, or why it is not one. */
export function readConfigFile(file) {
  if (!existsSync(file)) return { raw: null, obj: {} };
  let raw;
  try { raw = readFileSync(file, "utf8"); } catch (e) { return { error: `it could not be read (${e?.message ?? e})` }; }
  try {
    const obj = JSON.parse(raw);
    if (!isObj(obj)) return { error: "it is not a JSON object" };
    return { raw, obj };
  } catch (e) {
    return { error: `it is not plain JSON (${e?.message ?? e})` };
  }
}

/** Every leaf of an object (a value that is not an object with keys), as a dotted path. */
export function leafKeys(obj, prefix = "") {
  if (!isObj(obj) || (prefix && Object.keys(obj).length === 0)) return prefix ? [prefix] : [];
  return Object.entries(obj).flatMap(([k, v]) => leafKeys(v, prefix ? `${prefix}.${k}` : k));
}

// ─── the questions, the paths ────────────────────────────────────────────────

export function readQuestions(pkgRoot) {
  const q = JSON.parse(readFileSync(join(pkgRoot, "lib", "init_questions.json"), "utf8"));
  const byId = Object.fromEntries([...q.questions, ...q.permissions].map(x => [x.id, x]));
  return { ...q, byId };
}
const fill = (text, vars) => text.replace(/\{([a-z_]+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));

/** <agent folder>/molagent/init.json, the record of where each value init wrote came from. */
export function initPath(agentDir) { return join(agentDir, "molagent", "init.json"); }
/** <agent folder>/molagent/site/, where the user puts job scripts that worked and site documents. */
export function siteDir(agentDir) { return join(agentDir, "molagent", "site"); }
export function backupDir(agentDir) { return join(agentDir, "molagent", "backups"); }

// ─── the two readers (standard-library Python) ───────────────────────────────

function runJson(python, args, { timeoutMs, env }) {
  return new Promise(res => {
    execFile(python, ["-B", "-I", ...args], { cwd: "/", env, timeout: timeoutMs, maxBuffer: 64 * 1024 * 1024, encoding: "utf8" },
      (err, out, errText) => {
        if (err && !String(out ?? "").trim()) {
          return res({ error: String(errText || err.message || err).trim().split("\n").pop() || "it failed" });
        }
        try { res({ json: JSON.parse(out) }); } catch (e) { res({ error: `its output is not JSON (${e.message})` }); }
      });
  });
}

/** lib/probe.py --json (or --replay DIR); modules: the names to ask the module system for. */
export function runProbe(pkgRoot, { replay = null, modules = [], env = process.env, python = "python3" } = {}) {
  const args = [join(pkgRoot, "lib", "probe.py"), "--json"];
  if (replay) args.push("--replay", resolve(replay));
  else if (modules.length) args.push("--modules", ...modules);
  return runJson(python, args, { timeoutMs: 120000, env });
}

/** lib/jobscripts.py --json over the site folder, and with home a home folder scan that skips the skip folders. */
export function runJobscripts(pkgRoot, { paths = [], home = null, folders = [], skips = [], env = process.env, python = "python3" } = {}) {
  const args = [join(pkgRoot, "lib", "jobscripts.py"), "--json", "--tools", join(pkgRoot, "tools")];
  if (home || folders.length) {
    if (home) args.push("--home", home);
    for (const f of folders) args.push("--folder", f);
    args.push("--depth", String(HOME_SCAN.depth));
    for (const s of skips) args.push("--skip", s);
  }
  args.push(...paths);
  return runJson(python, args, { timeoutMs: 90000, env });
}

// ─── step 1: the probe in plain words ────────────────────────────────────────

const SCHED_NAME = { slurm: "SLURM", pbs: "PBS", lsf: "LSF", sge: "Grid Engine", htcondor: "HTCondor", flux: "Flux", pjm: "Fujitsu PJM" };
const num = v => (typeof v === "number" && Number.isFinite(v) ? v : null);
const hoursText = v => (v === "unlimited" || v === "none" ? "no limit" : num(v) !== null ? `${v} h` : "not known");

/** The accounts of the SLURM associations, in order: [{name, partitions[]}]. */
export function accountsOf(probe) {
  const out = [];
  for (const a of probe?.scheduler?.slurm?.associations ?? []) {
    if (!a?.account) continue;
    let e = out.find(x => x.name === a.account);
    if (!e) { e = { name: a.account, partitions: [] }; out.push(e); }
    if (a.partition && !e.partitions.includes(a.partition)) e.partitions.push(a.partition);
  }
  return out;
}

export function describeProbe(probe, replay = null) {
  const L = [replay ? `molagent:init, step 1 of 4: a replay of the recorded machine in ${replay} (MOLAGENT_INIT_REPLAY), not this machine (lib/probe.py --replay).`
                    : "molagent:init, step 1 of 4: this machine (lib/probe.py)."];
  const host = probe.host?.full || probe.host?.short || "unknown";
  const os = probe.os?.name ? `${probe.os.name}${probe.os.version ? " " + probe.os.version : ""}` : (probe.os?.system ?? "");
  const cores = num(probe.cpu?.usable_cores) ?? num(probe.cpu?.logical_cores);
  const mem = num(probe.memory_mb?.value);
  L.push(`Machine: ${host}${os ? ", " + os : ""}${cores !== null ? `, ${plural(cores, "core")}` : ""}${mem !== null ? `, ${mem} MB of memory` : ""}.`);
  const role = probe.node_role?.value ?? "unknown";
  const roleWord = { login: "a login node", compute: "a compute node", standalone: "a machine of its own (no scheduler)", unknown: "not known" }[role] ?? role;
  L.push(`Role: ${roleWord}${probe.node_role?.evidence ? ` (${probe.node_role.evidence})` : ""}.`);
  if (probe.job?.kind) L.push(`This runs inside ${SCHED_NAME[probe.job.kind] ?? probe.job.kind} job ${probe.job.id ?? ""}`.trim() + ".");
  const s = probe.scheduler ?? {};
  if (!s.kind || s.kind === "none") {
    const signs = Array.isArray(s.outside_path) ? s.outside_path : [];
    L.push(signs.length ? `Scheduler: no scheduler command on PATH, but a scheduler is here: ${signs.map(x => `${x.sign} (${SCHED_NAME[x.scheduler] ?? x.scheduler})`).join(", ")}.`
                        : "Scheduler: none found here.");
  } else {
    const sub = s.submit?.path ? `; jobs are submitted with ${s.submit.path}${s.submit.wrapper ? " (a wrapper script)" : ""}` : "";
    L.push(`Scheduler: ${SCHED_NAME[s.kind] ?? s.kind}${s.version ? " " + s.version : ""}${s.cluster ? `, cluster ${s.cluster}` : ""}${sub}.`);
    if (s.kind !== "slurm") {
      L.push("molagent sends jobs through SLURM only, so the questions about accounts, partitions and time are not asked here.");
    }
  }
  if (s.slurm) {
    const acc = accountsOf(probe);
    L.push(acc.length
      ? `Accounts you may use (${acc.length}): ${acc.map(a => `${a.name} (${list(a.partitions)})`).join(", ")}` +
        `${s.slurm.default_account ? `; your default account: ${s.slurm.default_account}` : ""}.`
      : "Accounts you may use: none seen (sacctmgr showed none).");
    const parts = s.slurm.partitions ?? [];
    L.push(parts.length
      ? `Partitions (${parts.length}): ${parts.map(p => `${p.name}${p.default ? " (the scheduler's default)" : ""}: ` +
          `longest job ${hoursText(p.max_time_h)}, default time ${hoursText(p.default_time_h)}`).join("; ")}.`
      : "Partitions: none seen.");
  }
  const m = probe.modules ?? {};
  const found = Object.entries(m.found ?? {}).filter(([, v]) => Array.isArray(v) && v.length);
  if (!m.system || m.system === "none") L.push("Modules: no module system here.");
  else L.push(`Modules: ${m.system}${found.length ? `; found ${found.map(([k, v]) => `${k}: ${v.join(", ")}`).join("; ")}` : "; none found for the programs the skills need"}.`);
  const envs = probe.conda?.environments ?? [];
  const exes = probe.conda?.executables ?? [];
  L.push(exes.length || envs.length
    ? `Conda: ${list(exes.map(e => e.path))}; environments (${envs.length}): ${list(envs.map(e => e.name))}.`
    : "Conda: none found.");
  const cont = probe.containers?.found ?? [];
  L.push(cont.length ? `Containers: ${cont.map(c => `${c.name} ${c.path}${c.version ? " " + c.version : ""}`).join(", ")}.` : "Containers: none found.");
  const eff = probe.limits?.cgroup?.effective;
  const lim = [];
  const c = num(eff?.cpu_cores);
  if (c !== null) lim.push(c === 0.5 ? "half a core" : c === 1 ? "1 core" : `${c} cores`);
  if (num(eff?.memory_mb) !== null) lim.push(`${eff.memory_mb} MB of memory`);
  const from = eff?.cpu_from || eff?.memory_from;
  const soft = num(probe.limits?.rlimit_cpu_s?.soft);
  const parts = [];
  if (lim.length) parts.push(`${lim.join(" and ")} for all your processes together (cgroup ${from})`);
  if (soft !== null) parts.push(`${soft} s of CPU per process (ulimit -t)`);
  L.push(`Your limits here: ${parts.length ? parts.join("; ") : "none set"}.`);
  return L.join("\n");
}

// ─── the login-node budget (G5) from the measured limits ─────────────────────

/**
 * The three numbers of guard G5 from the probe's limits, each with the facts it came from. The rule scales what the
 * recorded SLURM login node (test/probe/fixtures/puma-login) gives (half a core and 2048 MB for all of a user's processes: 60 s, 300 MB, 2):
 *   login_node_cpu_seconds     120 CPU seconds per core of the user's share, at most half of ulimit -t, at least 10;
 *   login_node_reserve_mb      15 % of the user's memory share, rounded down to 50 MB, at least 50;
 *   login_node_max_busy_python 4 per core of the user's share, at least 1.
 * Nothing is written where the probe measured no limit, inside a job (those are the job's limits), or where there is
 * no scheduler (G5 is off there).
 */
export function loginBudget(probe) {
  const kind = probe?.scheduler?.kind;
  if (!kind || kind === "none") return { values: [], why: "there is no scheduler here, so the login-node budget (G5) is off" };
  if (probe.job?.kind) return { values: [], why: "this runs inside a job: these are the job's limits, not the login node's" };
  const eff = probe.limits?.cgroup?.effective ?? null;
  const cores = num(eff?.cpu_cores), mem = num(eff?.memory_mb), soft = num(probe.limits?.rlimit_cpu_s?.soft);
  const values = [];
  const cpuFact = cores !== null ? `limits.cgroup.effective.cpu_cores = ${cores} (${eff.cpu_from})` : null;
  if (cores !== null) {
    const cap = soft !== null ? Math.floor(soft / 2) : null;
    let v = Math.round(120 * cores);
    if (cap !== null) v = Math.min(v, cap);
    v = Math.max(10, v);
    values.push({ key: "cluster.login_node_cpu_seconds", value: v,
                  facts: [cpuFact, ...(soft !== null ? [`limits.rlimit_cpu_s.soft = ${soft}`] : [])],
                  rule: "120 CPU seconds per core of your share, at most half of ulimit -t, at least 10" });
    values.push({ key: "cluster.login_node_max_busy_python", value: Math.max(1, Math.round(4 * cores)),
                  facts: [cpuFact], rule: "4 busy python processes per core of your share, at least 1" });
  }
  if (mem !== null) {
    values.push({ key: "cluster.login_node_reserve_mb", value: Math.max(50, Math.floor((0.15 * mem) / 50) * 50),
                  facts: [`limits.cgroup.effective.memory_mb = ${mem} (${eff.memory_from})`],
                  rule: "15 % of your memory share, rounded down to 50 MB" });
  }
  const why = values.length === 3 ? null
    : cores === null && mem === null ? "the probe measured no CPU or memory limit for your processes here"
    : cores === null ? "the probe measured no CPU limit for your processes here" : "the probe measured no memory limit for your processes here";
  return { values, why };
}

// ─── step 2: the job scripts in plain words ──────────────────────────────────

const cut = (s, n = 70) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

function scriptLine(s) {
  const v = s.values ?? {};
  const bits = [];
  const at = (k, label, text) => { if (v[k]) bits.push(`${label} ${text ?? v[k].value} (line ${v[k].line})`); };
  at("account", "account");
  at("partition", s.scheduler === "pbs" ? "queue" : "partition");
  at("qos", "qos");
  if (v.time) bits.push(`time ${v.time.hours !== null && v.time.hours !== undefined ? `${v.time.hours} h` : v.time.value} (line ${v.time.line})`);
  if (s.cores) bits.push(`cores ${s.cores.value} (line ${s.cores.lines.join(", ")})`);
  for (const k of ["memory", "memory_per_cpu", "memory_per_node"]) {
    if (v[k]) bits.push(`${k === "memory" ? "memory" : k.replace(/_/g, " ")} ${v[k].value} (line ${v[k].line})`);
  }
  for (const k of ["gpus", "gpus_per_node"]) if (v[k]) bits.push(`${k === "gpus" ? "GPUs" : "GPUs per node"} ${v[k].count ?? v[k].value} (line ${v[k].line})`);
  const mods = (s.modules ?? []).map(m => `${m.action}${m.names.length ? " " + m.names.join(" ") : ""} (line ${m.line})`);
  const progs = (s.programs ?? []).map(p => `${p.tool ?? "an unknown program"}: ${p.command}${p.launcher ? ` through ${p.launcher}` : ""} (line ${p.line})`);
  const head = `${s.kind === "shell" ? "a shell script" : SCHED_NAME[s.scheduler] ?? s.scheduler}${bits.length ? "; " + bits.join(", ") : ""}`;
  const out = [`- ${s.file}: ${head}.`];
  if (mods.length) out.push(`  modules: ${mods.join(", ")}.`);
  if (progs.length) out.push(`  starts: ${progs.join(", ")}.`);
  const un = (s.unread ?? []).length + (s.unread_more ?? 0);
  if (un) out.push(`  ${plural(un, "line")} not understood (kept in init.json): ${(s.unread ?? []).slice(0, 4).map(u => `line ${u.line}, ${u.why}`).join("; ")}${un > 4 ? "; …" : ""}.`);
  return out;
}

export function describeEvidence(ev, { site, home, homeAsked, folders = [], links = [] }) {
  const L = ["molagent:init, step 2 of 4: your job scripts (lib/jobscripts.py)."];
  const under = (f, d) => f === d || f.startsWith(d + "/");
  const inSite = ev.scripts.filter(s => under(s.file, site));
  const inHome = ev.scripts.filter(s => !under(s.file, site) && !folders.some(d => under(s.file, d)));
  const docs = ev.documents.filter(d => d.file !== join(site, "README.md"));
  const inp = ev.lammps_inputs ?? [];
  const count = (xs, d) => xs.filter(x => under(x.file, d)).length;
  const what = d => {
    const sc = ev.scripts.filter(s => under(s.file, d));
    const sh = sc.filter(s => s.kind === "shell").length;
    const dn = count(docs, d), ln = count(inp, d);
    return `${plural(sc.length - sh, "job script")}, ${plural(sh, "shell script")}, ${plural(dn, "document")}` +
           `${dn ? " (the model reads them: open items)" : ""}${ln ? `, ${plural(ln, "LAMMPS input")}` : ""}`;
  };
  L.push(`In ${site}: ${what(site)}.`);
  for (const f of folders) {
    const sc = (ev.folders ?? []).find(x => x.root === f);
    L.push(`In ${f} (your folder): ${what(f)}${sc ? ` (looked at ${sc.files_seen} files in ${sc.folders_seen} folders, up to ${sc.depth} deep${sc.stopped ? `; stopped early (${sc.stopped})` : ""})` : ""}.`);
  }
  if (links.length) L.push(`Links to your site's documentation: ${links.join(", ")} (the model reads them: open items).`);
  if (!homeAsked) L.push("Your home folder was not searched (your answer).");
  else if (ev.scan) {
    const sc = ev.scan;
    L.push(`In your home folder ${home}: ${plural(inHome.length, "job script")} (looked at ${sc.files_seen} files in ${sc.folders_seen} folders, ` +
           `up to ${sc.depth} deep${sc.stopped ? `; stopped early: ${sc.stopped === "time" ? `${sc.budget_s} s were used up` : `${sc.max_files} files were looked at`}` : ""}).`);
  }
  const shown = ev.scripts.slice(0, 20);
  for (const s of shown) L.push(...scriptLine(s));
  if (ev.scripts.length > shown.length) L.push(`… and ${ev.scripts.length - shown.length} more job scripts.`);
  if (docs.length) L.push(`Documents: ${docs.map(d => d.file).join(", ")}.`);
  for (const x of inp) L.push(`- ${x.file}: a LAMMPS input; styles ${x.styles.length ? x.styles.map(st => `${st.command} ${st.name} (line ${st.line})`).join(", ") : "none named"}.`);
  for (const e of ev.errors ?? []) L.push(`Not read: ${e}.`);
  if (!ev.scripts.length) L.push("No job script was found, so nothing below comes from one.");
  return L.join("\n");
}

/** The values of the SLURM job scripts, each distinct value with its count and lines, the most used first. */
export function scriptValues(ev) {
  const out = { account: [], partition: [], qos: [], time: [] };
  const add = (k, value, src) => {
    let e = out[k].find(x => sameValue(x.value, value));
    if (!e) { e = { value, sources: [] }; out[k].push(e); }
    e.sources.push(src);
  };
  for (const s of ev?.scripts ?? []) {
    if (s.scheduler !== "slurm") continue;
    for (const k of ["account", "partition", "qos"]) {
      const v = s.values?.[k];
      if (v?.value) add(k, v.value, { file: s.file, line: v.line, text: v.text });
    }
    const t = s.values?.time;
    if (t && typeof t.hours === "number" && t.hours > 0) add("time", t.hours, { file: s.file, line: t.line, text: t.text });
  }
  for (const k of Object.keys(out)) out[k].sort((a, b) => b.sources.length - a.sources.length);
  return out;
}

// ─── step 3: the programs ────────────────────────────────────────────────────

/**
 * The programs the loaded skills need, directly or through a program's route, and the programs one mode of a loaded
 * skill needs (metadata optional): [{ tool, skills[], optional[] }], by id. optional: the skills that name it only as
 * optional (all of skills when no loaded skill requires it).
 */
export function neededPrograms(loaded, tools) {
  const byId = new Map(tools.map(t => [t.id, t]));
  const need = new Map(), opt = new Map();
  const add = (id, skill, optional) => {
    if (!need.has(id)) { need.set(id, new Set()); opt.set(id, new Set()); }
    if (optional) { if (!need.get(id).has(skill)) opt.get(id).add(skill); }
    else opt.get(id).delete(skill);
    need.get(id).add(skill);
  };
  for (const s of loaded) {
    for (const id of s.requires ?? []) {
      add(id, s.name, false);
      for (const v of byId.has(id) ? routeOf(byId.get(id)).via : []) add(v, s.name, false);
    }
    for (const id of s.optional ?? []) {
      add(id, s.name, true);
      for (const v of byId.has(id) ? routeOf(byId.get(id)).via : []) add(v, s.name, true);
    }
  }
  const out = [], unknown = [];
  for (const [id, skills] of [...need.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1))) {
    const tool = byId.get(id);
    if (tool) out.push({ tool, skills: [...skills].sort(), optional: [...opt.get(id)].sort() });
    else unknown.push(id);
  }
  return { programs: out, unknown };
}

/** The skills of a needed program, each named only as optional marked so. */
export function forSkills(n) {
  return n.skills.map(s => ((n.optional ?? []).includes(s) ? `${s} (optional: only some of its modes)` : s)).join(", ");
}

/** The config keys of a program: { exe, module } or { need: [{key, kind}] }; null fields when it has none. */
export function keysOf(tool) {
  const r = routeOf(tool);
  if (r.need.length) return { exe: null, module: null, need: r.need.map(([key, kind]) => ({ key, kind })) };
  // a Python package found through the conda environment its config line names (tools/rdkit.md): every key
  if (tool.kind === "python-package") {
    return { exe: null, module: null, need: tool.config.length ? tool.config.map(key => ({ key, kind: key.endsWith("_profile") ? "file" : "name" })) : null };
  }
  const exe = r.exe[0] ?? r.files[0] ?? null;
  return { exe, module: r.module, need: null };
}
const keyList = k => (k.need ? k.need.map(n => n.key) : [k.exe, k.module].filter(Boolean));
/** A program's guide, as the package names it: tools/<id>.md. */
const guide = tool => `tools/${tool.file.split("/").pop()}`;
const REPLAY_NOTE = "This is a replay of a recorded machine (MOLAGENT_INIT_REPLAY): PATH is empty here and only " +
  "configured paths are looked at, so a program the recorded machine had can show as missing or broken.";

/** The "Usual folders:" paths of a tools/<id>.md Find section, ~ expanded. */
function usualFolders(tool, home) {
  const ln = tool.sections.find.split("\n").find(l => /Usual folders:/.test(l)) ?? "";
  return [...ln.matchAll(/`([^`]+)`/g)].map(m => m[1].replace(/^~(?=\/)/, home)).filter(p => p.startsWith("/"));
}

/**
 * The places a program may be, each as the keys it would set and where it was seen: { offered: [{ set: {key: value},
 * label, source: {kind: "probe", facts[]} | {kind: "evidence", file, line, text}, doubt? }], skipped: [text] }.
 * live: also the usual folders and the conda environments' bin/ on this machine (not in a replay). modulesForJobs: the
 * jobs may load modules (this machine has a module system, or the jobs run on other nodes).
 */
export function programCandidates(tool, { state, probe, ev, live, home, modulesForJobs = true }) {
  const k = keysOf(tool);
  const out = [], skipped = [];
  const push = (set, label, source) => {
    if (!Object.keys(set).length) return null;
    const same = out.find(c => sameValue(c.set, set));
    if (same) { same.also = (same.also ?? []).concat([source]); return same; }
    out.push({ set, label, source });
    return out[out.length - 1];
  };
  // the state's own finding on this machine (PATH, the conda environment of the config)
  if (state?.state === "found" && state.path && k.exe && state.source && !state.source.includes(".")) {
    push({ [k.exe]: state.path }, `${state.path}, on this machine (${state.source})`,
         { kind: "probe", facts: [`${tool.id} found at ${state.path} (${state.source}; lib/status.mjs)`] });
  }
  // the modules the probe saw
  if (k.module) {
    for (const prefix of tool.modules) {
      for (const m of probe?.modules?.found?.[prefix] ?? []) {
        push({ [k.module]: m }, `the module ${m}, seen by the probe`, { kind: "probe", facts: [`modules.found.${prefix} includes ${m} (module avail)`] });
      }
    }
  }
  // the container runtimes the probe saw
  if (tool.kind === "container-runtime" && k.exe) {
    for (const c of probe?.containers?.found ?? []) {
      if (tool.commands.includes(c.name) && c.path) {
        push({ [k.exe]: c.path }, `${c.path}${c.version ? ` (version ${c.version})` : ""}, seen by the probe`,
             { kind: "probe", facts: [`containers.found: ${c.name} ${c.path}`] });
      }
    }
  }
  // the conda environments the probe saw
  for (const e of probe?.conda?.environments ?? []) {
    if (!e?.path) continue;
    if (k.need) {
      const ce = k.need.find(n => n.key === "ligpargen.conda_env"), cp = k.need.find(n => n.key === "ligpargen.conda_profile");
      const root = /^(.*)\/envs\/[^/]+$/.exec(e.path)?.[1] ?? null;
      if (tool.kind === "python-package" && ce && cp && root && (e.name === "ligpargen" || e.name === tool.id)) {
        const prof = `${root}/etc/profile.d/conda.sh`;
        if (!live || isFile(prof)) {
          push({ [ce.key]: e.name, [cp.key]: prof }, `the conda environment ${e.name} of ${root}${live ? "" : ", not checked"}`,
               { kind: "probe", facts: [`conda.environments: ${e.name} ${e.path}`] });
        }
      }
      const py = k.need.find(n => n.key.endsWith(".conda_python"));
      if (py && e.name === tool.id) {
        const p = `${e.path}/bin/python`;
        if (!live || isFile(p)) {
          push({ [py.key]: p }, `the Python of the conda environment ${e.name} (${p})${live ? "" : ", not checked"}`,
               { kind: "probe", facts: [`conda.environments: ${e.name} ${e.path}`] });
        }
      }
    } else if (live && k.exe) {
      for (const c of tool.commands) {
        const p = `${e.path}/bin/${c}`;
        if (isExec(p)) push({ [k.exe]: p }, `${p}, in the conda environment ${e.name}`, { kind: "probe", facts: [`conda.environments: ${e.name} ${e.path}`, `${p} exists`] });
      }
    }
  }
  // the usual folders of its tools/<id>.md (this machine only)
  if (live && k.exe) {
    for (const p of usualFolders(tool, home)) {
      if (isExec(p)) push({ [k.exe]: p }, `${p}, a usual folder (${tool.file.split("/").slice(-2).join("/")})`, { kind: "probe", facts: [`${p} exists (usual folder)`] });
    }
  }
  // the programs the job scripts start, with the module they load first. One started after a module load is left
  // out where the jobs run on this machine and the probe saw no module system here (the script is from another
  // machine); on this machine (live), a path that is not there is offered, never written without a question.
  const noModules = !modulesForJobs;
  for (const s of ev?.scripts ?? []) {
    for (const p of s.programs ?? []) {
      if (p.tool !== tool.id) continue;
      const set = {};
      if (k.exe) set[k.exe] = p.path ?? p.command;
      const loads = [...(p.modules_loaded ?? [])].reverse().find(m => tool.modules.some(pre => m === pre || m.startsWith(pre + "/")));
      const mod = k.module ? loads : null;
      if (mod) set[k.module] = mod;
      const where = `${s.file} line ${p.line}`;
      if (loads && noModules) {
        skipped.push(`${p.path ?? p.command} after module load ${loads}, from ${where}: the jobs run on this machine, and it has no module system`);
        continue;
      }
      const missing = live && k.exe && set[k.exe]?.startsWith("/") && !isExec(set[k.exe]);
      const ml = mod ? (s.modules ?? []).filter(m => m.names.includes(mod)).pop() : null;
      const c = push(set, `${p.path ?? p.command}${mod ? ` after module load ${mod}` : ""}, from ${where}${missing ? ", not found on this machine" : ""}`,
                     { kind: "evidence", file: s.file, line: p.line, text: p.text, ...(ml ? { module_line: ml.line } : {}) });
      if (c && missing) c.doubt = true;
    }
  }
  return { offered: out, skipped };
}

/**
 * Keys other skills read for their own purpose (forcefield-opls's rdkit_env.sh, structure-convert's convert.py read
 * LigParGen's conda keys): a program found through them never has them written without a question.
 */
export const SHARED_KEYS = ["ligpargen.conda_env", "ligpargen.conda_profile"];

/** Does a candidate give the program a whole route (for a program of several keys: every key)? */
function complete(tool, set) {
  const k = keysOf(tool);
  if (k.need) return k.need.every(n => typeof set[n.key] === "string" && set[n.key]);
  return Boolean((k.exe && set[k.exe]) || (k.module && set[k.module]));
}

// ─── the text-keeping writer ─────────────────────────────────────────────────

function scanner(text) {
  const n = text.length;
  const ws = i => { while (i < n && /\s/.test(text[i])) i++; return i; };
  const str = i => { i++; while (i < n && text[i] !== '"') { if (text[i] === "\\") i++; i++; } return i + 1; };
  const value = i => {
    const c = text[i];
    if (c === '"') return str(i);
    if (c === "{" || c === "[") {
      let depth = 0;
      while (i < n) {
        const d = text[i];
        if (d === '"') { i = str(i); continue; }
        if (d === "{" || d === "[") depth++;
        else if (d === "}" || d === "]") { depth--; if (depth === 0) return i + 1; }
        i++;
      }
      return i;
    }
    while (i < n && !/[,}\]\s]/.test(text[i])) i++;
    return i;
  };
  /** The members of the object that starts at i: [{key, keyStart, valueStart, valueEnd}], and its end; null if none. */
  const object = i => {
    if (text[i] !== "{") return null;
    i = ws(i + 1);
    const members = [];
    if (text[i] === "}") return { members, end: i + 1 };
    while (i < n) {
      i = ws(i);
      if (text[i] !== '"') return null;
      const keyStart = i;
      const keyEnd = str(i);
      const key = JSON.parse(text.slice(keyStart, keyEnd));
      i = ws(keyEnd);
      if (text[i] !== ":") return null;
      const valueStart = ws(i + 1);
      const valueEnd = value(valueStart);
      members.push({ key, keyStart, valueStart, valueEnd });
      i = ws(valueEnd);
      if (text[i] === ",") { i++; continue; }
      if (text[i] === "}") return { members, end: i + 1 };
      return null;
    }
    return null;
  };
  return { ws, object };
}

/** The whitespace at the start of the line that holds position pos. */
function lineIndent(text, pos) {
  const start = text.lastIndexOf("\n", pos - 1) + 1;
  return /^[ \t]*/.exec(text.slice(start))[0];
}

/**
 * raw with each dotted key of values set: a value that is there is replaced in place, a key that is not goes after
 * the last member of its object, in the file's own indentation and line ending. Every other byte stays. When the
 * result would not parse to the expected object, the whole file is written as JSON.stringify with 2 spaces. A key
 * whose path goes through a value that is not an object is not written: it throws, naming the key and the value.
 */
export function setKeyPaths(raw, values) {
  for (const k of Object.keys(values)) assertSafeKey(k);
  const before = JSON.parse(raw);
  for (const k of Object.keys(values)) {
    const b = blockedPath(before, k);
    if (b) throw new Error(`${b.at} is ${JSON.stringify(b.value)}, not an object, so ${k} cannot be written inside it`);
  }
  const eol = raw.includes("\r\n") ? "\r\n" : "\n";
  const want = JSON.parse(JSON.stringify(before));
  for (const [k, v] of Object.entries(values)) setIn(want, k, v);
  const whole = JSON.stringify(want, null, 2).split("\n").join(eol) + eol;
  const sc = scanner(raw);
  const top = sc.ws(0);
  const obj = sc.object(top);
  if (!obj || !obj.members.length) return whole;
  const items = Object.entries(values).map(([k, v]) => ({ path: k.split("."), value: v }));
  let out;
  try {
    const inner = editObject(raw, sc, top, items, null, eol);
    if (inner === null) return whole;
    out = raw.slice(0, top) + inner + raw.slice(obj.end);
  } catch { return whole; }
  try { if (JSON.stringify(JSON.parse(out)) === JSON.stringify(want)) return out; } catch { /* fall through */ }
  return whole;
}

/**
 * raw without each dotted key of keys (every member of that name, at that path): a member's text goes with the comma
 * that joins it to its neighbour, every other byte stays. A key that is not there is skipped. When the result would
 * not parse to the expected object, the whole file is written as JSON.stringify with 2 spaces.
 */
export function removeKeyPaths(raw, keys) {
  const want = JSON.parse(raw);
  const drop = (o, segs) => {
    if (!isObj(o) || !(segs[0] in o)) return;
    if (segs.length === 1) delete o[segs[0]]; else drop(o[segs[0]], segs.slice(1));
  };
  for (const k of keys) drop(want, k.split("."));
  const eol = raw.includes("\r\n") ? "\r\n" : "\n";
  const whole = JSON.stringify(want, null, 2).split("\n").join(eol) + eol;
  let out = raw;
  try {
    for (const k of keys) {
      const sc = scanner(out);
      let at = sc.ws(0), obj = sc.object(at);
      const segs = k.split(".");
      for (const seg of segs.slice(0, -1)) {
        const m = obj?.members.filter(x => x.key === seg).pop();
        if (!m || out[m.valueStart] !== "{") { obj = null; break; }
        at = m.valueStart; obj = sc.object(at);
      }
      if (!obj) continue;
      const last = segs[segs.length - 1];
      // remove from the last member backwards, so the earlier positions stay right
      for (let i = obj.members.length - 1; i >= 0; i--) {
        const ms = obj.members;
        if (ms[i].key !== last) continue;
        if (ms.length === 1) out = out.slice(0, at + 1) + out.slice(obj.end - 1);
        else if (i > 0) out = out.slice(0, ms[i - 1].valueEnd) + out.slice(ms[i].valueEnd);
        else out = out.slice(0, ms[0].keyStart) + out.slice(ms[1].keyStart);
        obj = scanner(out).object(at);
        if (!obj) break;
      }
    }
    if (JSON.stringify(JSON.parse(out)) === JSON.stringify(want)) return out;
  } catch { /* fall through */ }
  return whole;
}

/**
 * raw with each move { old, new } applied: the old key's value under the new key (setKeyPaths), the old key removed
 * (removeKeyPaths); every other byte stays. A move whose old key is not there is skipped.
 */
export function moveKeyPaths(raw, moves) {
  const obj = JSON.parse(raw);
  const there = moves.filter(m => has(obj, m.old));
  if (!there.length) return raw;
  const values = Object.fromEntries(there.map(m => [m.new, get(obj, m.old)]));
  return setKeyPaths(removeKeyPaths(raw, there.map(m => m.old)), values);
}

function nest(items) {
  const o = {};
  for (const it of items) setIn(o, it.path.join("."), it.value);
  return o;
}

/** The new text of the object that starts at start, with the items set; unit: the indentation step (null: not known
 *  yet); eol: the file's line ending. */
function editObject(text, sc, start, items, unitIn, eol) {
  const obj = sc.object(start);
  if (!obj) return null;
  const objText = text.slice(start, obj.end);
  const base = lineIndent(text, start);
  // the members' indentation: the whitespace before the first member on its own line; null when it shares a line
  let ind = null;
  if (obj.members.length) {
    const p = obj.members[0].keyStart;
    const head = text.slice(text.lastIndexOf("\n", p - 1) + 1, p);
    if (head.trim() === "" && text.lastIndexOf("\n", p - 1) >= start) ind = head;
  }
  const unit = ind !== null && ind.startsWith(base) && ind.length > base.length ? ind.slice(base.length) : (unitIn ?? "  ");
  const render = (v, at) => (at === null ? JSON.stringify(v) : JSON.stringify(v, null, unit).split("\n").join(eol + at));
  if (!obj.members.length) {
    // an empty object: written whole, as the file's other objects are (one line when it shares a line)
    const multi = text.slice(start, obj.end).includes("\n") || unitIn !== null;
    return render(nest(items), multi ? base : null);
  }
  const groups = new Map();
  for (const it of items) {
    const k = it.path[0];
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push({ path: it.path.slice(1), value: it.value });
  }
  const edits = [];
  const added = [];
  for (const [k, sub] of groups) {
    const ms = obj.members.filter(m => m.key === k);
    const m = ms[ms.length - 1];
    const direct = sub.filter(s => s.path.length === 0);
    const deep = sub.filter(s => s.path.length > 0);
    let newValueText = null;
    if (!m) {
      if (direct.length && deep.length) return null;
      added.push(`${JSON.stringify(k)}: ${render(direct.length ? direct[direct.length - 1].value : nest(deep), ind)}`);
      continue;
    }
    if (direct.length && !deep.length) {
      newValueText = render(direct[direct.length - 1].value, ind);
    } else if (deep.length && !direct.length) {
      if (text[m.valueStart] === "{") {
        const inner = editObject(text, sc, m.valueStart, deep, unit, eol);
        if (inner === null) return null;
        newValueText = inner;
      } else {
        newValueText = render(nest(deep), ind);
      }
    } else {
      return null;
    }
    for (const x of ms.slice(0, -1)) edits.push({ at: x.valueStart, end: x.valueEnd, text: newValueText });
    edits.push({ at: m.valueStart, end: m.valueEnd, text: newValueText });
  }
  if (added.length) {
    const last = obj.members[obj.members.length - 1];
    const sep = ind !== null ? `,${eol}${ind}` : ", ";
    edits.push({ at: last.valueEnd, end: last.valueEnd, text: added.map(a => sep + a).join("") });
  }
  let out = objText;
  for (const e of edits.sort((a, b) => b.at - a.at)) out = out.slice(0, e.at - start) + e.text + out.slice(e.end - start);
  return out;
}

/** The facts of this machine: a project file never takes them (/molagent:init on the user's file measures them). */
export const MACHINE_FACTS = ["cluster.scheduler", "runner.mode", "cluster.name", "cluster.accounts", "cluster.login_node_cpu_seconds",
                              "cluster.login_node_max_busy_python", "cluster.login_node_reserve_mb"];

// ─── the record: init.json ───────────────────────────────────────────────────

export function readRecord(agentDir) {
  try {
    const j = JSON.parse(readFileSync(initPath(agentDir), "utf8"));
    if (j && j.init === INIT_VERSION && isObj(j.files)) return j;
  } catch { /* none, or not ours */ }
  return { init: INIT_VERSION, files: {} };
}

/**
 * The dated backup of a config file, before it is rewritten: <agent folder>/molagent/backups/<name>.<stamp>.json
 * (-2, -3, ... when that exists), checked to hold raw byte for byte. Returns its path.
 */
export function backupFile(agentDir, file, raw, name, stamp) {
  const dir = backupDir(agentDir);
  mkdirSync(dir, { recursive: true });
  let backup = join(dir, `${name}.${stamp}.json`);
  for (let n = 2; existsSync(backup); n++) backup = join(dir, `${name}.${stamp}-${n}.json`);
  copyFileSync(file, backup);
  if (readFileSync(backup, "utf8") !== raw) throw new Error(`the backup ${backup} differs from the file`);
  return backup;
}

/** Write text to a temporary file next to file and rename it into place. */
export function writeAtomic(file, text) {
  mkdirSync(dirname(file), { recursive: true });
  const tmp = join(dirname(file), `.${file.split("/").pop()}.tmp-${process.pid}-${randomBytes(4).toString("hex")}`);
  writeFileSync(tmp, text);
  try { renameSync(tmp, file); } catch (e) { rmSync(tmp, { force: true }); throw e; }
}

/**
 * Check g: the keys of a written file that have no source. A key passes when init.json records it for this file with
 * the same value, or the file before held it with the same value. [] when every key has a source.
 */
export function unsourcedKeys(written, before, record, file) {
  const rec = record?.files?.[file]?.keys ?? {};
  const out = [];
  for (const k of leafKeys(written)) {
    const v = get(written, k);
    if (rec[k] && sameValue(rec[k].value, v)) continue;
    if (before && has(before, k) && sameValue(get(before, k), v)) continue;
    // a list or object written whole by init is recorded at its own key
    const parent = Object.keys(rec).find(r => k.startsWith(r + ".") && sameValue(rec[r].value, get(written, r)));
    if (parent) continue;
    out.push(k);
  }
  return out;
}

// ─── how a source reads in the list of changes ───────────────────────────────

/** A change init made without a question: its source the probe, a replay of a recorded machine or a job script. */
export const isFoundChange = c => ["probe", "replay", "evidence"].includes(c?.source?.kind);

/**
 * The part "Found and used unless you change them" of step 4 and of the last message: each change init made without a
 * question (isFoundChange), one line each with its plain name (lib/init_questions.json summary.names), value (a changed
 * one with the value before), key and source; then each value of the user's file kept without a question (kept:
 * [{key, value}]), "kept from your file"; then each line of notWritten (a value that applies but is not written). [] when
 * there is none.
 */
export function foundLines(changes, words, short = f => f, kept = [], notWritten = []) {
  const found = changes.filter(isFoundChange);
  if (!found.length && !kept.length && !notWritten.length) return [];
  const name = k => (words.names[k] ? `${words.names[k]}: ` : "");
  const src = s => (s.kind === "evidence" ? `the job script ${short(s.file)}:${s.line}${s.text ? ` (${cut(s.text.trim())})` : ""}`
    : `the probe: ${s.facts.join("; ")}${s.rule ? `; rule: ${s.rule}` : ""}`);
  return [fill(words.found, { count: found.length + kept.length + notWritten.length }),
          ...found.map(c => `  - ${name(c.key)}${c.how === "changed" ? `${show(c.old)} becomes ` : ""}${show(c.value)} (${c.key}), from ${src(c.source)}${c.note ?? ""}`),
          ...kept.map(k => `  - ${name(k.key)}${show(k.value)} (${k.key}), ${words.kept}`),
          ...notWritten.map(l => `  - ${l}`)];
}

export function sourceText(src) {
  if (!src) return "";
  if (src.kind === "probe") return `probe: ${src.facts.join("; ")}${src.rule ? `; rule: ${src.rule}` : ""}`;
  if (src.kind === "replay") return `replay of ${src.folder}: ${src.facts.join("; ")}${src.rule ? `; rule: ${src.rule}` : ""}`;
  if (src.kind === "evidence") return `${src.file} line ${src.line}${src.text ? `: ${cut(src.text.trim())}` : ""}`;
  if (src.kind === "model") return `the model's question ${JSON.stringify(src.question)}, with the answer it reports ${JSON.stringify(src.answer)} (given by the model), confirmed in molagent's dialog`;
  if (src.kind === "answer") {
    const q = src.question.startsWith("program:") ? `the question about ${src.question.slice(8)}` : `"${src.question}"`;
    return `your answer to ${q}${src.from ? ` (${src.from})` : ""}`;
  }
  return "";
}

// ─── the check of the programs, in plain words ──────────────────────────────

const stateText = t => (t ? `${t.state}${t.path ? ` (${t.path})` : t.module ? ` (module ${t.module})` : ""}${t.version ? `, version ${t.version}` : ""}` : "not known");

/** The programs side by side: this machine's view before the check, and the check's. */
export function describeCheck(res, needed, loginView, stateOf, matched) {
  const at = res.where === "job" ? `on a compute node: check job ${res.job?.id ?? "?"} on ${res.host}` : `here, on ${res.host}`;
  const L = [`molagent:init, the programs ${at}, ${res.ended} (lib/check_job.py; ${res.checks.length} checks${res.stopped ? `; ${res.stopped}` : ""}).`];
  if (res.probe?.modules?.system) {
    const found = Object.entries(res.probe.modules.found ?? {}).filter(([, v]) => Array.isArray(v) && v.length);
    L.push(`Modules there: ${res.probe.modules.system}${found.length ? `; ${found.map(([k, v]) => `${k}: ${v.join(", ")}`).join("; ")}` : ""}.`);
  }
  for (const n of needed) {
    const id = n.tool.id;
    const before = loginView.get(id), after = stateOf.get(id);
    const m = matched[id];
    const others = res.checks.filter(c => c.tool === id && c !== m);
    const bits = [];
    const named = m ? (Object.keys(m.set ?? {}).length ? `the place the config names (${Object.entries(m.set).map(([k, v]) => `${k} = ${v}`).join(", ")})` : "the program on PATH") : "";
    if (m) bits.push(m.ok ? `${named} works${m.version ? ` (version ${m.version})` : ""}` : `${named} fails: ${m.why}`);
    else if (!others.length) bits.push("not checked");
    const ok = others.filter(c => c.ok), bad = others.filter(c => !c.ok);
    if (ok.length) bits.push(`works: ${ok.map(c => `${c.label}${c.version ? ` (version ${c.version})` : ""}`).join("; ")}`);
    if (bad.length && bad.length <= 3) bits.push(`fails: ${bad.map(c => `${c.label} (${c.why})`).join("; ")}`);
    else if (bad.length) bits.push(`${bad.length} other places fail`);
    L.push(`- ${n.tool.name} (${id}): here ${stateText(before)}; now ${stateText(after)}. ${bits.join("; ")}.`);
  }
  return L.join("\n");
}

// ─── the flow ────────────────────────────────────────────────────────────────

class Stop extends Error {}

/**
 * Run /molagent:init. o: pkgRoot, agentDir, cwd, target ("user" or "project"), userFile, loadConfig (async, the
 * extension's: {config, userConfig}), ui {select, confirm, input}, say(text, level), env, reload (async or null),
 * python, now (a Date), probe (the tests: the output of lib/probe.py --json to use instead of running it, as if
 * measured here). Returns { status, file, backup, proposals, changes, asked } for the tests: status "written",
 * "unchanged", "stopped" (Escape or a refusal) or "refused" (a file init cannot rewrite: it does not parse, or a new
 * key would go inside a value that is not an object).
 */
export async function runInit(o) {
  const { pkgRoot, agentDir, cwd, target = "user", userFile, loadConfig, ui, say } = o;
  const env = o.env ?? process.env;
  const python = o.python ?? "python3";
  const nowDate = o.now ?? new Date();
  const { date, stamp } = stamps(nowDate);
  const Q = readQuestions(pkgRoot);
  const lab = Q.labels;
  const file = target === "project" ? join(resolve(cwd), ".pi", "molagent.json") : userFile;
  const result = { status: null, file, backup: null, proposals: [], changes: [], asked: [] };
  const replay = o.probe ? null : env.MOLAGENT_INIT_REPLAY || null;
  const replayDir = replay ? resolve(replay) : null;
  const home = env.HOME || homedir();
  // a value measured in a replay is recorded as the replay's, with its folder
  const mark = src => (replayDir && src?.kind === "probe"
    ? { kind: "replay", folder: replayDir, facts: src.facts, ...(src.rule ? { rule: src.rule } : {}) } : src);

  const refuse = (f, why) => {
    say(`molagent:init wrote nothing: ${f} is not rewritten, because ${why}. Fix the file, then run /molagent:init again.`, "error");
    return { ...result, status: "refused" };
  };
  const cur = readConfigFile(file);
  if (cur.error) return refuse(file, cur.error);
  const user = target === "project" ? readConfigFile(userFile) : cur;
  if (user.error) return refuse(userFile, user.error);

  // the dialogs, each kept for the tests; Escape (undefined) stops init and nothing is written
  const select = async (id, title, options) => {
    result.asked.push({ id, method: "select", title, options });
    const a = await ui.select(title, options, { id });
    if (a === undefined || a === null) throw new Stop();
    return a;
  };
  const input = async (id, title, placeholder) => {
    result.asked.push({ id, method: "input", title, placeholder });
    const a = await ui.input(title, placeholder, { id });
    if (a === undefined || a === null) throw new Stop();
    return String(a).trim();
  };

  try {
    // ── 1. the machine
    const tools = listTools(pkgRoot, agentDir);
    let skills = [];
    try { skills = scanSkills(pkgRoot, agentDir).skills; } catch { /* the session start says why */ }
    const work = Array.isArray(user.obj?.profile?.work) ? user.obj.profile.work : null;
    const loadedNames = loadedByWork(pkgRoot, skills, work);
    const loaded = loadedNames ? skills.filter(s => loadedNames.includes(s.name)) : skills;
    const { programs: needed, unknown } = neededPrograms(loaded, tools);
    const withKeys = needed.filter(n => keyList(keysOf(n.tool)).length);
    const modules = [...new Set(withKeys.flatMap(n => n.tool.modules))];
    const pr = o.probe ? { json: o.probe } : await runProbe(pkgRoot, { replay, modules, env, python });
    if (pr.error) {
      say(`molagent:init stopped: the probe (lib/probe.py) failed: ${pr.error}. Nothing was written.`, "error");
      return { ...result, status: "stopped" };
    }
    const probe = pr.json;
    say(describeProbe(probe, replayDir));
    const kind = probe.scheduler?.kind ?? "none";
    const slurm = kind === "slurm";
    const role = probe.node_role?.value ?? "unknown";
    const live = !replay;
    // the jobs run on other nodes (a login node with a scheduler), or here; modules: where the jobs run, as far as known
    const elsewhere = (role === "login" || role === "unknown") && kind !== "none" && !probe.job?.kind;
    const modulesForJobs = elsewhere || (Boolean(probe.modules?.system) && probe.modules.system !== "none");

    // ── 2. the job scripts
    const site = siteDir(agentDir);
    const shortFile = f => (f.startsWith(site + "/") ? `site/${f.slice(site.length + 1)}` : f.startsWith(home + "/") ? `~/${f.slice(home.length + 1)}` : f);
    if (!existsSync(site)) mkdirSync(site, { recursive: true });
    if (!existsSync(join(site, "README.md"))) writeFileSync(join(site, "README.md"), SITE_README);
    const rec = readRecord(agentDir);
    const answersNow = {};
    const recFile = rec.files[file] ?? { keys: {}, answers: {} };
    // where the job scripts are: the site folder always; a folder (or a documentation link) the user names, or a search
    // of the home folder, after this answer (the last answer first)
    const ep = Q.byId.evidence;
    const EV = ["site", "folder", "home"];
    const lim = { site, home, depth: HOME_SCAN.depth, max_kb: HOME_SCAN.max_kb, head_kb: HOME_SCAN.head_kb };
    const evText = ep.options.map(x => fill(x, lim));
    const lastEv = recFile.answers?.evidence?.answer;
    const evOrder = EV.includes(lastEv) ? [lastEv, ...EV.filter(k => k !== lastEv)] : EV;
    const evAns = await select("evidence", ep.text, evOrder.map(k => evText[EV.indexOf(k)]));
    const evKind = EV[evText.indexOf(evAns)] ?? "site";
    const homeAsked = evKind === "home";
    const folders = [], links = [];
    let evTyped = null;
    if (evKind === "folder") {
      evTyped = await input("evidence", fill(ep.input, lim), recFile.answers?.evidence?.typed ?? "");
      for (const w of evTyped.split(/\s+/).filter(Boolean)) {
        if (/^https?:\/\//i.test(w)) links.push(w);
        else folders.push(resolve(cwd, w.replace(/^~(?=\/|$)/, home)));
      }
    }
    answersNow.evidence = { answer: evKind, ...(evTyped ? { typed: evTyped } : {}), date };
    const jr = await runJobscripts(pkgRoot, { paths: [site], home: homeAsked ? home : null, folders, skips: [agentDir], env, python });
    const ev = jr.json ?? { scripts: [], documents: [], skipped: [], scan: null, errors: [`lib/jobscripts.py failed: ${jr.error}`] };
    say(describeEvidence(ev, { site, home, homeAsked, folders, links }));
    const sv = scriptValues(ev);

    // ── 3. the programs
    const lc = await loadConfig();
    const cfg = lc.config ?? {};
    const userCfg = lc.userConfig ?? {};
    const states = await toolStates(pkgRoot, cfg, replay ? { env: { PATH: "" }, elsewhere, agentDir } : { env, agentDir });
    const stateOf = new Map(states.map(t => [t.id, t]));
    const versions = {};
    if (live && role === "standalone") {
      for (const n of needed) {
        const t = stateOf.get(n.tool.id);
        if (t?.state !== "found" || !t.path) continue;
        const v = await readToolVersion(n.tool, t.path, { env });
        if (v.version) versions[n.tool.id] = { version: v.version, checked: new Date().toISOString() };
      }
    }
    const cands = new Map(withKeys.map(n => [n.tool.id, programCandidates(n.tool, { state: stateOf.get(n.tool.id), probe, ev, live, home, modulesForJobs })]));
    const PL = [`molagent:init, step 3 of 4: the programs the loaded skills need (${plural(loaded.length, "skill")} loaded${loadedNames ? "" : ": every skill"}).`];
    for (const n of needed) {
      const t = stateOf.get(n.tool.id);
      const ks = keyList(keysOf(n.tool));
      const cs = cands.get(n.tool.id)?.offered ?? [];
      const sk = cands.get(n.tool.id)?.skipped ?? [];
      const ver = versions[n.tool.id] ? `, version ${versions[n.tool.id].version}` : "";
      const st = t ? `${t.state}${t.path ? ` (${t.path})` : t.module ? ` (module ${t.module})` : ""}${ver}${t.note ? `: ${t.note}` : ""}` : "not known";
      PL.push(`- ${n.tool.name} (${n.tool.id}), for ${forSkills(n)}: ${st}.` +
              (ks.length ? (cs.length ? ` Found: ${cs.map(c => c.label).join("; ")}.` : "") + (sk.length ? ` Not offered: ${sk.join("; ")}.` : "")
                         : ` It has no config key, so init asks nothing about it; its guide is ${guide(n.tool)}.`));
    }
    if (unknown.length) PL.push(`Named in a requires line but with no tools/<id>.md: ${unknown.join(", ")}.`);
    if (live && role !== "standalone") PL.push("No version is read here: the programs run inside the jobs, and their versions are read there.");
    if (replay) PL.push(REPLAY_NOTE);
    say(PL.join("\n"));

    // ── 4. the questions; each proposal: { key, value, source }
    // extra.for: a value measured for an answer (the longest job of the chosen partition); a project file takes it only
    // with that answer
    const props = [];
    const propose = (key, value, source, extra = {}) => {
      const i = props.findIndex(p => p.key === key);
      if (i >= 0) props.splice(i, 1);
      props.push({ key, value, source: mark(source), ...extra });
    };
    const answer = (id, picked, from, found = null) => ({ kind: "answer", question: id, picked, from, ...(found ? { found: mark(found) } : {}) });
    const setByFile = key => has(userCfg, key) && get(userCfg, key) !== "" && get(userCfg, key) !== null;
    const current = key => (setByFile(key) ? get(userCfg, key) : undefined);

    // the facts init measures (refreshed by a later init while the file still holds them)
    if (slurm) {
      propose("cluster.scheduler", "slurm", { kind: "probe", facts: [`scheduler.kind = slurm (${probe.scheduler.submit?.path ?? "PATH"})`] });
      propose("runner.mode", "slurm", { kind: "probe", facts: ["scheduler.kind = slurm: jobs go through SLURM"] });
      if (probe.scheduler.cluster) propose("cluster.name", probe.scheduler.cluster, { kind: "probe", facts: [`scheduler.cluster = ${probe.scheduler.cluster} (scontrol show config)`] });
      const acc = accountsOf(probe);
      if (acc.length) propose("cluster.accounts", acc, { kind: "probe", facts: [`scheduler.slurm.associations: ${acc.length} accounts (sacctmgr show associations)`] });
    } else if (kind === "none") {
      propose("cluster.scheduler", "none", { kind: "probe", facts: ["scheduler.kind = none: no scheduler command on PATH"] });
      propose("runner.mode", "local", { kind: "probe", facts: ["scheduler.kind = none: jobs run on this machine"] });
    }
    const g5 = loginBudget(probe);
    for (const v of g5.values) propose(v.key, v.value, { kind: "probe", facts: v.facts, rule: v.rule });

    const opt = (value, why) => (why ? `${value} — ${why}` : String(value));
    const typed = input;

    // a question still asked starts with "I don't know: decide for me", whose text says what it does: keeps the value
    // the file has, writes the value found (its source kept), leaves the key unset, or (a value no longer valid, nothing
    // found) writes nothing; never a made-up value
    const dontKnow = (q, { now, found, byDefault = false, asIs = false, ...vars } = {}) => (now !== undefined ? fill(q.dont_know.keep, { ...vars, value: String(now) })
      : found !== undefined ? fill(byDefault ? q.dont_know.default : q.dont_know.found, { ...vars, value: String(found) }) : asIs ? lab.dont_know_as_is : fill(q.dont_know.unset, vars));
    // a value the user's file has that is still valid is kept without a question (the part "Found and used unless you
    // change them" shows it as kept from your file); one no longer valid is asked, the reason in the question's title.
    // A project file's init still asks the account and the partition (its answers are what differ from the user's file).
    const keptFile = [];
    // the default qos the scheduler's association names for the account and partition chosen (DefaultQOS), shown in the
    // part Found when the qos stays unset; never written as found
    let qosDefault = null;
    const keepOwn = target === "user";
    const withWhy = (title, why) => (why ? `${title} ${why}` : title);
    const pick = (value, source) => ({ value, source });
    // decide for me is asked only for a value of the file no longer valid: the value found is written as the answer (an
    // answer replaces the file's value, which a measured value written by hand would not), its source kept with it
    const DK_FROM = "decide for me";

    if (slurm) {
      const acc = accountsOf(probe);
      const parts = probe.scheduler.slurm?.partitions ?? [];
      // the account: the file's, while the scheduler lists it for you (or lists no associations); else one found; else
      // the job scripts' most common, when the scheduler lists it for you; else the scheduler's default account; asked
      // only when several were found and none of these gives one; none found: not asked, left unset
      const aq = Q.byId.account;
      const aFound = [...new Set([...acc.map(a => a.name), ...sv.account.map(x => x.value)])];
      const aNow = current("runner.slurm.account");
      let account = aNow ?? null;
      const aAll = [...new Set([...(aNow ? [aNow] : []), ...aFound])];
      const aDefault = probe.scheduler.slurm?.default_account;
      const listed = x => !acc.length || acc.some(a => a.name === x);
      const aValid = aNow !== undefined && listed(aNow);
      const aScript = sv.account[0] && listed(sv.account[0].value) ? pick(sv.account[0].value, { kind: "evidence", ...sv.account[0].sources[0] }) : null;
      const aDef = aDefault && aFound.includes(aDefault)
        ? pick(aDefault, { kind: "probe", facts: [`scheduler.slurm.default_account = ${aDefault}: the scheduler's default account for you (sacctmgr show user)`] }) : null;
      const aWhy = aNow !== undefined && !aValid ? fill(aq.invalid, { value: aNow }) : null;
      if (aValid && keepOwn) {
        keptFile.push({ key: "runner.slurm.account", value: aNow });
      } else if (aAll.length === 1 && !aNow) {
        const only = aAll[0];
        const ev1 = sv.account.find(x => x.value === only);
        propose("runner.slurm.account", only, ev1 ? { kind: "evidence", ...ev1.sources[0] }
          : { kind: "probe", facts: [`scheduler.slurm.associations: the one account ${only}`] });
        account = only;
      } else if (aNow === undefined && (aScript ?? aDef)) {
        const f = aScript ?? aDef;
        propose("runner.slurm.account", f.value, f.source);
        account = f.value;
      } else if (aAll.length > 1 || aWhy) {
        const order = [...aAll].sort((x, y) => rank(x) - rank(y));
        function rank(x) {
          if (x === aNow) return 0;
          const s = sv.account.findIndex(e => e.value === x);
          if (s === 0) return 1;
          if (x === aDefault) return 2;
          return 3 + aFound.indexOf(x);
        }
        const why = x => {
          const bits = [];
          if (x === aNow) bits.push(lab.now);
          const a = acc.find(y => y.name === x);
          if (a) bits.push(`may use ${list(a.partitions)}`);
          if (x === aDefault) bits.push("your default account");
          const s = sv.account.find(e => e.value === x);
          if (s) bits.push(`in ${plural(s.sources.length, "job script")}`);
          return bits.join("; ") || "named in molagent.json";
        };
        // decide for me: the value it has while valid, else what would be found (the job scripts', the default)
        const aPick = aValid ? null : aScript ?? aDef;
        const dk = dontKnow(aq, { now: aValid ? aNow : undefined, found: aPick?.value, byDefault: Boolean(aPick) && aPick === aDef, asIs: aNow !== undefined });
        const options = [dk, ...order.map(x => opt(x, why(x))), lab.type_another, aNow ? lab.leave_as_is : lab.leave_unset];
        const title = withWhy(aFound.length ? fill(aq.text, { count: aFound.length }) : aq.text_none, aWhy);
        const a = await select("account", title, options);
        if (a === dk) {
          if (aPick) { propose("runner.slurm.account", aPick.value, answer("account", aPick.value, DK_FROM, aPick.source)); account = aPick.value; }
        } else if (a === lab.type_another) {
          const t = await typed("account", aq.input, "");
          if (t) { propose("runner.slurm.account", t, answer("account", t, "typed")); account = t; }
        } else if (a !== lab.leave_unset && a !== lab.leave_as_is) {
          const v = order[options.indexOf(a) - 1];      // options: decide for me, then order
          propose("runner.slurm.account", v, answer("account", v, v === aNow ? "the value it had" : "found"));
          account = v;
        }
      }

      // partitions never to use: asked before the partition is chosen (a site with two or more partitions), so the
      // partition found or offered next is never one of them
      const vq = Q.byId.avoid_partitions;
      const avoidNow = current("runner.slurm.avoid_partitions") ?? [];
      const pNow = current("runner.slurm.default_partition");
      let avoid = avoidNow;
      const vFound = [...new Set([...parts.map(p => p.name), ...avoidNow])].filter(p => p !== pNow);
      if (parts.length >= 2) {
        const chosen = [...avoidNow];
        let stopAsk = false, leave = false;
        while (!stopAsk) {
          const left = vFound.filter(p => !chosen.includes(p));
          const title = chosen.length ? `${fill(vq.text, { done: lab.done })} ${fill(vq.text_more, { list: chosen.join(", "), done: lab.done })}` : fill(vq.text, { done: lab.done });
          // "None that I know of" first, while the list is empty
          const options = [...(chosen.length ? [lab.done] : [lab.none_that_i_know]), ...left, lab.type_another, avoidNow.length ? lab.leave_as_is : lab.leave_unset];
          const a = await select("avoid_partitions", title, options);
          if (a === lab.none_that_i_know || a === lab.done) stopAsk = true;
          else if (a === lab.leave_unset || a === lab.leave_as_is) { stopAsk = true; leave = true; }
          else if (a === lab.type_another) {
            const t = await typed("avoid_partitions", vq.input, "");
            if (t && t !== pNow && !chosen.includes(t)) chosen.push(t);
          } else chosen.push(a);
        }
        if (!leave && chosen.length) propose("runner.slurm.avoid_partitions", chosen, answer("avoid_partitions", chosen.join(", "), "picked"));
        if (!leave) avoid = chosen;
      }
      const avoidCfg = { runner: { slurm: { avoid_partitions: avoid } } };

      // the partition: the file's, while usable (the account may use it, not one never to use); else one usable; else
      // the job scripts' most common usable one; else the scheduler's default, when usable; asked only when several are
      // usable and none of these gives one
      const pq = Q.byId.partition;
      const accEntry = acc.find(a => a.name === account);
      const usable = accEntry ? accEntry.partitions : parts.map(p => p.name);
      const usableOk = x => !isAvoided(avoidCfg, x) && (!usable.length || usable.includes(x));
      const pFound = [...new Set([...usable, ...sv.partition.map(x => x.value)])].filter(p => !isAvoided(avoidCfg, p));
      let partition = pNow ?? null;
      const pAll = [...new Set([...(pNow ? [pNow] : []), ...pFound])];
      const schedDefault = parts.find(p => p.default)?.name;
      const pValid = pNow !== undefined && usableOk(pNow);
      const pS = sv.partition.find(x => usableOk(x.value));
      const pScript = pS ? pick(pS.value, { kind: "evidence", ...pS.sources[0] }) : null;
      const pDef = schedDefault && usableOk(schedDefault) && usable.includes(schedDefault)
        ? pick(schedDefault, { kind: "probe", facts: [`partition ${schedDefault}: the scheduler's default partition, Default=YES (scontrol show partition)`] }) : null;
      const pWhy = pNow !== undefined && !pValid
        ? fill(pq.invalid, { value: pNow, why: isAvoided(avoidCfg, pNow) ? "is one never to use" : `account ${account ?? "(none)"} may not use` }) : null;
      if (pValid && keepOwn) {
        keptFile.push({ key: "runner.slurm.default_partition", value: pNow });
      } else if (pAll.length === 1 && !pNow) {
        const only = pAll[0];
        const e1 = sv.partition.find(x => x.value === only);
        propose("runner.slurm.default_partition", only, e1 ? { kind: "evidence", ...e1.sources[0] }
          : { kind: "probe", facts: [`scheduler.slurm.associations: account ${account} may use the one partition ${only}`] });
        partition = only;
      } else if (pNow === undefined && (pScript ?? pDef)) {
        const f = pScript ?? pDef;
        propose("runner.slurm.default_partition", f.value, f.source);
        partition = f.value;
      } else if (pAll.length > 1 || pWhy) {
        const rank = x => (x === pNow ? 0 : sv.partition[0]?.value === x ? 1 : x === schedDefault ? 2 : 3 + pFound.indexOf(x));
        const order = [...pAll].sort((x, y) => rank(x) - rank(y));
        const why = x => {
          const bits = [];
          if (x === pNow) bits.push(lab.now);
          if (isAvoided(avoidCfg, x)) bits.push("also in runner.slurm.avoid_partitions: no job of molagent goes there");
          const p = parts.find(y => y.name === x);
          if (p) bits.push(`longest job ${hoursText(p.max_time_h)}, default time ${hoursText(p.default_time_h)}`);
          if (x === schedDefault) bits.push("the scheduler's default");
          const s = sv.partition.find(e => e.value === x);
          if (s) bits.push(`in ${plural(s.sources.length, "job script")}`);
          return bits.join("; ") || "named in molagent.json";
        };
        // decide for me: the value it has while usable, else what would be found (the job scripts', the default)
        const pPick = pValid ? null : pScript ?? pDef;
        const dk = dontKnow(pq, { now: pValid ? pNow : undefined, found: pPick?.value, byDefault: Boolean(pPick) && pPick === pDef, asIs: pNow !== undefined });
        const options = [dk, ...order.map(x => opt(x, why(x))), lab.type_another, pNow ? lab.leave_as_is : lab.leave_unset];
        const title = withWhy(pFound.length ? fill(pq.text, { count: pFound.length, account: account ?? "(none chosen)" }) : pq.text_none, pWhy);
        const a = await select("partition", title, options);
        if (a === dk) {
          if (pPick) { propose("runner.slurm.default_partition", pPick.value, answer("partition", pPick.value, DK_FROM, pPick.source)); partition = pPick.value; }
        } else if (a === lab.type_another) {
          const t = await typed("partition", pq.input, "");
          if (t) { propose("runner.slurm.default_partition", t, answer("partition", t, "typed")); partition = t; }
        } else if (a !== lab.leave_unset && a !== lab.leave_as_is) {
          const v = order[options.indexOf(a) - 1];      // options: decide for me, then order
          propose("runner.slurm.default_partition", v, answer("partition", v, v === pNow ? "the value it had" : "found"));
          partition = v;
        }
      }

      // the qos: the file's, while the scheduler lets the account use it in the partition (or gives no list), is kept; a
      // value the job scripts use and the account may use is written as found; asked only when the partition requires a
      // qos (cluster.partitions) and none is found, or the file's is no longer allowed. The scheduler's list of allowed qos
      // alone is never written without a question; else unset (the partition's own qos). The default qos the scheduler's
      // association of the account and partition names (DefaultQOS) is never written as found (SLURM applies it to a job
      // that names none; written, it could be wrong after a later partition change): it is what decide for me writes
      // where the qos is asked, and one line of the part Found when the qos stays unset.
      const qq = Q.byId.qos;
      const pInfo = parts.find(p => p.name === partition);
      const assoc = (probe.scheduler.slurm?.associations ?? []).find(a => a.account === account && a.partition === partition);
      const allowed = (assoc?.qos ?? []).filter(Boolean);
      const extra = allowed.filter(q => q !== pInfo?.qos);
      const qNow = current("runner.slurm.qos");
      const requires = get(cfg, `cluster.partitions.${partition}.requires_qos`) === true;
      const qS = sv.qos.find(x => !allowed.length || allowed.includes(x.value)) ?? null;
      const qValid = qNow !== undefined && (!allowed.length || allowed.includes(qNow));
      const qDef = account && partition && assoc?.default_qos && (!allowed.length || allowed.includes(assoc.default_qos))
        ? pick(assoc.default_qos, { kind: "probe", facts: [`scheduler.slurm.associations: account ${account} in partition ${partition}: default qos ${assoc.default_qos} (sacctmgr show associations, DefaultQOS)`] }) : null;
      if (qDef) qosDefault = { value: qDef.value, account, partition };
      if (qValid) {
        if (keepOwn) keptFile.push({ key: "runner.slurm.qos", value: qNow });
      } else if (account && partition && qNow === undefined && qS) {
        propose("runner.slurm.qos", qS.value, { kind: "evidence", ...qS.sources[0] });
      } else if (account && partition && (qNow !== undefined || requires)) {
        const qPick = qS ? pick(qS.value, { kind: "evidence", ...qS.sources[0] }) : qDef;
        const dk = dontKnow(qq, { partition, found: qPick?.value, byDefault: Boolean(qPick) && qPick === qDef, asIs: qNow !== undefined });
        const why = () => `the scheduler lets ${account} use it in ${partition}`;
        const options = [dk, ...extra.map(x => opt(x, why())), lab.type_another, qNow !== undefined ? lab.leave_as_is : lab.leave_unset];
        const title = qNow !== undefined ? fill(qq.text_invalid, { value: qNow, account, partition }) : fill(qq.text, { account, partition });
        const a = await select("qos", title, options);
        if (a === dk) {
          if (qPick) propose("runner.slurm.qos", qPick.value, answer("qos", qPick.value, DK_FROM, qPick.source));
        } else if (a === lab.type_another) {
          const t = await typed("qos", qq.input, "");
          if (t) propose("runner.slurm.qos", t, answer("qos", t, "typed"));
        } else if (a !== lab.leave_unset && a !== lab.leave_as_is) {
          const v = extra[options.indexOf(a) - 1];      // options: decide for me, then extra
          propose("runner.slurm.qos", v, answer("qos", v, "found"));
        }
      }

      // the longest job: the chosen partition's MaxTime, else its qos's MaxWall, when the scheduler gives a number
      if (pInfo) {
        const qosInfo = (probe.scheduler.slurm?.qos ?? []).find(q => q.name === pInfo.qos);
        const forPart = { for: "runner.slurm.default_partition" };
        if (num(pInfo.max_time_h) !== null) {
          propose("runner.slurm.max_walltime_h", pInfo.max_time_h, { kind: "probe", facts: [`partition ${partition}: MaxTime ${pInfo.max_time_h} h (scontrol show partition)`] }, forPart);
        } else if (qosInfo && num(qosInfo.max_wall_h) !== null) {
          propose("runner.slurm.max_walltime_h", qosInfo.max_wall_h, { kind: "probe", facts: [`partition ${partition}: no MaxTime; its qos ${qosInfo.name}: MaxWall ${qosInfo.max_wall_h} h (sacctmgr show qos)`] }, forPart);
        }
      }

      // the time of a job when a skill does not say: the file's, while it is a number of hours above 0, is kept; else the
      // time most of the job scripts ask for, as found with its file and line, else the chosen partition's DefaultTime,
      // written without a question; asked only when neither exists or the file's is not hours above 0. The hours written
      // are the ones found or typed, never rounded.
      const tq = Q.byId.time;
      const tNow = current("runner.slurm.request_walltime_h");
      const tValid = num(tNow) !== null && tNow > 0;
      const dflt = num(pInfo?.default_time_h);
      const forPartT = { for: "runner.slurm.default_partition" };
      const tFound = sv.time.length ? { value: sv.time[0].value, source: { kind: "evidence", ...sv.time[0].sources[0] }, extra: {} }
        : dflt !== null ? { value: dflt, source: { kind: "probe", facts: [`partition ${partition}: DefaultTime ${dflt} h (scontrol show partition)`] }, extra: forPartT }
        : null;
      if (tValid) {
        if (keepOwn) keptFile.push({ key: "runner.slurm.request_walltime_h", value: tNow });
      } else if (tNow === undefined && tFound) {
        // the partition's default time is measured for the partition answered: a project file takes it with that answer
        propose("runner.slurm.request_walltime_h", tFound.value, tFound.source, tFound.extra);
      } else {
        // unset: a job asks for the merged config's value when another file sets it, else names no time (the
        // scheduler's default applies)
        const unsetH = num(get(cfg, "runner.slurm.request_walltime_h"));
        const dk = tNow !== undefined && tFound ? fill(tq.dont_know.found, { value: tFound.value })
          : tNow !== undefined ? lab.dont_know_as_is
          : unsetH !== null ? fill(tq.dont_know.unset, { hours: `${unsetH} h` }) : tq.dont_know.unset_none;
        const tOptions = [dk, lab.type_another, tNow !== undefined ? lab.leave_as_is : lab.leave_unset];
        const ta = await select("time", tNow !== undefined ? withWhy(tq.text_invalid, fill(tq.invalid, { value: show(tNow) })) : tq.text, tOptions);
        if (ta === dk) {
          if (tNow !== undefined && tFound) propose("runner.slurm.request_walltime_h", tFound.value, answer("time", String(tFound.value), DK_FROM, tFound.source));
        } else if (ta === lab.type_another) {
          // a time of 0 or less, or a text that is not a number of hours: refused, and asked again with the reason
          let title = tq.input;
          for (;;) {
            const t = await typed("time", title, "");
            if (!t) break;
            if (/^([0-9]+([.][0-9]*)?|[.][0-9]+)$/.test(t) && Number(t) > 0) {
              propose("runner.slurm.request_walltime_h", Number(t), answer("time", t, "typed"));
              break;
            }
            title = fill(tq.input_again, { typed: JSON.stringify(t) });
          }
        }
      }
    }

    // where the jobs run on this machine: the cores molagent's runs may use (runner.local.ntasks): the file's, while a
    // whole number of 1 or more, is kept; else, not asked, the cores usable here (the cgroup's limit first, then the CPU
    // affinity, then the logical cores), your share of them when others are logged in. None measured: unset. Asked only
    // when the file's is not a whole number of 1 or more.
    if (kind === "none") {
      const nq = Q.byId.ntasks;
      const cg = probe.limits?.cgroup?.effective;
      const cgCores = num(cg?.cpu_cores) !== null ? Math.max(1, Math.floor(cg.cpu_cores)) : null;
      const cpuCores = num(probe.cpu?.usable_cores) ?? num(probe.cpu?.logical_cores);
      const cores = cgCores !== null && (cpuCores === null || cgCores < cpuCores) ? cgCores : cpuCores;
      const coreFact = cores === cgCores && cgCores !== null
        ? `limits.cgroup.effective.cpu_cores = ${cg.cpu_cores} (${cg.cpu_from ?? "the cgroup"}): ${plural(cores, "core")}`
        : `cpu.${num(probe.cpu?.usable_cores) !== null ? "usable_cores" : "logical_cores"} = ${cores} (${probe.cpu?.source ?? "the probe"})`;
      const users = num(probe.users_logged_in?.value);
      const others = users !== null && users > 1 ? users - 1 : 0;
      const nFound = cores === null ? null
        : others ? { value: Math.max(1, Math.floor(cores / (others + 1))), source: { kind: "probe", facts: [coreFact, `users_logged_in = ${users} (who)`], rule: "the cores divided by the users logged in, at least 1" } }
        : { value: cores, source: { kind: "probe", facts: [coreFact] } };
      const nNow = current("runner.local.ntasks");
      if (Number.isInteger(nNow) && nNow >= 1) {
        if (keepOwn) keptFile.push({ key: "runner.local.ntasks", value: nNow });
      } else if (nNow === undefined) {
        if (nFound) propose("runner.local.ntasks", nFound.value, nFound.source);
      } else {
        const dk = nFound ? fill(nq.dont_know.found, { value: nFound.value }) : lab.dont_know_as_is;
        const othersText = others ? ` ${plural(others, "other user")} ${others === 1 ? "is" : "are"} logged in.` : "";
        const title = withWhy(fill(nq.text, { cores: cores !== null ? plural(cores, "core") : "a number of cores the probe could not measure", others: othersText }),
                              fill(nq.invalid, { value: show(nNow) }));
        const na = await select("ntasks", title, [dk, lab.type_another, lab.leave_as_is]);
        if (na === dk) {
          if (nFound) propose("runner.local.ntasks", nFound.value, answer("ntasks", String(nFound.value), DK_FROM, nFound.source));
        } else if (na === lab.type_another) {
          const t = await typed("ntasks", nq.input, "");
          if (/^[1-9][0-9]*$/.test(t)) propose("runner.local.ntasks", Number(t), answer("ntasks", t, "typed"));
        }
      }
    }

    // ── the check of the programs where the jobs run: a job on a compute node after a yes (a login node), or here
    const cw = checkWhere(probe);
    const waitS = o.checkWaitS ?? (Number(env.MOLAGENT_INIT_CHECK_WAIT_S) || WAIT_S);
    let checkRes = null, checkNote = null, checkDir = null;
    const toCheck = needed.filter(n => n.tool.id !== "git");
    const cfgNow = JSON.parse(JSON.stringify(cfg));
    const syncNow = () => { for (const p of props) setIn(cfgNow, p.key, p.value); };
    syncNow();
    // the scheduler's own sbatch, as the probe found it (an absolute path): the dry runs use it, never the submitter.
    // In a replay it is the recorded machine's, so nothing is tried (the tests give their stand-in as o.sbatch).
    const sbatchPath = o.sbatch ?? (replay ? null : probe.scheduler?.commands?.sbatch ?? null);
    const noSbatchWhy = replay ? "this is a replay of a recorded machine, whose sbatch is not run here"
                               : "the probe found no sbatch of the scheduler";
    if (cw === "signs") {
      const signs = schedulerSigns(probe).map(x => x.sign).join(", ");
      checkNote = `no check of the programs runs on this machine: no scheduler command is on PATH, but a scheduler is here (${signs}). ` +
                  "Start pi where the scheduler's commands are on PATH (a login shell), then run /molagent:init again";
    }
    if (toCheck.length && cw !== "none" && cw !== "signs" && (cw === "job" ? slurm : live)) {
      const offered = Object.fromEntries([...cands].map(([id, c]) => [id, c.offered.map(x => ({ set: x.set, label: x.label }))]));
      const styles = withInputStyles(pkgRoot, skillStyles(pkgRoot, loaded).styles, ev);
      const plan = buildPlan({ needed: toCheck, cfg: cfgNow, offered, states, styles, probe: o.checkProbe ?? cw === "job",
                               cluster: probeCluster(probe), pkg: packageInfo(pkgRoot) });
      if (cw === "job") {
        const jq = Q.byId.check_job;
        const acct = get(cfgNow, "runner.slurm.account"), qosV = get(cfgNow, "runner.slurm.qos");
        // the partition the job goes to, always named and never one avoided (lib/partitions.mjs)
        const jp = jobPartition(cfgNow, probe);
        let base = null;
        if (jp.partition && sbatchPath) {
          // the base settings first (sbatch --test-only, no job): a wrong account, partition or qos is named by its key
          // before any job is submitted
          base = await dryRun({ pkgRoot, agentDir, cfg: cfgNow, loaded, sbatch: sbatchPath, partition: jp.partition, env, python, baseOnly: true });
          result.baseDryRun = base;
          say(describeDryRun(base).replace("molagent:init, the dry run", "molagent:init, the settings tried before the check job"));
        }
        const baseBad = base && !(base.lines[0]?.ok);
        if (!jp.partition) {
          checkNote = `no check job: ${jp.why}, so no partition is allowed for it. Answer the partition question with a partition jobs may use`;
        } else if (baseBad) {
          const l = base.lines[0];
          checkNote = `no check job: the settings were not accepted by sbatch --test-only (${l?.text ?? base.stopped})${l?.key ? `; change ${l.key}` : ""}`;
        } else {
          const lastJ = recFile.answers?.check_job?.answer;
          const jOpts = lastJ === jq.options[1] ? [jq.options[1], jq.options[0]] : jq.options;
          const partSaid = `partition ${jp.partition} (${jp.from === "config" ? "runner.slurm.default_partition" : "the scheduler's default, as the probe found it"})`;
          const request = [acct ? `account ${acct}` : "your default account", partSaid, ...(qosV ? [`qos ${qosV}`] : [])].join(", ");
          const submitter = get(cfgNow, "runner.slurm.submitter") || "sbatch";
          const dirShown = join(checksDir(agentDir), stamp);
          const dirSaid = `${checksDir(agentDir)}/, in a folder named by the date and time (only the last check is kept)`;
          const waitText = waitS >= 120 ? `${Math.round(waitS / 6) / 10} minutes` : `${waitS} s`;
          const ja = await select("check_job", fill(jq.text, { submitter, request, minutes: CHECK_MINUTES, dir: dirSaid, wait: waitText }), jOpts);
          answersNow.check_job = { answer: ja, date };
          if (ja === jq.options[1]) {
            if (replay && !setByFile("runner.slurm.submitter")) {
              checkNote = "the check job was not submitted: this is a replay of a recorded machine (MOLAGENT_INIT_REPLAY), and molagent.json names no runner.slurm.submitter";
            } else {
              // a check job of an earlier init still queued or running is cancelled before its folder is replaced
              const prev = await cancelPrevious(agentDir, env);
              if (prev) say(`molagent:init: ${prev.text}.`, prev.cancelled ? "info" : "warning");
              checkDir = writeCheck(agentDir, stamp, plan, jobScript({ dir: dirShown, pkgRoot, account: acct, partition: jp.partition, qos: qosV, python }));
              const sub = await submitCheck({ submitter, dir: checkDir, env });
              if (sub.error) checkNote = `the check job could not be submitted: ${sub.error}; init goes on with the login node's view`;
              else {
                result.checkJob = { id: sub.id, dir: checkDir };
                const st0 = await jobState(sub.id, env);
                say(`molagent:init: the check job ${sub.id} is submitted (${st0 || "state not known"}) to ${partSaid}; init waits up to ${waitText} for it. Its files: ${checkDir}.`);
                const w = await waitForResult({ dir: checkDir, id: sub.id, waitS, env, pollMs: o.pollMs ?? 2000 });
                result.checkJob.wait = { state: w.state, seconds: w.seconds, queue: w.queue };
                if (w.state === "ended") { checkRes = w.result; markAnnounced(checkDir); }
                else if (w.state === "failed") checkNote = `the check job ${sub.id} ended without a result${w.result?.refused ? ` (${w.result.refused})` : w.why ? ` (its output: ${w.why})` : ""}; init goes on with the login node's view`;
                else checkNote = `the check job ${sub.id} has not ended after ${w.seconds} s (${w.queue ?? "state not known"}); init goes on with the login node's view, and the next session start reads its result and says what it changed`;
              }
            }
          }
        }
      } else {
        checkDir = writeCheck(agentDir, stamp, plan, null);
        const h = await runHere({ pkgRoot, dir: checkDir, python, env });
        if (h.result && !h.result.refused) { checkRes = h.result; markAnnounced(checkDir); }
        else checkNote = `the checks here did not run: ${h.result?.refused ?? h.error ?? "no result"}`;
      }
    }
    if (checkRes) {
      const loginView = new Map(states.map(t => [t.id, { ...t }]));
      const matched = matchingChecks(checkRes, tools, cfgNow, states);
      applyChecks({ result: checkRes, toolDefs: tools, cfg: cfgNow, states });
      result.checkStates = { login: [...loginView.values()], after: states.map(t => ({ ...t })) };
      // what the check found working becomes a place the program question offers; a place that failed is in doubt
      const host = checkRes.where === "job" ? `a compute node (${checkRes.host})` : `this machine (${checkRes.host})`;
      for (const n of withKeys) {
        const c = cands.get(n.tool.id);
        if (!c) continue;
        for (const ch of checkRes.checks.filter(x => x.tool === n.tool.id && x.kind !== "import")) {
          const ex = c.offered.find(x => sameValue(x.set, ch.set));
          if (ex) {
            ex.label += ch.ok ? `; it works on ${host}${ch.version ? `, version ${ch.version}` : ""}` : `; it fails on ${host}: ${ch.why}`;
            if (!ch.ok) ex.doubt = true;
          } else if (ch.ok && Object.keys(ch.set ?? {}).length) {
            c.offered.push({ set: ch.set, fromJob: true, label: `${ch.label}, checked on ${host}${ch.version ? `: version ${ch.version}` : ""}`,
                             source: { kind: "probe", facts: [`${checkRes.where === "job" ? `check job ${checkRes.job?.id}` : "the checks here"} on ${checkRes.host}: ${ch.label} passed (lib/check_job.py)`] } });
          }
        }
      }
      say(describeCheck(checkRes, needed, loginView, stateOf, matched));
    } else if (checkNote) say(`molagent:init: ${checkNote}.`);

    // a Python package found through LigParGen's conda keys (RDKit): only the environments where its import passed
    // (in the check job, or in the checks here) are offered; with no check, none is
    for (const n of withKeys.filter(x => x.tool.kind === "python-package")) {
      const c = cands.get(n.tool.id);
      if (!c) continue;
      c.offered = c.offered.flatMap(x => {
        const ok = (checkRes?.checks ?? []).find(ch => ch.tool === n.tool.id && ch.kind === "import" && ch.ok && sameValue(ch.set, x.set));
        return ok ? [{ ...x, label: `${x.label}; import ${ok.module} passed there${ok.version ? `, version ${ok.version}` : ""}`, imported: true }] : [];
      });
    }

    // each program the loaded skills need, with a config key: a choice (two or more places) is asked; the programs
    // not found are asked only after one question for all of them, "now or later"
    const pq = Q.byId.program;
    const help = keyHelp(pkgRoot, agentDir);
    const asks = [];
    for (const n of withKeys) {
      const tool = n.tool, k = keysOf(tool), keys = keyList(k);
      const t = stateOf.get(tool.id);
      const cs = cands.get(tool.id)?.offered ?? [];
      const anySet = keys.some(setByFile);
      const working = t && (t.state === "found" || t.state === "configured");
      const blocked = !t || BLOCKING.has(t.state) || (t.state === "unchecked" && !anySet);
      if (working && anySet) continue;
      // keys other skills read too (LigParGen's conda keys): never written without a question, nor when the program
      // is found already
      const shared = keys.some(key => SHARED_KEYS.includes(key));
      if (shared && t?.state === "found") continue;
      // one place found here, giving the whole route and not in doubt: written without a question (a place only the
      // check found where the jobs run is offered by the question instead)
      if (!shared && !anySet && cs.length === 1 && complete(tool, cs[0].set) && !cs[0].doubt && !cs[0].fromJob) {
        for (const [key, value] of Object.entries(cs[0].set)) propose(key, value, cs[0].source);
        continue;
      }
      if (!blocked && cs.length <= 1) continue;
      asks.push(n);
    }
    // the programs only optional lines name (one mode of a loaded skill starts them) are asked only through the gate
    // below, when it is asked anyway: those not found join its list, marked optional, and come after the others on
    // Now; otherwise none is asked, and the summary names each not found with its config key
    const onlyOpt = n => (n.optional ?? []).length === n.skills.length;
    const absent = n => { const cs = cands.get(n.tool.id)?.offered ?? []; return cs.length < 2 && !cs.some(x => x.fromJob); };
    const reqNotFound = asks.filter(n => !onlyOpt(n) && absent(n));
    let later = false, gate = false;
    let notFound = [];
    // two or more programs not found: one question first, "Later" first; one program not found gets its own question
    if (reqNotFound.length >= 2) {
      notFound = [...reqNotFound, ...asks.filter(n => onlyOpt(n) && absent(n))];
      const gq = Q.byId.programs_now;
      const gOpts = gq.options;
      const item = n => onlyOpt(n) ? `${n.tool.name} (optional, for ${n.skills.join(", ")})` : `${n.tool.name} (for ${forSkills(n)})`;
      const g = await select("programs_now", fill(gq.text, { count: notFound.length, list: notFound.map(item).join(", ") }), gOpts);
      later = g === gq.options[0];
      gate = true;
      answersNow.programs_now = { answer: g, date };
    }
    const placesLeft = [];
    const optSkipped = [];
    let ligLeft = false;
    const sharedSkipped = [];
    for (const n of [...asks.filter(x => !onlyOpt(x)), ...asks.filter(onlyOpt)]) {
      // an optional program is asked only as one the gate listed, after Now
      if (onlyOpt(n) && !(gate && !later && notFound.includes(n))) { optSkipped.push(n); continue; }
      if (later && notFound.includes(n)) continue;
      const tool = n.tool, k = keysOf(tool), keys = keyList(k);
      // LigParGen left unset by the answer just given: its conda keys are not asked about for another program
      if (ligLeft && keys.some(key => SHARED_KEYS.includes(key))) { sharedSkipped.push(tool); continue; }
      const t = stateOf.get(tool.id);
      const cs = cands.get(tool.id)?.offered ?? [];
      const anySet = keys.some(setByFile);
      const skillsText = forSkills(n);
      const needs = n.skills.length === 1 ? "needs" : "need";
      const onlyOptional = (n.optional ?? []).length === n.skills.length;
      const nowSet = keys.filter(setByFile).map(key => `${key} = ${show(get(userCfg, key))}`);
      const last = recFile.answers?.[`program:${tool.id}`]?.answer;
      const title = cs.length >= 2 ? fill(pq.text_several, { name: tool.name, count: cs.length, skills: skillsText, needs })
                    : onlyOptional ? fill(pq.text_optional, { name: tool.name, skills: n.skills.join(", ") })
                    : fill(pq.text, { name: tool.name, skills: skillsText, needs });
      const nowLine = nowSet.length ? ` Now: ${nowSet.join(", ")}${t?.note ? ` (${t.state}: ${t.note})` : ""}.` : "";
      const options = [];
      const pick = new Map();
      if (last === lab.not_installed) { options.push(`${lab.not_installed} — your last answer`); pick.set(options.at(-1), { kind: "not" }); }
      for (const c of cs) { options.push(opt(Object.values(c.set).join(" and "), c.label)); pick.set(options.at(-1), { kind: "cand", c }); }
      if (k.need) { options.push(lab.type_paths); pick.set(lab.type_paths, { kind: "paths" }); }
      else if (k.exe) { options.push(lab.type_path); pick.set(lab.type_path, { kind: "path" }); }
      if (k.module && modulesForJobs) { options.push(lab.type_module); pick.set(lab.type_module, { kind: "module" }); }
      if (last !== lab.not_installed) { options.push(lab.not_installed); pick.set(lab.not_installed, { kind: "not" }); }
      const leave = anySet ? lab.leave_as_is : lab.leave_unset;
      options.push(leave); pick.set(leave, { kind: "leave" });
      const a = await select(`program:${tool.id}`, title + nowLine, options);
      const what = key => (help[tool.file]?.[key] || key).replace(/`/g, "");
      const ch = pick.get(a) ?? { kind: "leave" };
      if (ch.kind === "not") { answersNow[`program:${tool.id}`] = { answer: lab.not_installed, date }; continue; }
      if (ch.kind === "leave" && tool.id === "ligpargen") ligLeft = true;
      if (ch.kind === "leave") {
        if (cs.length >= 2 && !anySet) placesLeft.push({ tool, skills: n.skills, keys, offered: cs });
        continue;
      }
      if (ch.kind === "cand") {
        for (const [key, value] of Object.entries(ch.c.set)) propose(key, value, answer(`program:${tool.id}`, String(value), ch.c.label, ch.c.source));
        if (k.need) {
          for (const nk of k.need.filter(x => !(x.key in ch.c.set) && !setByFile(x.key))) {
            const v = await input(`program:${tool.id}`, fill(pq.input_key, { what: what(nk.key), key: nk.key }), "");
            if (v) propose(nk.key, v, answer(`program:${tool.id}`, v, "typed"));
          }
        }
        answersNow[`program:${tool.id}`] = { answer: "picked", date };
        continue;
      }
      if (ch.kind === "path") {
        const v = await input(`program:${tool.id}`, fill(pq.input_path, { what: what(k.exe), key: k.exe }), "");
        if (v) { propose(k.exe, v, answer(`program:${tool.id}`, v, "typed")); answersNow[`program:${tool.id}`] = { answer: "typed", date }; }
        continue;
      }
      if (ch.kind === "module") {
        const v = await input(`program:${tool.id}`, fill(pq.input_module, { name: tool.name, key: k.module }), "");
        if (v) { propose(k.module, v, answer(`program:${tool.id}`, v, "typed")); answersNow[`program:${tool.id}`] = { answer: "typed", date }; }
        continue;
      }
      if (ch.kind === "paths") {
        let any = false;
        for (const nk of k.need) {
          const v = await input(`program:${tool.id}`, fill(pq.input_key, { what: what(nk.key), key: nk.key }), "");
          if (v) { propose(nk.key, v, answer(`program:${tool.id}`, v, "typed")); any = true; }
        }
        if (any) answersNow[`program:${tool.id}`] = { answer: "typed", date };
      }
    }
    result.proposals = props;

    // ── 5. the changes against the file
    const before = cur.obj;
    const base = target === "project" ? user.obj : null;
    const changes = [];         // [{ key, old?, value, source, how: "added" | "changed", note? }]
    const kept = [];            // [{ key, value, why }]
    const records = {};         // key -> { value, source, date }
    const forUser = [];         // --project: measured here, so they belong in the user's file, which lacks them
    const userRec = rec.files[userFile]?.keys ?? {};
    const userByHand = key => has(user.obj, key) && !(userRec[key] && sameValue(userRec[key].value, get(user.obj, key)));
    // a value measured from a replay before, and measured again now (not from the same replay)
    const replayNote = (r, src) => (r?.source?.kind === "replay" && !(src.kind === "replay" && src.folder === r.source.folder)
      ? `; the value before came from a replay of ${r.source.folder}` : "");
    const consider = p => {
      const inFile = has(before, p.key);
      const old = inFile ? get(before, p.key) : undefined;
      const r = recFile.keys?.[p.key];
      if (base && !inFile && has(base, p.key) && sameValue(get(base, p.key), p.value)) {
        kept.push({ key: p.key, value: p.value, why: `the same in the user's file ${userFile}; not repeated here` });
        return;
      }
      if (p.source.kind === "answer") {
        if (inFile && sameValue(old, p.value)) kept.push({ key: p.key, value: old, why: sourceText(p.source) });
        else changes.push({ key: p.key, old, value: p.value, source: p.source, how: inFile ? "changed" : "added" });
        records[p.key] = { value: p.value, source: p.source, date };
        return;
      }
      const note = replayNote(r, p.source);
      if (!inFile) {
        changes.push({ key: p.key, value: p.value, source: p.source, how: "added" });
        records[p.key] = { value: p.value, source: p.source, date };
      } else if (sameValue(old, p.value)) {
        kept.push({ key: p.key, value: old, why: sourceText(p.source) + (note ? `${note}, and is measured here now` : "") });
        if (r && sameValue(r.value, old)) records[p.key] = { value: p.value, source: p.source, date };
      } else if (r && sameValue(r.value, old)) {
        changes.push({ key: p.key, old, value: p.value, source: p.source, how: "changed", note });
        records[p.key] = { value: p.value, source: p.source, date };
      } else {
        kept.push({ key: p.key, value: old, why: `written by hand; init found ${show(p.value)} (${sourceText(p.source)})` });
      }
    };
    // a project file takes the answers that differ from the user's file and what was measured for one of them; the
    // facts of this machine, and any other measured value, belong in the user's file, and never override a key the
    // user wrote by hand there
    const byHandThere = [];     // --project: measured for an answer here, but the user's file sets the key by hand
    // the answer a value was measured for is in the project file: written now, or there already with the same value
    // (the answer is proposed before the value measured for it, so it is looked at first)
    const inProject = key => changes.some(c => c.key === key) || (has(before, key) && kept.some(k => k.key === key));
    for (const p of props) {
      if (base && (p.source.kind !== "answer" || MACHINE_FACTS.includes(p.key))) {
        if (p.for && !MACHINE_FACTS.includes(p.key) && inProject(p.for)) {
          if (userByHand(p.key)) byHandThere.push(p.key); else consider(p);
        } else if (!has(base, p.key)) forUser.push(p.key);
        continue;
      }
      consider(p);
    }
    result.changes = changes;
    // a new key inside a value that is not an object: the file is not rewritten
    const crossing = changes.map(c => ({ c, b: blockedPath(before, c.key) })).find(x => x.b);
    if (crossing) {
      return refuse(file, `${crossing.b.at} is ${show(crossing.b.value)} there, not an object, so ${crossing.c.key} cannot be written inside it`);
    }
    const touched = new Set([...changes.map(c => c.key), ...kept.map(c => c.key)]);
    const others = leafKeys(before).filter(k => !touched.has(k) && ![...touched].some(t => k.startsWith(t + ".")));
    const D = [`molagent:init, step 4 of 4: the changes to ${file}${cur.raw === null ? " (a new file)" : ""}.`];
    if (replayDir) D.push(`The measured values come from a replay of the recorded machine in ${replayDir} (MOLAGENT_INIT_REPLAY), not from this machine.`);
    // the values written without a question, each with its source: before the lists of step 4 and in the last message
    // each key once: the values written without a question and the user's values kept are in the part; the lists
    // below hold the rest
    const qosUnset = !changes.some(c => c.key === "runner.slurm.qos") && !has(before, "runner.slurm.qos") && !(base && has(base, "runner.slurm.qos"));
    const foundPart = foundLines(changes, Q.summary, shortFile, keptFile, qosDefault && qosUnset ? [fill(Q.summary.default_qos, qosDefault)] : []);
    D.push(...foundPart);
    const added = changes.filter(c => c.how === "added" && !isFoundChange(c)), changed = changes.filter(c => c.how === "changed" && !isFoundChange(c));
    D.push(added.length ? `Added (${added.length}):` : "Added: none.");
    for (const c of added) D.push(`  ${c.key} = ${show(c.value)}   from ${sourceText(c.source)}`);
    D.push(changed.length ? `Changed (${changed.length}):` : "Changed: none.");
    for (const c of changed) D.push(`  ${c.key}: ${show(c.old)} becomes ${show(c.value)}   from ${sourceText(c.source)}${c.note ?? ""}`);
    const keptAll = [...kept, ...others.filter(k => !keptFile.some(x => x.key === k)).map(k => {
      const r = recFile.keys?.[k];
      const byInit = r && sameValue(r.value, get(before, k));
      return { key: k, value: get(before, k), why: !byInit ? "in your file, not written by init"
        : `written by init on ${r.date}${r.source?.kind === "replay" ? `, from a replay of ${r.source.folder}` : ""}` };
    })];
    D.push(keptAll.length ? `Kept as they are (${keptAll.length}):` : "Kept: nothing else is in the file.");
    for (const c of keptAll) D.push(`  ${c.key} = ${show(c.value)}   ${c.why}`);
    // the keys a job needs that no answer gives and neither this file nor, for a project file, the user's file sets
    const unset = slurm ? ["runner.slurm.account", "runner.slurm.default_partition"]
      .filter(k => !props.some(p => p.key === k) && !has(before, k) && !(base && has(base, k))) : [];
    if (g5.why) D.push(`Not written: the login-node budget (cluster.login_node_*): ${g5.why}.`);
    if (kind !== "none" && kind !== "slurm") D.push(`Not written: cluster.scheduler and runner.mode: molagent.json has no value for ${SCHED_NAME[kind] ?? kind}.`);
    if (unset.length) D.push(`Left unset: ${unset.join(", ")}; /molagent:doctor names them.`);
    if (forUser.length) D.push(`Not written here: ${forUser.join(", ")}: measured on this machine, so they belong in the user's file ${userFile}, which does not have them.`);
    for (const k of byHandThere) D.push(`Not written here: ${k}: the user's file ${userFile} sets it by hand (${show(get(user.obj, k))}), and a measured value does not override it.`);
    say(D.join("\n"));

    const recordAnswers = () => {
      const next = readRecord(agentDir);
      const f = next.files[file] ?? { keys: {}, answers: {} };
      f.time = nowDate.toISOString();
      f.keys = { ...(f.keys ?? {}), ...records };
      f.answers = { ...(f.answers ?? {}), ...answersNow };
      next.files[file] = f;
      writeAtomic(initPath(agentDir), JSON.stringify(next, null, 2) + "\n");
    };

    if (!changes.length) {
      recordAnswers();
      result.status = "unchanged";
      say(`Nothing to change in ${file}; it stays as it is.`);
    } else {
      const wq = Q.byId.write;
      const wText = fill(wq.text, { file, backups: backupDir(agentDir) }) + (replayDir ? " " + fill(wq.text_replay, { folder: replayDir }) : "");
      result.asked.push({ id: "write", method: "confirm", title: "molagent:init", message: wText });
      const yes = await ui.confirm("molagent:init", wText, { id: "write" });
      if (!yes) throw new Stop();
      // ── 6. the backup, then the write
      const at = readConfigFile(file);
      if (at.error) return refuse(file, at.error);
      if (at.raw !== cur.raw) {
        say(`molagent:init wrote nothing: ${file} changed while init ran. Run /molagent:init again.`, "error");
        return { ...result, status: "stopped" };
      }
      const values = Object.fromEntries(changes.map(c => [c.key, c.value]));
      let backup = null;
      try {
        if (at.raw !== null) backup = backupFile(agentDir, file, at.raw, target === "project" ? "molagent.project" : "molagent", stamp);
        mkdirSync(dirname(file), { recursive: true });
        let text;
        if (at.raw === null) { const o2 = {}; for (const [k2, v2] of Object.entries(values)) setIn(o2, k2, v2); text = JSON.stringify(o2, null, 2) + "\n"; }
        else text = setKeyPaths(at.raw, values);
        JSON.parse(text);
        writeFileSync(file, text, "utf8");
      } catch (e) {
        say(`molagent:init could not write ${file}: ${e?.message ?? e}.${backup ? ` The file as it was is in ${backup}.` : ""}`, "error");
        return { ...result, status: "stopped", backup };
      }
      result.backup = backup;
      recordAnswers();
      result.status = "written";
    }

    // ── 7. the dry run of the settings written (sbatch --test-only: no job), status.json, then the summary
    const lc2 = await loadConfig();
    const effAfter = lc2.config ?? {};
    let dry = null;
    if (slurm && get(effAfter, "runner.mode") !== "local") {
      const jpAfter = jobPartition(effAfter, probe);
      if (!sbatchPath) {
        result.dryRun = { skipped: noSbatchWhy };
      } else if (!jpAfter.partition) {
        result.dryRun = { skipped: jpAfter.why };
      } else {
        try {
          dry = await dryRun({ pkgRoot, agentDir, cfg: effAfter, loaded, sbatch: sbatchPath, partition: jpAfter.partition, env, python });
          result.dryRun = dry;
          say(describeDryRun(dry), dry.stopped ? "warning" : "info");
        } catch (e) { say(`molagent:init: the dry run failed: ${e?.message ?? e}.`, "warning"); }
      }
    }
    const after = await toolStates(pkgRoot, effAfter, replay ? { env: { PATH: "" }, elsewhere, agentDir } : { env, agentDir });
    if (checkRes) applyChecks({ result: checkRes, toolDefs: tools, cfg: effAfter, states: after });
    try {
      writeStatus(agentDir, buildStatus({ pkgRoot, tools: after, skills, loaded: loadedNames, work, previous: readStatus(agentDir), versions,
                                          lastCheck: checkRes ? { date: checkRes.ended, cluster: checkRes.cluster ?? null, used: true, why: null } : null }));
    } catch (e) { say(`molagent: the status file could not be written (${e?.message ?? e}).`, "warning"); }
    // molagent sends its jobs through SLURM only: with another scheduler (and jobs not run here), a skill that requires a
    // program that runs only in a job (tools/<id>.md runs: job) cannot run, whatever that program's state
    const jobOnly = kind !== "slurm" && kind !== "none" && get(effAfter, "runner.mode") !== "local"
      ? new Set(tools.filter(t => routeOf(t).runs === "job").map(t => t.id)) : new Set();
    const ss = skillStates(loaded, after).map(x => {
      const inJob = x.requires.filter(id => jobOnly.has(id));
      return inJob.length ? { ...x, state: "blocked", inJob } : x;
    });
    const ready = ss.filter(s => s.state === "ready").map(s => s.name);
    const waiting = ss.filter(s => s.state !== "ready");
    const afterBy = new Map(after.map(t => [t.id, t]));
    const S = [result.status === "written"
      ? `molagent:init saved ${file}${result.backup ? `; the file as it was before is in ${result.backup}` : " (there was no file before, so there is no backup)"}. Where each value came from: ${initPath(agentDir)}.`
      : `molagent:init changed nothing in ${file}.`];
    if (result.status === "written") S.push(...foundPart);
    S.push(`Skills ready (${ready.length} of ${loaded.length} loaded): ${list(ready)}.`);
    const needs = x => [...(x.waiting_for.length ? [x.waiting_for.join(", ")] : []),
                        ...(x.inJob ? [`SLURM: ${x.inJob.join(", ")} ${x.inJob.length === 1 ? "runs" : "run"} only in a job, and molagent sends jobs through SLURM only`] : [])].join("; ");
    if (waiting.length) S.push(`Skills waiting (${waiting.length}): ${waiting.map(s => `${s.name} (needs ${needs(s)})`).join(", ")}.`);
    const missing = needed.filter(n => BLOCKING.has(afterBy.get(n.tool.id)?.state));
    for (const n of missing) {
      const t = afterBy.get(n.tool.id);
      const ks = keyList(keysOf(n.tool));
      S.push(`- ${n.tool.name} (${n.tool.id}) is ${t.state}: ${ks.length ? `config key ${ks.join(" or ")}` : "no config key of its own"}; needed by ${forSkills(n)}; guide ${guide(n.tool)}.`);
    }
    // the optional programs not asked (no gate, or Later): each with its config key, unless named just above
    for (const n of optSkipped.filter(x => !missing.includes(x) && !BLOCKING.has(afterBy.get(x.tool.id)?.state) && afterBy.get(x.tool.id)?.state !== "found" && afterBy.get(x.tool.id)?.state !== "configured")) {
      const t = afterBy.get(n.tool.id);
      S.push(`- ${n.tool.name} (${n.tool.id}) is not set (${t?.state ?? "not known"}): config key ${keyList(keysOf(n.tool)).join(" or ")}; optional for ${n.skills.join(", ")} (only some of their modes start it); guide ${guide(n.tool)}.`);
    }
    if (replay) S.push(REPLAY_NOTE);
    if (result.dryRun?.skipped) S.push(`The dry run (sbatch --test-only) was not tried: ${result.dryRun.skipped}.`);
    if (result.dryRun?.stopped) S.push(`The dry run stopped: ${result.dryRun.stopped}.`);
    // a default partition that is also avoided: no job of molagent goes there
    const dpAfter = get(effAfter, "runner.slurm.default_partition");
    if (slurm && isAvoided(effAfter, dpAfter)) {
      S.push(`runner.slurm.default_partition is ${dpAfter}, which runner.slurm.avoid_partitions also lists: no job of molagent goes there, and a job without a partition of its own is blocked. Run /molagent:init again and pick another partition, or remove it from the list.`);
    }
    if (checkNote && !checkRes) S.push(`The check of the programs: ${checkNote}.`);
    if (forUser.length) S.push(`Your file ${userFile} has no ${forUser.join(", ")}: /molagent:init on your file measures them.`);
    if (answersNow && Object.values(answersNow).some(a => a.answer === lab.not_installed)) {
      S.push(`Not installed here, by your answer: ${Object.entries(answersNow).filter(([, a]) => a.answer === lab.not_installed).map(([k2]) => k2.slice(8)).join(", ")}.`);
    }
    if (sharedSkipped.length) {
      S.push(`Not asked: ${sharedSkipped.map(t => t.name).join(", ")}: found through LigParGen's conda keys (${SHARED_KEYS.join(", ")}), and you left LigParGen unset.`);
    }
    const canReload = typeof o.reload === "function";
    // what init cannot settle by itself goes to the model, in one message after the summary
    const items = openItems({ ev, links, places: placesLeft, short: shortFile, readmeOf: join(site, "README.md") });
    if (items.length) {
      const listFile = items.length > ITEMS_MAX ? writeAllItems(agentDir, items) : null;
      result.openItems = { items, text: openItemsText(items, { listFile, ask: o.askTool === false ? "text" : "tool" }), listFile };
      const named = items.slice(0, ITEMS_MAX).map(it => (it.line ? `${it.file} line ${it.line}` : it.file)).join(", ");
      const more = items.length > ITEMS_MAX ? `, and ${items.length - ITEMS_MAX} more (listed in ${result.openItems.listFile})` : "";
      S.push(`Open items (${items.length}): ${named}${more}; the model asks you about ${items.length > ITEMS_MAX ? `the first ${ITEMS_MAX}, then offers the others` : "each"}${canReload && result.status === "written" ? " after the reload" : ""}.`);
    }
    S.push(canReload ? "The session reloads now, so it uses the new config." : "Run /reload to use the new config.");
    // where the user corrects or adds anything, last
    S.push(fill(Q.summary.last, { file, site: siteDir(agentDir) + "/" }));
    say(S.join("\n"));
    if (items.length) {
      if (canReload && result.status === "written") writePending(agentDir, result.openItems.text);
      else if (typeof o.handOff === "function") await o.handOff(result.openItems.text);
    }
    if (canReload && result.status === "written") {
      try { await o.reload(); } catch (e) { say(`molagent: the reload failed (${e?.message ?? e}); run /reload.`, "warning"); }
    }
    return result;
  } catch (e) {
    if (e instanceof Stop) {
      // a check job already submitted goes on: its result is measured facts only, read at the next session start
      const cj = result.checkJob && !result.checkStates && result.checkJob.wait?.state !== "failed" ? result.checkJob : null;
      say("molagent:init stopped: nothing was written." + (cj ? ` The check job ${cj.id}, submitted before, goes on (its files: ${cj.dir}); ` +
          "its result holds only what it measured, and the next session start reads it and says what it changed." : ""));
      return { ...result, status: "stopped" };
    }
    throw e;
  }
}

// ─── one value the model asked the user about (the tool molagent_config_write) ───────────────────────────────

/** A value as the model gives it: JSON (a number, true, a list, a quoted string), else the text as a string. */
export function parseValue(text) {
  const t = String(text ?? "").trim();
  try { return JSON.parse(t); } catch { return t; }
}

// ─── the keys that control a guard, and the keys whose value molagent runs ───────────────────────────────────
// From extension/loginguard.ts (G5), extension/guards.ts (G3, G3b, G3c), extension/preflight.ts and extension/config.ts.
// dir(old, new): what the change does to the guard: "off", "weaker", "stricter", "on", or null (no change in it).

const numDir = (higherIsWeaker) => (a, b) => {
  const x = Number(a), y = Number(b);
  if (!Number.isFinite(x) || !Number.isFinite(y) || x === y) return Number.isFinite(y) ? null : "changes";
  return (y > x) === higherIsWeaker ? "weaker" : "stricter";
};
const listOf = v => (Array.isArray(v) ? v.filter(x => typeof x === "string") : []);
const cmdSet = v => typeof v === "string" && v.trim() !== "";

export const GUARD_KEYS = [
  { key: "cluster.login_node_compute_policy", guard: "G5, the login-node budget",
    dir: (a, b) => (b === "off" && a !== "off" ? "off" : a === "off" && b !== "off" ? "on" : null) },
  { key: "cluster.login_node_cpu_seconds", guard: "G5, the login-node budget (CPU seconds a process may use)", dir: numDir(true) },
  { key: "cluster.login_node_reserve_mb", guard: "G5, the login-node budget (memory kept free)", dir: numDir(false) },
  { key: "cluster.login_node_max_busy_python", guard: "G5, the login-node budget (busy python processes)", dir: numDir(true) },
  { key: "cluster.login_node_python_stdlib_only", guard: "G5's rule for python on the login node",
    dir: (a, b) => (a !== false && b === false ? "weaker" : a === false && b !== false ? "stricter" : null) },
  { key: "cluster.scheduler", guard: "G3, G3b and G5 (they apply only with a scheduler)",
    dir: (a, b) => (b === "none" && a !== "none" ? "off" : a === "none" && b !== "none" ? "on" : null) },
  { key: "runner.mode", guard: "G3 and G3b (they apply only to SLURM jobs)",
    dir: (a, b) => (b === "local" && a !== "local" ? "off" : a === "local" && b !== "local" ? "on" : null) },
  ...["allocation_cmd", "limits_cmd", "queue_cmd"].map(k => ({ key: `cluster.preflight.${k}`, guard: "G3, the preflight before a submission",
    dir: (a, b) => (cmdSet(a) && !cmdSet(b) ? "weaker" : !cmdSet(a) && cmdSet(b) ? "stricter" : a !== b ? "changes" : null) })),
  { key: "cluster.preflight.tight_headroom_fraction", guard: "G3, the preflight (when it says TIGHT)", dir: numDir(false) },
  { key: "cluster.accounts", guard: "G3b, a submission without an account",
    dir: (a, b) => { const x = listOf((a ?? []).map?.(e => e?.name)), y = listOf((b ?? []).map?.(e => e?.name));
                     if (x.length && !y.length) return "off"; if (!x.length && y.length) return "on"; return x.length === y.length ? null : y.length < x.length ? "weaker" : "stricter"; } },
  { key: "runner.slurm.avoid_partitions", guard: "G3c, the partitions never to use",
    dir: (a, b) => { const x = listOf(a), y = listOf(b);
                     if (x.length && !y.length) return "off"; if (!x.length && y.length) return "on";
                     if (x.some(p => !y.includes(p))) return "weaker"; if (y.some(p => !x.includes(p))) return "stricter"; return null; } },
];

/** A value molagent runs as a program or a command: the key matches. */
export const RUN_KEYS = [/^runner\.slurm\.submitter$/, /^binaries\./, /^cluster\.preflight\.(allocation|limits|queue)_cmd$/];

const DIR_WORDS = { off: "turns it OFF", weaker: "makes it WEAKER", stricter: "makes it stricter", on: "turns it on", changes: "changes it" };

/**
 * What writing value at key does to each guard: [{ key, guard, dir, text }]. old: the value in effect now (the
 * effective config, the package's default included); the key may be a guard key, inside one, or hold some.
 */
export function guardEffects(key, oldEff, value) {
  const out = [];
  for (const g of GUARD_KEYS) {
    let a, b;
    if (g.key === key) { a = oldEff; b = value; }
    else if (g.key.startsWith(key + ".")) { const rest = g.key.slice(key.length + 1); a = get(isObj(oldEff) ? oldEff : {}, rest); b = get(isObj(value) ? value : {}, rest); }
    else continue;
    const d = g.dir(a, b);
    if (d) out.push({ key: g.key, guard: g.guard, dir: d, text: `This change ${DIR_WORDS[d]}: ${g.guard} (${g.key}: ${a === undefined ? "not set" : show(a)} becomes ${b === undefined ? "not set" : show(b)}).` });
  }
  return out;
}

/** The confirm of the tool molagent_config_write, in molagent's own words only (never the model's). */
export function configChangeText({ file, key, value, meaning, effective, higher, backups, base = null }) {
  const L = [];
  // a guard is judged where the written file is in effect: base (the user's file, else the package's default) when a
  // higher file keeps its own value in this project, else the value in effect now
  for (const g of guardEffects(key, (base ?? effective)?.value, value)) L.push(`GUARD: ${g.text}`);
  // a module key is loaded, not run: module load <value>
  if (/_module$/.test(key) && typeof value === "string") L.push(`RUN: molagent will load this module: module load ${value} (${key}).`);
  else if (RUN_KEYS.some(re => re.test(key))) L.push(`RUN: molagent will run this value: ${show(value)} (${key}), as a program or command of its own.`);
  L.push(`File: ${file}; a dated copy of it goes to ${backups} first.`);
  L.push(`Key: ${key}: ${meaning || "the schema gives no description"}.`);
  const from = effective?.layer ? ` (from ${effective.layer === "package" ? "the package's default" : `the ${effective.layer} file ${effective.file}`})` : "";
  L.push(`In effect now: ${effective?.value === undefined ? "not set" : show(effective.value)}${from}.`);
  L.push(`New value: ${show(value)}.`);
  if (higher) {
    L.push(`In this project the ${higher.layer} file ${higher.file} sets ${key} to ${show(higher.value)}; that value stays in effect in this project after this write.`);
    const bfrom = base?.layer === "user" ? `your file ${file}` : "the package's default";
    L.push(`Everywhere else now: ${base?.value === undefined ? "not set" : show(base.value)} (from ${bfrom}); this write changes it there.`);
  }
  L.push("The model asked for this change; its question and the answer it reports are kept in init.json as the model's.");
  return L.join("\n");
}

/**
 * Write one config value after the user's yes, through init's writer: the confirm (configChangeText) shows the file,
 * the key and its meaning, the value in effect now with its source, the new value, first what the change does to a
 * guard, and a line for a value molagent runs; then the backup, the text-keeping write, and init.json records the key
 * with the model's question and answer, marked as the model's. check(): the config's warnings; the warnings the write
 * adds (after against before) put the file back as it was. by "user": the user answered molagent's own dialog (no
 * model in between), and init.json records it so. Returns { status: "written" | "unchanged" | "stopped" |
 * "refused", why?, backup?, higher? }.
 */
export async function writeConfigValue({ agentDir, file, key, value, question, answer: ans, source = null, confirm, check = null, now = new Date(),
                                         meaning = null, effective = null, higher = null, packageDefault = undefined, by = "model" }) {
  const { date, stamp } = stamps(now);
  const bad = unsafeKey(key);
  if (bad) return { status: "refused", why: `${key} has the segment "${bad}", which molagent never writes` };
  const cur = readConfigFile(file);
  if (cur.error) return { status: "refused", why: `${file}: ${cur.error}` };
  if (!/^[a-z_]+(\.[A-Za-z0-9_.-]+)+$/.test(key)) return { status: "refused", why: `${key} is not a key of molagent.json` };
  const b = blockedPath(cur.obj, key);
  if (b) return { status: "refused", why: `${b.at} is ${show(b.value)}, not an object, so ${key} cannot be written inside it` };
  const old = get(cur.obj, key);
  if (old !== undefined && sameValue(old, value)) return { status: "unchanged", higher };
  const eff = effective ?? { value: old, layer: old === undefined ? null : "user", file };
  // where this file is in effect (every folder without a higher file): its value, else the package's default
  const base = higher ? (old !== undefined ? { value: old, layer: "user", file } : { value: packageDefault, layer: "package", file: null }) : null;
  const msg = configChangeText({ file, key, value, meaning, effective: eff, higher, backups: backupDir(agentDir), base });
  const warnBefore = check ? await check() : [];
  const yes = await confirm("molagent: a config value", msg);
  if (!yes) return { status: "stopped" };
  const at = readConfigFile(file);
  if (at.error || at.raw !== cur.raw) return { status: "refused", why: `${file} changed meanwhile; nothing was written` };
  let backup = null;
  try {
    // the backup is checked against the file before, as runInit's is; the write goes through a temporary file
    if (at.raw !== null) backup = backupFile(agentDir, file, at.raw, "molagent", stamp);
    let text;
    if (at.raw === null) { const o2 = {}; setIn(o2, key, value); text = JSON.stringify(o2, null, 2) + "\n"; }
    else text = setKeyPaths(at.raw, { [key]: value });
    writeAtomic(file, text);
  } catch (e) {
    return { status: "refused", why: `${file} could not be written: ${e?.message ?? e}${backup ? `; the file as it was is in ${backup}` : ""}`, backup };
  }
  // only a warning this write adds puts the file back
  const added = check ? (await check()).filter(w => !warnBefore.includes(w)) : [];
  if (added.length) {
    if (at.raw === null) rmSync(file, { force: true }); else writeAtomic(file, at.raw);
    if (backup) rmSync(backup, { force: true });
    return { status: "refused", why: `the config would not load cleanly (${added.join("; ")}); the file is as it was` };
  }
  const next = readRecord(agentDir);
  const f = next.files[file] ?? { keys: {}, answers: {} };
  const given = by === "user" ? { kind: "user", question, answer: String(ans), given_by: "the user, in molagent's own dialog" }
    : { kind: "model", question, answer: String(ans), given_by: "the model (its question and the answer it reports); the user's yes in molagent's confirm" };
  f.keys = { ...(f.keys ?? {}), [key]: { value, date, source: { ...given,
             ...(source ? { found: { kind: "document", text: source } } : {}) } } };
  next.files[file] = f;
  writeAtomic(initPath(agentDir), JSON.stringify(next, null, 2) + "\n");
  return { status: "written", backup, higher };
}
