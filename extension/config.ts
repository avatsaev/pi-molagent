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
    xtune:            Type.Optional(Type.String({ description: "The xtune script of gaussian-tuned-omega, e.g. xtune_g16_python3.py" })),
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

// ─── Site facts (§1) ──────────────────────────────────────────────────────────
// cluster.* describes what the site IS. runner.* records what this user CHOSE.
// Everything here is optional: a config without it behaves exactly as before,
// and the preflight (§4) reports SKIPPED rather than inventing a substitute.

const AccountSchema = Type.Object(
  {
    name:       Type.String({ description: "SLURM account name" }),
    partitions: Type.Optional(Type.Array(Type.String(), {
      description: "Partitions this account may submit to",
    })),
    qos:        Type.Optional(Type.Record(Type.String(), Type.String(), {
      description: "Per-partition QOS, e.g. { \"high_priority\": \"user_qos_jlbredas\" }",
    })),
    role:       Type.Optional(Type.Union([
      Type.Literal("primary"),
      Type.Literal("backup"),
      Type.Literal("personal"),
    ])),
  },
  { additionalProperties: false },
);

const PartitionSchema = Type.Object(
  {
    cpu_limit:      Type.Optional(Type.Number({ description: "Total CPU cores the account group may hold in this partition" })),
    gpu_limit:      Type.Optional(Type.Number()),
    max_walltime_h: Type.Optional(Type.Number()),
    requires_qos:   Type.Optional(Type.Boolean({
      description: "When true, runner.slurm.qos must be set to submit here",
    })),
    notes:          Type.Optional(Type.String()),
  },
  { additionalProperties: false },
);

const PreflightSchema = Type.Object(
  {
    // null means THIS SITE HAS NO SUCH COMMAND -> the step reports SKIPPED.
    // It must never be replaced by a guessed equivalent.
    allocation_cmd: Type.Optional(Type.Union([Type.String(), Type.Null()], {
      description: "Allocation/usage command, e.g. \"va\". null = not available at this site",
    })),
    limits_cmd:     Type.Optional(Type.Union([Type.String(), Type.Null()], {
      description: "Per-account limits command. {account} and {user} are interpolated",
    })),
    queue_cmd:      Type.Optional(Type.Union([Type.String(), Type.Null()], {
      description: "Running/pending jobs command. {account} and {user} are interpolated",
    })),
    tight_headroom_fraction: Type.Optional(Type.Number({
      default: 0.10,
      description: "Below this fraction of a partition's cpu_limit free, preflight reports TIGHT",
    })),
  },
  { additionalProperties: false },
);

const ClusterSchema = Type.Object(
  {
    name:                         Type.Optional(Type.String({ default: "unknown" })),
    scheduler:                    Type.Optional(Type.Union([
      Type.Literal("slurm"),
      Type.Literal("none"),
    ], { default: "slurm", description: "\"none\" = no batch scheduler; runner.mode must then be \"local\"" })),
    accounts:                     Type.Optional(Type.Array(AccountSchema)),
    partitions:                   Type.Optional(Type.Record(Type.String(), PartitionSchema, {
      description: "The ONLY source of CPU/GPU/walltime caps. Prose docs must not restate them",
    })),
    preflight:                    Type.Optional(PreflightSchema),
    login_node_compute_policy:    Type.Optional(Type.Union([
      Type.Literal("auto"),
      Type.Literal("strict"),
      Type.Literal("warn"),
      Type.Literal("off"),
    ], { default: "auto", description: "\"auto\" = the login-node budget (G5, extension/loginguard.ts); \"off\" disables it. \"warn\"/\"strict\" are old names for \"auto\": nothing asks any more" })),
    login_node_cpu_seconds:       Type.Optional(Type.Number({ default: 60,
      description: "CPU seconds one process may use on the login node before it is stopped and sent to SLURM" })),
    login_node_reserve_mb:        Type.Optional(Type.Number({ default: 300,
      description: "Free memory (MB) kept for the pi sessions; below it python/compute commands go to SLURM" })),
    login_node_max_busy_python:   Type.Optional(Type.Number({ default: 2,
      description: "Busy python processes of the user at which new python commands go to SLURM" })),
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
    improper_style: Type.Optional(Type.String({ default: "cvff" })),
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

// The user's answers to /molagent:onboarding (extension/onboarding.ts); global config only.
const ProfileSchema = Type.Object(
  {
    work:  Type.Array(Type.String(), { description: "Ids of the choices in catalog.json: the kinds of work the user does" }),
    other: Type.Optional(Type.String({ description: "The text typed for the choice \"other\"" })),
    date:  Type.Optional(Type.String({ description: "The day the answers were given, YYYY-MM-DD" })),
  },
  { additionalProperties: false },
);

const SharingSchema = Type.Object(
  {
    profile:  Type.Optional(Type.Boolean({ default: false, description: "Share the onboarding answers with the MolAgent team" })),
    feedback: Type.Optional(Type.Boolean({ default: false })),
    skills:   Type.Optional(Type.Boolean({ default: false })),
    records:  Type.Optional(Type.Boolean({ default: false })),
  },
  { additionalProperties: false },
);

export const ConfigSchema = Type.Object(
  {
    profile:         Type.Optional(ProfileSchema),
    sharing:         Type.Optional(SharingSchema),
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
    login_node_compute_policy:     "auto",
    login_node_cpu_seconds:        60,
    login_node_reserve_mb:         300,
    login_node_max_busy_python:    2,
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
    improper_style: "cvff",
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
 * falls back to it when no project config is present. agentDir is pi's agent
 * folder (getAgentDir(): $PI_CODING_AGENT_DIR, else ~/.pi/agent).
 */
export function globalConfigPath(agentDir: string): string {
  return join(agentDir, "molagent.json");
}

/**
 * Candidate config file paths, in priority order (first found wins).
 * $MOLAGENT_CONFIG overrides all; the global config is the last resort.
 */
function candidatePaths(cwd: string, agentDir: string): string[] {
  const candidates: string[] = [];
  if (process.env.MOLAGENT_CONFIG) {
    candidates.push(process.env.MOLAGENT_CONFIG);
  }
  candidates.push(
    join(cwd, ".molagent.json"),
    join(cwd, "molagent.json"),
    join(cwd, ".pi", "molagent.json"),
    globalConfigPath(agentDir),
  );
  return candidates;
}

/**
 * Expand `~` and `$HOME` in every string value of the config.
 *
 * JSON is not a shell: `"$HOME/vmd/bin/vmd"` is a literal string starting with a
 * dollar sign, and nothing downstream expands it, so the key looks configured
 * while the binary never resolves. Writing `~/...` is the natural thing to do
 * and it silently failed.
 *
 * ONLY `~` and `$HOME`/`${HOME}` are expanded. Every other `$VAR` is left
 * untouched on purpose:
 *   cluster.scratch_dir = "/tmp/$SLURM_JOB_ID"  — expanded on the compute node
 *   cluster.preflight.* = "job-limits {account}" — interpolated by the preflight
 * Expanding those here would silently produce "/tmp/" on a login node.
 *
 * `~` is expanded only as a leading path segment, so a filename containing a
 * tilde is safe.
 */
function expandHome(value: string, home: string): string {
  let out = value;
  if (out === "~") out = home;
  else if (out.startsWith("~/")) out = home + out.slice(1);
  return out.replace(/\$\{HOME\}/g, home).replace(/\$HOME(?![A-Za-z0-9_])/g, home);
}

function expandPathsDeep(node: unknown, home: string): unknown {
  if (typeof node === "string") return expandHome(node, home);
  if (Array.isArray(node))      return node.map(v => expandPathsDeep(v, home));
  if (node && typeof node === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(node as Record<string, unknown>)) {
      out[k] = expandPathsDeep(v, home);
    }
    return out;
  }
  return node;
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
  /**
   * The user's file as parsed, BEFORE merging with DEFAULTS. Needed to tell a
   * value the user actually set from one that fell through to a built-in
   * default — the injected context must not present the latter as a site fact
   * (§2 R2.1).
   */
  userConfig: Record<string, unknown>;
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
 * Cross-field validation (§2.4) — contradictions no single-key schema can catch.
 *
 * Every check is skipped when the optional key it depends on is absent, so a
 * config predating §1 validates exactly as before.
 */
function validateCrossFields(cfg: Record<string, any>, path: string): string[] {
  const out: string[] = [];
  const at = (s: string) => `${path}: ${s}`;

  const cluster    = cfg.cluster ?? {};
  const runner     = cfg.runner ?? {};
  const slurm      = runner.slurm ?? {};
  const partitions = cluster.partitions ?? null;
  const accounts   = cluster.accounts ?? null;
  const scheduler  = cluster.scheduler ?? "slurm";
  const mode       = runner.mode ?? "slurm";

  // A12 — a site with no scheduler cannot run in slurm mode.
  if (scheduler === "none" && mode !== "local") {
    out.push(at(
      `cluster.scheduler is "none" (no batch scheduler) but runner.mode is "${mode}". ` +
      `Set runner.mode to "local", or name the scheduler in cluster.scheduler.`,
    ));
  }

  // R1.3 — the chosen partition must be one the site actually has.
  const chosen = slurm.default_partition;
  if (partitions && chosen && !(chosen in partitions)) {
    out.push(at(
      `runner.slurm.default_partition "${chosen}" is not in cluster.partitions. ` +
      `Configured partitions: ${Object.keys(partitions).join(", ") || "(none)"}.`,
    ));
  }

  // R1.4 — a partition that requires a QOS cannot be used without one.
  if (partitions && chosen && partitions[chosen]?.requires_qos && !slurm.qos) {
    out.push(at(
      `partition "${chosen}" has requires_qos: true but runner.slurm.qos is empty. ` +
      `Set runner.slurm.qos to the QOS your site requires for that partition.`,
    ));
  }

  // The chosen account must be one the site knows about.
  if (accounts?.length && slurm.account) {
    const names = accounts.map((a: any) => a?.name).filter(Boolean);
    if (!names.includes(slurm.account)) {
      out.push(at(
        `runner.slurm.account "${slurm.account}" is not listed in cluster.accounts. ` +
        `Configured accounts: ${names.join(", ") || "(none)"}.`,
      ));
    }
    // ...and it must be allowed to submit to the chosen partition.
    const acct = accounts.find((a: any) => a?.name === slurm.account);
    if (acct?.partitions?.length && chosen && !acct.partitions.includes(chosen)) {
      out.push(at(
        `account "${slurm.account}" is not configured for partition "${chosen}". ` +
        `It may submit to: ${acct.partitions.join(", ")}.`,
      ));
    }
  }

  // Only {account} and {user} may appear in preflight commands — an unknown
  // placeholder would reach the shell verbatim.
  const pf = cluster.preflight ?? {};
  for (const key of ["allocation_cmd", "limits_cmd", "queue_cmd"]) {
    const cmd = pf[key];
    if (typeof cmd !== "string") continue;
    for (const m of cmd.matchAll(/\{([a-z_]+)\}/g)) {
      if (m[1] !== "account" && m[1] !== "user") {
        out.push(at(
          `cluster.preflight.${key} uses unknown placeholder "{${m[1]}}". ` +
          `Only {account} and {user} are interpolated.`,
        ));
      }
    }
  }

  return out;
}

/**
 * Load, validate and merge molagent.json with built-in defaults.
 * Never throws — parse and validation errors are returned as warnings.
 */
export async function loadConfig(cwd: string, agentDir: string): Promise<LoadResult> {
  const warnings: string[] = [];
  let userConfig: Record<string, unknown> = {};
  let sourceFile: string | null = null;

  const candidates = candidatePaths(cwd, agentDir);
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
      `forcefield-opls will fail at job submission. ` +
      `Run /molagent:init --global to create one.`,
    );
  }

  // Merge user config on top of defaults, then expand ~ and $HOME once, here.
  // Doing it at load time means every consumer — the environment probe, the
  // effective config written for the Python and shell scripts, the doctor, the
  // injected context — sees the same already-expanded values, and no two of
  // them can disagree about what a path means.
  const merged = expandPathsDeep(
    deepMerge(DEFAULTS as unknown as Record<string, unknown>, userConfig),
    homedir(),
  ) as MolagentConfig;

  // Cross-field checks run on the MERGED config: a contradiction between an
  // explicit key and an inherited default is still a contradiction.
  if (sourceFile) {
    warnings.push(...validateCrossFields(merged as Record<string, any>, sourceFile));
  }

  return { config: merged, sourceFile, warnings, userConfig };
}

/**
 * Was this dotted path actually set in the user's own config file?
 *
 * Distinguishes a value the user chose from one that fell through to a built-in
 * default. Both the injected context (§2) and the doctor checklist (§5) depend
 * on that distinction, so it lives here rather than being reimplemented in each.
 */
export function isConfigured(userCfg: Record<string, any>, path: string): boolean {
  let node: any = userCfg;
  for (const seg of path.split(".")) {
    if (node == null || typeof node !== "object" || !(seg in node)) return false;
    node = node[seg];
  }
  return node !== undefined && node !== null && node !== "";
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
