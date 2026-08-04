/**
 * molagent — commands.ts
 *
 * Registers the four /molagent:* slash commands:
 *
 *   /molagent:doctor   — environment status table
 *   /molagent:init     — write a starter molagent.json
 *   /molagent:config   — show / open effective config
 *   /molagent:test     — run a skill smoke-test
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { writeFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { cpus } from "node:os";
import { execFileSync } from "node:child_process";
import type { EnvironmentProbe } from "./env-check.js";
import type { MolagentConfig } from "./config.js";
import { globalConfigPath } from "./config.js";
import { probeEnvironment } from "./env-check.js";
import { parseJobLimits, decide } from "./preflight.js";
import type { PreflightResult } from "./preflight.js";

// Skill names for /molagent:test autocomplete
const ALL_SKILL_NAMES = [
  "structure-analyze",
  "polymer-builder",
  "ligpargen-from-mol",
  "opls-pipeline",
  "solvent-pack",
  "merge-data",
  "wrap-unwrap",
  "extract-molecules",
  "dft-charges",
  "dihedral-fit-pipeline",
  "plot-standards",
  "find-skills",
];

// ─── doctor ──────────────────────────────────────────────────────────────────

function renderDoctorReport(
  cfg: MolagentConfig,
  probe: EnvironmentProbe,
  sourceFile: string | null,
  pkgRoot: string,
): string {
  const lines: string[] = [];

  lines.push("# molagent:doctor");
  lines.push("");
  lines.push(`**Package root:** \`${pkgRoot}\``);
  lines.push(`**Config file:** ${sourceFile ? `\`${sourceFile}\`` : "*(built-in defaults)*"}`);
  lines.push(`**Cluster:** ${cfg.cluster?.name ?? "unknown"}`);
  lines.push(`**Runner mode:** ${cfg.runner?.mode ?? "?"}`);
  lines.push(`**SLURM available:** ${probe.slurmAvailable ? "✅" : "❌"}`);
  lines.push("");

  // Steering
  lines.push("## Steering");
  lines.push(`**AGENTS.md:** ${probe.agentsmdPath ? `✅ \`${probe.agentsmdPath}\`` : "❌ not found"}`);
  lines.push(`**RULE #0 policy:** ${cfg.cluster?.login_node_compute_policy ?? "warn"}`);
  lines.push("");

  // Binaries
  lines.push("## Resolved Binaries");
  lines.push("| Binary | Status | Path | Source |");
  lines.push("|--------|--------|------|--------|");
  for (const [name, info] of Object.entries(probe.binaries)) {
    const status = info.resolvedPath ? "✅" : "❌";
    const path   = info.resolvedPath ?? "*(not found)*";
    const source = info.source;
    const ver    = info.version ? ` (${info.version})` : "";
    lines.push(`| \`${name}\` | ${status} | \`${path}\`${ver} | ${source} |`);
  }
  lines.push("");

  // Skills
  lines.push("## Skill Readiness");
  lines.push("| Skill | Status | Missing |");
  lines.push("|-------|--------|---------|");
  for (const s of probe.skills) {
    const emoji =
      s.status === "ready"   ? "✅" :
      s.status === "partial" ? "⚠️" : "❌";
    const missing = s.missing.length > 0 ? s.missing.join(", ") : "—";
    lines.push(`| \`${s.skill}\` | ${emoji} ${s.status} | ${missing} |`);
  }
  lines.push("");

  // LAMMPS defaults
  const ld = cfg.lammps_defaults;
  if (ld) {
    lines.push("## LAMMPS Defaults");
    lines.push("```");
    lines.push(`pair_style     ${ld.pair_style ?? ""}`);
    lines.push(`pair_modify    ${ld.pair_modify ?? ""}`);
    lines.push(`kspace_style   ${ld.kspace_style ?? ""}`);
    lines.push(`bond_style     ${ld.bond_style ?? ""}`);
    lines.push(`angle_style    ${ld.angle_style ?? ""}`);
    lines.push(`dihedral_style ${ld.dihedral_style ?? ""}`);
    lines.push(`improper_style ${ld.improper_style ?? ""}`);
    lines.push(`special_bonds  ${ld.special_bonds ?? ""}`);
    lines.push("```");
  }

  lines.push("");
  lines.push(
    `Run \`/molagent:init\` to generate a starter \`molagent.json\` with auto-discovered paths.`
  );

  return lines.join("\n");
}

// ─── init template ───────────────────────────────────────────────────────────

/** Strip null values so the generated JSON is cleaner. */
function prune<T extends Record<string, unknown>>(obj: T): Partial<T> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(obj)) {
    if (v !== null && v !== undefined) out[k] = v;
  }
  return out as Partial<T>;
}

function buildInitConfig(probe: EnvironmentProbe): Record<string, unknown> {
  const ntasksDefault = Math.min(Math.max(cpus().length, 1), 8);
  const slurmAvailable = probe.slurmAvailable;
  return {
    $schema: "https://molagent.dev/schema/v1.json",
    binaries: prune({
      vmd:           probe.binaries["vmd"]?.resolvedPath ?? null,
      lammps:        probe.binaries["lammps"]?.resolvedPath ?? "lmp_mpi",
      lammps_module: slurmAvailable ? "lammps/7Feb2024" : null,
      gaussian:      probe.binaries["gaussian"]?.resolvedPath ?? "g16",
      apptainer:     probe.binaries["apptainer"]?.resolvedPath ?? "apptainer",
      python:        "python3",
    }),
    ligpargen: {
      _comment:      "Fill in absolute paths to LigParGen + BOSS. See docs/INSTALL.md.",
      conda_env:     "ligpargen",
      charge_model:  "CM1A-LBCC",
      default_formats: ["lammps"],
    },
    runner: {
      mode:  slurmAvailable ? "slurm" : "local",
      slurm: prune({
        account:              "<your-slurm-account>",
        default_partition:    "high_priority",
        qos:                  null,
        fallback_partitions:  ["standard"],
        submitter:            "sbatch",
        max_walltime_h:       240,
        request_walltime_h:   220,
      }),
      local: {
        ntasks: ntasksDefault,
        mpirun: "mpirun",
      },
    },
    cluster: {
      name:                          "<cluster-name>",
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
  };
}

// ─── smoke tests ─────────────────────────────────────────────────────────────

async function runSmokeTest(
  skill: string,
  pkgRoot: string,
  probe: EnvironmentProbe,
): Promise<{ passed: boolean; message: string }> {
  // Smoke tests are read-only / dry-run. Skills that need external binaries
  // report "blocked" rather than failing hard when the binary is missing.
  const skillInfo = probe.skills.find(s => s.skill === skill);

  if (!skillInfo) {
    return { passed: false, message: `Unknown skill: ${skill}` };
  }

  if (skillInfo.status === "blocked") {
    return {
      passed: false,
      message: `❌ Blocked — missing: ${skillInfo.missing.join(", ")}. Configure paths in molagent.json.`,
    };
  }

  // Verify the SKILL.md exists
  const skillMd = join(pkgRoot, "skills", skill, "SKILL.md");
  if (!existsSync(skillMd)) {
    return { passed: false, message: `❌ SKILL.md not found at ${skillMd}` };
  }

  // Verify scripts/ directory exists for skills that have scripts
  const scriptsDir = join(pkgRoot, "skills", skill, "scripts");
  const hasScripts = existsSync(scriptsDir);

  const noScriptSkills = ["find-skills", "plot-standards"];
  if (!noScriptSkills.includes(skill) && !hasScripts) {
    return { passed: false, message: `❌ scripts/ directory not found at ${scriptsDir}` };
  }

  return {
    passed: true,
    message: `✅ ${skill}: SKILL.md found${hasScripts ? " + scripts/" : ""}. Status: ${skillInfo.status}.`,
  };
}

// ─── registerCommands ────────────────────────────────────────────────────────

export function registerCommands(
  pi: ExtensionAPI,
  pkgRoot: string,
  getProbe: () => { cfg: MolagentConfig; probe: EnvironmentProbe; sourceFile: string | null } | null,
  markPreflightDone: () => void = () => {},
): void {

  // ── /molagent:preflight ───────────────────────────────────────────────────
  //
  // Gates G3: nothing may be submitted until this has run in the session.
  // Emits one machine-readable verdict line plus the action it implies (§4).
  pi.registerCommand("molagent:preflight", {
    description: "Check scheduler allocation and limits before submitting (required by guard G3)",
    handler: async (_args, ctx) => {
      const state   = getProbe();
      const cfg     = (state?.cfg ?? {}) as MolagentConfig;
      const cluster = (cfg.cluster ?? {}) as any;
      const slurm   = ((cfg.runner ?? {}) as any)?.slurm ?? {};
      const mode    = (cfg.runner as any)?.mode ?? "slurm";

      let result: PreflightResult;

      if (cluster.scheduler === "none" || mode === "local") {
        result = {
          verdict: "NOT-APPLICABLE",
          headline: "PREFLIGHT: NOT-APPLICABLE  local mode — no scheduler",
          detail: ["There is no allocation to check and nothing to submit. Proceed."],
          raw: [],
        };
      } else {
        const pf      = cluster.preflight ?? {};
        const account = slurm.account ?? "";
        const user    = process.env.USER ?? "";
        const fill    = (c: string) =>
          c.replace(/\{account\}/g, account).replace(/\{user\}/g, user);

        const raw: string[] = [];
        const runCmd = (c: string): string | null => {
          raw.push(`$ ${c}`);
          try {
            const out = execFileSync("bash", ["-lc", c], {
              encoding: "utf8", timeout: 20000, stdio: ["ignore", "pipe", "pipe"],
            });
            raw.push(out.trimEnd() || "(no output)");
            return out;
          } catch (err) {
            raw.push(`FAILED: ${(err as Error).message.split("\n")[0]}`);
            return null;
          }
        };

        // A null command means the site has no such tool. That is recorded as
        // SKIPPED, never replaced by an invented equivalent (R1.1).
        const limitsCmd = typeof pf.limits_cmd === "string" && pf.limits_cmd ? fill(pf.limits_cmd) : null;
        const allocCmd  = typeof pf.allocation_cmd === "string" && pf.allocation_cmd ? fill(pf.allocation_cmd) : null;

        if (!limitsCmd && !allocCmd) {
          result = {
            verdict: "SKIPPED",
            headline: "PREFLIGHT: SKIPPED  cluster.preflight is not configured at this site",
            detail: [
              "No limit check was performed. You may proceed, but you MUST state in your",
              "final report to the user that no allocation or limit check ran.",
              "To enable it, set cluster.preflight.limits_cmd (and allocation_cmd) in",
              "molagent.json. If this site genuinely has no such command, set them to null.",
            ],
            raw,
          };
        } else {
          if (allocCmd) runCmd(allocCmd);
          const limitsOut = limitsCmd ? runCmd(limitsCmd) : null;

          if (!limitsOut) {
            result = {
              verdict: "UNPARSEABLE",
              headline: "PREFLIGHT: UNPARSEABLE  the limits command produced no usable output",
              detail: [
                "Do not submit. Show the raw output below to the user and ask them to",
                "interpret it, or to correct cluster.preflight.limits_cmd.",
              ],
              raw,
            };
          } else {
            const partition = slurm.default_partition;
            const d = decide({
              usage:         parseJobLimits(limitsOut, account),
              partition,
              configuredCap: cluster.partitions?.[partition]?.cpu_limit ?? null,
              tightFraction: typeof pf.tight_headroom_fraction === "number"
                ? pf.tight_headroom_fraction : 0.10,
              fallbacks:     slurm.fallback_partitions ?? [],
            });
            result = { ...d, raw };
          }
        }
      }

      // Every verdict marks the session: G3 exists to guarantee the check was
      // RUN, not to guarantee it passed. FULL and UNPARSEABLE tell the model not
      // to submit; enforcing that is the model's job, and the block message for
      // a premature submit would otherwise be unreachable.
      markPreflightDone();

      const body = [
        result.headline,
        "",
        ...result.detail,
        ...(result.raw.length ? ["", "--- raw command output ---", ...result.raw] : []),
      ].join("\n");

      pi.sendMessage(
        { customType: "molagent-preflight", content: body, display: true },
        { deliverAs: "nextTurn" },
      );
      ctx.ui.notify(`Preflight: ${result.verdict}`, result.verdict === "OK" ? "info" : "warning");
    },
  });

  // ── /molagent:doctor ──────────────────────────────────────────────────────
  pi.registerCommand("molagent:doctor", {
    description: "Print molagent environment and skill readiness status",
    handler: async (_args, ctx) => {
      const state = getProbe();
      if (!state) {
        ctx.ui.notify("molagent not fully initialized — try /reload", "error");
        return;
      }
      const { cfg, probe, sourceFile } = state;
      const report = renderDoctorReport(cfg, probe, sourceFile, pkgRoot);
      // Send as a user-visible message so the LLM can also see it
      pi.sendMessage(
        { customType: "molagent-doctor", content: report, display: true },
        { deliverAs: "nextTurn" },
      );
      ctx.ui.notify("Doctor report injected into context ↑", "info");
    },
  });

  // ── /molagent:init ────────────────────────────────────────────────────────
  pi.registerCommand("molagent:init", {
    description: "Write a starter molagent.json — '--global' for every directory, default is this project's .pi/",
    getArgumentCompletions: (prefix: string) => {
      const opts = ["--global", "--project"];
      const filtered = opts.filter(o => o.startsWith(prefix));
      return filtered.length > 0 ? filtered.map(v => ({ value: v, label: v })) : null;
    },
    handler: async (args, ctx) => {
      const state = getProbe();
      const probe = state?.probe ?? (await probeEnvironment({}, pkgRoot));

      // Global writes to the same path loadConfig falls back to, so an
      // initialized config is actually found from every working directory.
      const isGlobal = (args ?? "").trim() === "--global";

      let dest: string;
      if (isGlobal) {
        dest = globalConfigPath();
        mkdirSync(dirname(dest), { recursive: true });
      } else {
        const dotPi = join(ctx.cwd, ".pi");
        if (!existsSync(dotPi)) {
          mkdirSync(dotPi, { recursive: true });
        }
        dest = join(dotPi, "molagent.json");
      }

      if (existsSync(dest)) {
        const overwrite = await ctx.ui.confirm(
          "molagent:init",
          `${dest} already exists. Overwrite?`,
        );
        if (!overwrite) return;
      }

      const initCfg = buildInitConfig(probe as EnvironmentProbe);
      writeFileSync(dest, JSON.stringify(initCfg, null, 2) + "\n", "utf8");
      const scope = isGlobal
        ? "applies from every directory"
        : `applies under ${ctx.cwd} only — use --global to cover every directory`;
      ctx.ui.notify(`✅ Written to ${dest} (${scope}). Edit to fill in paths, then /reload.`, "info");
    },
  });

  // ── /molagent:config ──────────────────────────────────────────────────────
  pi.registerCommand("molagent:config", {
    description: "Show effective molagent config (pass 'edit' to open config file)",
    getArgumentCompletions: (prefix: string) => {
      const opts = ["show", "edit"];
      const filtered = opts.filter(o => o.startsWith(prefix));
      return filtered.length > 0 ? filtered.map(v => ({ value: v, label: v })) : null;
    },
    handler: async (args, ctx) => {
      const arg = (args ?? "show").trim();

      if (arg === "edit") {
        const state = getProbe();
        const src = state?.sourceFile;
        if (!src) {
          ctx.ui.notify(
            "No molagent.json found. Run /molagent:init to create one.",
            "info",
          );
          return;
        }
        ctx.ui.notify(`Config file: ${src}`, "info");
        return;
      }

      // Default: show effective config
      const cfgPath = process.env.MOLAGENT_EFFECTIVE_CONFIG;
      if (!cfgPath || !existsSync(cfgPath)) {
        ctx.ui.notify("Effective config not available — reload session.", "error");
        return;
      }
      const raw = readFileSync(cfgPath, "utf8");
      pi.sendMessage(
        {
          customType: "molagent-config",
          content: `**Effective molagent config** (\`${cfgPath}\`):\n\`\`\`json\n${raw}\n\`\`\``,
          display: true,
        },
        { deliverAs: "nextTurn" },
      );
      ctx.ui.notify("Effective config injected into context ↑", "info");
    },
  });

  // ── /molagent:test ────────────────────────────────────────────────────────
  pi.registerCommand("molagent:test", {
    description: "Run a smoke test for a molagent skill",
    getArgumentCompletions: (prefix: string) => {
      const filtered = ALL_SKILL_NAMES.filter(n => n.startsWith(prefix));
      return filtered.length > 0 ? filtered.map(n => ({ value: n, label: n })) : null;
    },
    handler: async (args, ctx) => {
      const skill = (args ?? "").trim();

      if (!skill) {
        // Show a skill picker
        const choice = await ctx.ui.select(
          "Select skill to test",
          ALL_SKILL_NAMES,
        );
        if (!choice) return;
        return runAndReport(choice, ctx);
      }

      if (!ALL_SKILL_NAMES.includes(skill)) {
        ctx.ui.notify(
          `Unknown skill: "${skill}". Valid: ${ALL_SKILL_NAMES.join(", ")}`,
          "error",
        );
        return;
      }

      return runAndReport(skill, ctx);
    },
  });

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  async function runAndReport(skill: string, ctx: any) {
    const state = getProbe();
    const probe = state?.probe ?? (await probeEnvironment({}, pkgRoot));
    const result = await runSmokeTest(skill, pkgRoot, probe as EnvironmentProbe);
    ctx.ui.notify(result.message, result.passed ? "info" : "error");
  }
}
