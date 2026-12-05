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
 *   R2.4  deep references stay in the skills (the entry skills lammps and gaussian, tools/<id>.md)
 *   R2.5  the rules are the package's AGENTS.md, injected whole, so text and prompt cannot drift
 *
 * Budget: LINE_BUDGET lines. Enforced by acceptance test A8.
 */

import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import type { MolagentConfig, Source } from "./config.js";
import type { EnvironmentProbe } from "./env-check.js";
import { listSkills } from "../lib/skills_view.mjs";
import { unsafeKey } from "../lib/keys.mjs";

// The rules, the site facts and the skill list, carried on every turn. Acceptance
// test A8 holds the block to this many lines.
export const LINE_BUDGET = 85;

/** Rendered when a value the model would otherwise invent is absent. */
const MISSING = "NOT CONFIGURED — ask the user";

/**
 * Part A — the rules: the package's AGENTS.md, whole.
 *
 * Read rather than duplicated in TypeScript: editing AGENTS.md must change
 * what sessions are told, or the two silently diverge (R2.5).
 */
export function extractRules(pkgRoot: string): string | null {
  const path = join(pkgRoot, "AGENTS.md");
  if (!existsSync(path)) return null;
  try {
    return readFileSync(path, "utf8").trim() || null;
  } catch {
    return null;
  }
}

/**
 * Render a value, marking it by where it came from: `*` a built-in default, `^` the project's file,
 * no mark the user's file.
 *
 * A built-in default such as submitter "sbatch" is a guess about the user's site, not a fact about it.
 * Presenting one unmarked is exactly the failure this section exists to remove: at a site where it is
 * wrong, an unmarked default is a wrong fact stated confidently.
 */
function val(merged: unknown, mark: string): string {
  if (merged === null || merged === undefined || merged === "") return MISSING;
  return `${String(merged)}${mark}`;
}

/** The files the config came from and the source of each value (config.ts loadConfig). */
export interface ConfigSources { files: Source[]; sources: Record<string, Source> }

/** The mark of a dotted path: from its source when known, else from the files' own values. */
function markOf(path: string, userCfg: Record<string, any>, src: ConfigSources | null): string {
  if (src) {
    const s = src.sources[path];
    return !s || s.layer === "package" || s.layer === "site" ? "*" : s.layer === "project" ? "^" : "";
  }
  return isSet(userCfg, path) ? "" : "*";
}

/** Was this dotted path present in the user's own file (not the defaults)? */
function isSet(userCfg: Record<string, any>, path: string): boolean {
  if (unsafeKey(path)) return false;
  let node: any = userCfg;
  for (const seg of path.split(".")) {
    if (node == null || typeof node !== "object" || !Object.hasOwn(node, seg)) return false;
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
function siteBlock(cfg: MolagentConfig, userCfg: Record<string, any>, src: ConfigSources | null): string[] {
  const cluster = (cfg.cluster ?? {}) as any;
  const slurm   = (cfg.runner?.slurm ?? {}) as any;
  const mode    = cfg.runner?.mode ?? "slurm";
  const local   = mode === "local" || cluster.scheduler === "none";
  const v = (p: string, m: unknown) => val(m, markOf(p, userCfg, src));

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
      `  account ${v("runner.slurm.account", slurm.account)}   partition ${v("runner.slurm.default_partition", slurm.default_partition)}   qos ${v("runner.slurm.qos", slurm.qos)}` +
        (Array.isArray(slurm.avoid_partitions) && slurm.avoid_partitions.length
          ? `   never ${slurm.avoid_partitions.join(", ")}${markOf("runner.slurm.avoid_partitions", userCfg, src)}` : ""),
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

/** The skills the work profile loads (null: every skill), and the kinds of work it leaves out. */
export interface Loading { loaded: string[] | null; notLoaded: string[] }

/** Part C — readiness, naming the exact key that blocks each skill. Only the skills that load. */
function skillBlock(probe: EnvironmentProbe | null, skillsView: string | null, pkgRoot: string, loading: Loading | null): string[] {
  if (!probe) return ["SKILLS  environment not probed — run /molagent:doctor"];
  const loaded  = loading?.loaded ? new Set(loading.loaded) : null;
  // a skill of the user's own packs loads in every work profile
  const skills  = loaded ? probe.skills.filter(s => loaded.has(s.skill) || s.user_pack) : probe.skills;
  const ready   = skills.filter(s => s.status === "ready").map(s => s.skill);
  const blocked = skills.filter(s => s.status !== "ready");

  const out = [`SKILLS ready (${ready.length}): ${ready.join(", ") || "none"}`];

  // A name with no address is what a filesystem scan looks like. The list above
  // is names only, so a model that has decided on one and wants to read it has
  // nowhere to go and falls back to `find /`, which walks the whole disk before
  // reaching an answer that was known all along.
  // The view's absolute path: the read tool does not expand $MOLAGENT_SKILLS.
  if (skillsView) {
    out.push(`  each is ${skillsView}/<name-above>/SKILL.md — read it there, never search for it.`);
  } else {
    // No view: name each ready skill's folder under packs/, on one line, since <field>/<pack> is not in its name.
    let where = new Map<string, string>();
    try { where = new Map(listSkills(pkgRoot).map(s => [s.name, `${s.field}/${s.pack}/${s.name}`] as [string, string])); } catch { /* the error is shown at session start */ }
    out.push(`  each is ${pkgRoot}/packs/<folder>/SKILL.md — read it there, never search for it (the skill view could not be made); folders: ` +
      (ready.filter(n => where.has(n)).map(n => where.get(n)).join(", ") || "none"));
  }

  if (loading?.notLoaded.length) {
    out.push(`  not loaded, by the user's choice: the skills for ${loading.notLoaded.join(", ")} — /molagent:onboarding adds them.`);
  }
  if (blocked.length) {
    out.push("  NOT ready — do not invoke these; report the missing key and ask the user; a value the user gives is set only with the tool molagent_config_write, after the user's yes in its dialog:");
    // each program it waits for with its config key (tools/<id>.md), so the key the header asks for is there to report
    const key = new Map((probe?.tools ?? []).map(t => [t.id, t.fix?.config ?? null] as [string, string | null]));
    for (const s of blocked.slice(0, 6)) {
      out.push(`    ${s.skill}: missing ${s.missing.map(id => (key.has(id) ? (key.get(id) ? `${id} (${key.get(id)})` : id) : `${id} (no tools file for ${id})`)).join(", ")}`);
    }
    if (blocked.length > 6) out.push(`    …and ${blocked.length - 6} more — see /molagent:doctor`);
  }
  return out;
}

/**
 * Assemble the full block. `probe` may be null when the environment has not
 * been probed yet; the block still renders, saying so.
 */
export function buildContextBlock(
  cfg: MolagentConfig,
  probe: EnvironmentProbe | null,
  pkgRoot: string,
  configSource: string | null,
  userConfig: Record<string, unknown> = {},
  cwd?: string,
  skillsView: string | null = null,
  loading: Loading | null = null,
  src: ConfigSources | null = null,
): string {
  const lines: string[] = [];

  const rules = extractRules(pkgRoot);
  if (rules) {
    lines.push(...rules.split("\n"));
  } else {
    // Losing the rules silently would be worse than a noisy fallback.
    lines.push(
      "RULES UNAVAILABLE — the package's AGENTS.md is missing or empty. Treat the login",
      "node as off-limits for compute, install nothing, and refactor no working script",
      "until the user restores the file.",
    );
  }

  lines.push("");
  lines.push(...siteBlock(cfg, userConfig as Record<string, any>, src));
  const files = src ? src.files.map(f => `${f.layer} ${f.file}`).join(" · ") : configSource;
  lines.push(`  config source ${files || "NONE FOUND — every value above is a built-in default. Ask the user to run /molagent:init --global"}`);
  lines.push("  * = built-in default, NOT from this user's config. Verify before relying on it. ^ = from the project's file.");

  lines.push("");
  lines.push(...skillBlock(probe, skillsView, pkgRoot, loading));

  // The entry skills of the programs (they name the skills of their pack and hold the program's knowledge), when loaded and ready.
  const entry = ["lammps", "gaussian"].filter(n => probe?.skills.some(s => s.skill === n && s.status === "ready") &&
                                                  (!loading?.loaded || loading.loaded.includes(n)));
  lines.push("");
  lines.push(...[
    "ENFORCED IN CODE, not advised — blocked: unfilled placeholders, scripts of a",
    "  not-ready skill, build_polymer.py without --head/--tail, submitting before",
    "  the allocation check returned FULL or UNPARSEABLE.",
    `MORE ON DEMAND — /molagent:doctor${entry.map(n => ` · the skill ${n}`).join("")}`,
  ]);

  return lines.join("\n");
}
