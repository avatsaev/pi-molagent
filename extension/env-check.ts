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

export type SkillStatus = "ready" | "partial" | "blocked";

export interface BinaryInfo {
  name: string;
  resolvedPath: string | null;
  source: "config" | "path" | "fallback" | "unresolved";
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
}

// Binaries each skill needs (at minimum)
const SKILL_REQUIREMENTS: Record<string, string[]> = {
  // ── OPLS / LAMMPS workflow ────────────────────────────────────────────────
  "structure-analyze":         [],
  "polymer-builder":           [],
  "ligpargen-from-mol":        ["apptainer", "vmd"],
  "opls-pipeline":             ["apptainer", "vmd", "lammps"],
  "solvent-pack":              ["lammps"],
  "merge-data":                [],
  "wrap-unwrap":               [],
  "extract-molecules":         [],
  "dft-charges":               ["gaussian"],
  "dihedral-fit-pipeline":     ["gaussian", "lammps"],
  "plot-standards":            [],
  "find-skills":               [],
  // ── Gaussian / quantum workflow (independent from above) ─────────────────
  // All gaussian-* skills are pure input-builders / output-parsers; they do
  // not execute Gaussian themselves, so no binary deps. The user is expected
  // to submit the produced .gjf via their own SLURM/cluster setup.
  "gaussian-structure-check":  [],
  "gaussian-input-builder":    [],
  "gaussian-sp":               [],
  "gaussian-freq":             [],
  "gaussian-fix-imag":         [],
  "gaussian-tuned-omega":      [],
  "gaussian-tddft":            [],
  "gaussian-deltae":           [],
  "gaussian-scan":             [],
  "gaussian-parse-output":     [],
  "gaussian-ir-raman":         [],
  "gaussian-tddft-analysis":   [],
  "gaussian-deltae-analysis":  [],
  "gaussian-scan-analysis":    [],
};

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

function resolveBinary(name: string, configPath: string | undefined): BinaryInfo {
  // 1. Explicit config
  if (configPath) {
    if (existsSync(configPath)) {
      return { name, resolvedPath: configPath, source: "config", version: tryVersion(configPath) };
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
  // The steering/AGENTS.md inside the package
  const candidate = `${pkgRoot}/steering/AGENTS.md`;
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

  // Compute per-skill readiness
  const skills: SkillReadiness[] = Object.entries(SKILL_REQUIREMENTS).map(
    ([skill, deps]) => {
      const missing: string[] = [];
      const resolved: string[] = [];
      for (const dep of deps) {
        const bin = resolvedBins[dep];
        if (bin?.resolvedPath) resolved.push(dep);
        else missing.push(dep);
      }
      const status: SkillStatus =
        missing.length === 0   ? "ready"
        : missing.length < deps.length ? "partial"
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
