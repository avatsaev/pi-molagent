/**
 * molagent — loginguard.ts  (RULE #0, guard G5)
 *
 * The login node is protected by a budget, not by a question.
 *
 * Why it changed
 * ──────────────
 * G5 used to open a confirm dialog whenever a python command line named
 * numpy, rdkit, … Nobody is always there to answer it, so work stood still for
 * days. It also judged words, not load: `python3 script.py` with the imports
 * inside the file went through unseen, and `sbatch --wrap "python3 -c 'import
 * numpy'"`, which runs on a compute node, was stopped.
 *
 * What the site already does (measured on the puma login node junonia):
 * every user's processes share one cgroup capped at 0.5 core and 2 GB, and each
 * process gets 2 h of CPU. Other users are protected from us by that. What an
 * agent can still hurt is the user's own pi sessions, which live in the same
 * 2 GB, and the site's goodwill.
 *
 * What G5 does, for every bash and bg_start command on a login node
 * ─────────────────────────────────────────────────────────────────
 *   1. BLOCK parallel fan-out: python or a compute program sent to the
 *      background (&, nohup, setsid, disown), `xargs -P N` with N ≠ 1, GNU
 *      parallel. This is the 2026-04-09 incident (55 forked python processes).
 *   2. BLOCK a python / compute command when there is no room for it: free
 *      memory in the user's cgroup below the reserve, or already
 *      `login_node_max_busy_python` busy python processes of this user.
 *   3. Otherwise RUN it inside a budget put in front of the command: a CPU-time
 *      limit per process (ulimit -t, no core dump), nice 10, and
 *      oom_score_adj 1000 so that when memory runs out the command is killed
 *      first, not a pi session.
 *
 * A block, or a command killed by the budget, tells the MODEL to write the
 * work into a job script file, submit that file itself and carry on. Nobody is
 * asked; nothing waits.
 *
 * G5 is off when the policy is "off", when there is no scheduler
 * (scheduler "none": a desktop, not a login node), or when pi itself runs
 * inside a batch job of any scheduler (a variable of lib/job_env.json set:
 * that is a compute node).
 */

import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { getPkgRoot } from "./paths.js";

export interface LoginBudget {
  /** CPU seconds one process may use before it is stopped. */
  cpuSeconds:    number;
  /** Free memory (MB) the user's cgroup must keep for the pi sessions. */
  reserveMb:     number;
  /** Busy python processes of this user at which new python goes to SLURM. */
  maxBusyPython: number;
}

export interface LoginRoom {
  /** Free memory in the user's cgroup (or the machine) in MB; null if unknown. */
  freeMb:     number | null;
  /** Python processes of this user that are busy (CPU or memory). */
  busyPython: number;
}

export interface LoginVerdict {
  block:    boolean;
  reason?:  string;
  /** The command to run instead of the original (budget prefix added). */
  command?: string;
}

/** Marker of the budget line; tool_result uses it to recognise a wrapped command. */
export const BUDGET_MARK = "# molagent login budget";

const num = (v: unknown, d: number) =>
  typeof v === "number" && Number.isFinite(v) && v > 0 ? v : d;

export function budgetOf(cfg: any): LoginBudget {
  const c = cfg?.cluster ?? {};
  return {
    cpuSeconds:    num(c.login_node_cpu_seconds,     60),
    reserveMb:     num(c.login_node_reserve_mb,      300),
    maxBusyPython: num(c.login_node_max_busy_python, 2),
  };
}

/** A variable that means "inside a batch job"; `with` must be set too (SGE's JOB_ID is a common name). */
export interface JobVar { scheduler: string; var: string; with?: string }

const jobVarsCache = new Map<string, JobVar[]>();

/**
 * The job variables of every scheduler, from lib/job_env.json: the one list, which lib/probe.py reads
 * too. The package is pkgRoot, else this file's own, else $MOLAGENT_PKG_ROOT (a copy of extension/ outside
 * its package, as the acceptance suite makes). A list that cannot be read is empty: G5 then stays on.
 */
export function readJobVars(pkgRoot?: string): JobVar[] {
  const roots = [pkgRoot, getPkgRoot(), process.env.MOLAGENT_PKG_ROOT].filter((r): r is string => !!r);
  for (const root of roots) {
    const file = join(root, "lib", "job_env.json");
    if (jobVarsCache.has(file)) return jobVarsCache.get(file)!;
    if (!existsSync(file)) continue;
    try {
      const list = (JSON.parse(readFileSync(file, "utf8")).job_vars ?? [])
        .filter((j: any) => j && typeof j.var === "string") as JobVar[];
      jobVarsCache.set(file, list);
      return list;
    } catch { /* try the next root */ }
  }
  return [];
}

/** The scheduler whose job this process runs in, from the environment, or null. */
export function insideJob(env: NodeJS.ProcessEnv = process.env, vars: JobVar[] = readJobVars()): string | null {
  for (const j of vars) {
    if (env[j.var] && (!j.with || env[j.with] !== undefined)) return j.scheduler;
  }
  return null;
}

export function loginGuardActive(cfg: any, env: NodeJS.ProcessEnv = process.env, vars: JobVar[] = readJobVars()): boolean {
  const cluster = cfg?.cluster ?? {};
  if (cluster.login_node_compute_policy === "off") return false;
  if (cluster.scheduler === "none") return false;
  if (insideJob(env, vars)) return false;
  return true;
}

// ─── reading the command ──────────────────────────────────────────────────────

/**
 * The part of a command the shell runs HERE. Heredoc bodies are dropped (a job
 * script being written is not run), `bash -c '…'` is opened up (it is run), and
 * other quoted strings are emptied (sbatch --wrap "…" runs elsewhere; awk and
 * sed programs are full of & and | that mean nothing to the shell).
 */
export function runnablePart(cmd: string): string {
  const out: string[] = [];
  let end: string | null = null;
  for (const line of cmd.split("\n")) {
    if (end !== null) {
      if (line.replace(/^\t+/, "").trim() === end) end = null;
      continue;
    }
    const m = line.match(/(?<!<)<<(?!<)-?\s*(['"]?)([A-Za-z_][A-Za-z0-9_]*)\1/);
    if (m) end = m[2];
    out.push(line);
  }
  return out.join("\n")
    .replace(/\b(?:ba)?sh\s+-c\s+'([^']*)'/g, " $1 ")
    .replace(/\b(?:ba)?sh\s+-c\s+"((?:[^"\\]|\\.)*)"/g, " $1 ")
    .replace(/'[^']*'/g, "''")
    .replace(/"(?:[^"\\]|\\.)*"/g, '""');
}

/** Python, or a program that computes rather than inspects. */
const COMPUTE =
  /(^|[\s;|&(`\/])(python[0-9.]*|ipython|lmp\w*|mpirun|mpiexec|obabel|g16|g09|apptainer|singularity|Rscript|julia|matlab)(?=[\s;|&)`]|$)/m;

const XARGS_P      = /\bxargs\b[^\n;|]*?(?:-P\s*|--max-procs[=\s]*)(\d+)/;
const GNU_PARALLEL = /(^|[\s;|&(])parallel\s/m;
const LONE_AMP     = /(?<![&>|<])&(?![&>])/;            // `cmd &`, not && 2>&1 &> |&
const DETACH       = /(^|[\s;|&(])(nohup|setsid|disown)\b/m;

export function isCompute(cmd: string): boolean {
  return COMPUTE.test(runnablePart(cmd));
}

/** Why this command fans out in parallel, or null. */
export function fanOut(cmd: string): string | null {
  const run = runnablePart(cmd);
  const x = run.match(XARGS_P);
  if (x && x[1] !== "1") return `xargs -P ${x[1]}`;
  if (GNU_PARALLEL.test(run)) return "GNU parallel";
  if (COMPUTE.test(run) && (LONE_AMP.test(run) || DETACH.test(run))) {
    return "a python/compute process sent to the background";
  }
  return null;
}

// ─── measuring the room ───────────────────────────────────────────────────────

function cgroupFreeMb(): number | null {
  try {
    const rel = readFileSync("/proc/self/cgroup", "utf8")
      .split("\n").find(l => l.startsWith("0::"))?.slice(3).trim();
    if (rel) {
      let dir = join("/sys/fs/cgroup", rel);
      while (dir.startsWith("/sys/fs/cgroup/")) {
        try {
          const max = readFileSync(join(dir, "memory.max"), "utf8").trim();
          if (max !== "max") {
            const cur  = Number(readFileSync(join(dir, "memory.current"), "utf8").trim());
            const stat = readFileSync(join(dir, "memory.stat"), "utf8");
            const inactive = Number(stat.match(/^inactive_file (\d+)/m)?.[1] ?? 0);
            return Math.round((Number(max) - (cur - inactive)) / 1048576);
          }
        } catch { /* no memory controller at this level */ }
        dir = dirname(dir);
      }
    }
  } catch { /* not Linux cgroup v2 */ }
  try {
    const kb = readFileSync("/proc/meminfo", "utf8").match(/^MemAvailable:\s+(\d+)/m)?.[1];
    return kb ? Math.round(Number(kb) / 1024) : null;
  } catch {
    return null;
  }
}

/** Python processes of this user using >10 % of a core on average, or >300 MB. */
function countBusyPython(): number {
  const uid = process.getuid?.();
  if (uid === undefined) return 0;
  let n = 0;
  try {
    const hz     = 100;  // USER_HZ, 100 on every Linux this runs on
    const uptime = Number(readFileSync("/proc/uptime", "utf8").split(" ")[0]);
    for (const pid of readdirSync("/proc")) {
      if (!/^\d+$/.test(pid)) continue;
      try {
        const comm = readFileSync(`/proc/${pid}/comm`, "utf8").trim();
        if (!/^python[0-9.]*$/.test(comm)) continue;
        if (statSync(`/proc/${pid}`).uid !== uid) continue;
        const s   = readFileSync(`/proc/${pid}/stat`, "utf8");
        const f   = s.slice(s.lastIndexOf(")") + 2).split(" ");   // f[0] = field 3
        const cpu = (Number(f[11]) + Number(f[12])) / hz;          // utime + stime
        const age = uptime - Number(f[19]) / hz;                   // starttime
        const rssMb = Number(f[21]) * 4096 / 1048576;
        if ((age > 0 && cpu / age > 0.1) || rssMb > 300) n++;
      } catch { /* process ended while reading */ }
    }
  } catch { /* no /proc */ }
  return n;
}

export function readRoom(): LoginRoom {
  return { freeMb: cgroupFreeMb(), busyPython: countBusyPython() };
}

// ─── the verdict ──────────────────────────────────────────────────────────────

/**
 * What the model does instead: write the command into a job script file and submit that file, with the
 * account, partition and qos of molagent.json. Never the command itself on the submit line: this site's
 * sbatch may be a wrapper that splits a wrapped string again and runs parts of it here.
 */
function slurmHint(cfg: any): string {
  const s = cfg?.runner?.slurm ?? {};
  const submit = typeof s.submitter === "string" && s.submitter ? s.submitter : "sbatch";
  const lines = [
    s.account           ? `#SBATCH --account=${s.account}`             : null,
    s.default_partition ? `#SBATCH --partition=${s.default_partition}` : null,
    s.qos               ? `#SBATCH --qos=${s.qos}`                     : null,
  ].filter(Boolean);
  const site = lines.length
    ? `${lines.join(", ")} (the account, partition and qos of molagent.json)`
    : "the account, partition and qos of molagent.json (none is set there, so leave those lines out)";
  return `Do not ask the user and do not retry it on the login node. Submit it as a ` +
    `batch job yourself: the skill's own job script if it has one; otherwise write the command ` +
    `into a job script file with ${site} and #SBATCH --ntasks=1, --mem=4G, --time=00:30:00, ` +
    `and submit that file (\`${submit} <file>\`), never the command itself on the ${submit} line. ` +
    `Wait for it, and carry on with the result.`;
}

/** The budget line put in front of a command. One line, so the original stays readable. */
export function budgetPrefix(b: LoginBudget): string {
  return `{ ulimit -St ${b.cpuSeconds}; ulimit -Ht ${b.cpuSeconds + 10}; ulimit -c 0; ` +
    `echo 1000 >/proc/self/oom_score_adj; renice -n 10 -p $$; } >/dev/null 2>&1  ${BUDGET_MARK}\n`;
}

export function judgeLoginCommand(
  cmd: string, cfg: any, room: () => LoginRoom = readRoom,
): LoginVerdict {
  const b = budgetOf(cfg);

  const fan = fanOut(cmd);
  if (fan) {
    return { block: true, reason:
      `RULE #0: ${fan} on the login node. Parallel work on the login node is what ` +
      `hung it for everyone on 2026-04-09. Run the items in one SLURM job (a loop ` +
      `inside the job, or a job array). ` + slurmHint(cfg) };
  }

  if (isCompute(cmd)) {
    const r = room();
    if (r.freeMb !== null && r.freeMb < b.reserveMb) {
      return { block: true, reason:
        `RULE #0: only ${r.freeMb} MB of memory is left for this user on the login ` +
        `node (the pi sessions need ${b.reserveMb} MB). ` + slurmHint(cfg) };
    }
    if (r.busyPython >= b.maxBusyPython) {
      return { block: true, reason:
        `RULE #0: this user already has ${r.busyPython} busy python processes on the ` +
        `login node (limit ${b.maxBusyPython}). ` + slurmHint(cfg) };
    }
  }

  return { block: false, command: budgetPrefix(b) + cmd };
}

/** Text appended to a result when the budget stopped the command; null otherwise. */
export function budgetKillNote(output: string, cfg: any): string | null {
  const code = /exited with code (\d+)/.exec(output)?.[1];
  const hit  = code === "152" || code === "137" ||
               /CPU time limit exceeded|\bKilled\b/.test(output);
  if (!hit) return null;
  const b = budgetOf(cfg);
  return `[molagent RULE #0] The login-node budget stopped this command ` +
    `(${b.cpuSeconds} s of CPU per process, or memory ran out). It is too heavy ` +
    `for the login node. ` + slurmHint(cfg);
}
