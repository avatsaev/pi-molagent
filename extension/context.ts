/**
 * molagent — context.ts
 *
 * Builds the block every session carries: a section of the system prompt, set at before_agent_start.
 *
 * Why this exists
 * ───────────────
 * Previously the model received six lines that announced `RULE#0=warn` without
 * stating what RULE #0 is, and advertised `/hpc` without loading it. Every
 * substantive fact sat on disk behind a slash command a weak model never
 * invokes. It then filled the gaps from its own training.
 *
 * Contract:
 *   R2.1  no site fact appears here unless it came from the user's files (site.json, molagent.json for the programs)
 *   R2.2  an unset key renders as "NOT CONFIGURED", never omitted —
 *         silence is what invites invention
 *   R2.3  regenerated per session, never cached to disk
 *   R2.4  deep references stay in the packs (each pack's README.md and references/) and in tools/<id>.md
 *   R2.5  the rules are the package's AGENTS.md, injected whole, so text and prompt cannot drift, less each
 *         rule line the user switched off (rules.off, their own file only); its part Fields and packs and the
 *         packs' folder are filled in here (lib/layers.mjs), with the skills in no pack below the fields
 *
 * Budget: LINE_BUDGET lines besides the fields, the packs and the skills in no pack. Enforced by acceptance test A8.
 */

import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import type { MolagentConfig, Source } from "./config.js";
import type { EnvironmentProbe } from "./env-check.js";
import { FIELDS_MARK, PACKS_MARK, fieldLines, noPackLines } from "../lib/layers.mjs";
import type { MapEntry } from "../lib/skill_map.mjs";
import { unsafeKey } from "../lib/keys.mjs";

// The rules and the site facts. Acceptance test A8 holds the block to this many lines besides the fields, the packs and
// the skills in no pack, which grow with the user's own.
export const LINE_BUDGET = 85;

/** The block's section of the system prompt: pi wraps it in a tag of this name. */
export const CONTEXT_SECTION = "molagent";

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

/** A rule line or an entry of rules.off as they are compared: no leading "- ", lower case, one space for each run. */
const ruleKey = (t: string): string => t.replace(/^\s*-\s+/, "").toLowerCase().replace(/\s+/g, " ").trim();

export interface RulesOff {
  /** The rules as injected: each line one entry matched left out, and a section heading with no rule left. */
  text: string;
  /** The entries that matched exactly one rule line, with that line. */
  off: { entry: string; line: string }[];
  /** One sentence per entry that matched no rule line or more than one; such an entry leaves every line in. */
  problems: string[];
}

/**
 * The user's rules.off applied to the package's AGENTS.md. Each entry is the opening words of one rule line ("- "
 * lines), matched from the start of the line, case and spaces aside. An entry that matches no line, or more than
 * one, takes nothing out and is named in problems, so a rule reworded by an update shows. A section ("## " heading)
 * whose every rule is out loses its heading too.
 */
export function rulesOff(rules: string, entries: unknown): RulesOff {
  const list = Array.isArray(entries) ? entries.filter((e): e is string => typeof e === "string") : [];
  const lines = rules.split("\n");
  const drop = new Set<number>();
  const off: RulesOff["off"] = [], problems: string[] = [];
  for (const entry of list) {
    const k = ruleKey(entry);
    if (!k) { problems.push(`rules.off entry "${entry}" is empty; nothing is switched off by it.`); continue; }
    const hits = lines.map((l, i) => (/^- /.test(l) && ruleKey(l).startsWith(k) ? i : -1)).filter(i => i >= 0);
    if (hits.length === 1) { drop.add(hits[0]); off.push({ entry, line: lines[hits[0]] }); }
    else problems.push(hits.length
      ? `rules.off entry "${entry}" matches ${hits.length} rules of the package's AGENTS.md; nothing is switched off by it: give more of the rule's opening words.`
      : `rules.off entry "${entry}" matches no rule of the package's AGENTS.md (reworded by an update?); nothing is switched off by it.`);
  }
  // a section with no rule left: its heading, the blank line before it and its blank lines go too, so one blank line
  // stays between the sections around it
  for (let i = 0; i < lines.length; i++) {
    if (!/^## /.test(lines[i])) continue;
    let j = i + 1, any = false;
    for (; j < lines.length && !/^#{1,2} /.test(lines[j]); j++) if (/^- /.test(lines[j]) && !drop.has(j)) any = true;
    if (!any && [...drop].some(d => d > i && d < j)) {
      drop.add(i);
      if (i > 0 && lines[i - 1].trim() === "") drop.add(i - 1);
      for (let k = i + 1; k < j - 1; k++) if (lines[k].trim() === "") drop.add(k);
    }
  }
  return { text: lines.filter((_, i) => !drop.has(i)).join("\n"), off, problems };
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
    return !s || s.layer === "package" ? "*" : s.layer === "project" ? "^" : "";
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
function siteBlock(cfg: MolagentConfig, userCfg: Record<string, any>, src: ConfigSources | null, probe: EnvironmentProbe | null): string[] {
  const cluster = (cfg.cluster ?? {}) as any;
  const slurm   = (cfg.runner?.slurm ?? {}) as any;
  const mode    = cfg.runner?.mode ?? "slurm";
  const local   = mode === "local" || cluster.scheduler === "none";
  const v = (p: string, m: unknown) => val(m, markOf(p, userCfg, src));

  const out = [
    "SITE — from site.json",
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
      `  walltime request ${slurm.request_walltime_h == null ? "unset (a job names no time: the scheduler's default)" : `${v("runner.slurm.request_walltime_h", slurm.request_walltime_h)} h`}   submitter ${v("runner.slurm.submitter", slurm.submitter)}`,
    );
    const pf = cluster.preflight ?? {};
    const cmds = ["allocation_cmd", "limits_cmd", "queue_cmd"]
      .map(k => pf[k] === null ? `${k}=none-at-this-site`
                : pf[k]        ? `${k}=${pf[k]}`
                : `${k}=NOT CONFIGURED`)
      .join("  ");
    out.push(`  preflight ${cmds}`);
  }

  out.push(`  scratch ${v("cluster.scratch_dir", cluster.scratch_dir)}`);
  const minutes = v("cluster.login_node_minutes", cluster.login_node_minutes);
  out.push(minutes === MISSING ? `  login node: the minutes a command may run here ${MISSING}` : `  login node: a command here finishes within ${minutes} minutes`);
  out.push(...pythonLine(probe));
  return out;
}

/** newer: the skills pi uses the user's own version of while the package's changed since (lib/updates.mjs newerShipped). */
/** entries: the skills pi loaded for this chat (lib/skill_map.mjs buildEntries); null when pi gave no list. */
/** agentDir: pi's agent folder, for the user's own packs. */
export interface Loading { newer?: { name: string; dir: string }[]; entries?: MapEntry[] | null; agentDir?: string | null }

/**
 * What a skill that is not ready misses, each program with its config key (tools/<id>.md), so the key the NOT ready
 * line asks for is there to report; a program that is there but whose route goes through one missing or broken names
 * that one as the cause.
 */
export function missingOf(probe: EnvironmentProbe | null): (e: { missing?: string[] }) => string {
  const key = new Map((probe?.tools ?? []).map(t => [t.id, t.fix?.config ?? null] as [string, string | null]));
  const tool = new Map((probe?.tools ?? []).map(t => [t.id, t] as [string, any]));
  const name = (id: string) => (key.has(id) ? (key.get(id) ? `${id} (${key.get(id)})` : id) : `${id} (no tools file for ${id})`);
  const through = (id: string): string[] => {
    const t = tool.get(id);
    if (t?.state !== "broken" || !/its route needs/.test(t.note ?? "")) return [];
    return (t.via ?? []).filter((v: string) => ["missing", "broken"].includes(tool.get(v)?.state));
  };
  return e => {
    const miss = e.missing ?? [];
    const own = miss.filter(id => !through(id).length), routed = miss.filter(id => through(id).length);
    return [...(own.length ? [`missing ${own.map(name).join(", ")}`] : []),
            ...routed.map(id => `${name(id)} is set, but its route needs ${through(id).map(name).join(", ")}`)].join("; ");
  };
}

/** The entries of every skill the probe found, when pi gave no list of the skills it loaded: all count as on. */
export function entriesOfProbe(probe: EnvironmentProbe | null, view: string | null): MapEntry[] {
  return (probe?.skills ?? []).map(s => ({ name: s.skill, description: "", path: view ? `${view}/${s.skill}/SKILL.md` : "",
                                           field: (s as any).field ?? null, pack: (s as any).pack ?? null,
                                           ready: s.status === "ready", missing: s.missing ?? [] }));
}

/**
 * The Python of analysis and plot scripts, a fact of this machine: binaries.python, else $PI_STUDIO_PYTHON, else
 * python3 (tools/python.md), so a model never probes interpreters or installs one itself.
 */
function pythonLine(probe: EnvironmentProbe | null): string[] {
  if (!probe) return [];
  const tool = new Map((probe.tools ?? []).map(t => [t.id, t] as [string, any]));
  const py = tool.get("python");
  const from = py?.source === "PI_STUDIO_PYTHON" ? "the Pi-Studio daemon's managed Python" : py?.source;
  const lacking = ["numpy", "pandas", "matplotlib"].filter(id => tool.get(id)?.state !== "found");
  return [`  python for analysis and plot scripts: ${py?.state === "found" && py.path
    ? `${py.path} (${from})${lacking.length ? `, missing ${lacking.join(", ")}: ask the user which Python to use, install nothing` : ""}`
    : "NOT FOUND — ask the user which Python to use, install nothing; /molagent:doctor"}`];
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
    // the user's rules.off first, then the marks: the fields and packs, the skills in no pack below them, the packs' folder
    const agentDir = loading?.agentDir ?? null;
    const entries = loading?.entries ?? entriesOfProbe(probe, skillsView);
    const missing = missingOf(probe);
    const fields = [...fieldLines({ pkgRoot, agentDir, entries })];
    const loose = noPackLines({ pkgRoot, agentDir, entries, view: skillsView, missing });
    const filled = rulesOff(rules, (cfg as any).rules?.off).text
      .split(FIELDS_MARK).join([...fields, ...(loose.length ? ["", ...loose] : [])].join("\n"))
      .split(PACKS_MARK).join(join(pkgRoot, "packs"));
    lines.push(...filled.split("\n"));
  } else {
    // Losing the rules silently would be worse than a noisy fallback.
    lines.push(
      "RULES UNAVAILABLE — the package's AGENTS.md is missing or empty. Treat the login",
      "node as off-limits for compute, install nothing, and refactor no working script",
      "until the user restores the file.",
    );
  }

  lines.push("");
  lines.push(...siteBlock(cfg, userConfig as Record<string, any>, src, probe));
  lines.push(`  skills folder: $MOLAGENT_SKILLS = ${skillsView ?? "(none: each skill is in its pack's folder)"}; a skill's files are in $MOLAGENT_SKILLS/<name>/`);
  const files = src ? src.files.map(f => `${f.layer} ${f.file}`).join(" · ") : configSource;
  lines.push(`  config source ${files || "NONE FOUND — every value above is a built-in default. Ask the user to run /molagent:init --global"}`);
  lines.push("  * = built-in default, NOT from this user's config. Verify before relying on it. ^ = from the project's file.");

  lines.push("");
  lines.push(...[
    "ENFORCED IN CODE, not advised — blocked: an edit or write inside the package folder (make the skill your own first).",
    "MORE ON DEMAND — /molagent:doctor",
  ]);

  const newer = loading?.newer ?? [];
  if (newer.length) {
    lines.push("");
    lines.push("THE USER'S OWN VERSIONS — pi uses them; the package's version changed since:");
    for (const n of newer) lines.push(`  ${n.name}: ${n.dir}`);
    lines.push("  When you use one, tell the user once. Their switch, run only when they ask, then /reload:",
               "  node $MOLAGENT_PKG_ROOT/lib/user_skills.mjs use <name> ours (the package's; theirs goes to",
               "  molagent/your-versions/<name>) or use <name> mine (theirs, named no more).");
  }

  return lines.join("\n");
}
