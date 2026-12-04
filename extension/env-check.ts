/**
 * molagent — env-check.ts
 *
 * Probes the host for the external binaries and tools that molagent skills
 * depend on.  Results are cached for the lifetime of the session and written
 * into the effective config under `_resolvedEnv`.
 *
 * Discovery order for each binary:
 *   1. Explicit path in molagent.json  (`binaries.<name>`)
 *   2. PATH lookup via `which`
 *   3. Common install locations for the binary
 *   4. → unresolved (skill is "blocked")
 */

import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import type { MolagentConfig } from "./config.js";
import { scanSkills } from "../lib/skills_view.mjs";

export type SkillStatus = "ready" | "partial" | "blocked";

export interface BinaryInfo {
  name: string;
  resolvedPath: string | null;
  // "config-deferred" = configured, but this node is not where it runs; the
  // job script re-resolves it on the compute node.
  source: "config" | "config-deferred" | "path" | "fallback" | "unresolved";
  version?: string;
}

export interface SkillReadiness {
  skill: string;
  status: SkillStatus;
  missing: string[];
  resolved: string[];
}

export interface EnvironmentProbe {
  binaries: Record<string, BinaryInfo>;
  skills: SkillReadiness[];
  slurmAvailable: boolean;
  agentsmdPath: string | null;
  probeTimestamp: number;
  skillsError?: string;   // the package's skills could not be listed (listSkills)
  skillsProblems?: string[];  // skills left out of the package's list, one message each (scanSkills)
}

// Skills whose scripts go through lib/resolve_ligpargen.sh, which hard-aborts
// unless all four ligpargen.* config keys are set.
const SKILLS_NEEDING_LIGPARGEN = new Set(["forcefield-opls"]);
const LIGPARGEN_REQUIRED_KEYS = 4;

// Common install locations to fall back to if PATH lookup fails
const FALLBACK_LOCATIONS: Record<string, string[]> = {
  vmd: [
    "/usr/local/bin/vmd",
    "/opt/vmd/bin/vmd",
    `${process.env.HOME ?? ""}/vmd/bin/vmd`,
  ],
  apptainer: [
    "/usr/bin/apptainer",
    "/usr/local/bin/apptainer",
    "/opt/apptainer/bin/apptainer",
  ],
  lammps: [
    "/usr/local/bin/lmp_mpi",
    "/usr/local/bin/lmp",
    "/opt/lammps/bin/lmp_mpi",
  ],
  gaussian: [
    "/usr/local/g16/g16",
    "/opt/gaussian/g16/g16",
  ],
};

function which(name: string): string | null {
  try {
    const out = execFileSync("which", [name], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
      timeout: 3000,
    }).trim();
    return out.length > 0 ? out : null;
  } catch {
    return null;
  }
}

// Binaries to skip version probing for entirely (slow start-up, can hang, or
// have non-trivial output we don't need).
const SKIP_VERSION_PROBE = new Set([
  "vmd",       // launches a Tcl console; --version hangs
  "lammps", "lmp", "lmp_mpi", "lmp_serial",  // would start an MPI job
  "gaussian", "g16", "g09",  // license-checked binary; slow
]);

function baseName(p: string): string {
  const i = p.lastIndexOf("/");
  return i === -1 ? p : p.slice(i + 1);
}

function tryVersion(binary: string): string | undefined {
  if (SKIP_VERSION_PROBE.has(baseName(binary))) return undefined;
  try {
    const out = execFileSync(binary, ["--version"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
      timeout: 3000,
    });
    return out.split("\n")[0].trim().slice(0, 80);
  } catch {
    return undefined;
  }
}

// Binaries that legitimately do not exist on the node running pi. The container
// runtime lives on the compute nodes (on Puma/Ocelote apptainer is /usr/bin
// there but absent on login), and every generated job re-resolves it with
// `command -v apptainer || command -v singularity`. Probing the login node for
// these produces a permanent false "blocked", so a configured path is accepted
// as-is and verified at run time instead.
const COMPUTE_NODE_BINARIES = new Set(["apptainer", "vmd"]);

function resolveBinary(name: string, configPath: string | undefined): BinaryInfo {
  // 1. Explicit config
  if (configPath) {
    // A bare command name ("lmp_mpi", "g16", "python3") is a PATH lookup, not a
    // filesystem path — the schema defaults are bare names, so testing them with
    // existsSync would report every one of them unresolved.
    if (!configPath.includes("/")) {
      const fromPath = which(configPath);
      if (fromPath) {
        return { name, resolvedPath: fromPath, source: "config", version: tryVersion(fromPath) };
      }
      return { name, resolvedPath: null, source: "config" };
    }
    if (existsSync(configPath)) {
      return { name, resolvedPath: configPath, source: "config", version: tryVersion(configPath) };
    }
    if (COMPUTE_NODE_BINARIES.has(name)) {
      return { name, resolvedPath: configPath, source: "config-deferred" };
    }
    // config path given but not accessible — still treat as config intent but flag missing
    return { name, resolvedPath: null, source: "config" };
  }

  // 2. PATH
  const fromPath = which(name);
  if (fromPath) {
    return { name, resolvedPath: fromPath, source: "path", version: tryVersion(name) };
  }

  // 3. Fallback locations
  for (const loc of FALLBACK_LOCATIONS[name] ?? []) {
    if (existsSync(loc)) {
      return { name, resolvedPath: loc, source: "fallback", version: tryVersion(loc) };
    }
  }

  return { name, resolvedPath: null, source: "unresolved" };
}

function checkSlurm(): boolean {
  return which("sbatch") !== null || which("squeue") !== null;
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
): Promise<EnvironmentProbe> {
  const binCfg = cfg.binaries ?? {};

  // Resolve the named binaries we care about
  const binaryNames = ["vmd", "lammps", "apptainer", "gaussian", "python3"] as const;
  const resolvedBins: Record<string, BinaryInfo> = {};

  for (const name of binaryNames) {
    const cfgKey = name === "python3" ? "python" : name === "lammps" ? "lammps" : name;
    const cfgPath = (binCfg as Record<string, string | undefined>)[cfgKey];
    resolvedBins[name] = resolveBinary(name, cfgPath);
  }

  // Also resolve the lammps fallback binary name from config (may differ)
  const lammpsName = binCfg.lammps ?? "lmp_mpi";
  if (lammpsName !== "lammps" && !resolvedBins["lammps"].resolvedPath) {
    resolvedBins["lammps"] = resolveBinary(lammpsName, binCfg.lammps_fallback);
  }

  // LigParGen is gated by config keys, not by a binary: lib/resolve_ligpargen.sh
  // aborts on any of these being unset. Without this check a session with no
  // molagent.json reports these skills "ready" and then fails at job submission.
  const lg = (cfg.ligpargen ?? {}) as Record<string, string | undefined>;
  const missingLigpargenKeys = (["container", "boss_dir", "src_dir", "conda_python"] as const)
    .filter(k => !lg[k])
    .map(k => `ligpargen.${k}`);

  // Compute per-skill readiness
  // The programs each skill needs are the ids of `requires` under `metadata` in its SKILL.md
  // frontmatter, read through scanSkills. Keep them honest: a phantom dependency blocks a skill that
  // would have run, and a missing one lets it report ready and then die at submission time. A program
  // reached only inside the batch job is no requirement: Gaussian, for one, is loaded there with
  // `module load <binaries.gaussian_module>`, so resolveBinary("g16") always fails on a login node and a
  // skill that submits Gaussian (dft-charges-v2, dihedral-fit-pipeline) would read NOT READY on a cluster
  // where its jobs run fine; the doctor checklist reports binaries.gaussian_module instead.
  let requirements: [string, string[]][] = [];
  let skillsError: string | undefined;
  let skillsProblems: string[] = [];
  try {
    const scan = scanSkills(pkgRoot);
    requirements = scan.skills.map(s => [s.name, s.requires]);
    skillsProblems = scan.problems;
  } catch (e) {
    skillsError = (e as Error).message;
  }
  const skills: SkillReadiness[] = requirements.map(
    ([skill, deps]) => {
      const missing: string[] = [];
      const resolved: string[] = [];
      for (const dep of deps) {
        const bin = resolvedBins[dep];
        if (bin?.resolvedPath) resolved.push(dep);
        else missing.push(dep);
      }
      if (SKILLS_NEEDING_LIGPARGEN.has(skill)) {
        missing.push(...missingLigpargenKeys);
        if (missingLigpargenKeys.length === 0) resolved.push("ligpargen.*");
      }
      const total = deps.length +
        (SKILLS_NEEDING_LIGPARGEN.has(skill) ? LIGPARGEN_REQUIRED_KEYS : 0);
      const status: SkillStatus =
        missing.length === 0 ? "ready"
        : missing.length < total ? "partial"
        : "blocked";
      return { skill, status, missing, resolved };
    },
  );

  // Skills with no external deps are always ready
  return {
    binaries:       resolvedBins,
    skills,
    slurmAvailable: checkSlurm(),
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
