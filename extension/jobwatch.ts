/**
 * jobwatch — notice when a submitted job finishes, without being asked.
 *
 * A skill submits, prints a job id, and the session goes quiet. Until now the
 * only way to learn the outcome was to type `qstat` and tell the agent what it
 * said, which makes a person the polling loop.
 *
 * So: remember the ids OUR skills submit, ask the scheduler every 10 s, and
 * when one reaches a terminal state push a message into the session with
 * triggerTurn, which wakes the agent to report it. Nothing else changes — no
 * skill is touched and no output moves.
 *
 * Three things this deliberately does NOT do:
 *
 *   - watch everything under the username. Only ids captured from this
 *     package's own submissions are tracked, so a job someone submitted by
 *     hand in another terminal is not this session's business.
 *   - speak while a job is merely progressing. PENDING -> RUNNING is a status
 *     bar, not news; it goes to the UI and never wakes the agent.
 *   - outlive the work. The timer is unref'd so it cannot hold the process
 *     open, and it stops itself the moment the last job is accounted for.
 */

import { execFileSync } from "node:child_process";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { scriptSkill } from "./paths.js";

const POLL_MS = 10_000;

/** States the scheduler will not move a job out of. */
const TERMINAL = new Set([
  "COMPLETED", "FAILED", "CANCELLED", "TIMEOUT",
  "OUT_OF_MEMORY", "NODE_FAIL", "PREEMPTED", "BOOT_FAIL", "DEADLINE",
]);

/** `JOB=123` is what opls.sh and lammps.sh print; the packer relays sbatch's
 *  own wording. Both are this package announcing something it just submitted. */
const ID_PATTERNS = [
  /^JOB=(\d+)\s*$/gm,
  /Submitted batch job (\d+)/g,
];

/** Only commands that ran one of this package's entry points count: they name
 *  $MOLAGENT_PKG_ROOT or $MOLAGENT_SKILLS, or run <known skill>/scripts/ by any
 *  path (the view, packs/..., a user's copy), as G2 reads them. A bare sbatch
 *  typed by hand is someone else's job and stays untracked. */
const OURS = /MOLAGENT_PKG_ROOT|MOLAGENT_SKILLS|pack\.py/;
function isOurs(cmd: string, names: readonly string[]): boolean {
  return OURS.test(cmd) || scriptSkill(cmd, names) !== null;
}

interface Job {
  id: string;
  what: string;      // short human label, e.g. "lammps-run"
  state: string;     // last state seen
  announced: boolean;
}

function labelFor(cmd: string, names: readonly string[]): string {
  if (/lammps\.sh/.test(cmd)) return "lammps-run";
  if (/opls\.sh/.test(cmd))   return "forcefield-opls";
  if (/pack\.py/.test(cmd))   return "solvent-pack";
  return scriptSkill(cmd, names) ?? "job";
}

function run(bin: string, args: string[]): string {
  try {
    return execFileSync(bin, args, {
      encoding: "utf-8",
      timeout: 8_000,
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return "";
  }
}

/** Live states, by id, for jobs the queue still knows about. */
function queueStates(ids: string[]): Map<string, string> {
  const out = new Map<string, string>();
  if (!ids.length) return out;
  const text = run("squeue", ["-h", "-j", ids.join(","), "-o", "%i|%T"]);
  for (const line of text.split("\n")) {
    const [id, state] = line.trim().split("|");
    if (id && state) out.set(id.trim(), state.trim());
  }
  return out;
}

/** A job the queue has forgotten has ended; sacct knows how. */
function finalState(id: string): string {
  const text = run("sacct", ["-j", id, "-o", "State", "-P", "-n"]);
  const first = text.split("\n")[0]?.trim().split(" ")[0] ?? "";
  // sacct goes quiet for a moment right after a job leaves the queue. Saying
  // nothing is better than announcing a state that is only missing accounting.
  return first || "";
}

export interface JobWatch {
  /** Record any ids this command's output announced. */
  noteResult(cmd: string, output: string): void;
  /** How many jobs are still being followed. */
  pending(): number;
  stop(): void;
}

/** names: the package's skill names, read at each command (the view may be rebuilt). */
export function createJobWatch(pi: ExtensionAPI, notify?: (m: string) => void,
                               names: () => readonly string[] = () => []): JobWatch {
  const jobs = new Map<string, Job>();
  let timer: ReturnType<typeof setInterval> | null = null;

  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  function start() {
    if (timer) return;
    timer = setInterval(poll, POLL_MS);
    // Never a reason for this to keep the process alive.
    (timer as any).unref?.();
  }

  function poll() {
    try { pollOnce(); }
    catch (e: any) { notify?.(`job watch error: ${e?.message ?? e}`); }
  }

  function pollOnce() {
    const live = [...jobs.values()].filter(j => !j.announced);
    if (!live.length) { stop(); return; }

    const states = queueStates(live.map(j => j.id));

    for (const job of live) {
      const queued = states.get(job.id);

      if (queued) {
        // Still in the queue. A change here is progress, not news: it reaches
        // the UI and never wakes the agent.
        if (queued !== job.state) {
          job.state = queued;
          notify?.(`${job.what} ${job.id}: ${queued}`);
        }
        continue;
      }

      // Gone from the queue — ask accounting what happened.
      const done = finalState(job.id);
      if (!done) continue;               // accounting lagging; try next tick
      if (!TERMINAL.has(done)) { job.state = done; continue; }

      job.state = done;
      job.announced = true;

      const ok = done === "COMPLETED";
      notify?.(`job ${job.id} ${done} — telling the agent`);
      pi.sendMessage(
        {
          customType: "molagent-job",
          content:
            `Job ${job.id} (${job.what}) ${ok ? "finished" : "ended " + done}.\n\n` +
            `Nobody asked for this — the scheduler reported it and you were told.\n` +
            `Check the run's own status command and report what it says: the ` +
            `outcome, and where the result is. Do not re-submit anything.` +
            (ok ? "" : `\nIt did not succeed, so say so plainly and name the log.`),
          display: true,
        },
        { triggerTurn: true },
      );
    }

    if (![...jobs.values()].some(j => !j.announced)) stop();
  }

  return {
    noteResult(cmd, output) {
      if (!isOurs(cmd, names())) return;
      const what = labelFor(cmd, names());
      for (const re of ID_PATTERNS) {
        re.lastIndex = 0;
        let m: RegExpExecArray | null;
        while ((m = re.exec(output))) {
          const id = m[1];
          if (jobs.has(id)) continue;
          jobs.set(id, { id, what, state: "SUBMITTED", announced: false });
          // Visible on purpose. Built silent, this could fail at capture or at
          // delivery and look identical from the outside; saying so at capture
          // separates the two without guessing.
          notify?.(`watching ${what} job ${id}`);
          start();
        }
      }
    },
    pending() {
      return [...jobs.values()].filter(j => !j.announced).length;
    },
    stop,
  };
}
