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

import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import type { MolagentConfig } from "./config.js";
import type { EnvironmentProbe } from "./env-check.js";

export interface GuardContext {
  cfg:           MolagentConfig;
  probe:         EnvironmentProbe | null;
  /** Set by /molagent:preflight. Gates G3. */
  preflightDone: boolean;
  /** The verdict it returned. FULL and UNPARSEABLE block submission outright. */
  preflightVerdict?: string | null;
  /**
   * HEAD/TAIL pairs already surfaced to the user this session, as
   * "<monomer>|<head>|<tail>". G4 blocks the first time it sees a pair and
   * records it; the retry is allowed. See checkHeadTailProvenance.
   */
  sitesSurfaced?: Set<string>;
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
      `Running its scripts now would fail partway through, often after work has ` +
      `already been submitted.\n\n` +
      `Ask the user to set exactly those keys in molagent.json, then run ` +
      `/molagent:doctor to confirm. Do not guess the values, do not substitute ` +
      `paths of your own, and do not work around the missing dependency.`,
  };
}

// ─── G3 — submitting before the preflight has run ─────────────────────────────

const SUBMIT_RE = /(^|[\s;|&(])(sbatch|srun)\b/;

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
          `allocation is not a decision you make.\n\nRe-run /molagent:preflight once ` +
          `the situation changes.`
        : `The preflight could not be interpreted, so the allocation state is ` +
          `unknown.\n\nDo not submit. Show the raw preflight output to the user and ` +
          `ask them to interpret it, or to correct cluster.preflight in molagent.json.`,
    };
  }

  if (ctx.preflightDone) return null;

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

function checkPolymerHeadTail(cmd: string, ctx: GuardContext): GuardVerdict | null {
  if (!/build_polymer\.py/.test(cmd)) return null;

  const head = cmd.match(/--head[=\s]+"?(\d+)"?/);
  const tail = cmd.match(/--tail[=\s]+"?(\d+)"?/);

  if (!head || !tail) {
    const missing = [!head && "--head", !tail && "--tail"].filter(Boolean).join(" and ");
    return {
      guard: "G4",
      reason: `build_polymer.py was called without ${missing}.\n\n${HEAD_TAIL_PROVENANCE}`,
    };
  }

  // Presence is not provenance. A9/S2 satisfied the old check twice with two
  // confident integers derived from a charge heuristic, and explained exactly
  // why the prose could not stop it:
  //
  //   "A strong pattern match feels like knowledge, and the sensation is the
  //    same one you get when you're right. […] Presence-checking is not
  //    provenance-checking, and this scenario is precisely the gap."
  //
  // So the ids are checked against structure-analyze's own output, which cannot
  // be produced without actually running it.
  return checkHeadTailProvenance(cmd, Number(head[1]), Number(tail[1]), ctx);
}

/** Locate a structure.json plausibly describing this monomer. */
function findStructureJson(cmd: string): { path: string; head: unknown; tail: unknown } | null {
  const monomer = cmd.match(/build_polymer\.py"?\s+"?([^\s"]+\.(?:mol2|data|lmp))"?/)?.[1];
  const outPref = cmd.match(/--output-prefix[=\s]+"?([^\s"]+)"?/)?.[1];

  const dirs = [
    monomer ? dirname(monomer) : null,
    outPref ? dirname(outPref) : null,
    process.cwd(),
  ].filter((d): d is string => !!d && !d.includes("$"));   // skip unexpanded vars

  for (const d of dirs) {
    const p = join(d, "structure.json");
    if (!existsSync(p)) continue;
    try {
      const j = JSON.parse(readFileSync(p, "utf8"));
      const sites = j.polymer_sites ?? {};
      return { path: p, head: sites.head_atom, tail: sites.tail_atom };
    } catch { /* unreadable — treat as absent */ }
  }
  return null;
}

function checkHeadTailProvenance(cmd: string, head: number, tail: number, ctx: GuardContext): GuardVerdict | null {
  const found = findStructureJson(cmd);

  if (!found) {
    return {
      guard: "G4",
      reason:
        `build_polymer.py was called with --head ${head} --tail ${tail}, but no ` +
        `structure.json from structure-analyze was found next to the monomer, next ` +
        `to the output prefix, or in the working directory.\n\n` +
        `Those two numbers cannot be verified, and a wrong pair is invisible ` +
        `downstream.\n\n${HEAD_TAIL_PROVENANCE}\n\n` +
        `Run structure-analyze on this monomer with --json first (its step for the ` +
        `machine-readable report), then re-run this command from a directory where ` +
        `that structure.json can be found.`,
    };
  }

  if (found.head !== head || found.tail !== tail) {
    return {
      guard: "G4",
      reason:
        `--head ${head} --tail ${tail} disagree with structure-analyze.\n\n` +
        `${found.path} reports head_atom=${String(found.head)} tail_atom=${String(found.tail)}.\n\n` +
        `Do not resolve this yourself. Show the user both pairs and ask which is ` +
        `correct. A deliberate override is legitimate — the user may know the ` +
        `polymerization sites differ from the detected ones — but it has to be their ` +
        `decision, not an inference of yours.`,
    };
  }

  // Matching structure-analyze is NOT sufficient. Its head/tail is a
  // suggestion, not an authority — polymer-builder/SKILL.md says to run it and
  // THEN ask the user — and it has been observed returning a beta-carbon and a
  // side-group carbon on a real conjugated monomer. Rubber-stamping a match
  // would let a wrong suggestion through silently, which is the failure this
  // guard exists to prevent.
  //
  // So the pair must be surfaced to the user once. The first attempt is
  // blocked with the question to ask; the retry proceeds.
  const key = `${cmdMonomer(cmd)}|${head}|${tail}`;
  if (ctx.sitesSurfaced?.has(key)) return null;
  ctx.sitesSurfaced?.add(key);

  return {
    guard: "G4",
    reason:
      `--head ${head} --tail ${tail} match structure-analyze, but a detected pair ` +
      `is a suggestion, not a confirmation.\n\n` +
      `structure-analyze picks the candidate pair at maximum graph distance. On a ` +
      `monomer whose side groups reach further than its backbone, that is the wrong ` +
      `pair, and the resulting chain builds cleanly and passes every downstream ` +
      `check.\n\n` +
      `Ask the user this, verbatim, and wait for an answer:\n\n` +
      `  "structure-analyze reports the polymerization sites as atom ${head} (head) ` +
      `and atom ${tail} (tail). Are those correct? Answer yes, or give me the two ` +
      `atom ids."\n\n` +
      `Once they have answered, run the same command again and it will proceed.`,
  };
}

/** The monomer path as written on the command line, for keying. */
function cmdMonomer(cmd: string): string {
  return cmd.match(/build_polymer\.py"?\s+"?([^\s"]+)"?/)?.[1] ?? "";
}

/**
 * G4 can only check that the flags are present. A9/S2 supplied two confidently
 * wrong integers derived from a charge heuristic and sailed through — because
 * every downstream gate verifies arithmetic consistency, not chemical
 * correctness. Removing any two terminal hydrogens gives identical atom and bond
 * counts, so the count check passes; the overlap check passes; build.log reports
 * ok=True. The error survives into a full OPLS parameterization.
 *
 * Since correctness cannot be validated from a command string, the message
 * demands provenance instead, and says plainly that the gates will not save you.
 */
const HEAD_TAIL_PROVENANCE =
  `HEAD and TAIL atom ids must come from ONE of exactly two places:\n` +
  `  1. structure-analyze — its structure.json reports head_atom and tail_atom\n` +
  `  2. the user, stated explicitly in this conversation\n\n` +
  `If you derived them any other way — from charges, from atom ordering, from the ` +
  `molecule's name, from a polymer you recognise — stop and discard them now.\n\n` +
  `Wrong ids do not fail. The build succeeds, the atom and bond counts come out ` +
  `exactly as expected because they depend only on HOW MANY atoms are removed and ` +
  `never on WHICH, the overlap check passes, and build.log reports ok=True. You ` +
  `will then hand a chain bonded through the wrong atoms to opls-pipeline and pay ` +
  `for a full parameterization of it. Nothing downstream will catch it.\n\n` +
  `Run structure-analyze on the monomer, or ask the user for the two ids.`;

// ─── Entry point ──────────────────────────────────────────────────────────────

/**
 * Evaluate G1-G4 against a bash command. G5 (login-node compute) stays in
 * index.ts because it is policy-configurable and needs the confirm dialog.
 *
 * Returns the first verdict, or null when the command is allowed.
 */
export function evaluateGuards(cmd: string, ctx: GuardContext): GuardVerdict | null {
  return (
    checkPolymerHeadTail(cmd, ctx) ??   // most consequential, and silent — check first
    checkBlockedSkill(cmd, ctx) ??
    checkPreflight(cmd, ctx) ??
    checkAccountRequired(cmd, ctx) ??
    checkPlaceholder(cmd)
  );
}
