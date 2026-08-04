/**
 * molagent — config.ts
 *
 * TypeBox schema, loader, validator, and merger for molagent.json.
 * Loaded once at session_start; the merged result is written to a
 * temp file and pointed at by $MOLAGENT_EFFECTIVE_CONFIG so Python
 * scripts can read it without any TypeScript dependency.
 */

import { Type, type Static } from "typebox";
import { Errors } from "typebox/value";
import { readFileSync, existsSync } from "node:fs";
import { resolve, join } from "node:path";
import { homedir } from "node:os";

// ─── Schema ───────────────────────────────────────────────────────────────────

const BinariesSchema = Type.Object(
  {
    vmd:              Type.Optional(Type.String({ description: "Path to VMD executable" })),
    lammps:           Type.Optional(Type.String({ default: "lmp_mpi" })),
    lammps_module:    Type.Optional(Type.String({ description: "SLURM module name, e.g. lammps/7Feb2024" })),
    lammps_fallback:  Type.Optional(Type.String({ description: "Absolute fallback binary if module unavailable" })),
    gaussian:         Type.Optional(Type.String({ default: "g16" })),
    gaussian_module:  Type.Optional(Type.String({ description: "Module providing Gaussian, e.g. gaussian/g16" })),
    gaussian_root:    Type.Optional(Type.String({ description: "Gaussian install root (GAUSS_EXEDIR); derived from the binary when unset" })),
    vasp:             Type.Optional(Type.String({ description: "VASP executable, e.g. vasp_std" })),
    vasp_module:      Type.Optional(Type.String({ description: "Module providing VASP; site-specific (licensed build)" })),
    apptainer:        Type.Optional(Type.String({ default: "apptainer" })),
    python:           Type.Optional(Type.String({ default: "python3" })),
  },
  { additionalProperties: false },
);

const LigpargenSchema = Type.Object(
  {
    container:      Type.Optional(Type.String({ description: "Apptainer .sif image path" })),
    boss_dir:       Type.Optional(Type.String({ description: "BOSS install dir (host bind-mount)" })),
    src_dir:        Type.Optional(Type.String({ description: "Patched LigParGen source tree (host bind-mount)" })),
    conda_python:   Type.Optional(Type.String({ description: "Absolute path to conda env python" })),
    conda_profile:  Type.Optional(Type.String({ description: "conda.sh profile path" })),
    conda_env:      Type.Optional(Type.String({ default: "ligpargen" })),
    charge_model:   Type.Optional(Type.String({ default: "CM1A-LBCC" })),
    default_formats: Type.Optional(Type.Array(Type.String(), { default: ["lammps"] })),
  },
  { additionalProperties: false },
);

const SlurmSchema = Type.Object(
  {
    account:              Type.Optional(Type.String({ description: "SLURM account name" })),
    default_partition:    Type.Optional(Type.String({ default: "high_priority" })),
    qos:                  Type.Optional(Type.String()),
    fallback_partitions:  Type.Optional(Type.Array(Type.String())),
    submitter:            Type.Optional(Type.String({ default: "sbatch" })),
    max_walltime_h:       Type.Optional(Type.Number({ default: 240 })),
    request_walltime_h:   Type.Optional(Type.Number({ default: 220 })),
  },
  { additionalProperties: false },
);

const LocalSchema = Type.Object(
  {
    ntasks: Type.Optional(Type.Number({ default: 4 })),
    mpirun: Type.Optional(Type.String({ default: "mpirun" })),
  },
  { additionalProperties: false },
);

const RunnerSchema = Type.Object(
  {
    mode:  Type.Optional(Type.Union([
      Type.Literal("slurm"),
      Type.Literal("local"),
      Type.Literal("dry-run"),
    ], { default: "slurm" })),
    slurm: Type.Optional(SlurmSchema),
    local: Type.Optional(LocalSchema),
  },
  { additionalProperties: false },
);

const ClusterSchema = Type.Object(
  {
    name:                         Type.Optional(Type.String({ default: "unknown" })),
    login_node_compute_policy:    Type.Optional(Type.Union([
      Type.Literal("strict"),
      Type.Literal("warn"),
      Type.Literal("off"),
    ], { default: "warn" })),
    login_node_python_stdlib_only: Type.Optional(Type.Boolean({ default: true })),
    scratch_dir:                  Type.Optional(Type.String({ default: "/tmp/$SLURM_JOB_ID" })),
    module_load_cmd:              Type.Optional(Type.String({ default: "module load" })),
    extra_modules:                Type.Optional(Type.Array(Type.String(), {
      description: "Modules loaded before the tool module in every generated job, e.g. [\"intel\", \"contrib\"]",
    })),
    extra_ld_library_path:        Type.Optional(Type.String({
      description: "Prepended to LD_LIBRARY_PATH in generated jobs (site libraries a tool build links against, e.g. HDF5)",
    })),
  },
  { additionalProperties: false },
);

const LammpsDefaultsSchema = Type.Object(
  {
    pair_style:     Type.Optional(Type.String({ default: "lj/cut/coul/long 12.0" })),
    pair_modify:    Type.Optional(Type.String({ default: "mix geometric tail yes" })),
    kspace_style:   Type.Optional(Type.String({ default: "pppm 1.0e-4" })),
    bond_style:     Type.Optional(Type.String({ default: "harmonic" })),
    angle_style:    Type.Optional(Type.String({ default: "harmonic" })),
    improper_style: Type.Optional(Type.String({ default: "harmonic" })),
    dihedral_style: Type.Optional(Type.String({ default: "nharmonic" })),
    special_bonds:  Type.Optional(Type.String({ default: "lj/coul 0.0 0.0 0.5" })),
  },
  { additionalProperties: false },
);

const SkillsSchema = Type.Object(
  {
    solvent_pack:         Type.Optional(Type.Object({
      default_min_dist:       Type.Optional(Type.Number({ default: 2.0 })),
      default_dispersion_k:   Type.Optional(Type.Number({ default: 2 })),
      bond_warn_threshold:    Type.Optional(Type.Number({ default: 2.5 })),
    })),
    merge_data:           Type.Optional(Type.Object({
      default_overlap_cutoff: Type.Optional(Type.Number({ default: 3.0 })),
    })),
    polymer_csp:          Type.Optional(Type.Object({
      default_partition:      Type.Optional(Type.String({
        description: "Partition for the long CSP stages (VASP, dedupe, recall, GIWAXS). Falls back to runner.slurm.default_partition when unset",
      })),
    })),
    dihedral_fit_pipeline: Type.Optional(Type.Object({
      default_partition:      Type.Optional(Type.String({ default: "high_priority" })),
      outlier_mad_factor:     Type.Optional(Type.Number({ default: 5.0 })),
      outlier_min_kcal:       Type.Optional(Type.Number({ default: 1.0 })),
    })),
    dft_charges:          Type.Optional(Type.Object({
      method: Type.Optional(Type.String({ default: "M06-2X" })),
      basis:  Type.Optional(Type.String({ default: "6-31G**" })),
      pop:    Type.Optional(Type.String({ default: "Hirshfeld" })),
    })),
  },
  { additionalProperties: false },
);

export const ConfigSchema = Type.Object(
  {
    binaries:        Type.Optional(BinariesSchema),
    ligpargen:       Type.Optional(LigpargenSchema),
    runner:          Type.Optional(RunnerSchema),
    cluster:         Type.Optional(ClusterSchema),
    lammps_defaults: Type.Optional(LammpsDefaultsSchema),
    skills:          Type.Optional(SkillsSchema),
    // Internal field set by the extension at load time (not user-facing)
    _pkgRoot:        Type.Optional(Type.String()),
    _resolvedEnv:    Type.Optional(Type.Any()),
  },
  { additionalProperties: true },
);

export type MolagentConfig = Static<typeof ConfigSchema>;

// ─── Built-in defaults ────────────────────────────────────────────────────────

export const DEFAULTS: MolagentConfig = {
  binaries: {
    lammps:           "lmp_mpi",
    lammps_module:    "lammps/7Feb2024",
    gaussian:         "g16",
    apptainer:        "apptainer",
    python:           "python3",
  },
  runner: {
    mode: "slurm",
    slurm: {
      default_partition:   "high_priority",
      submitter:           "sbatch",
      max_walltime_h:      240,
      request_walltime_h:  220,
      fallback_partitions: ["standard"],
    },
    local: {
      ntasks: 4,
      mpirun: "mpirun",
    },
  },
  cluster: {
    name:                          "unknown",
    login_node_compute_policy:     "warn",
    login_node_python_stdlib_only: true,
    scratch_dir:                   "/tmp/$SLURM_JOB_ID",
    module_load_cmd:               "module load",
  },
  lammps_defaults: {
    pair_style:     "lj/cut/coul/long 12.0",
    pair_modify:    "mix geometric tail yes",
    kspace_style:   "pppm 1.0e-4",
    bond_style:     "harmonic",
    angle_style:    "harmonic",
    improper_style: "harmonic",
    dihedral_style: "nharmonic",
    special_bonds:  "lj/coul 0.0 0.0 0.5",
  },
  skills: {
    solvent_pack: {
      default_min_dist:     2.0,
      default_dispersion_k: 2,
      bond_warn_threshold:  2.5,
    },
    merge_data: {
      default_overlap_cutoff: 3.0,
    },
    dihedral_fit_pipeline: {
      default_partition:  "high_priority",
      outlier_mad_factor: 5.0,
      outlier_min_kcal:   1.0,
    },
    dft_charges: {
      method: "M06-2X",
      basis:  "6-31G**",
      pop:    "Hirshfeld",
    },
  },
};

// ─── Loader ───────────────────────────────────────────────────────────────────

/**
 * Absolute path to the user-global config: the one that applies from every
 * working directory. `/molagent:init --global` writes here and loadConfig
 * falls back to it when no project config is present.
 */
export function globalConfigPath(): string {
  return join(homedir(), ".pi", "agent", "molagent.json");
}

/**
 * Candidate config file paths, in priority order (first found wins).
 * $MOLAGENT_CONFIG overrides all; the global config is the last resort.
 */
function candidatePaths(cwd: string): string[] {
  const candidates: string[] = [];
  if (process.env.MOLAGENT_CONFIG) {
    candidates.push(process.env.MOLAGENT_CONFIG);
  }
  candidates.push(
    join(cwd, ".molagent.json"),
    join(cwd, "molagent.json"),
    join(cwd, ".pi", "molagent.json"),
    globalConfigPath(),
  );
  return candidates;
}

function deepMerge(base: Record<string, unknown>, override: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = { ...base };
  for (const [key, val] of Object.entries(override)) {
    if (
      val !== null &&
      typeof val === "object" &&
      !Array.isArray(val) &&
      typeof result[key] === "object" &&
      result[key] !== null &&
      !Array.isArray(result[key])
    ) {
      result[key] = deepMerge(
        result[key] as Record<string, unknown>,
        val as Record<string, unknown>,
      );
    } else {
      result[key] = val;
    }
  }
  return result;
}

export interface LoadResult {
  config: MolagentConfig;
  sourceFile: string | null;
  warnings: string[];
}

/**
 * Validate a parsed config against ConfigSchema.
 * Returns one human-readable warning per violation (empty array = clean).
 *
 * This is what turns a typo like `ligpargen.contaner` into an immediate
 * "unknown key" at session start, instead of a confusing
 * "Missing LigParGen config keys" from a job script an hour later.
 */
function validateConfig(cfg: unknown, path: string): string[] {
  const out: string[] = [];

  // Resolve a JSON-pointer schemaPath (e.g. "#/properties/runner/properties/slurm")
  // back to its schema node, so an unknown key can be reported alongside the keys
  // that section actually accepts.
  const schemaAt = (schemaPath: string): Record<string, unknown> | null => {
    let node: unknown = ConfigSchema;
    for (const seg of schemaPath.replace(/^#\/?/, "").split("/").filter(Boolean)) {
      node = (node as Record<string, unknown> | undefined)?.[seg];
      if (!node) return null;
    }
    return node as Record<string, unknown>;
  };

  for (const err of Errors(ConfigSchema, cfg)) {
    const where = err.instancePath
      ? err.instancePath.replace(/^\//, "").replace(/\//g, ".")
      : "(root)";
    const unknown = (err.params as { additionalProperties?: string[] } | undefined)
      ?.additionalProperties;

    if (unknown?.length) {
      const valid = Object.keys(
        (schemaAt(err.schemaPath)?.properties as Record<string, unknown>) ?? {},
      );
      const list = valid.length ? ` — valid keys here: ${valid.join(", ")}` : "";
      out.push(
        `${path}: unknown key${unknown.length > 1 ? "s" : ""} ` +
        `${unknown.map(k => `\`${where === "(root)" ? k : `${where}.${k}`}\``).join(", ")}${list}`,
      );
    } else {
      out.push(`${path}: \`${where}\` ${err.message}`);
    }

    if (out.length >= 10) {
      out.push(`${path}: … further validation errors suppressed`);
      break;
    }
  }
  return out;
}

/**
 * Load, validate and merge molagent.json with built-in defaults.
 * Never throws — parse and validation errors are returned as warnings.
 */
export async function loadConfig(cwd: string): Promise<LoadResult> {
  const warnings: string[] = [];
  let userConfig: Record<string, unknown> = {};
  let sourceFile: string | null = null;

  const candidates = candidatePaths(cwd);
  for (const candidate of candidates) {
    const path = resolve(candidate);
    if (existsSync(path)) {
      try {
        const raw = readFileSync(path, "utf8");
        userConfig = JSON.parse(raw);
        sourceFile = path;
        warnings.push(...validateConfig(userConfig, path));
        break;
      } catch (err) {
        warnings.push(`Failed to parse ${path}: ${(err as Error).message}`);
      }
    }
  }

  // No config anywhere is a silent-failure trap: the built-in DEFAULTS carry no
  // ligpargen paths, so LigParGen-backed skills would report ready and then die
  // at submission time. Say so at session start instead.
  if (!sourceFile) {
    warnings.push(
      `No molagent.json found (looked in: ${candidates.join(", ")}). ` +
      `Using built-in defaults, which have no ligpargen paths — ` +
      `ligpargen-from-mol and opls-pipeline will fail at job submission. ` +
      `Run /molagent:init --global to create one.`,
    );
  }

  // Merge user config on top of defaults
  const merged = deepMerge(
    DEFAULTS as unknown as Record<string, unknown>,
    userConfig,
  ) as MolagentConfig;

  return { config: merged, sourceFile, warnings };
}

/**
 * Return the effective config currently in $MOLAGENT_EFFECTIVE_CONFIG,
 * or null if not set / not readable.
 */
export function readEffectiveConfig(): MolagentConfig | null {
  const path = process.env.MOLAGENT_EFFECTIVE_CONFIG;
  if (!path || !existsSync(path)) return null;
  try {
    return JSON.parse(readFileSync(path, "utf8")) as MolagentConfig;
  } catch {
    return null;
  }
}
