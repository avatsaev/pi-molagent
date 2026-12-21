// after_skill.mjs — the question after a skill's work: when a skill's work counts, and what each answer keeps.
// Plain Node (ESM, node: modules only). The extension (extension/afterskill.ts) feeds it every bash result and the
// job watch's messages, and asks at agent_settled; the tests drive it the same way with scripted answers.
//
// A skill's work counts when a script of that skill ran in this agent run and reached a result:
//   - the command runs <skill>/scripts/<file> (as the program, or after python, bash, sh, node, perl, Rscript), its
//     exit is 0, it printed no NEED line, and
//   - its last STATE= value is a final one (not SUBMITTED, RUNNING, PENDING, QUEUED, PREPARING, WAITING, NEEDS_*), or
//     it printed none and a file the command or its output names was written while it ran;
//   - a script that announced a job (JOB=<id>, "Submitted batch job <id>") counts when the job watch reports that job
//     ended ("Job <id> (...) finished" or "ended ..."), never at the submission.
// skill-feedback never counts: the answers themselves go through it.

import { statSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { runFeedback } from "./updates.mjs";

export const QUESTION = skill => `Did ${skill} do what you needed?`;
export const OPTIONS = ["Yes", "No", "Skip", "Stop asking"];
export const COMMENT = skill => `A comment on ${skill}, in one line (optional: Enter or Escape for none)`;
/** The config key of the question: false after "Stop asking"; unset or true: asked. */
export const ASK_KEY = "feedback.ask";
/** The session entry that marks a skill as asked in this task (the session), kept across a reload. */
export const ASKED_ENTRY = "molagent-asked";
export const NOT_ASKED = new Set(["skill-feedback"]);

const WAIT_STATES = new Set(["SUBMITTED", "RUNNING", "PENDING", "QUEUED", "PREPARING", "WAITING"]);
const RUNNERS = new Set(["python", "python3", "bash", "sh", "zsh", "node", "perl", "Rscript", "exec", "time", "nohup", "env", "command", "source", "."]);
const JOB_RES = [/^JOB=(\d+)\s*$/gm, /Submitted batch job (\d+)/g];
const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The skills whose scripts a command runs, in order: one per shell segment that runs <skill>/scripts/<file>. */
export function scriptsRun(cmd, names) {
  return scriptCalls(cmd, names).map(c => c.skill);
}

/** The script calls of a command, one per skill, in order: { skill }. */
export function scriptCalls(cmd, names) {
  if (!names.length) return [];
  const re = new RegExp(`(?<![A-Za-z0-9_-])(${names.map(esc).join("|")})/scripts/([^\\s'";|&)]+)`);
  const out = [];
  for (const seg of String(cmd).split(/&&|\|\||[;|\n]|\$\(|`/)) {
    const words = seg.trim().split(/\s+/).filter(Boolean);
    let i = 0;
    while (i < words.length && (/^[A-Za-z_][A-Za-z0-9_]*=/.test(words[i]) || /^\(+$/.test(words[i]))) i++;
    // the program, or the first word after a runner and its options (python3 -u x.py, bash -e x.sh, env A=1 x)
    for (; i < words.length; i++) {
      const w = words[i].replace(/^["'(]+|["')]+$/g, "");
      const base = w.split("/").pop() ?? "";
      const m = re.exec(w);
      if (m) { if (!out.some(c => c.skill === m[1])) out.push({ skill: m[1] }); break; }
      if (RUNNERS.has(base) || /^python3(\.\d+)?$/.test(base)) continue;
      if (i > 0 && /^-/.test(w)) continue;
      if (i > 0 && /^[A-Za-z_][A-Za-z0-9_]*=/.test(w)) continue;
      break;
    }
  }
  return out;
}

/** The job ids an output announces. */
export function jobIds(output) {
  const ids = [];
  for (const re of JOB_RES) {
    re.lastIndex = 0;
    let m;
    while ((m = re.exec(output))) if (!ids.includes(m[1])) ids.push(m[1]);
  }
  return ids;
}

/** The exit code a bash result shows: "Command exited with code N", else 0 (1 when isError says so). */
export function exitCode(output, isError) {
  const m = /exited with code (\d+)\s*$/.exec(String(output).trimEnd()) ?? /exited with code (\d+)/.exec(String(output));
  return m ? Number(m[1]) : isError ? 1 : 0;
}

/** Files the command or its output names that were written since `since` (ms; 2 s of slack for a file server's clock). */
export function writtenFiles(cmd, output, cwd, since) {
  const seen = new Set(), out = [];
  for (const t of `${cmd}\n${output}`.split(/[\s'"`=,;:()<>|]+/)) {
    if (!t || t.includes("$") || !(t.includes("/") || /\.[A-Za-z0-9]{1,8}$/.test(t))) continue;
    const p = isAbsolute(t) ? t : resolve(cwd, t);
    if (seen.has(p)) continue;
    seen.add(p);
    try { const s = statSync(p); if ((s.isFile() || s.isDirectory()) && s.mtimeMs >= since - 2000) out.push(p); } catch { /* not a file */ }
  }
  return out;
}

/**
 * What one bash result gives: [{ skill, kind: "done" | "job" | "none", jobs, why }] for each skill whose script the
 * command ran. o: cmd, output, isError, names (the package's skills), cwd, since (ms, when the command started).
 */
export function judge(o) {
  const calls = scriptCalls(o.cmd, o.names).filter(c => !NOT_ASKED.has(c.skill));
  if (!calls.length) return [];
  const code = exitCode(o.output, o.isError);
  const jobs = jobIds(o.output);
  const states = [...String(o.output).matchAll(/\bSTATE=([A-Z][A-Z_]*)/g)].map(m => m[1]);
  const last = states.at(-1) ?? null;
  let kind = "none", why;
  const need = /^NEED[:=]/m.test(o.output);
  if (code !== 0) why = need ? `exit ${code}, a NEED question` : `exit ${code}`;
  else if (need) why = "a NEED question";
  else if (jobs.length) { kind = "job"; why = `job ${jobs.join(", ")} submitted`; }
  else if (last && (WAIT_STATES.has(last) || /^NEEDS?_/.test(last))) why = `STATE=${last}`;
  else if (last) { kind = "done"; why = `STATE=${last}`; }
  else {
    const files = writtenFiles(o.cmd, o.output, o.cwd ?? process.cwd(), o.since ?? 0);
    if (files.length) { kind = "done"; why = `exit 0, wrote ${files[0]}`; }
    else why = "exit 0, no STATE line and no file written";
  }
  return calls.map(({ skill }) => ({ skill, kind, jobs: kind === "job" ? jobs : [], why }));
}

/** The job ids a job watch message (customType molagent-job) reports as ended ("finished" or "ended ..."). */
export function endedJobs(text) {
  return [...String(text).matchAll(/^Job (\d+) \([^)]*\) (?:finished|ended)/gm)].map(m => m[1]);
}

/**
 * The state of one task (one session): which skills counted, which wait for a job, which were asked.
 * due(): the skills to ask now, in the order their work counted; none while a job of a skill waits.
 */
export function createTracker() {
  const counted = new Map();   // skill -> why, in order
  const waiting = new Map();   // job id -> skill
  const asked = new Set();
  return {
    note(results) {
      for (const r of results) {
        if (asked.has(r.skill)) continue;
        if (r.kind === "done") { if (!counted.has(r.skill)) counted.set(r.skill, r.why); }
        else if (r.kind === "job") for (const id of r.jobs) waiting.set(id, r.skill);
      }
    },
    jobEnded(id) {
      const skill = waiting.get(id);
      if (!skill) return null;
      waiting.delete(id);
      if (!asked.has(skill) && !counted.has(skill)) counted.set(skill, `job ${id} ended`);
      return skill;
    },
    waitingJobs() { return [...waiting.keys()]; },
    due() {
      if (waiting.size) return [];
      return [...counted.keys()].filter(s => !asked.has(s));
    },
    markAsked(skill) { asked.add(skill); counted.delete(skill); },
    wasAsked(skill) { return asked.has(skill); },
    counted() { return [...counted.entries()]; },
  };
}

/**
 * Keep a Yes or a No as one line of the skill's summary.md (skill_feedback.py answer), with the user's comment:
 * { ok, state, file, out, err }; Skip and Stop asking keep nothing (state NONE).
 */
export function keepAnswer({ pkgRoot, agentDir, skill, answer, comment, env = process.env, python }) {
  if (answer !== "Yes" && answer !== "No") return { ok: true, state: "NONE" };
  const c = String(comment ?? "").replace(/\s+/g, " ").trim().slice(0, 300);
  const r = runFeedback(pkgRoot, agentDir, ["answer", skill, answer === "Yes" ? "yes" : "no", ...(c ? [`--comment=${c}`] : [])],
                        { env, python, timeoutMs: 30000 });
  const ok = r.code === 0 && /STATE=LOGGED/.test(r.out);
  return { ok, state: ok ? "LOGGED" : "FAILED", file: /SUMMARY=(.*)$/m.exec(r.out)?.[1] ?? null, out: r.out, err: r.err || r.error || "" };
}

/** The time each dialog of the question waits for an answer: then the select is Skip and the input no comment. */
export const ASK_TIMEOUT_MS = 300_000;

/** The message to the model after a No, sent with the user's next prompt (deliverAs nextTurn): no run of its own. */
export function completeMessage(skill, comment) {
  const c = String(comment ?? "").replace(/\s+/g, " ").trim();
  return `The user answered that ${skill} did not do what they needed${c ? ` ("${c}")` : ""}. Before you go on with the user's ` +
    `message, log the problem with skill-feedback, from what this task showed and the user's comment. Do not run ${skill} again unless the user asks.`;
}
