/**
 * molagent — env-check.ts
 *
 * The state of each program the skills use (tools/<id>.md) on this machine, and each skill's readiness from the
 * ids of its requires line (lib/status.mjs, which status.json, the doctor and the tests use too). Computed once per
 * session start and written into the effective config under `_resolvedEnv`.
 *
 * Nothing is started here but the PATH lookups (in this process) and one python process per interpreter, which
 * locates the Python packages without importing them. Versions are read by init.
 */

import { existsSync } from "node:fs";
import type { MolagentConfig } from "./config.js";
import { scanSkills } from "../lib/skills_view.mjs";
import { toolStates, skillStates, jobsElsewhere, schedulerHere } from "../lib/status.mjs";
import type { ToolState } from "../lib/status.mjs";

export type SkillStatus = "ready" | "partial" | "blocked";

/** One program of tools/ and its state here (lib/status.mjs toolStates). */
export type ToolInfo = ToolState;

export interface SkillReadiness {
  skill: string;
  status: SkillStatus;
  /** The tool ids it waits for: a required program, or one its route goes through, that is missing or broken. */
  missing: string[];
  /** The required tool ids that do not block it. */
  resolved: string[];
  /** null for a skill in no pack (<agent folder>/skills/<name> that no pack.json names). */
  field: string | null;
  pack: string | null;
  requires: string[];
  /** The tool ids only one mode of it needs (metadata optional): never blocking. */
  optional: string[];
  /** "<field>/<pack>" for a skill of the user's own packs (<agent folder>/molagent/packs). */
  user_pack?: string;
}

export interface EnvironmentProbe {
  tools: ToolInfo[];
  skills: SkillReadiness[];
  slurmAvailable: boolean;
  /** The jobs run on other machines than this one (a login node): a program they start need not be here. */
  jobsElsewhere: boolean;
  agentsmdPath: string | null;
  probeTimestamp: number;
  skillsError?: string;   // the package's skills could not be listed (listSkills)
  skillsProblems?: string[];  // skills left out of the package's list, and required ids with no tools/<id>.md
}

function findAgentsMd(pkgRoot: string): string | null {
  // The package's AGENTS.md, the rules context.ts injects into every session
  const candidate = `${pkgRoot}/AGENTS.md`;
  return existsSync(candidate) ? candidate : null;
}

/**
 * Probe the runtime environment.  Safe to call multiple times; returns a
 * fresh snapshot each call (the extension caches the first result).
 */
export async function probeEnvironment(
  cfg: MolagentConfig,
  pkgRoot: string,
  env: NodeJS.ProcessEnv = process.env,
  agentDir: string | null = null,   // with it, an own version's requires line and the user's own packs
): Promise<EnvironmentProbe> {
  // The programs each skill needs are the tool ids of `requires` under `metadata` in its SKILL.md frontmatter
  // (scanSkills); each id is a tools/<id>.md. A program the skills start only inside their batch jobs is
  // "configured" or "unchecked" on a login node and blocks nothing; only "missing" and "broken" block.
  let tools: ToolInfo[] = [];
  try { tools = await toolStates(pkgRoot, cfg ?? {}, { env, agentDir }); } catch { /* no tools/: every skill without requires */ }
  let skillsError: string | undefined;
  let skillsProblems: string[] = [];
  let skills: SkillReadiness[] = [];
  try {
    const scan = scanSkills(pkgRoot, agentDir);
    skillsProblems = [...scan.problems];
    const states = skillStates(scan.skills, tools);
    skills = states.map((s, i) => ({
      skill: s.name, status: s.state === "ready" ? "ready" : "blocked", missing: s.waiting_for,
      resolved: s.requires.filter(id => !s.waiting_for.includes(id) && !s.unknown.includes(id)),
      field: s.field, pack: s.pack, requires: s.requires, optional: s.optional,
      ...(scan.skills[i].user_pack ? { user_pack: scan.skills[i].user_pack } : {}),
    }));
    for (const s of states) {
      for (const id of s.unknown) {
        skillsProblems.push(s.requires.includes(id) ? `${s.name} requires ${id}: no tools file for ${id}, so ${s.name} is blocked`
                                                    : `${s.name} names ${id} as optional: no tools file for ${id}; not checked`);
      }
    }
  } catch (e) {
    skillsError = (e as Error).message;
  }

  return {
    tools,
    skills,
    slurmAvailable: schedulerHere(env),
    jobsElsewhere:  jobsElsewhere(cfg ?? {}, pkgRoot, env),
    agentsmdPath:   findAgentsMd(pkgRoot),
    probeTimestamp: Date.now(),
    ...(skillsError ? { skillsError } : {}),
    ...(skillsProblems.length ? { skillsProblems } : {}),
  };
}

/**
 * Quick summary string for the footer status bar.
 */
export function envSummary(probe: EnvironmentProbe, cfg: MolagentConfig): string {
  const ready   = probe.skills.filter(s => s.status === "ready").length;
  const total   = probe.skills.length;
  const cluster = cfg.cluster?.name ?? "unknown";
  const runner  = cfg.runner?.mode ?? "?";
  return `molagent: ${cluster} | runner=${runner} | ${ready}/${total} skills ready`;
}
