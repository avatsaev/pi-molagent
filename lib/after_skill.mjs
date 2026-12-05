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
//
// The run count (feedback.count_runs, on unless false): each such script call adds one line to <log>/<skill>/runs.md
// through skill_feedback.py run, ok at exit 0 and failed otherwise; a call that submitted a job adds its line when the
// job watch reports the job's end (ok when COMPLETED), and a call that ended with a NEED question adds none.

import { statSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { runFeedback, runFeedbackAsync } from "./updates.mjs";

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

/** The file name of a script path: the path up to its first character no path of a script holds (a redirection, a
 * variable), then its last part, at most 100 characters. */
const scriptName = p => (/^[A-Za-z0-9_][A-Za-z0-9._+-]*/.exec(/^[A-Za-z0-9._+\/-]*/.exec(p)[0].split("/").pop() ?? "")?.[0] ?? "unknown").slice(0, 100);

/** The script calls of a command, one per skill, in order: { skill, script }, script the file name of its first script. */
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
      if (m) { if (!out.some(c => c.skill === m[1])) out.push({ skill: m[1], script: scriptName(m[2]) }); break; }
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
  return calls.map(({ skill, script }) => ({ skill, kind, jobs: kind === "job" ? jobs : [], why, script, code, need }));
}

/**
 * The run-count line one judged result gives now: { skill, script, exit } at the call's end, null for a call that
 * submitted a job (its line comes at the job's end) or ended with a NEED question.
 */
export function runOf(r) {
  if (r.kind === "job" || r.need) return null;
  return { skill: r.skill, script: r.script, exit: r.code };
}

/** The job ids a job watch message (customType molagent-job) reports as ended. */
export function endedJobs(text) {
  return jobEnds(text).map(j => j.id);
}

/** The jobs a job watch message reports as ended, with their end state: [{ id, state }]; "finished" is COMPLETED. */
export function jobEnds(text) {
  return [...String(text).matchAll(/^Job (\d+) \([^)]*\) (?:(finished)|ended(?: ([A-Z][A-Z_]*))?)/gm)]
    .map(m => ({ id: m[1], state: m[2] ? "COMPLETED" : m[3] ?? "UNKNOWN" }));
}

/** The config key of the run count: false: no line; unset or true: one line per run. */
export const COUNT_KEY = "feedback.count_runs";

/**
 * One line of <log>/<skill>/runs.md through skill_feedback.py run, without waiting: { skill, script, exit } or
 * { skill, script, job }. A promise of { ok, out, err }.
 */
export async function countRun({ pkgRoot, agentDir, skill, script, exit, job, env = process.env, python, lockWait = 30 }) {
  const how = job !== undefined && job !== null ? ["--job", String(job)] : ["--exit", String(exit ?? 0)];
  const r = await runFeedbackAsync(pkgRoot, agentDir, ["run", skill, "--script", String(script), ...how, "--lock-wait", String(lockWait)],
                                   { env, python, timeoutMs: (lockWait + 30) * 1000 });
  return { ok: r.code === 0 && /STATE=RUN /.test(r.out), out: r.out, err: r.err || r.error || "" };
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

/** The text of the problem the user's No opens: the comment, else a line that names the answer. */
export function noProblem(skill, comment, when = new Date()) {
  const c = String(comment ?? "").replace(/\s+/g, " ").trim();
  if (c) return c.length > 400 ? c.slice(0, 397) + "..." : c;
  return `The user answered No to "${QUESTION(skill)}" on ${when.toISOString().slice(0, 16)}, with no comment.`;
}

/**
 * Keep an answer in the log through skill_feedback.py: Yes: worked; No: add --answer-no (the comment as the problem;
 * the script's placeholder fix until the model completes it; cwd: the session's folder, the record's project), or seen
 * when that problem is logged already. { ok, id, state, file, text, out, err }.
 */
export function keepAnswer({ pkgRoot, agentDir, skill, answer, comment, model, cwd = null, env = process.env, python, now = new Date() }) {
  const c = String(comment ?? "").replace(/\s+/g, " ").trim();
  if (answer === "Yes") {
    const r = runFeedback(pkgRoot, agentDir, ["worked", skill, "--comment", c.slice(0, 300)], { env, python, timeoutMs: 30000 });
    const ok = r.code === 0 && /STATE=WORKED/.test(r.out);
    return { ok, state: ok ? "WORKED" : "FAILED", file: /FILE=(.*)$/m.exec(r.out)?.[1] ?? null, out: r.out, err: r.err || r.error || "" };
  }
  if (answer !== "No") return { ok: true, state: "NONE" };
  const r = runFeedback(pkgRoot, agentDir, ["add", skill, "--type", "bug", "--found", "use", "--problem", noProblem(skill, c, now),
                                            "--answer-no", "--model", model || "unknown", ...(cwd ? ["--project", cwd] : [])],
                       { env, python, timeoutMs: 30000 });
  let id = /ID=(\S+)/.exec(r.out)?.[1] ?? null;
  if (r.code === 3 && id) {
    const s = runFeedback(pkgRoot, agentDir, ["seen", id, "--skill", skill], { env, python, timeoutMs: 30000 });
    const ok = s.code === 0;
    return { ok, id, state: ok ? "SEEN" : "FAILED", file: /FILE=(.*)$/m.exec(r.out)?.[1] ?? null, out: r.out + s.out, err: s.err || s.error || "" };
  }
  const ok = r.code === 0 && /STATE=LOGGED/.test(r.out);
  return { ok, id, state: ok ? "LOGGED" : "FAILED", file: /FILE=(.*)$/m.exec(r.out)?.[1] ?? null, out: r.out, err: r.err || r.error || "" };
}

/** The message that asks the model to complete the problem the user's No opened. */
/** The time each dialog of the question waits for an answer: then the select is Skip and the input no comment. */
export const ASK_TIMEOUT_MS = 300_000;

/** The message to the model after a No, sent with the user's next prompt (deliverAs nextTurn): no run of its own. */
export function completeMessage(skill, k) {
  const script = "python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py";
  const how = k.state === "SEEN"
    ? `The same problem was logged before, so it was counted again on ${k.id}. If this run adds something, put it in with ${script} complete ${k.id} --error "<error>" (skill-feedback).`
    : `It is logged as ${k.id}, with the user's words as its problem. Before you go on with the user's message, complete it with what failed in that run (skill-feedback): ` +
      `${script} complete ${k.id} --type <type> --fix "<fix>" --command "<command>" --error "<error>"`;
  return `The user answered that ${skill} did not do what they needed. ${how}. Then tell the user the id in one line. Do not run ${skill} again unless the user asks.`;
}
