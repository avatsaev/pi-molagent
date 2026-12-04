/**
 * molagent — guards.ts  (cahier des charges §3)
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
 * Contract (§3.4):
 *   R3.1  every message says what is missing and who to ask — never just "denied"
 *   R3.2  use session state where available rather than guessing from text
 *   R3.3  login_node_compute_policy: "off" disables G5 ONLY.
 *         G1-G4 are not configurable: they protect correctness, not policy.
 */

import { readFileSync, statSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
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
}

export interface GuardVerdict {
  guard:  string;
  reason: string;
}

// ─── G1 — unfilled placeholders ───────────────────────────────────────────────
//
// Detection must survive real shell syntax used constantly by these skills:
//   awk '/@<TRIPOS>MOLECULE/{...}'     mol2 section headers
//   grep -c "^@<TRIPOS>ATOM" "$MOL"
//   cmd < file   2>&1   <<'EOF'   <(...)   ${VAR}   {1..10}   find -exec {} \;
//
// So a bare <WORD> is NOT treated as a placeholder — that would fire on every
// mol2 command in the package. What marks a real placeholder is prose inside
// the brackets (a space), a lowercase-hyphenated slug, or explicit filler.

const PLACEHOLDER_PATTERNS: Array<{ re: RegExp; what: (m: RegExpMatchArray) => string }> = [
  // <absolute path to the input .mol2>, <short molecule name>, <your slurm account>
  { re: /<[^<>\n]*\s[^<>\n]*>/, what: m => m[0] },
  // <your-slurm-account>, <cluster-name>, <partition-name>
  { re: /<[a-z]+(?:-[a-z]+)+>/, what: m => m[0] },
  // explicit filler tokens
  { re: /\b(CHANGEME|FIXME|TODO_[A-Z_]+|XXXXX+)\b/, what: m => m[0] },
  { re: /<your-[^<>\n]*>|\byour-(?:slurm-)?account\b|<\.\.\.>/, what: m => m[0] },
];

function checkPlaceholder(cmd: string): GuardVerdict | null {
  // Strip constructs that legitimately contain angle brackets before scanning.
  const scrubbed = cmd
    .replace(/@<[A-Za-z_]+>/g, "")      // @<TRIPOS>ATOM and friends
    .replace(/<<-?\s*['"]?\w+['"]?/g, "") // heredocs
    .replace(/<\(|>\(/g, "")            // process substitution
    .replace(/\d*>&\d*/g, "");          // fd redirection

  for (const { re, what } of PLACEHOLDER_PATTERNS) {
    const m = scrubbed.match(re);
    if (m) {
      return {
        guard: "G1",
        reason:
          `This command still contains an unfilled placeholder: ${what(m).trim()}\n\n` +
          `Do not substitute a value of your own. Ask the user what it should be, ` +
          `or read it from a file or from molagent.json, then run the command again ` +
          `with the real value.`,
      };
    }
  }
  return null;
}

// ─── G2 — invoking a blocked skill ────────────────────────────────────────────

function checkBlockedSkill(cmd: string, ctx: GuardContext): GuardVerdict | null {
  if (!ctx.probe) return null;
  const name = scriptSkill(cmd, ctx.probe.skills.map(s => s.skill));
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

const SUBMIT_RE = /(^|[\s;|&(])(sbatch|srun)\b/;

/** Does this command submit to a scheduler? Exported so the extension can run
 *  the preflight itself before G3 judges the verdict. */
export function isSubmission(cmd: string): boolean {
  return SUBMIT_RE.test(cmd);
}

function checkPreflight(cmd: string, ctx: GuardContext): GuardVerdict | null {
  if (!SUBMIT_RE.test(cmd)) return null;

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

function checkAccountRequired(cmd: string, ctx: GuardContext): GuardVerdict | null {
  if (!SUBMIT_RE.test(cmd)) return null;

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
interface ShState { cwd: string | null; start: string; oldpwd: string | null; dirs: (string | null)[]; vars: Record<string, string | null>; files: Map<string, string> }
interface ShHow { piped: boolean; argsFromStdin?: boolean }
const shCopy = (s: ShState): ShState => ({ cwd: s.cwd, start: s.start, oldpwd: s.oldpwd, dirs: [...s.dirs], vars: { ...s.vars }, files: s.files });

type OptTable = { value: Set<string>; optional: Set<string> };
const optTable = (o: { value: string[]; optional: string[] }): OptTable => ({ value: new Set(o.value), optional: new Set(o.optional) });
const SUBMIT_TABLES = new Map<string, OptTable>([["sbatch", optTable(SUBMIT_OPTIONS.sbatch)], ["srun", optTable(SUBMIT_OPTIONS.srun)],
                                                   ["salloc", optTable(SUBMIT_OPTIONS.salloc)]]);
const PREFIXES = new Map(Object.entries(SUBMIT_OPTIONS.prefixes).map(([k, v]) => [k, { ...v, t: optTable(v) }]));
const PART_VARS = new Map<string, string>(Object.entries(SUBMIT_OPTIONS.partition_variable));
const PART_VAR_NAMES = new Set(PART_VARS.values());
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

/** The partition of a job script's #SBATCH lines (the last one wins), read before its first command, as sbatch does. */
function directivePartitions(text: string): string[] | null {
  const got: { found: string[] | null } = { found: null };
  for (const line of text.split("\n")) {
    const t = line.trim();
    if (!t) continue;
    if (!t.startsWith("#")) break;
    if (!/^#SBATCH(\s|$)/.test(t)) continue;
    const words = shLex(t.slice(7).replace(/\s#.*$/, "")).flatMap(x => (x.k === "w" ? [x.w] : []));
    readOpts(words, 0, SUBMIT_TABLES.get("sbatch")!, (name, value) => {
      if ((name === "-p" || name === "--partition") && value !== null) got.found = partList(value);
    });
  }
  return got.found;
}

/** Every command of a shell text, in order, with the folder and variables each one sees. */
function shWalk(text: string, st: ShState, out: { name: string; where: string }[], depth: number): void {
  if (depth > 6) return;
  const scopes: ShState[] = [];
  let words: ShWord[] = [], redirs: ShRedir[] = [], before = "";
  const flush = (after: string) => {
    if (words.length || redirs.length) {
      const piped = before === "|" || before === "|&" || after === "|" || after === "|&" || after === "&";
      shSimple(words, redirs, st, out, depth, { piped });
    }
    words = []; redirs = []; before = after;
  };
  for (const t of shLex(text)) {
    if (t.k === "w") words.push(t.w);
    else if (t.k === "r") redirs.push(t.r);
    else {
      flush(t.v);
      if (t.v === "(") { scopes.push(st); st = shCopy(st); }
      else if (t.v === ")" && scopes.length) st = scopes.pop()!;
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
  const env: Record<string, string | null> = {};
  while (k < words.length && /^[A-Za-z_][A-Za-z0-9_]*\+?=/.test(words[k].raw)) {
    const w = words[k], name = w.raw.slice(0, w.raw.indexOf("=")).replace(/\+$/, "");
    if (PART_VAR_NAMES.has(name)) env[name] = w.dyn ? null : w.text.slice(w.text.indexOf("=") + 1);
    k++;
  }
  if (k >= words.length) { if (!how.piped) Object.assign(st.vars, env); return; }
  shCommand(words, k, redirs, st, { ...st.vars, ...env }, st.cwd, out, depth, how);
}

function shCommand(words: ShWord[], k: number, redirs: ShRedir[], st: ShState, vars: Record<string, string | null>, cwd: string | null,
                   out: { name: string; where: string }[], depth: number, how: ShHow): void {
  for (let guard = 0; guard < 16 && k < words.length; guard++) {
    const w = words[k];
    if (w.dyn) return;
    const prog = w.text.split("/").pop() ?? "";
    const pre = PREFIXES.get(prog);
    if (pre) {
      let j = readOpts(words, k + 1, pre.t, (name, value, known) => {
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
          if (PART_VAR_NAMES.has(name)) vars = { ...vars, [name]: words[j].dyn ? null : t.slice(t.indexOf("=") + 1) };
        }
      }
      j += pre.operands ?? 0;
      if (prog === "xargs") how = { ...how, argsFromStdin: true };
      k = j;
      continue;
    }
    if (SHELLS.has(prog)) {
      for (let j = k + 1; j < words.length; j++) {
        const t = words[j].text;
        if (t === "-o" || t === "+o" || t === "-O" || t === "+O") { j++; continue; }
        if (/^-[A-Za-z]*c[A-Za-z]*$/.test(t)) {
          if (words[j + 1]) shWalk(words[j + 1].text, { ...shCopy(st), cwd, vars: { ...vars } }, out, depth + 1);
          return;
        }
        if (!t.startsWith("-") && !t.startsWith("+")) return;
      }
      return;
    }
    if (prog === "eval") { shWalk(words.slice(k + 1).map(x => x.text).join(" "), st, out, depth + 1); return; }
    if (prog === "find") {
      for (let j = k + 1; j < words.length; j++) {
        if (!["-exec", "-execdir", "-ok", "-okdir"].includes(words[j].text)) continue;
        let e = j + 1;
        while (e < words.length && words[e].text !== ";" && words[e].text !== "+") e++;
        shCommand(words.slice(j + 1, e), 0, [], st, { ...vars }, cwd, out, depth + 1, { piped: true, argsFromStdin: true });
        j = e;
      }
      return;
    }
    if (prog === "cd" || prog === "pushd" || prog === "popd") { if (!how.piped) shCd(prog, words.slice(k + 1), st); return; }
    if (["export", "declare", "typeset", "local", "readonly"].includes(prog)) { if (!how.piped) shExport(prog, words.slice(k + 1), st); return; }
    if (prog === "unset") { if (!how.piped) for (const a of words.slice(k + 1)) delete st.vars[a.text]; return; }
    if (prog === "cat" || prog === "tee") { shWrites(prog, words.slice(k + 1), redirs, st, cwd); return; }
    if (SUBMIT_TABLES.has(prog)) { shSubmit(prog, words.slice(k + 1), redirs, vars, cwd, st, out, how); return; }
    return;
  }
}

function shCd(prog: string, args: ShWord[], st: ShState): void {
  if (prog === "popd") { st.oldpwd = st.cwd; st.cwd = st.dirs.length ? st.dirs.pop()! : null; return; }
  let k = 0;
  while (k < args.length && /^-[LPe@]+$/.test(args[k].text)) k++;
  if (args[k]?.text === "--") k++;
  const a = args[k];
  const to = !a ? (prog === "cd" ? process.env.HOME ?? null : null)
           : a.dyn ? null : a.text === "-" ? st.oldpwd : shPath(a.text, st.cwd, a.raw);
  if (prog === "pushd") st.dirs.push(st.cwd);
  st.oldpwd = st.cwd;
  st.cwd = to;
}

function shExport(prog: string, args: ShWord[], st: ShState): void {
  let unexport = false;
  for (const a of args) {
    if (/^[-+][A-Za-z]+$/.test(a.text)) { if (prog === "export" && /^-[A-Za-z]*n/.test(a.text)) unexport = true; continue; }
    const m = /^([A-Za-z_][A-Za-z0-9_]*)(\+?=)?/.exec(a.text);
    if (!m || !PART_VAR_NAMES.has(m[1])) continue;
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

function shSubmit(prog: string, args: ShWord[], redirs: ShRedir[], vars: Record<string, string | null>, cwd: string | null,
                  st: ShState, out: { name: string; where: string }[], how: ShHow): void {
  const got: { opt: string[] | "unknown" | null; wrap: boolean } = { opt: null, wrap: false };
  const k = readOpts(args, 0, SUBMIT_TABLES.get(prog)!, (name, value, known) => {
    if (name === "-p" || name === "--partition") got.opt = known && value !== null && value !== "" ? partList(value) : "unknown";
    else if (name === "--wrap") got.wrap = true;
  });
  if (got.opt === "unknown") return;
  if (got.opt) { for (const p of got.opt) out.push({ name: p, where: `the ${prog} option` }); return; }
  const vn = PART_VARS.get(prog)!;
  if (vn in vars) {
    const v = vars[vn];
    if (v === null) return;
    if (v !== "") { for (const p of partList(v)) out.push({ name: p, where: `${vn} in this command` }); return; }
  }
  if (prog !== "sbatch" || got.wrap) return;
  // the script: the file named, else what is fed to it (a heredoc, a here-string, < file)
  let text: string | null = null, where = "";
  const named = (w: ShWord, path: string) => (cwd !== st.start && !isAbsolute(w.text) ? path : w.text);
  const s = args[k];
  if (s) {
    const path = s.dyn ? null : shPath(s.text, cwd, s.raw);
    if (!path) return;
    if (st.files.has(path)) { text = st.files.get(path)!; where = `an #SBATCH line of ${named(s, path)}, as this command writes it`; }
    else { text = readSmall(path); where = `an #SBATCH line of ${named(s, path)}`; }
  } else if (!how.argsFromStdin) {
    const input = [...redirs].reverse().find(r => ["<<", "<<-", "<<<", "<"].includes(r.op) && (!r.fd || r.fd === "0"));
    if (input?.op === "<") {
      const path = !input.target || input.target.dyn ? null : shPath(input.target.text, cwd, input.target.raw);
      if (!path) return;
      text = st.files.get(path) ?? readSmall(path);
      where = `an #SBATCH line of ${named(input.target!, path)}`;
    } else if (input) {
      text = input.op === "<<<" ? (input.target ? input.target.text + "\n" : null) : input.body;
      where = "an #SBATCH line of the heredoc fed to sbatch";
    }
  }
  const fp = text === null ? null : directivePartitions(text);
  if (fp) for (const p of fp) out.push({ name: p, where });
}

/** Each partition a submission in this command names, with where it is named; cwd: the folder the command runs in. */
export function submittedPartitions(cmd: string, cwd?: string): { name: string; where: string }[] {
  const out: { name: string; where: string }[] = [];
  const start = resolve(cwd ?? process.cwd());
  try { shWalk(cmd, { cwd: start, start, oldpwd: null, dirs: [], vars: {}, files: new Map() }, out, 0); }
  catch { /* a text this reader cannot follow: nothing is read from it */ }
  return out;
}

function checkAvoidedPartition(cmd: string, ctx: GuardContext): GuardVerdict | null {
  // a looser test than SUBMIT_RE: bash -c 'sbatch …' names sbatch after a quote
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

// A flag carries a value when something follows it that is not another flag.
// The value may be bare (--head 182), quoted (--head "182"), joined
// (--head=182) or a shell variable (--head "$HEAD"), which is how a caller that
// set HEAD=182 earlier in the same script writes it. Matching digits alone
// rejected that last spelling and blocked a command whose ids were already the
// user's, which is the one thing this guard exists to protect.
function carriesValue(cmd: string, flag: string): boolean {
  return new RegExp(`${flag}[=\\s]+(?!-)\\S`).test(cmd);
}

function checkPolymerHeadTail(cmd: string): GuardVerdict | null {
  const head = carriesValue(cmd, "--head");
  const tail = carriesValue(cmd, "--tail");

  // Only when the script is being RUN. Naming it — ls, cat, grep — is not a
  // polymer request, and blocking that costs a round trip and explains nothing.
  if (/\bpython3?\b[^;|&]*\bbuild_polymer\.py/.test(cmd)) {
    if (head && tail) return null;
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
  if (/forcefield-opls\/scripts\//.test(cmd)) {
    const nmon = carriesValue(cmd, "--n-monomers");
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

// ─── Entry point ──────────────────────────────────────────────────────────────

/**
 * Evaluate G1-G4 (and G3b, G3c) against a bash command. G5 (login-node compute) stays in
 * index.ts because it is policy-configurable and needs the confirm dialog.
 *
 * Returns the first verdict, or null when the command is allowed.
 */
export function evaluateGuards(cmd: string, ctx: GuardContext): GuardVerdict | null {
  return (
    checkPolymerHeadTail(cmd) ??   // most consequential, and silent — check first
    checkBlockedSkill(cmd, ctx) ??
    checkAvoidedPartition(cmd, ctx) ??
    checkPreflight(cmd, ctx) ??
    checkAccountRequired(cmd, ctx) ??
    checkPlaceholder(cmd)
  );
}
