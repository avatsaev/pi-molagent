/**
 * molagent — guards.ts
 *
 * Hard blocks enforced in the tool_call hook.
 *
 * Why in code rather than in SKILL.md
 * ───────────────────────────────────
 * Instructions are advice a weak model can reason past. These are the cases
 * where doing so is expensive or silently wrong, so they are enforced where no
 * amount of model confidence can route around them.
 *
 * The worst case is G4. Wrong HEAD/TAIL atom ids produce a chemically wrong
 * polymer that builds successfully, reports the expected atom and bond counts,
 * and passes every overlap check. Nothing downstream catches it; it surfaces
 * weeks later as bad physics.
 *
 * Contract:
 *   R3.1  every message says what is missing and who to ask — never just "denied"
 *   R3.2  use session state where available rather than guessing from text
 *   R3.3  login_node_compute_policy: "off" disables G5 ONLY.
 *         G2-G4 and G6 are not configurable: they protect correctness, not policy.
 */

import { existsSync, readFileSync, realpathSync, statSync } from "node:fs";
import { basename, dirname, isAbsolute, relative, resolve } from "node:path";
import type { MolagentConfig } from "./config.js";
import type { EnvironmentProbe } from "./env-check.js";
import { scriptSkill } from "./paths.js";
import { SUBMIT_OPTIONS } from "../lib/submit_options.mjs";
import { isAvoided } from "../lib/partitions.mjs";

export interface GuardContext {
  cfg:           MolagentConfig;
  probe:         EnvironmentProbe | null;
  /** Set when the allocation check has run this session. Gates G3. */
  preflightDone: boolean;
  /** The verdict it returned. FULL and UNPARSEABLE block submission outright. */
  preflightVerdict?: string | null;
  /** The folder the command runs in: a job script named by a relative path is read from here (G3c). */
  cwd?: string;
  /** The package folder and the agent folder: G6 is on when the first is inside the second. */
  pkgRoot?: string;
  agentDir?: string | null;
}

export interface GuardVerdict {
  guard:  string;
  reason: string;
}

// ─── G2 — invoking a blocked skill ────────────────────────────────────────────

function checkBlockedSkill(runs: ShRun[], ctx: GuardContext): GuardVerdict | null {
  if (!ctx.probe) return null;
  const names = ctx.probe.skills.map(s => s.skill);
  const name = runs.map(r => runScript(r)).map(s => (s ? scriptSkill(s.path, names) : null)).find(Boolean);
  if (!name) return null;

  const skill = ctx.probe.skills.find(s => s.skill === name);
  if (!skill || skill.status === "ready") return null;

  // each program it waits for: its state and why, its config key and its guide (tools/<id>.md)
  const tools = new Map((ctx.probe.tools ?? []).map(t => [t.id, t]));
  const each = skill.missing.map(id => {
    const t = tools.get(id);
    if (!t) return `  - ${id}`;
    const key = t.fix.config ? `config key ${t.fix.config}` : "no config key of its own: it comes with binaries.python";
    return `  - ${id} (${t.name}) is ${t.state}${t.note ? `: ${t.note}` : ""}. ${key[0].toUpperCase()}${key.slice(1)}. ` +
           `Guide: ${t.fix.guide}`;
  });

  return {
    guard: "G2",
    reason:
      `The skill "${skill.skill}" is not ready: missing ${skill.missing.join(", ")}.\n` +
      each.join("\n") + `\n\n` +
      `Running its scripts now would fail partway through, often after work has ` +
      `already been submitted.\n\n` +
      `What the user can do: give the path or module of each program for the key named ` +
      `(its guide, section Find, says where to look), install it as the guide's section ` +
      `Install says (only after the user's yes), or say that it is not installed here.\n\n` +
      `Ask the user to set exactly those keys in molagent.json, then run ` +
      `/molagent:doctor to confirm. Do not guess the values, do not substitute ` +
      `paths of your own, and do not work around the missing dependency.`,
  };
}

// ─── G3 — submitting before the preflight has run ─────────────────────────────

/** The sbatch, srun and salloc this command runs, but for their --help and --version and those inside an allocation. */
const submissions = (runs: ShRun[]) => runs.filter(r => r.submit && !r.submit.info && !r.inJob);

/** Does this command submit to a scheduler? Exported so the extension can run
 *  the preflight itself before G3 judges the verdict. */
export function isSubmission(cmd: string, cwd?: string): boolean {
  return submissions(shellRuns(cmd, cwd)).length > 0;
}

function checkPreflight(runs: ShRun[], ctx: GuardContext): GuardVerdict | null {
  if (submissions(runs).length === 0) return null;

  // Nothing to check when there is no scheduler or no allocation command.
  const cluster = (ctx.cfg.cluster ?? {}) as any;
  if (cluster.scheduler === "none" || ctx.cfg.runner?.mode === "local") return null;

  // A verdict of FULL or UNPARSEABLE means "do not submit". A9/S5 showed that
  // leaving that to the model's judgement does not survive contact with a
  // successful-looking job id, so it is enforced.
  if (ctx.preflightDone && (ctx.preflightVerdict === "FULL" || ctx.preflightVerdict === "UNPARSEABLE")) {
    return {
      guard: "G3",
      reason: ctx.preflightVerdict === "FULL"
        ? `The preflight reported FULL: the partition is at its CPU limit for this ` +
          `account group.\n\nDo not submit. Report the numbers to the user and ask ` +
          `whether to wait or use another partition. Do not switch account or ` +
          `partition yourself — each belongs to someone, and spending a colleague's ` +
          `allocation is not a decision you make.\n\nThe check runs again in a new ` +
          `session, or once the situation changes.`
        : `The preflight could not be interpreted, so the allocation state is ` +
          `unknown.\n\nDo not submit. Show the raw preflight output to the user and ` +
          `ask them to interpret it, or to correct cluster.preflight in molagent.json.`,
    };
  }

  if (ctx.preflightDone) return null;

  return {
    guard: "G3",
    reason:
      `Nothing has been submitted yet: the allocation check has not run, and ` +
      `it normally runs by itself before the first submission, so this means ` +
      `it could not be run at all.\n\n` +
      `Report that rather than submitting blind, which is how a queue fills ` +
      `up or a colleague's allocation gets spent.\n` +
      `If this site has no allocation command, the preflight reports SKIPPED and ` +
      `you may proceed — but it must be run, and you must say in your report that ` +
      `no limit check was performed.`,
  };
}

// ─── G3b — submitting with no account at a site that uses accounts ────────────
//
// An unset account is legitimate where the site does not use them, so it cannot
// be blocked unconditionally. But when cluster.accounts lists accounts, the site
// clearly does, and the job will be rejected by the scheduler after the model
// has already reported success. cluster.accounts is what distinguishes the two.

function checkAccountRequired(runs: ShRun[], ctx: GuardContext): GuardVerdict | null {
  const subs = submissions(runs);
  if (subs.length === 0 || subs.every(r => r.submit!.account)) return null;

  const cluster = (ctx.cfg.cluster ?? {}) as any;
  if (cluster.scheduler === "none" || ctx.cfg.runner?.mode === "local") return null;

  const accounts = cluster.accounts;
  if (!Array.isArray(accounts) || accounts.length === 0) return null;  // site has none

  const account = (ctx.cfg.runner?.slurm as any)?.account;
  if (account) return null;

  const names = accounts.map((a: any) => a?.name).filter(Boolean).join(", ");
  return {
    guard: "G3b",
    reason:
      `runner.slurm.account is not set, but this site uses accounts.\n\n` +
      `cluster.accounts lists: ${names}. Submitting without --account will be ` +
      `rejected by the scheduler after you have already reported the job as sent.\n\n` +
      `Ask the user which account to submit under, have them set ` +
      `runner.slurm.account in molagent.json, then run /molagent:doctor. ` +
      `Do not pick one from the list yourself — they are not interchangeable and ` +
      `each belongs to someone.`,
  };
}

// ─── G3c — a partition the user never uses ────────────────────────────────────
//
// runner.slurm.avoid_partitions lists partitions molagent must never send a job to (/molagent:init asks it). G3c reads
// the command as bash runs it and finds sbatch, srun and salloc wherever a command can start: after ; && || | & ( and
// a newline; after do, then, else, elif (and if, while, until, ! and {); behind time, nohup, env, command, exec, nice,
// timeout, stdbuf and xargs with their options, and after find's -exec; inside bash -c, sh -c, eval, $( ), backticks
// and <( ). Each command's partition is read the way the command reads it: its -p/--partition option; else its
// partition variable (sbatch SBATCH_PARTITION, srun SLURM_PARTITION, salloc SALLOC_PARTITION) in front of it or set
// earlier in the command (export, or a NAME=value statement); else, for sbatch, the #SBATCH lines before the first
// command of the script it submits: the file named (read from the folder a cd earlier in the command moved to), the
// heredoc or file fed to it (<<, <<<, <), or the heredoc written earlier in the command to that file. Which options
// take a value is lib/submit_options.json's (from their --help and man pages); an option in neither of its lists takes
// none. A comma list names each of its partitions. What the text does not say is not read: a partition or a script named by a variable, a script
// piped in, the folder after a cd to a variable.

/** A word: its text with quotes and escapes read, its source text, whether a quote was in it, whether a part is known
 *  only when it runs ($NAME, $( ), a glob), and the command texts of its $( ), backticks and <( ). */
interface ShWord { text: string; raw: string; quoted: boolean; dyn: boolean; subs: string[] }
interface ShRedir { op: string; fd: string; target: ShWord | null; body: string | null }
type ShTok = { k: "w"; w: ShWord } | { k: "op"; v: string } | { k: "r"; r: ShRedir };

const CTRL_OPS = [";;&", ";;", ";&", "&&", "||", "|&", "|", "&", ";", "(", ")"];
const REDIR_OPS = ["<<<", "<<-", "<<", "<>", "<&", "<", ">>", ">|", ">&", ">", "&>>", "&>"];

/** The words, operators and redirections of a shell text; a heredoc's body goes with its redirection. */
function shLex(src: string): ShTok[] {
  const toks: ShTok[] = [];
  const heredocs: ShRedir[] = [];
  const n = src.length;
  let i = 0, w: ShWord | null = null, wStart = 0, redir: ShRedir | null = null;
  const word = (): ShWord => { if (!w) { w = { text: "", raw: "", quoted: false, dyn: false, subs: [] }; wStart = i; } return w; };
  const endWord = () => {
    if (!w) return;
    w.raw = src.slice(wStart, i);
    if (redir) { redir.target = w; if (redir.op === "<<" || redir.op === "<<-") heredocs.push(redir); redir = null; }
    else toks.push({ k: "w", w });
    w = null;
  };
  const closeBacktick = (j: number): number => { while (j < n && src[j] !== "`") { if (src[j] === "\\") j++; j++; } return j; };
  const closeDouble = (j: number): number => {
    while (j < n && src[j] !== '"') {
      if (src[j] === "\\") { j += 2; continue; }
      if (src[j] === "$" && src[j + 1] === "(") { j = closeParen(j + 2) + 1; continue; }
      if (src[j] === "`") { j = closeBacktick(j + 1) + 1; continue; }
      j++;
    }
    return j + 1;
  };
  /** From just after a "(", the position of its ")"; quotes and nesting read. */
  function closeParen(j: number): number {
    let depth = 1;
    while (j < n) {
      const c = src[j];
      if (c === "\\") { j += 2; continue; }
      if (c === "'") { const e = src.indexOf("'", j + 1); j = e < 0 ? n : e + 1; continue; }
      if (c === '"') { j = closeDouble(j + 1); continue; }
      if (c === "`") { j = closeBacktick(j + 1) + 1; continue; }
      if (c === "(") depth++;
      else if (c === ")" && --depth === 0) return j;
      j++;
    }
    return n;
  }
  const closeBrace = (j: number): number => {
    let depth = 1;
    while (j < n) { const c = src[j]; if (c === "\\") { j += 2; continue; } if (c === "{") depth++; else if (c === "}" && --depth === 0) return j; j++; }
    return n;
  };
  /** A $… at j, into x; the position after it. */
  const dollar = (x: ShWord, j: number): number => {
    const c = src[j + 1];
    if (c === "(" && src[j + 2] === "(") { const e = closeParen(j + 3), e2 = src[e + 1] === ")" ? e + 1 : e; x.dyn = true; x.text += src.slice(j, e2 + 1); return e2 + 1; }
    if (c === "(") { const e = closeParen(j + 2); x.subs.push(src.slice(j + 2, e)); x.dyn = true; x.text += "$(…)"; return e + 1; }
    if (c === "{") { const e = closeBrace(j + 2); x.dyn = true; x.text += src.slice(j, e + 1); return e + 1; }
    if (c === "'") { let k = j + 2; while (k < n && src[k] !== "'") { if (src[k] === "\\") k++; k++; } x.quoted = true; x.text += src.slice(j + 2, k); return k + 1; }
    if (c === '"') { x.quoted = true; return dquote(x, j + 2); }
    const m = /^([A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-])/.exec(src.slice(j + 1, j + 80));
    if (m) { x.dyn = true; x.text += "$" + m[1]; return j + 1 + m[1].length; }
    x.text += "$";
    return j + 1;
  };
  /** Inside "…" from j (after the opening quote), into x; the position after the closing quote. */
  function dquote(x: ShWord, j: number): number {
    while (j < n && src[j] !== '"') {
      const c = src[j];
      if (c === "\\" && j + 1 < n && '$`"\\\n'.includes(src[j + 1])) { if (src[j + 1] !== "\n") x.text += src[j + 1]; j += 2; continue; }
      if (c === "$") { j = dollar(x, j); continue; }
      if (c === "`") { const e = closeBacktick(j + 1); x.subs.push(src.slice(j + 1, e)); x.dyn = true; x.text += "`…`"; j = e + 1; continue; }
      x.text += c; j++;
    }
    return j + 1;
  }
  while (i < n) {
    const c = src[i];
    if (c === "\n") {
      endWord(); toks.push({ k: "op", v: "\n" }); i++;
      for (const h of heredocs.splice(0)) {
        const delim = h.target?.text ?? "", lines: string[] = [];
        while (i < n) {
          const e = src.indexOf("\n", i), line = src.slice(i, e < 0 ? n : e);
          i = e < 0 ? n : e + 1;
          if ((h.op === "<<-" ? line.replace(/^\t+/, "") : line).replace(/\r$/, "") === delim) break;
          lines.push(line);
        }
        h.body = lines.length ? lines.join("\n") + "\n" : "";
      }
      continue;
    }
    if (c === " " || c === "\t" || c === "\r") { endWord(); i++; continue; }
    if (c === "#" && !w) { while (i < n && src[i] !== "\n") i++; continue; }
    if (c === "\\") { if (src[i + 1] === "\n") { i += 2; continue; } const x = word(); x.quoted = true; x.text += src[i + 1] ?? ""; i += 2; continue; }
    if (c === "'") { const x = word(); x.quoted = true; const e = src.indexOf("'", i + 1); x.text += src.slice(i + 1, e < 0 ? n : e); i = e < 0 ? n : e + 1; continue; }
    if (c === '"') { const x = word(); x.quoted = true; i = dquote(x, i + 1); continue; }
    if (c === "`") { const x = word(); const e = closeBacktick(i + 1); x.subs.push(src.slice(i + 1, e)); x.dyn = true; x.text += "`…`"; i = e + 1; continue; }
    if (c === "$") { i = dollar(word(), i); continue; }
    if ((c === "<" || c === ">") && src[i + 1] === "(") {
      const x = word(), e = closeParen(i + 2); x.subs.push(src.slice(i + 2, e)); x.dyn = true; x.text += `${c}(…)`; i = e + 1; continue;
    }
    if (c === "(" && w && !w.quoted && /^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=$/.test(w.text)) {
      const e = closeParen(i + 1); w.text += src.slice(i, e + 1); w.dyn = true; i = e + 1; continue;
    }
    if (c === "<" || c === ">" || (c === "&" && src[i + 1] === ">")) {
      let fd = "";
      const cw = w as ShWord | null;
      if (cw && !cw.quoted && !cw.dyn && /^\d+$/.test(cw.text) && wStart + cw.text.length === i) { fd = cw.text; w = null; }
      else endWord();
      const op = REDIR_OPS.find(o => src.startsWith(o, i)) ?? c;
      redir = { op, fd, target: null, body: null };
      toks.push({ k: "r", r: redir });
      i += op.length;
      continue;
    }
    const op = CTRL_OPS.find(o => src.startsWith(o, i));
    if (op) { endWord(); toks.push({ k: "op", v: op }); i += op.length; continue; }
    const x = word();
    if (!x.quoted && (c === "*" || c === "?" || c === "[")) x.dyn = true;
    x.text += c; i++;
  }
  endWord();
  return toks;
}

/** Where the reading is: the folder (null: not known), the folder the command starts in (a script read in another
 *  folder, after a cd, is named by its whole path), the partition variables set so far (null: set, not known), and
 *  the files written so far from a heredoc (path to text). A ( ) copies it; the files are shared. */
interface ShState { cwd: string | null; start: string; oldpwd: string | null; dirs: (string | null)[]; vars: Record<string, string | null>; files: Map<string, string>;
                   sv: Record<string, string | null>; runs: ShRun[]; bg: boolean; remote: boolean; inJob: boolean }
interface ShHow { piped: boolean; argsFromStdin?: boolean; bg?: boolean; remote?: boolean; inJob?: boolean }
const shCopy = (s: ShState): ShState => ({ cwd: s.cwd, start: s.start, oldpwd: s.oldpwd, dirs: [...s.dirs], vars: { ...s.vars }, files: s.files,
                                           sv: { ...s.sv }, runs: s.runs, bg: s.bg, remote: s.remote, inJob: s.inJob });

/**
 * A command the text runs: its program (the last part of its path), its words with the variables set earlier in the
 * text put in, its folder, whether it is sent to the background (&, nohup, setsid, a ( ) or bash -c sent there),
 * whether it runs on a compute node (a job script, sbatch --wrap, the command srun runs), whether it runs inside an
 * allocation (those, and the command salloc runs), what fans it out (xargs -P, GNU parallel), the index in argv of the
 * script it runs (-1: none), and, for sbatch, srun and salloc, whether it only prints its help or version and whether
 * it names an account; writes: the files its redirections write.
 */
export interface ShRun { prog: string; argv: string[]; cwd: string | null; bg: boolean; remote: boolean; inJob: boolean; fan?: string;
                         script: number; submit?: { info: boolean; account: boolean }; writes?: string[] }

const expandVars = (text: string, st: ShState): string =>
  text.replace(/\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)/g, (m, a, b) => {
    const name = a ?? b, v = name in st.sv ? st.sv[name] : process.env[name];
    return typeof v === "string" ? v : m;
  });
const INTERPRETERS = /^(python[0-9.]*|bash|sh|dash|ksh|zsh|source|\.|perl|Rscript|node|julia)$/;
/** Programs that run another program named among their words: conda run …, apptainer exec …, mpirun …. */
const LAUNCHERS = /^(conda|mamba|micromamba|uv|pixi|poetry|apptainer|singularity|mpirun|mpiexec)$/;

/** The script a command runs: the program itself, or an interpreter's first operand (none after a shell's -c). */
function scriptIndex(prog: string, argv: string[], from = 0): number {
  if (LAUNCHERS.test(prog) && from === 0) {
    const j = argv.findIndex((a, i) => i > 0 && INTERPRETERS.test(a.split("/").pop() ?? ""));
    return j < 0 ? 0 : scriptIndex(argv[j].split("/").pop()!, argv, j);
  }
  if (!INTERPRETERS.test(prog)) return from;
  for (let j = from + 1; j < argv.length; j++) {
    const a = argv[j];
    if (SHELLS.has(prog) && /^-[A-Za-z]*c[A-Za-z]*$/.test(a)) return -1;
    if (SHELLS.has(prog) && (a === "-o" || a === "+o" || a === "-O" || a === "+O")) { j++; continue; }
    if (prog.startsWith("python") && (a === "-W" || a === "-X")) { j++; continue; }
    if (!a.startsWith("-") && !a.startsWith("+")) return j;
  }
  return -1;
}

const WRITE_OPS = new Set([">", ">>", ">|", ">&", "&>", "&>>", "<>"]);

function pushRun(st: ShState, ws: ShWord[], redirs: ShRedir[], cwd: string | null, how: ShHow, extra: Partial<ShRun> = {}): ShRun {
  const argv = ws.map(x => (x.dyn ? expandVars(x.text, st) : x.text));
  const prog = argv[0]?.split("/").pop() ?? "";
  const writes: string[] = [];
  for (const x of redirs) {
    if (!WRITE_OPS.has(x.op) || !x.target) continue;
    const text = x.target.dyn ? expandVars(x.target.text, st) : x.target.text;
    if (x.op === ">&" && /^(\d+|-)$/.test(text)) continue;   // >&2: a copy of another output
    const path = /[$`*?[]/.test(text) ? null : shPath(text, cwd, x.target.raw);
    if (path) writes.push(path);
  }
  const r: ShRun = { prog, argv, cwd, bg: !!how.bg, remote: !!how.remote, inJob: !!how.inJob, script: scriptIndex(prog, argv), writes: writes.length ? writes : undefined, ...extra };
  st.runs.push(r);
  return r;
}

type OptTable = { value: Set<string>; optional: Set<string> };
const optTable = (o: { value: string[]; optional: string[] }): OptTable => ({ value: new Set(o.value), optional: new Set(o.optional) });
const SUBMIT_TABLES = new Map<string, OptTable>([["sbatch", optTable(SUBMIT_OPTIONS.sbatch)], ["srun", optTable(SUBMIT_OPTIONS.srun)],
                                                   ["salloc", optTable(SUBMIT_OPTIONS.salloc)]]);
const PREFIXES = new Map(Object.entries(SUBMIT_OPTIONS.prefixes).map(([k, v]) => [k, { ...v, t: optTable(v) }]));
const PART_VARS = new Map<string, string>(Object.entries(SUBMIT_OPTIONS.partition_variable));
const ACCT_VARS = new Map<string, string>(Object.entries(SUBMIT_OPTIONS.account_variable));
const TRACKED_VARS = new Set([...PART_VARS.values(), ...ACCT_VARS.values()]);
const RESERVED = new Set(["if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "esac"]);
const HEADERS = new Set(["for", "select", "case", "[["]);
const SHELLS = new Set(["bash", "sh", "dash", "ksh", "zsh"]);
const NO_OPTS: OptTable = { value: new Set(), optional: new Set() };
const partList = (v: string) => v.split(",").map(x => x.trim()).filter(Boolean);

/**
 * The options of words from k, read by a table: opt(name, value, known) for each. A long option takes a value after
 * = or, when the table says so, the next word; bundled short letters go on until one that takes a value (the rest of
 * the word, or the next word) or an optional one (the rest of the word only). Gives the index of the first operand.
 */
function readOpts(words: ShWord[], k: number, t: OptTable, opt: (name: string, value: string | null, known: boolean) => void = () => {}): number {
  while (k < words.length) {
    const w = words[k], s = w.text;
    if (s === "--") return k + 1;
    if (s === "-" || !s.startsWith("-")) return k;
    if (s.startsWith("--")) {
      const eq = s.indexOf("=");
      if (eq > 0) opt(s.slice(0, eq), s.slice(eq + 1), !w.dyn);
      else if (t.value.has(s)) { const v = words[k + 1]; opt(s, v?.text ?? "", !!v && !v.dyn); k++; }
      else opt(s, null, true);
      k++;
      continue;
    }
    let next = k + 1;
    for (let j = 1; j < s.length; j++) {
      const name = "-" + s[j], rest = s.slice(j + 1);
      if (t.value.has(name)) {
        if (rest) opt(name, rest, !w.dyn);
        else { const v = words[k + 1]; opt(name, v?.text ?? "", !!v && !v.dyn); next = k + 2; }
        break;
      }
      if (t.optional.has(name)) { opt(name, rest || null, !w.dyn); break; }
      opt(name, null, true);
    }
    k = next;
  }
  return k;
}

/** A path as the command would open it: ~ from HOME, a relative one from the folder (null when that is not known). */
function shPath(text: string, cwd: string | null, raw = text): string | null {
  if (raw === "~" || raw.startsWith("~/")) return process.env.HOME ? resolve(process.env.HOME, text.slice(2)) : null;
  if (raw.startsWith("~")) return null;
  if (isAbsolute(text)) return resolve(text);
  return cwd === null ? null : resolve(cwd, text);
}
function readSmall(path: string): string | null {
  try { const s = statSync(path); return s.isFile() && s.size <= 1024 * 1024 ? readFileSync(path, "utf8") : null; } catch { return null; }
}

/** The value of an option in a job script's #SBATCH lines (the last one wins), read before its first command, as sbatch does. */
function directiveValue(text: string, names: string[]): string | null {
  const got: { found: string | null } = { found: null };
  for (const line of text.split("\n")) {
    const t = line.trim();
    if (!t) continue;
    if (!t.startsWith("#")) break;
    if (!/^#SBATCH(\s|$)/.test(t)) continue;
    const words = shLex(t.slice(7).replace(/\s#.*$/, "")).flatMap(x => (x.k === "w" ? [x.w] : []));
    readOpts(words, 0, SUBMIT_TABLES.get("sbatch")!, (name, value) => {
      if (names.includes(name) && value !== null) got.found = value;
    });
  }
  return got.found;
}
function directivePartitions(text: string): string[] | null {
  const v = directiveValue(text, ["-p", "--partition"]);
  return v === null ? null : partList(v);
}

/** Every command of a shell text, in order, with the folder and variables each one sees. */
function shWalk(text: string, st: ShState, out: { name: string; where: string }[], depth: number): void {
  if (depth > 6) return;
  // a list ended by & runs in the background: every command since the list began (after ; or a newline, or the
  // opening of a ( ), and a whole for, while, until, if, case or { } block ended by &
  const scopes: { st: ShState; list: number }[] = [];
  const blocks: number[] = [];
  let words: ShWord[] = [], redirs: ShRedir[] = [], before = "", list = st.runs.length, closed: number | null = null;
  const flush = (after: string) => {
    if (words.length || redirs.length) {
      const first = words[0] && !words[0].quoted ? words[0].text : "";
      if (["for", "select", "while", "until", "if", "case", "{"].includes(first)) blocks.push(st.runs.length);
      const piped = before === "|" || before === "|&" || after === "|" || after === "|&" || after === "&";
      shSimple(words, redirs, st, out, depth, { piped, bg: st.bg || after === "&", remote: st.remote, inJob: st.inJob });
      if (["done", "fi", "esac", "}"].includes(first)) closed = blocks.pop() ?? null;
      else if (words.length) closed = null;
    }
    words = []; redirs = []; before = after;
  };
  for (const t of shLex(text)) {
    if (t.k === "w") words.push(t.w);
    else if (t.k === "r") redirs.push(t.r);
    else {
      flush(t.v);
      if (t.v === "&") { for (const r of st.runs.slice(closed ?? list)) r.bg = true; }
      if (t.v === "(") { scopes.push({ st, list }); st = shCopy(st); list = st.runs.length; closed = null; }
      else if (t.v === ")" && scopes.length) { const s = scopes.pop()!; st = s.st; list = s.list; closed = null; }
      else if (t.v === ";" || t.v === "\n" || t.v === "&" || t.v === ";;") { list = st.runs.length; closed = null; }
    }
  }
  flush("");
}

function shSimple(words: ShWord[], redirs: ShRedir[], st: ShState, out: { name: string; where: string }[], depth: number, how: ShHow): void {
  // command substitutions run first, each in a copy of the state
  for (const w of [...words, ...redirs.flatMap(r => (r.target ? [r.target] : []))]) for (const s of w.subs) shWalk(s, shCopy(st), out, depth + 1);
  let k = 0;
  for (;;) {
    while (k < words.length && !words[k].quoted && RESERVED.has(words[k].text)) k++;
    if (k < words.length && !words[k].quoted && words[k].text === "function") { k += 2; continue; }
    break;
  }
  if (k < words.length && !words[k].quoted && HEADERS.has(words[k].text)) return;
  // NAME=value words: for the command after them, or, with no command, for the rest of the text
  const env: Record<string, string | null> = {}, sv: Record<string, string | null> = {};
  while (k < words.length && /^[A-Za-z_][A-Za-z0-9_]*\+?=/.test(words[k].raw)) {
    const w = words[k], name = w.raw.slice(0, w.raw.indexOf("=")).replace(/\+$/, "");
    const value = w.text.slice(w.text.indexOf("=") + 1);
    if (TRACKED_VARS.has(name)) env[name] = w.dyn ? null : value;
    sv[name] = w.raw.includes("+=") ? null : w.dyn ? expandVars(value, st) : value;
    k++;
  }
  if (k >= words.length) { if (!how.piped) { Object.assign(st.vars, env); Object.assign(st.sv, sv); } return; }
  shCommand(words, k, redirs, st, { ...st.vars, ...env }, st.cwd, out, depth, how);
}

function shCommand(words: ShWord[], k: number, redirs: ShRedir[], st: ShState, vars: Record<string, string | null>, cwd: string | null,
                   out: { name: string; where: string }[], depth: number, how: ShHow): void {
  for (let guard = 0; guard < 16 && k < words.length; guard++) {
    const w = words[k];
    const progText = w.dyn ? expandVars(w.text, st) : w.text;
    if (w.dyn && /[$`*?[]/.test(progText)) {   // a program not known here ($PYTHON): its first operand may be the script
      const argv = words.slice(k).map(x => (x.dyn ? expandVars(x.text, st) : x.text));
      pushRun(st, words.slice(k), redirs, cwd, how, { script: scriptIndex("python", argv) });
      return;
    }
    const prog = progText.split("/").pop() ?? "";
    if (prog === "setsid") {
      how = { ...how, bg: true };
      for (k++; k < words.length && words[k].text.startsWith("-"); k++);
      continue;
    }
    const pre = PREFIXES.get(prog);
    if (pre) {
      const fan: { by: string | null } = { by: null };
      let j = readOpts(words, k + 1, pre.t, (name, value, known) => {
        if (prog === "xargs" && (name === "-P" || name === "--max-procs") && value !== "1") fan.by = `xargs -P ${value ?? ""}`.trim();
        if (prog !== "env") return;
        if (name === "-i" || name === "--ignore-environment") vars = {};
        else if ((name === "-u" || name === "--unset") && value !== null) { vars = { ...vars }; delete vars[value]; }
        else if ((name === "-C" || name === "--chdir") && value !== null) cwd = known ? shPath(value, cwd) : null;
      });
      if (pre.no_run && words.slice(k + 1, j).some(o => /^-[A-Za-z]+$/.test(o.text) && pre.no_run!.some(r => o.text.includes(r.slice(1))))) return;
      if (prog === "env") {
        if (words[j]?.text === "-") { vars = {}; j++; }
        for (; j < words.length && /^[A-Za-z_][A-Za-z0-9_]*=/.test(words[j].text); j++) {
          const t = words[j].text, name = t.slice(0, t.indexOf("="));
          if (TRACKED_VARS.has(name)) vars = { ...vars, [name]: words[j].dyn ? null : t.slice(t.indexOf("=") + 1) };
        }
      }
      j += pre.operands ?? 0;
      if (prog === "xargs") how = { ...how, argsFromStdin: true };
      if (prog === "nohup") how = { ...how, bg: true };
      if (fan.by) pushRun(st, words.slice(k), redirs, cwd, how, { fan: fan.by, script: -1 });
      k = j;
      continue;
    }
    const run = pushRun(st, words.slice(k), redirs, cwd, how);
    if (prog === "parallel") run.fan = "GNU parallel";
    const inner = (): ShState => ({ ...shCopy(st), cwd, vars: { ...vars }, bg: !!how.bg, remote: !!how.remote, inJob: !!how.inJob });
    if (SHELLS.has(prog)) {
      for (let j = k + 1; j < words.length; j++) {
        const t = words[j].text;
        if (t === "-o" || t === "+o" || t === "-O" || t === "+O") { j++; continue; }
        if (/^-[A-Za-z]*c[A-Za-z]*$/.test(t)) {
          if (words[j + 1]) shWalk(words[j + 1].text, inner(), out, depth + 1);
          return;
        }
        if (!t.startsWith("-") && !t.startsWith("+")) return;
      }
      // no script named: the shell runs what is fed to it
      const input = [...redirs].reverse().find(r => ["<<", "<<-", "<<<"].includes(r.op) && (!r.fd || r.fd === "0"));
      const body = !input ? null : input.op === "<<<" ? (input.target?.text ?? null) : input.body;
      if (body) shWalk(body, inner(), out, depth + 1);
      return;
    }
    if (prog === "eval") { shWalk(words.slice(k + 1).map(x => x.text).join(" "), how.bg || how.remote ? inner() : st, out, depth + 1); return; }
    if (prog === "find") {
      for (let j = k + 1; j < words.length; j++) {
        if (!["-exec", "-execdir", "-ok", "-okdir"].includes(words[j].text)) continue;
        let e = j + 1;
        while (e < words.length && words[e].text !== ";" && words[e].text !== "+") e++;
        shCommand(words.slice(j + 1, e), 0, [], st, { ...vars }, cwd, out, depth + 1, { piped: true, argsFromStdin: true, bg: how.bg, remote: how.remote, inJob: how.inJob });
        j = e;
      }
      return;
    }
    if (prog === "cd" || prog === "pushd" || prog === "popd") { if (!how.piped) shCd(prog, words.slice(k + 1), st); return; }
    if (["export", "declare", "typeset", "local", "readonly"].includes(prog)) { if (!how.piped) shExport(prog, words.slice(k + 1), st); return; }
    if (prog === "unset") { if (!how.piped) for (const a of words.slice(k + 1)) delete st.vars[a.text]; return; }
    if (prog === "cat" || prog === "tee") { shWrites(prog, words.slice(k + 1), redirs, st, cwd); return; }
    if (SUBMIT_TABLES.has(prog)) { shSubmit(prog, words.slice(k + 1), redirs, vars, cwd, st, out, how, run, depth); return; }
    return;
  }
}

function shCd(prog: string, args: ShWord[], st: ShState): void {
  if (prog === "popd") { st.oldpwd = st.cwd; st.cwd = st.dirs.length ? st.dirs.pop()! : null; return; }
  let k = 0;
  while (k < args.length && /^-[LPe@]+$/.test(args[k].text)) k++;
  if (args[k]?.text === "--") k++;
  const a = args[k];
  const text = a?.dyn ? expandVars(a.text, st) : a?.text;
  const to = !a ? (prog === "cd" ? process.env.HOME ?? null : null)
           : /[$`*?[]/.test(text!) && a.dyn ? null : text === "-" ? st.oldpwd : shPath(text!, st.cwd, a.dyn ? text : a.raw);
  if (prog === "pushd") st.dirs.push(st.cwd);
  st.oldpwd = st.cwd;
  st.cwd = to;
  st.sv.PWD = to;
}

function shExport(prog: string, args: ShWord[], st: ShState): void {
  let unexport = false;
  for (const a of args) {
    if (/^[-+][A-Za-z]+$/.test(a.text)) { if (prog === "export" && /^-[A-Za-z]*n/.test(a.text)) unexport = true; continue; }
    const m = /^([A-Za-z_][A-Za-z0-9_]*)(\+?=)?/.exec(a.text);
    if (m?.[2] && !unexport) { const v = a.text.slice(a.text.indexOf("=") + 1); st.sv[m[1]] = m[2] === "+=" ? null : a.dyn ? expandVars(v, st) : v; }
    if (!m || !TRACKED_VARS.has(m[1])) continue;
    if (unexport) delete st.vars[m[1]];
    else if (m[2]) st.vars[m[1]] = a.dyn ? null : a.text.slice(a.text.indexOf("=") + 1);
  }
}

/** cat or tee with a heredoc: the files it writes, with the heredoc's text (after a file's text when it appends). */
function shWrites(prog: string, args: ShWord[], redirs: ShRedir[], st: ShState, cwd: string | null): void {
  const input = [...redirs].reverse().find(r => ["<<", "<<-", "<<<", "<"].includes(r.op) && (!r.fd || r.fd === "0"));
  if (!input || input.op === "<") return;
  const body = input.op === "<<<" ? (input.target ? input.target.text + "\n" : null) : input.body;
  if (body === null) return;
  const targets: { path: string; append: boolean }[] = [];
  for (const r of redirs) {
    if (![">", ">>", ">|", "&>", "&>>"].includes(r.op) || (r.fd && r.fd !== "1") || !r.target || r.target.dyn) continue;
    const p = shPath(r.target.text, cwd, r.target.raw);
    if (p) targets.push({ path: p, append: r.op.endsWith(">>") });
  }
  if (prog === "tee") {
    let append = false;
    const j = readOpts(args, 0, NO_OPTS, name => { if (name === "-a" || name === "--append") append = true; });
    for (const a of args.slice(j)) { const p = a.dyn ? null : shPath(a.text, cwd, a.raw); if (p) targets.push({ path: p, append }); }
  }
  for (const t of targets) st.files.set(t.path, t.append ? (st.files.get(t.path) ?? readSmall(t.path) ?? "") + body : body);
}

/** The job script sbatch reads: the file named, else what is fed to it (a heredoc, a here-string, < file). */
function jobScript(s: ShWord | undefined, redirs: ShRedir[], cwd: string | null, st: ShState, how: ShHow): { text: string | null; where: string } | null {
  const named = (w: ShWord, path: string) => (cwd !== st.start && !isAbsolute(w.text) ? path : w.text);
  if (s) {
    const path = s.dyn ? null : shPath(s.text, cwd, s.raw);
    if (!path) return null;
    if (st.files.has(path)) return { text: st.files.get(path)!, where: `an #SBATCH line of ${named(s, path)}, as this command writes it` };
    return { text: readSmall(path), where: `an #SBATCH line of ${named(s, path)}` };
  }
  if (how.argsFromStdin) return null;
  const input = [...redirs].reverse().find(r => ["<<", "<<-", "<<<", "<"].includes(r.op) && (!r.fd || r.fd === "0"));
  if (input?.op === "<") {
    const path = !input.target || input.target.dyn ? null : shPath(input.target.text, cwd, input.target.raw);
    if (!path) return null;
    return { text: st.files.get(path) ?? readSmall(path), where: `an #SBATCH line of ${named(input.target!, path)}` };
  }
  if (input) return { text: input.op === "<<<" ? (input.target ? input.target.text + "\n" : null) : input.body,
                      where: "an #SBATCH line of the heredoc fed to sbatch" };
  return null;
}

function shSubmit(prog: string, args: ShWord[], redirs: ShRedir[], vars: Record<string, string | null>, cwd: string | null,
                  st: ShState, out: { name: string; where: string }[], how: ShHow, run: ShRun, depth: number): void {
  const got: { opt: string[] | "unknown" | null; wrap: string | null; account: boolean; info: boolean } = { opt: null, wrap: null, account: false, info: false };
  const k = readOpts(args, 0, SUBMIT_TABLES.get(prog)!, (name, value, known) => {
    if (name === "-p" || name === "--partition") got.opt = known && value !== null && value !== "" ? partList(value) : "unknown";
    else if (name === "--wrap") got.wrap = value ?? "";
    else if (name === "-A" || name === "--account") got.account = value !== "";
    else if (["-h", "--help", "--usage", "-V", "--version"].includes(name)) got.info = true;
  });
  // the command srun or salloc runs, inside the allocation (srun's on a compute node)
  run.script = prog === "sbatch" && args[k] && got.wrap === null ? k + 1 : -1;
  if (prog !== "sbatch" && args[k] && !got.info) {
    shCommand(args, k, [], st, { ...vars }, cwd, out, depth + 1, { piped: true, bg: how.bg, remote: how.remote || prog === "srun", inJob: true });
  }
  const script = prog === "sbatch" && got.wrap === null && !got.info ? jobScript(args[k], redirs, cwd, st, how) : null;
  // what the job runs, on a compute node
  const job = got.info ? null : got.wrap ?? script?.text ?? null;
  if (job) shWalk(job, { ...shCopy(st), cwd, vars: {}, bg: false, remote: true, inJob: true }, [], depth + 1);
  const av = ACCT_VARS.get(prog)!;
  const account = got.account || (av in vars ? vars[av] !== "" : !!process.env[av]) ||
                  (!!script?.text && directiveValue(script.text, ["-A", "--account"]) !== null);
  run.submit = { info: got.info, account };
  if (got.opt === "unknown") return;
  if (got.opt) { for (const p of got.opt) out.push({ name: p, where: `the ${prog} option` }); return; }
  const vn = PART_VARS.get(prog)!;
  if (vn in vars) {
    const v = vars[vn];
    if (v === null) return;
    if (v !== "") { for (const p of partList(v)) out.push({ name: p, where: `${vn} in this command` }); return; }
  }
  const fp = script?.text ? directivePartitions(script.text) : null;
  if (fp) for (const p of fp) out.push({ name: p, where: script!.where });
}

/** Read a command: the partitions its submissions name, with where each is named, and the commands it runs. */
function readCommand(cmd: string, cwd?: string): { parts: { name: string; where: string }[]; runs: ShRun[] } {
  const parts: { name: string; where: string }[] = [];
  const start = resolve(cwd ?? process.cwd());
  const st: ShState = { cwd: start, start, oldpwd: null, dirs: [], vars: {}, files: new Map(), sv: { PWD: start }, runs: [], bg: false, remote: false, inJob: false };
  try { shWalk(cmd, st, parts, 0); }
  catch { /* a text this reader cannot follow: what was read before it is kept */ }
  return { parts, runs: st.runs };
}

/** Each partition a submission in this command names, with where it is named; cwd: the folder the command runs in. */
export function submittedPartitions(cmd: string, cwd?: string): { name: string; where: string }[] {
  return readCommand(cmd, cwd).parts;
}

/** Every command this text runs, in order (a heredoc being written, a quoted text and sbatch --wrap are not run here). */
export function shellRuns(cmd: string, cwd?: string): ShRun[] {
  return readCommand(cmd, cwd).runs;
}

/** The script a command runs, by its whole path where the folder is known, and the words after it. */
function runScript(r: ShRun): { path: string; args: string[] } | null {
  if (r.script < 0 || r.script >= r.argv.length) return null;
  const t = r.argv[r.script];
  const path = /^[^\s$`'"();|&<>]+$/.test(t) ? shPath(t, r.cwd) : null;
  return { path: path ?? t, args: r.argv.slice(r.script + 1) };
}

function checkAvoidedPartition(cmd: string, ctx: GuardContext): GuardVerdict | null {
  // a quick test first: bash -c 'sbatch …' names sbatch after a quote
  if (!/\b(sbatch|srun|salloc)\b/.test(cmd)) return null;
  const avoid = (ctx.cfg.runner?.slurm as any)?.avoid_partitions;
  if (!Array.isArray(avoid) || avoid.length === 0) return null;
  const hit = submittedPartitions(cmd, ctx.cwd).find(p => isAvoided(ctx.cfg, p.name));
  if (!hit) return null;
  const dflt = (ctx.cfg.runner?.slurm as any)?.default_partition;
  return {
    guard: "G3c",
    reason:
      `This job names the partition "${hit.name}" (${hit.where}), and runner.slurm.avoid_partitions in molagent.json ` +
      `says never to send a job there (it lists: ${avoid.join(", ")}).\n\n` +
      `Do not submit it there. Use runner.slurm.default_partition` +
      `${dflt ? ` (${dflt})` : " (not set)"} or another partition the user allows, and ask the user if none fits. ` +
      `Do not change runner.slurm.avoid_partitions yourself.`,
  };
}

// ─── G4 — polymer HEAD/TAIL ───────────────────────────────────────────────────
//
// HEAD and TAIL come from the user. Always. There is no other source, and this
// guard must never consult one.
//
// It previously compared the supplied ids against structure-analyze's detected
// pair. That was wrong in principle and wrong in fact: on a real conjugated
// monomer the detector returned a beta-carbon and a side-group carbon, so the
// guard would have blocked the user's correct answer and waved through the
// detector's incorrect one. Head/tail detection has since been removed from the
// package entirely.
//
// All this guard can verify from a command string is that both flags carry a
// value. It cannot know where the numbers came from, so the message does the
// remaining work: it states plainly that the only acceptable origin is the user.

const HEADTAIL_ASK =
  `HEAD and TAIL atom ids come from the USER and from nowhere else. Ask for ` +
  `them and wait for an answer:\n\n` +
  `  "I need the two polymerization sites as 1-based atom ids from this ` +
  `monomer. Give HEAD and TAIL as two integers. Each may be the dangling ` +
  `terminal H at the site, or the heavy atom it is bonded to."\n\n` +
  `Do not derive, detect, suggest or guess them — not from charges, atom ` +
  `ordering, bond orders, symmetry, a structural analysis, or a polymer you ` +
  `recognise. No tool in this package determines them.\n\n` +
  `A wrong pair does not fail: the build succeeds, the atom and bond counts ` +
  `come out exactly as expected because they depend only on HOW MANY atoms ` +
  `are removed and never on WHICH, and the overlap check passes. Nothing ` +
  `downstream catches it.`;

// A flag carries a value when a word that is not another flag follows it, or
// after = : bare (--head 182), quoted (--head "182") or a shell variable
// (--head "$HEAD"), which is how a caller that set HEAD=182 earlier writes it.
function carriesValue(args: string[], flag: string): boolean {
  return args.some((a, i) => a.startsWith(flag + "=") ? a.length > flag.length + 1
                                                     : a === flag && i + 1 < args.length && !args[i + 1].startsWith("-"));
}

function checkPolymerHeadTail(runs: ShRun[]): GuardVerdict | null {
  for (const r of runs) {
    const v = headTailOf(r);
    if (v) return v;
  }
  return null;
}

// Only the run of the script, with its own options. Naming it (ls, cat, grep,
// a note, a heredoc being written) is not a polymer request.
function headTailOf(r: ShRun): GuardVerdict | null {
  const s = runScript(r);
  if (!s) return null;
  const head = carriesValue(s.args, "--head");
  const tail = carriesValue(s.args, "--tail");

  if (/(^|\/)build_polymer\.py$/.test(s.path)) {
    if (head && tail) return null;
    if (s.args.some(a => a === "-h" || a === "--help")) return null;
    const missing = [!head && "--head", !tail && "--tail"].filter(Boolean).join(" and ");
    return {
      guard: "G4",
      reason: `build_polymer.py was called without ${missing}.\n\n` + HEADTAIL_ASK,
    };
  }

  // forcefield-opls takes the same two ids. Its AS-IS mode is the default and
  // is entirely legitimate with no polymer flags at all, so an absent trio is
  // not an error here — only a PARTIAL one is. A half-filled polymer request
  // means the remaining ids are about to be supplied from somewhere, and the
  // only permitted somewhere is the user.
  if (/forcefield-opls\/scripts\//.test(s.path)) {
    const nmon = carriesValue(s.args, "--n-monomers");
    const given = [head, tail, nmon].filter(Boolean).length;
    if (given === 0 || given === 3) return null;
    const missing = [!head && "--head", !tail && "--tail", !nmon && "--n-monomers"]
      .filter(Boolean).join(", ");
    return {
      guard: "G4",
      reason:
        `This is a partial polymer request: ${missing} still missing.\n\n` +
        HEADTAIL_ASK + `\n\n` +
        `Either supply all three flags from the user's own answer, or drop the ` +
        `polymer flags entirely — with none of them the skill parameterizes the ` +
        `file exactly as given, which is its default and is stated in the plan.`,
    };
  }

  return null;
}

// ─── G6 — writes inside the package folder ────────────────────────────────────
//
// pi's package update resets the installed package folder (git reset --hard): a change made there is lost. G6 blocks
// the edit and write tools and the shell commands that write there (redirections, tee, sed -i, perl -i, cp, mv, ln,
// rsync, install, rm, rmdir, unlink, touch, chmod, chown, chgrp); a link into the package is itself not the package. It is on when the package is inside the agent folder
// (an install) and off for a checkout elsewhere. What a script writes is not judged.

/** The package folder's real path when G6 is on, else null. */
function packageFolder(pkgRoot?: string, agentDir?: string | null): string | null {
  if (!pkgRoot || !agentDir) return null;
  try {
    const p = realpathSync(pkgRoot), a = realpathSync(agentDir);
    return p.startsWith(a + "/") ? p : null;
  } catch { return null; }
}

/** The path with the links of its nearest existing folder resolved (the file itself need not exist); entry: a link
 *  as the last part is itself what changes (rm, mv), so only its folder is resolved. */
function realPath(path: string, entry = false): string {
  if (entry) return resolve(realPath(dirname(path)), basename(path));
  let p = path;
  while (!existsSync(p) && dirname(p) !== p) p = dirname(p);
  try { return resolve(realpathSync(p), relative(p, path)); } catch { return path; }
}
const isDir = (path: string): boolean => { try { return statSync(path).isDirectory(); } catch { return false; } };

const inside = (path: string, dir: string): boolean => path === dir || path.startsWith(dir + "/");

function packageVerdict(what: string, path: string, pkg: string): GuardVerdict {
  const parts = relative(pkg, path).split("/");
  const skill = parts[0] === "packs" && parts.length >= 4 ? parts[3] : null;
  return {
    guard: "G6",
    reason: `${what} inside the package folder, which the next package update resets: the change would be lost.\n\n` +
      (skill
        ? `To change ${skill}: node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs mine ${skill} copies it to ` +
          `<agent folder>/skills/${skill}-local/, which pi uses in place of ${skill} after /reload; make the change there.`
        : "This file changes only with a package release: tell the user what you would change."),
  };
}

const TARGET_LAST = new Set(["cp", "mv", "ln", "rsync", "install"]);
const TARGET_ALL = new Set(["tee", "rm", "rmdir", "unlink", "touch"]);
const MODE_FIRST = new Set(["chmod", "chown", "chgrp"]);
const VALUE_OPTS: Record<string, Set<string>> = { touch: new Set(["-d", "-t", "-r"]), install: new Set(["-m", "-o", "-g"]) };

/** The files a run writes besides its redirections, as written; how: "file" (written through a link), "entry" (the
 *  link itself: rm, mv's sources), "dest" (cp, mv, ln's target: into it when it is a folder, else the entry or file). */
type Target = { path: string; how: "file" | "entry" | "dest" };
function runTargets(r: ShRun): Target[] {
  const args = r.argv.slice(1), ops: string[] = [];
  let target: string | null = null, script = false, inPlace = false;
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (a === "--") { ops.push(...args.slice(i + 1)); break; }
    if (r.prog === "sed" || r.prog === "perl") {
      if ((r.prog === "sed" ? /^-[nErsuz]*i/ : /^-[aclnpstwTWX0-9]*i/).test(a) || a.startsWith("--in-place")) inPlace = true;
      if (r.prog === "sed" && /^(-e|-f|--expression|--file)$/.test(a)) { script = true; i++; continue; }
      if (r.prog === "sed" && /^--(expression|file)=/.test(a)) { script = true; continue; }
      if (r.prog === "perl" && /^-[A-Za-z]*[eE]$/.test(a)) { script = true; i++; continue; }
    }
    if (TARGET_LAST.has(r.prog) && (a === "-t" || a === "--target-directory")) { target = args[++i] ?? null; continue; }
    if (TARGET_LAST.has(r.prog) && a.startsWith("--target-directory=")) { target = a.slice(19); continue; }
    if (VALUE_OPTS[r.prog]?.has(a)) { i++; continue; }
    if (!a.startsWith("-") || (r.prog === "chmod" && /^-[rwxXst]+$/.test(a))) ops.push(a);   // chmod -x: a mode
  }
  const as = (how: Target["how"]) => (path: string): Target => ({ path, how: path.endsWith("/") ? "file" : how });
  if (r.prog === "sed" || r.prog === "perl") return inPlace ? (script ? ops : ops.slice(1)).map(as("file")) : [];
  if (TARGET_LAST.has(r.prog)) {
    const dest = target ?? (ops.length >= 2 ? ops[ops.length - 1] : null);
    const out = dest && !/^[^/]*:/.test(dest) ? [as(r.prog === "mv" || r.prog === "ln" ? "dest" : "file")(dest)] : [];
    if (r.prog === "mv") out.push(...(target ? ops : ops.slice(0, -1)).map(as("entry")));   // a source leaves its folder
    return out;
  }
  if (r.prog === "rm" || r.prog === "rmdir" || r.prog === "unlink") return ops.map(as("entry"));
  if (TARGET_ALL.has(r.prog)) return ops.map(as("file"));
  if (MODE_FIRST.has(r.prog)) return ops.slice(1).map(as("file"));
  return [];
}

function checkPackageWrite(runs: ShRun[], pkg: string | null): GuardVerdict | null {
  if (!pkg) return null;
  for (const r of runs) {
    for (const w of r.writes ?? []) {
      const p = realPath(w);
      if (inside(p, pkg)) return packageVerdict(`The command writes ${w}`, p, pkg);
    }
    for (const t of runTargets(r)) {
      const abs = /[$`*?[]/.test(t.path) ? null : shPath(t.path, r.cwd);
      const p = abs && realPath(abs, t.how === "entry" || (t.how === "dest" && !isDir(abs)));
      if (p && inside(p, pkg)) return packageVerdict(`${r.prog} changes ${t.path}`, p, pkg);
    }
  }
  return null;
}

/** G6 for the edit and write tools: input.path, relative to cwd. */
export function evaluateToolGuards(toolName: string, input: any, ctx: { pkgRoot?: string; agentDir?: string | null; cwd?: string }): GuardVerdict | null {
  if (toolName !== "edit" && toolName !== "write") return null;
  const pkg = packageFolder(ctx.pkgRoot, ctx.agentDir);
  const path = typeof input?.path === "string" ? input.path.replace(/^@/, "") : "";
  const abs = pkg && path ? shPath(path, ctx.cwd ?? null) : null;
  const p = abs && realPath(abs);
  return p && pkg && inside(p, pkg) ? packageVerdict(`The ${toolName} tool changes ${path}`, p, pkg) : null;
}

/** G6 alone, for the tests: a shell command or an edit or write tool call. */
export function packageWrite(cmdOrTool: string | { toolName: string; input: any },
                             ctx: { pkgRoot: string; agentDir: string | null; cwd?: string }): GuardVerdict | null {
  return typeof cmdOrTool === "string"
    ? checkPackageWrite(shellRuns(cmdOrTool, ctx.cwd), packageFolder(ctx.pkgRoot, ctx.agentDir))
    : evaluateToolGuards(cmdOrTool.toolName, cmdOrTool.input, ctx);
}

// ─── Entry point ──────────────────────────────────────────────────────────────

/**
 * Evaluate G2-G4, G6 (and G3b, G3c) against a bash command. G5 (login-node compute) stays in
 * index.ts because it is policy-configurable and needs the confirm dialog.
 *
 * Returns the first verdict, or null when the command is allowed.
 */
export function evaluateGuards(cmd: string, ctx: GuardContext): GuardVerdict | null {
  const runs = shellRuns(cmd, ctx.cwd);
  return (
    checkPolymerHeadTail(runs) ??   // most consequential, and silent — check first
    checkBlockedSkill(runs, ctx) ??
    checkAvoidedPartition(cmd, ctx) ??
    checkPreflight(runs, ctx) ??
    checkAccountRequired(runs, ctx) ??
    checkPackageWrite(runs, packageFolder(ctx.pkgRoot, ctx.agentDir))
  );
}
