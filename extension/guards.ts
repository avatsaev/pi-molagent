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

import type { MolagentConfig } from "./config.js";
import type { EnvironmentProbe } from "./env-check.js";
import { scriptSkill } from "./paths.js";

export interface GuardContext {
  cfg:           MolagentConfig;
  probe:         EnvironmentProbe | null;
  /** Set when the allocation check has run this session. Gates G3. */
  preflightDone: boolean;
  /** The verdict it returned. FULL and UNPARSEABLE block submission outright. */
  preflightVerdict?: string | null;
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
 * Evaluate G1-G4 against a bash command. G5 (login-node compute) stays in
 * index.ts because it is policy-configurable and needs the confirm dialog.
 *
 * Returns the first verdict, or null when the command is allowed.
 */
export function evaluateGuards(cmd: string, ctx: GuardContext): GuardVerdict | null {
  return (
    checkPolymerHeadTail(cmd) ??   // most consequential, and silent — check first
    checkBlockedSkill(cmd, ctx) ??
    checkPreflight(cmd, ctx) ??
    checkAccountRequired(cmd, ctx) ??
    checkPlaceholder(cmd)
  );
}
