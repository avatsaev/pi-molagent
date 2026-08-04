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

export interface GuardContext {
  cfg:           MolagentConfig;
  probe:         EnvironmentProbe | null;
  /** Set by /molagent:preflight. Gates G3. */
  preflightDone: boolean;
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
  const m = cmd.match(/skills\/([a-z0-9-]+)\/scripts\//);
  if (!m) return null;

  const skill = ctx.probe.skills.find(s => s.skill === m[1]);
  if (!skill || skill.status === "ready") return null;

  return {
    guard: "G2",
    reason:
      `The skill "${skill.skill}" is not ready: missing ${skill.missing.join(", ")}.\n\n` +
      `Running its scripts now would fail partway through, often after submitting ` +
      `work. Tell the user exactly which of those keys are unset in molagent.json ` +
      `and ask them to set them, then run /molagent:doctor. Do not guess the values ` +
      `and do not work around the missing dependency.`,
  };
}

// ─── G3 — submitting before the preflight has run ─────────────────────────────

const SUBMIT_RE = /(^|[\s;|&(])(sbatch|srun)\b/;

function checkPreflight(cmd: string, ctx: GuardContext): GuardVerdict | null {
  if (ctx.preflightDone) return null;
  if (!SUBMIT_RE.test(cmd)) return null;

  // Nothing to check when there is no scheduler or no allocation command.
  const cluster = (ctx.cfg.cluster ?? {}) as any;
  if (cluster.scheduler === "none" || ctx.cfg.runner?.mode === "local") return null;

  return {
    guard: "G3",
    reason:
      `Nothing has been submitted yet: the preflight has not run in this session.\n\n` +
      `Run /molagent:preflight first. It reports whether the partition has room ` +
      `and, if it does not, what the alternatives are. Submitting blind is how a ` +
      `queue fills up or a colleague's allocation gets spent.\n` +
      `If this site has no allocation command, the preflight reports SKIPPED and ` +
      `you may proceed — but it must be run, and you must say in your report that ` +
      `no limit check was performed.`,
  };
}

// ─── G4 — polymer HEAD/TAIL ───────────────────────────────────────────────────

function checkPolymerHeadTail(cmd: string): GuardVerdict | null {
  if (!/build_polymer\.py/.test(cmd)) return null;
  const hasHead = /--head(?:[=\s]|$)/.test(cmd);
  const hasTail = /--tail(?:[=\s]|$)/.test(cmd);
  if (hasHead && hasTail) return null;

  const missing = [!hasHead && "--head", !hasTail && "--tail"].filter(Boolean).join(" and ");
  return {
    guard: "G4",
    reason:
      `build_polymer.py was called without ${missing}.\n\n` +
      `HEAD and TAIL atom ids must come from structure-analyze (its structure.json ` +
      `reports head_atom and tail_atom) or directly from the user. Never infer them ` +
      `from the molecule, from a similar monomer, or from atom ordering.\n\n` +
      `Wrong ids do not fail: the build succeeds, the atom and bond counts come out ` +
      `as expected, and the overlap check passes. The chain is simply connected at ` +
      `the wrong atoms, and nothing downstream will catch it.\n\n` +
      `Run structure-analyze on the monomer first, or ask the user for the two ids.`,
  };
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
    checkPlaceholder(cmd)
  );
}
