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
import { unsafeKey } from "../lib/keys.mjs";
import { isAvoided } from "../lib/partitions.mjs";
import { ownPackage as toolsPackage, userConfigKeys } from "../lib/tools.mjs";

// ─── Schema ───────────────────────────────────────────────────────────────────

const BinariesSchema = Type.Object(
  {
    vmd:              Type.Optional(Type.String({ description: "Path to VMD executable" })),
    lammps:           Type.Optional(Type.String({ default: "lmp_mpi" })),
    lammps_module:    Type.Optional(Type.String({ description: "Module that provides LAMMPS (module load <this>); unset: lammps is taken from PATH" })),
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
    default_partition:    Type.Optional(Type.String({ description: "Partition of every job; unset: the job names none and the scheduler's default applies, or the skill stops and names this key" })),
    qos:                  Type.Optional(Type.String()),
    fallback_partitions:  Type.Optional(Type.Array(Type.String())),
    avoid_partitions:     Type.Optional(Type.Array(Type.String(), { description: "Partitions molagent never sends a job to; a submission that names one is blocked (guard G3c)" })),
    submitter:            Type.Optional(Type.String({ default: "sbatch" })),
    max_walltime_h:       Type.Optional(Type.Number({ description: "The longest walltime this site allows (h); unset: no cap" })),
    request_walltime_h:   Type.Optional(Type.Number({ description: "The hours a job asks for when a skill does not say; unset: the job script names no time and the scheduler's default applies" })),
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

// ─── Site facts ────────────────────────────────────────────────────────────────
// cluster.* describes what the site IS. runner.* records what this user CHOSE.
// Everything here is optional: a config without it behaves exactly as before,
// and the preflight reports SKIPPED rather than inventing a substitute.

const AccountSchema = Type.Object(
  {
    name:       Type.String({ description: "SLURM account name" }),
    partitions: Type.Optional(Type.Array(Type.String(), {
      description: "Partitions this account may submit to",
    })),
    qos:        Type.Optional(Type.Record(Type.String(), Type.String(), {
      description: "Per-partition QOS, e.g. { \"gpu\": \"gpu_qos\" }",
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
      default_partition:      Type.Optional(Type.String({ description: "Read by no script today" })),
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

// The question after a skill's work and the run count (extension/afterskill.ts)
const FeedbackSchema = Type.Object(
  {
    ask: Type.Optional(Type.Boolean({ default: true, description: "Ask after a skill's work whether it did what you needed (Yes, No, Skip, Stop asking); false after Stop asking; read from the user's file only" })),
    count_runs: Type.Optional(Type.Boolean({ default: true, description: "Count each run of a skill's script, ok or failed, as one line of <log>/<skill>/runs.md, with no question; false: no line; read from the user's file only" })),
  },
  { additionalProperties: false },
);

// The rules of the package's AGENTS.md the user switched off for themselves (extension/context.ts rulesOff)
const RulesSchema = Type.Object(
  {
    off: Type.Optional(Type.Array(Type.String(), { description: "Rules of the package's AGENTS.md left out of your sessions: each entry the opening words of one rule line (without the leading \"- \"), case and spaces aside; an entry that matches no rule or several leaves every rule in and is named at session start; molagent's code guards stay on; read from the user's file only" })),
  },
  { additionalProperties: false },
);

// The skill map of the molagent section (extension/skillmap.ts, lib/skill_map.mjs)
const SkillMapSchema = Type.Object(
  {
    on: Type.Optional(Type.Boolean({ default: true, description: "true: each chat starts with a short map of the skills, by program, and pi finds the others with the tool molagent_skills; false: pi lists every skill with its full description, as before 2.1.0" })),
    budget: Type.Optional(Type.Number({ default: 8000, minimum: 1000, description: "The most characters the skill map takes at the start of a chat (4 characters are about 1 token); with more skills than fit, their lines get shorter, then only names, then only programs" })),
  },
  { additionalProperties: false },
);

export const ConfigSchema = Type.Object(
  {
    profile:         Type.Optional(ProfileSchema),
    sharing:         Type.Optional(SharingSchema),
    feedback:        Type.Optional(FeedbackSchema),
    rules:           Type.Optional(RulesSchema),
    skill_map:       Type.Optional(SkillMapSchema),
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

/**
 * The schema with the keys of the user's own programs: each binaries.<id> or binaries.<id>_<word> the config line of a
 * tools/<id>.md of the user's packs names (<agent folder>/molagent/packs/<field>/<pack>/tools/, lib/tools.mjs
 * userConfigKeys), a string. The rest is ConfigSchema, so an unknown key is still refused.
 */
export function configSchemaFor(agentDir?: string | null): any {
  if (!agentDir) return ConfigSchema;
  let names: string[] = [];
  try { names = (userConfigKeys(toolsPackage(), agentDir).binaries ?? []) as string[]; } catch { names = []; }
  names = names.filter(n => !Object.hasOwn(BinariesSchema.properties, n));
  if (!names.length) return ConfigSchema;
  const own = Object.fromEntries(names.map(n => [n, Type.Optional(Type.String({
    description: n.endsWith("_module") ? "Module that provides a program of your own pack (module load <this>)"
                                       : "A program of your own pack: its path, or its command on PATH" }))]));
  const binaries = Type.Object({ ...BinariesSchema.properties, ...own }, { additionalProperties: false });
  return Type.Object({ ...ConfigSchema.properties, binaries: Type.Optional(binaries) }, { additionalProperties: true });
}

// ─── Built-in defaults ────────────────────────────────────────────────────────

export const DEFAULTS: MolagentConfig = {
  binaries: {
    lammps:           "lmp_mpi",
    gaussian:         "g16",
    apptainer:        "apptainer",
    python:           "python3",
  },
  runner: {
    mode: "slurm",
    slurm: {
      submitter:           "sbatch",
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
 * The user's file: $MOLAGENT_CONFIG when it is set (it names the user's file for this run, so a test or
 * a second setup stays closed), else <agent folder>/molagent.json. agentDir is pi's agent folder
 * (getAgentDir(): $PI_CODING_AGENT_DIR, else ~/.pi/agent). One rule everywhere: the loader, onboarding's
 * reader and writer, and /molagent:init --global use it.
 */
export function userConfigPath(agentDir: string, env: NodeJS.ProcessEnv = process.env): string {
  return env.MOLAGENT_CONFIG ? resolve(env.MOLAGENT_CONFIG) : join(agentDir, "molagent.json");
}

/**
 * A project's files, lowest first: <cwd>/.pi/molagent.json (what /molagent:init writes), then the older
 * names <cwd>/molagent.json and <cwd>/.molagent.json. A later one wins key by key, which keeps the old
 * first-found order (.molagent.json, molagent.json, .pi/molagent.json) for a key two of them set.
 */
export function projectConfigPaths(cwd: string): string[] {
  return [join(cwd, ".pi", "molagent.json"), join(cwd, "molagent.json"), join(cwd, ".molagent.json")];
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

/** Objects merge key by key; a list or any other value replaces the lower one; null replaces it with null ("none here"). */
function deepMerge(base: Record<string, unknown>, override: Record<string, unknown>): Record<string, unknown> {
  const result: Record<string, unknown> = { ...base };
  for (const [key, val] of Object.entries(override)) {
    if (unsafeKey(key)) continue;   // __proto__, prototype, constructor: never a key of molagent.json (lib/keys.mjs)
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

// ─── Layers ───────────────────────────────────────────────────────────────────

/** The layers, lowest first. "site" is the slot for a site profile (P8); nothing fills it yet. */
export type LayerName = "package" | "site" | "user" | "project";
export const LAYER_ORDER: readonly LayerName[] = ["package", "site", "user", "project"];

/** One layer: its name, its file (null for the package's defaults) and what it holds. */
export interface Layer { layer: LayerName; file: string | null; config: Record<string, unknown> }

/** Where one value comes from. */
export interface Source { layer: LayerName; file: string | null }

const isPlainObject = (v: unknown): v is Record<string, unknown> =>
  v !== null && typeof v === "object" && !Array.isArray(v);

function hasPath(obj: unknown, path: string[]): boolean {
  let node: unknown = obj;
  for (const seg of path) {
    if (!isPlainObject(node) || !(seg in node)) return false;
    node = node[seg];
  }
  return true;
}

/** Every leaf of a config (a value that is not an object with keys), as a dotted path. */
export function leafPaths(obj: unknown, prefix: string[] = []): string[][] {
  if (!isPlainObject(obj) || (prefix.length > 0 && Object.keys(obj).length === 0)) return prefix.length ? [prefix] : [];
  return Object.entries(obj).flatMap(([k, v]) => leafPaths(v, [...prefix, k]));
}

/**
 * Merge the layers, lowest first, and give each leaf of the result the layer and file it came from:
 * the last layer that holds that path.
 */
export function mergeLayers(layers: Layer[]): { config: Record<string, unknown>; sources: Record<string, Source> } {
  let config: Record<string, unknown> = {};
  for (const l of layers) config = deepMerge(config, l.config);
  const sources: Record<string, Source> = {};
  for (const p of leafPaths(config)) {
    for (let i = layers.length - 1; i >= 0; i--) {
      if (hasPath(layers[i].config, p)) { sources[p.join(".")] = { layer: layers[i].layer, file: layers[i].file }; break; }
    }
  }
  return { config, sources };
}

/** Keys only the user's file may set: the answers of /molagent:onboarding (P2) and of the question after a skill's work. */
export const USER_ONLY_KEYS = ["profile", "sharing", "feedback", "rules"] as const;

export interface LoadResult {
  config: MolagentConfig;
  /** The file of the highest layer that was read (a project's, else the user's), or null. */
  sourceFile: string | null;
  warnings: string[];
  /**
   * What the files set, merged, BEFORE the package's defaults: tells a value a file set from one that fell
   * through to a built-in default (the injected context must not present the latter as a site fact).
   */
  userConfig: Record<string, unknown>;
  /** The user's file, read or not ($MOLAGENT_CONFIG, else <agent folder>/molagent.json). */
  userFile: string;
  /** The files read, lowest first, each with its layer. */
  files: Source[];
  /** Every leaf of config, dotted, with the layer and file it came from. */
  sources: Record<string, Source>;
}

/**
 * Validate a parsed config against ConfigSchema.
 * Returns one human-readable warning per violation (empty array = clean).
 *
 * This is what turns a typo like `ligpargen.contaner` into an immediate
 * "unknown key" at session start, instead of a confusing
 * "Missing LigParGen config keys" from a job script an hour later.
 */
function validateConfig(cfg: unknown, path: string, schema: any = ConfigSchema): string[] {
  const out: string[] = [];

  // Resolve a JSON-pointer schemaPath (e.g. "#/properties/runner/properties/slurm")
  // back to its schema node, so an unknown key can be reported alongside the keys
  // that section actually accepts.
  const schemaAt = (schemaPath: string): Record<string, unknown> | null => {
    let node: unknown = schema;
    for (const seg of schemaPath.replace(/^#\/?/, "").split("/").filter(Boolean)) {
      node = (node as Record<string, unknown> | undefined)?.[seg];
      if (!node) return null;
    }
    return node as Record<string, unknown>;
  };

  for (const err of Errors(schema, cfg)) {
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
 * Cross-field validation — contradictions no single-key schema can catch.
 *
 * Every check is skipped when the optional key it depends on is absent, so a
 * config without the site facts validates exactly as before.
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

  // A partition never to use cannot be the default or a fallback one (the rule: lib/partitions.mjs isAvoided).
  if (chosen && isAvoided(cfg, chosen)) {
    out.push(at(
      `runner.slurm.default_partition "${chosen}" is also in runner.slurm.avoid_partitions, so every job ` +
      `without a partition of its own is blocked. Remove it from one of the two.`,
    ));
  }
  for (const f of Array.isArray(slurm.fallback_partitions) ? slurm.fallback_partitions : []) {
    if (isAvoided(cfg, f)) {
      out.push(at(`runner.slurm.fallback_partitions names "${f}", which runner.slurm.avoid_partitions says never to use.`));
    }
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

/** Read one file: its object, or why it was not read. A file that is not there gives neither. */
function readLayerFile(path: string): { config?: Record<string, unknown>; error?: string } {
  if (!existsSync(path)) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(readFileSync(path, "utf8"));
  } catch (err) {
    return { error: `Failed to parse ${path}: ${(err as Error).message}. This file is skipped; the others still load.` };
  }
  if (!isPlainObject(parsed)) return { error: `${path} does not hold a JSON object. This file is skipped; the others still load.` };
  return { config: parsed };
}

/**
 * Load the layers, each file checked on its own, and merge them key by key, the later winning:
 * the package's defaults (code), then the user's file, then the project's files (projectConfigPaths).
 * Never throws: parse and validation errors are returned as warnings, and a broken file is skipped.
 */
export async function loadConfig(cwd: string, agentDir: string): Promise<LoadResult> {
  const warnings: string[] = [];
  const userFile = userConfigPath(agentDir);
  const fileLayers: Layer[] = [];
  const schema = configSchemaFor(agentDir);

  const add = (layer: LayerName, path: string): void => {
    const r = readLayerFile(path);
    if (r.error) { warnings.push(r.error); return; }
    if (!r.config) return;
    warnings.push(...validateConfig(r.config, path, schema));
    let config = r.config;
    if (layer === "project") {
      const own = USER_ONLY_KEYS.filter(k => k in config);
      if (own.length) {
        warnings.push(`${path}: ${own.length > 1 ? `${own.slice(0, -1).join(", ")} and ${own[own.length - 1]}` : own[0]} ${own.length > 1 ? "are" : "is"} read from the user's file only (${userFile}); ignored here.`);
        config = Object.fromEntries(Object.entries(config).filter(([k]) => !(USER_ONLY_KEYS as readonly string[]).includes(k)));
      }
    }
    fileLayers.push({ layer, file: path, config });
  };

  if (process.env.MOLAGENT_CONFIG && !existsSync(userFile)) {
    warnings.push(`MOLAGENT_CONFIG names ${userFile}, which does not exist: this run has no user's file.`);
  }
  add("user", userFile);
  // A folder whose molagent.json is the user's own (cwd = the agent folder) reads it once, as the user's.
  const projectFiles = projectConfigPaths(resolve(cwd)).filter(p => existsSync(p) && p !== userFile);
  if (projectFiles.length > 1) {
    warnings.push(`This folder has ${projectFiles.length} project files: ${projectFiles.join(", ")}. All are read, the later ` +
                  `winning key by key; keep one (${join(resolve(cwd), ".pi", "molagent.json")}).`);
  }
  for (const p of projectFiles) add("project", p);

  // No config anywhere is a silent-failure trap: the built-in DEFAULTS carry no
  // ligpargen paths, so LigParGen-backed skills would report ready and then die
  // at submission time. Say so at session start instead.
  if (fileLayers.length === 0) {
    warnings.push(
      `No molagent.json found (looked in: ${[userFile, ...projectConfigPaths(resolve(cwd))].join(", ")}). ` +
      `Using built-in defaults, which have no ligpargen paths — ` +
      `forcefield-opls will fail at job submission. ` +
      `Run /molagent:init --global to create one.`,
    );
  }

  // The site layer (P8) goes between the package and the user.
  const layers: Layer[] = [{ layer: "package", file: null, config: DEFAULTS as unknown as Record<string, unknown> }, ...fileLayers];
  const { config: mergedRaw, sources } = mergeLayers(layers);

  // Expand ~ and $HOME once, here. Doing it at load time means every consumer — the environment probe,
  // the effective config written for the Python and shell scripts, the doctor, the injected context —
  // sees the same already-expanded values, and no two of them can disagree about what a path means.
  const merged = expandPathsDeep(mergedRaw, homedir()) as MolagentConfig;
  const files = fileLayers.map(l => ({ layer: l.layer, file: l.file }));

  // Cross-field checks run on the MERGED config: a contradiction between an
  // explicit key and an inherited default is still a contradiction.
  if (fileLayers.length) {
    warnings.push(...validateCrossFields(merged as Record<string, any>, files.map(f => f.file).join(" + ")));
  }

  return {
    config: merged,
    sourceFile: fileLayers.length ? fileLayers[fileLayers.length - 1].file : null,
    warnings,
    userConfig: mergeLayers(fileLayers).config,
    userFile,
    files,
    sources,
  };
}

/**
 * Was this dotted path actually set in the user's own config file?
 *
 * Distinguishes a value the user chose from one that fell through to a built-in
 * default. Both the injected context and the doctor checklist depend
 * on that distinction, so it lives here rather than being reimplemented in each.
 */
export function isConfigured(userCfg: Record<string, any>, path: string): boolean {
  if (unsafeKey(path)) return false;
  let node: any = userCfg;
  for (const seg of path.split(".")) {
    if (node == null || typeof node !== "object" || !Object.hasOwn(node, seg)) return false;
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
