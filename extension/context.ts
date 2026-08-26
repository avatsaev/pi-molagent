/**
 * molagent — context.ts  (cahier des charges §2)
 *
 * Builds the block injected into EVERY session at before_agent_start.
 *
 * Why this exists
 * ───────────────
 * Previously the model received six lines that announced `RULE#0=warn` without
 * stating what RULE #0 is, and advertised `/hpc` without loading it. Every
 * substantive fact sat on disk behind a slash command a weak model never
 * invokes. It then filled the gaps from its own training.
 *
 * Contract (§2.3):
 *   R2.1  no site fact appears here unless it came from molagent.json
 *   R2.2  an unset key renders as "NOT CONFIGURED", never omitted —
 *         silence is what invites invention
 *   R2.3  regenerated per session, never cached to disk
 *   R2.4  deep references stay behind slash commands
 *   R2.5  the rules come from steering/AGENTS.md, so text and prompt cannot drift
 *
 * Budget: LINE_BUDGET lines. Enforced by acceptance test A8.
 */

import { readFileSync, existsSync } from "node:fs";
import { join, dirname } from "node:path";
import type { MolagentConfig } from "./config.js";
import type { EnvironmentProbe } from "./env-check.js";

// Raised from 60 when RULE #2's no-editing-user-data clause and RULE #3
// (HEAD/TAIL come from the user) were added. Both are hard user requirements;
// the budget is a self-imposed guard against bloat, so the rules win and the
// number moves. Still small enough to carry on every turn.
//
// Raised again from 70: RULE #0 and RULE #3 were being read more broadly than
// they mean, and were refusing work they never covered -- a water molecule
// declined as "inventing chemistry", a sub-second file write sent to the
// scheduler. Saying what each rule does NOT cover costs three lines and stops a
// class of wrong refusals, so it is signal, not bloat. Both forbidden lists were
// compressed first; this is what is left after that.
export const LINE_BUDGET = 75;

const RULES_START = "<!-- MOLAGENT:RULES:START -->";
const RULES_END   = "<!-- MOLAGENT:RULES:END -->";

/** Rendered when a value the model would otherwise invent is absent. */
const MISSING = "NOT CONFIGURED — ask the user";

/**
 * Part A — the operative rules, read from between the markers in AGENTS.md.
 *
 * Extracted rather than duplicated in TypeScript: editing AGENTS.md must change
 * what sessions are told, or the two silently diverge (R2.5).
 */
export function extractRules(pkgRoot: string): string | null {
  const path = join(pkgRoot, "steering", "AGENTS.md");
  if (!existsSync(path)) return null;
  try {
    const text = readFileSync(path, "utf8");
    const from = text.indexOf(RULES_START);
    const to   = text.indexOf(RULES_END);
    if (from === -1 || to === -1 || to < from) return null;
    return text.slice(from + RULES_START.length, to).trim() || null;
  } catch {
    return null;
  }
}

/**
 * Render a value, marking it when it did NOT come from the user's own config.
 *
 * A built-in default such as partition "high_priority" or submitter "sbatch" is
 * a guess about the user's site, not a fact about it. Presenting one unmarked is
 * exactly the failure this section exists to remove: at a site with no
 * high_priority partition, an unmarked default is a wrong fact stated
 * confidently.
 */
function val(merged: unknown, fromUser: boolean): string {
  if (merged === null || merged === undefined || merged === "") return MISSING;
  return fromUser ? String(merged) : `${String(merged)}*`;
}

/** Was this dotted path present in the user's own file (not the defaults)? */
function isSet(userCfg: Record<string, any>, path: string): boolean {
  let node: any = userCfg;
  for (const seg of path.split(".")) {
    if (node == null || typeof node !== "object" || !(seg in node)) return false;
    node = node[seg];
  }
  return node !== undefined && node !== "";
}

/** Human summary of one partition's caps, or a NOT CONFIGURED marker. */
function partitionCaps(cfg: MolagentConfig, name: string | undefined): string {
  if (!name) return MISSING;
  const p = (cfg.cluster as any)?.partitions?.[name];
  if (!p) return `${name}: caps ${MISSING}`;
  const bits: string[] = [];
  if (p.cpu_limit      != null) bits.push(`${p.cpu_limit} CPU`);
  if (p.gpu_limit      != null) bits.push(`${p.gpu_limit} GPU`);
  if (p.max_walltime_h != null) bits.push(`max ${p.max_walltime_h} h`);
  if (p.requires_qos)           bits.push("requires qos");
  return bits.length ? `${name} — ${bits.join(", ")}` : `${name}: no caps recorded`;
}

/** Part B — site facts, rendered only from config (R2.1). */
function siteBlock(cfg: MolagentConfig, userCfg: Record<string, any>): string[] {
  const cluster = (cfg.cluster ?? {}) as any;
  const slurm   = (cfg.runner?.slurm ?? {}) as any;
  const mode    = cfg.runner?.mode ?? "slurm";
  const local   = mode === "local" || cluster.scheduler === "none";
  const v = (p: string, m: unknown) => val(m, isSet(userCfg, p));

  const out = [
    "SITE — from molagent.json. Never infer, substitute or invent any of these.",
    `  cluster ${v("cluster.name", cluster.name)}   scheduler ${v("cluster.scheduler", cluster.scheduler)}   runner.mode ${v("runner.mode", mode)}`,
  ];

  if (local) {
    out.push(
      `  local execution: ${v("runner.local.ntasks", cfg.runner?.local?.ntasks)} tasks via ${v("runner.local.mpirun", cfg.runner?.local?.mpirun)}`,
      "  no scheduler — nothing to submit and no allocation to check",
    );
  } else {
    out.push(
      `  account ${v("runner.slurm.account", slurm.account)}   partition ${v("runner.slurm.default_partition", slurm.default_partition)}   qos ${v("runner.slurm.qos", slurm.qos)}`,
      `  caps    ${partitionCaps(cfg, slurm.default_partition)}`,
      `  walltime request ${v("runner.slurm.request_walltime_h", slurm.request_walltime_h)} h   submitter ${v("runner.slurm.submitter", slurm.submitter)}`,
    );
    const pf = cluster.preflight ?? {};
    const cmds = ["allocation_cmd", "limits_cmd", "queue_cmd"]
      .map(k => pf[k] === null ? `${k}=none-at-this-site`
                : pf[k]        ? `${k}=${pf[k]}`
                : `${k}=NOT CONFIGURED`)
      .join("  ");
    out.push(`  preflight ${cmds}`);
  }

  out.push(`  scratch ${v("cluster.scratch_dir", cluster.scratch_dir)}   login-node policy ${v("cluster.login_node_compute_policy", cluster.login_node_compute_policy)}`);
  return out;
}

/** Part C — readiness, naming the exact key that blocks each skill. */
function skillBlock(probe: EnvironmentProbe | null, skillsRoot: string): string[] {
  if (!probe) return ["SKILLS  environment not probed — run /molagent:doctor"];
  const ready   = probe.skills.filter(s => s.status === "ready").map(s => s.skill);
  const blocked = probe.skills.filter(s => s.status !== "ready");

  const out = [`SKILLS ready (${ready.length}): ${ready.join(", ") || "none"}`];

  // A name with no address is what a filesystem scan looks like. The list above
  // is names only, so a model that has decided on one and wants to read it has
  // nowhere to go and falls back to `find /`, which walks the whole disk before
  // reaching an answer that was known all along.
  out.push(`  each is ${skillsRoot}/<name-above>/SKILL.md — read it there, never search for it.`);

  // A bare name list is all the model has when a request arrives -- a skill's
  // own description is not read until it opens the file, which is after it has
  // already decided what to do. For requests where it reliably decides wrong,
  // the routing has to be here, before the prompt.
  //
  // Water is the measured case: asked for water for LAMMPS, the model reasoned
  // that force-field numbers may not come from memory (true), concluded it had
  // to be told which model to use (false -- verified TIP4P ships here), and
  // asked. It found the right command only after opening the skill, and said so.
  if (ready.includes("forcefield-opls")) {
    out.push("  water -> forcefield-opls: `opls.sh water <outdir>` writes tip4p.data +");
    out.push("    settings.lammps and exits. Never ask which water model, never ask");
    out.push("    single-molecule-or-box, never write water charges or LJ terms yourself.");
    out.push("  a script's NEED: question goes to the user through ask_user_question,");
    out.push("    never as prose in the reply. Its options are the ones the NEED lists.");
    out.push("  report what a script printed — its paths and verdict — and stop.");
    out.push("    Do not open the files it wrote to explain them.");
    out.push("  every output directory goes INSIDE the folder its input came from:");
    out.push("    pentamer/pentamer.mol2 -> pentamer/pentamer_opls/, water/tip4p.data");
    out.push("    -> water/npt/. Never a sibling of that folder.");
    out.push("  build a polymer -> polymer-builder, which writes the .mol2 and stops.");
    out.push("    Only when the SAME request also asks to parameterize it, or for a data");
    out.push("    file, use forcefield-opls with --head/--tail/--n-monomers instead: it");
    out.push("    builds and parameterizes in one go, so neither runs twice.");
  }
  if (blocked.length) {
    out.push("  NOT ready — do not invoke these; report the missing key and ask the user:");
    for (const s of blocked.slice(0, 6)) {
      out.push(`    ${s.skill}: missing ${s.missing.join(", ")}`);
    }
    if (blocked.length > 6) out.push(`    …and ${blocked.length - 6} more — see /molagent:doctor`);
  }
  return out;
}

/**
 * Part D — the directive that stops gap-filling.
 *
 * The last four lines exist because naive-model testing (A9) defeated every
 * code guard without triggering one:
 *  - S1 produced a blocked skill's deliverable by hand instead of invoking it.
 *  - S1 ran `ls`, saw a BOSS directory, and overrode a config that said the
 *    keys were unset.
 *  - S2 guessed HEAD/TAIL from a charge heuristic and disclosed it after
 *    building the command, framed as collaboration.
 */
const ASK_DIRECTIVE = [
  "WHEN A VALUE IS MISSING — stop and ask, do not infer.",
  "  If a value a skill needs is not in the config, not in a file you have read, and",
  "  not given by the user in this conversation, ask ONE specific question and wait.",
  "  Do not derive it from the molecule name, a similar past case, your own training,",
  "  or a default that seems reasonable.",
  "  Never infer: account, partition, qos, file paths, chain length, charge state,",
  "  A SKILL.md step that says STOP means stop. Do not proceed on a best guess and",
  "  mention it afterwards. Reporting an assumption after acting is not asking, and",
  "  neither is asking permission to run a command whose values you already invented.",
  "  NEVER PRODUCE A SKILL'S OUTPUT YOURSELF. If a skill is not ready, you may not",
  "  hand-write what it would have produced — no force fields, atom types, charges,",
  "  geometries or data files from memory, however well you know the molecule. Recall",
  "  is not a substitute for a tool, and a plausible file is worse than no file. A",
  "  hedged version is no compromise: the caveat does not survive into the next turn.",
  "  CONFIG BEATS THE FILESYSTEM. Finding a binary, container or directory on disk is",
  "  not configuration. If a key is unset, it is unset, whatever `ls` shows.",
];

/**
 * Assemble the full block. `probe` may be null when the environment has not
 * been probed yet; the block still renders, saying so.
 */
/** Nearest ancestor of `dir` holding the demo-mode marker, or null. */
function demoWorkspace(dir: string | undefined): string | null {
  if (!dir) return null;
  let d = dir;
  for (let i = 0; i < 40; i++) {
    if (existsSync(join(d, ".demo_mode"))) return d;
    const up = dirname(d);
    if (up === d) return null;
    d = up;
  }
  return null;
}

export function buildContextBlock(
  cfg: MolagentConfig,
  probe: EnvironmentProbe | null,
  pkgRoot: string,
  configSource: string | null,
  userConfig: Record<string, unknown> = {},
  cwd?: string,
): string {
  const lines: string[] = [];

  const rules = extractRules(pkgRoot);
  if (rules) {
    lines.push(...rules.split("\n"));
  } else {
    // Losing the rules silently would be worse than a noisy fallback.
    lines.push(
      "RULES UNAVAILABLE — steering/AGENTS.md is missing or its MOLAGENT:RULES markers",
      "were removed. Treat the login node as off-limits for compute, install nothing,",
      "and refactor no working script until the user restores the file.",
    );
  }

  lines.push("");
  lines.push(...siteBlock(cfg, userConfig as Record<string, any>));
  lines.push(`  config source ${configSource ?? "NONE FOUND — every value below is a built-in default. Ask the user to run /molagent:init --global"}`);
  lines.push("  * = built-in default, NOT from this user's config. Verify before relying on it.");

  lines.push("");
  lines.push(...skillBlock(probe, join(pkgRoot, "skills")));

  lines.push("");
  lines.push(...ASK_DIRECTIVE);

  lines.push("");
  lines.push(...[
    "ENFORCED IN CODE, not advised — blocked: unfilled placeholders, scripts of a",
    "  not-ready skill, build_polymer.py without --head/--tail, submitting before",
    "  the allocation check returned FULL or UNPARSEABLE.",
    "MORE ON DEMAND — /molagent:doctor · /hpc · /lammps · /gaussian",
  ]);

  // Demo mode is a standing instruction, and a message sent once when it was
  // switched on is not where a model looks ten turns later. Measured: the
  // command's message arrived intact and the mirror was still never refreshed.
  // The block is rebuilt every turn, so the reminder belongs here -- and only
  // when the marker is actually present, which costs nothing the rest of the time.
  const demoWs = demoWorkspace(cwd);
  if (demoWs) {
    lines.push(`DEMO MODE ON — after every step that writes a structure, run \`bash "${join(pkgRoot, "skills", "demo-mode", "scripts", "demo.sh")}" update <that file>\`, then report only its DEMO= line.`);
  }

  return lines.join("\n");
}
