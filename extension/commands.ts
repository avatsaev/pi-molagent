/**
 * molagent — commands.ts
 *
 * Registers four /molagent:* slash commands (/molagent:onboarding is in onboarding.ts):
 *
 *   /molagent:doctor   — environment status table
 *   /molagent:init     — write a starter molagent.json
 *   /molagent:config   — show / open effective config
 *   /molagent:test     — run a skill smoke-test
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { writeFileSync, existsSync, mkdirSync, readFileSync, mkdtempSync } from "node:fs";
import { join, dirname } from "node:path";
import { tmpdir } from "node:os";
import { execFileSync } from "node:child_process";
import type { EnvironmentProbe } from "./env-check.js";
import type { MolagentConfig, Source } from "./config.js";
import { userConfigPath, isConfigured, leafPaths } from "./config.js";
import type { ConfigSources } from "./context.js";
import { probeEnvironment } from "./env-check.js";
import type { PreflightResult } from "./preflight.js";
import { listSkills } from "../lib/skills_view.mjs";
import type { ProfileState } from "./onboarding.js";
import { workLabels } from "./onboarding.js";

/** The folder of a skill of the package (listSkills), or null. */
function skillFolder(pkgRoot: string, skill: string): string | null {
  try {
    return listSkills(pkgRoot).find(s => s.name === skill)?.dir ?? null;
  } catch {
    return null;
  }
}


// ─── doctor ──────────────────────────────────────────────────────────────────

/**
 * Config keys the four OPLS skills need, each with a way to FIND its value (§5).
 *
 * A checklist entry that only says "missing" leaves the user searching. Every
 * entry here answers "so how do I get it?", because the alternative is the user
 * asking the model, and the model guessing.
 */
interface KeySpec { key: string; why: string; how: string; when?: (c: MolagentConfig) => boolean }

const isSlurm = (c: MolagentConfig) =>
  (c.cluster as any)?.scheduler !== "none" && (c.runner as any)?.mode !== "local";

const REQUIRED_KEYS: KeySpec[] = [
  { key: "binaries.vmd", why: "forcefield-opls (topology perception)",
    how: "`which vmd`, or `module avail vmd`, or the install path such as ~/vmd/bin/vmd" },
  { key: "binaries.apptainer", why: "forcefield-opls (BOSS container)",
    how: "`which apptainer` **on a compute node** — many sites have it only there, which is fine; the job re-resolves it at run time" },
  { key: "ligpargen.container", why: "forcefield-opls",
    how: "absolute path to your BOSS/LigParGen .sif image. Leave unset if you use a native conda install instead — see docs/INSTALL.md" },
  { key: "ligpargen.boss_dir", why: "forcefield-opls",
    how: "the BOSS installation directory (the one containing its scripts and parameter files)" },
  { key: "ligpargen.src_dir", why: "forcefield-opls",
    how: "the patched LigParGen source tree, used as PYTHONPATH inside the container" },
  { key: "ligpargen.conda_python", why: "forcefield-opls",
    how: "`conda run -n ligpargen which python` — must be the absolute path, not the env name" },
  { key: "ligpargen.conda_profile", why: "molecule identity check (RDKit + OpenBabel)",
    how: "usually <conda-root>/etc/profile.d/conda.sh; only needed if obabel/rdkit are not already on PATH" },
  { key: "runner.slurm.account", why: "every submitted job", when: isSlurm,
    how: "`sacctmgr show associations user=$USER format=Account` — omit the key entirely if your site does not use accounts" },
  { key: "runner.slurm.default_partition", why: "every submitted job", when: isSlurm,
    how: "`sinfo -o \"%P %l %c %m\"` lists partitions with their walltime, cores and memory" },
  { key: "runner.slurm.qos", why: "partitions that require a QOS", when: isSlurm,
    how: "`sacctmgr show associations user=$USER format=QOS` — omit if your partition needs none" },
  { key: "cluster.name", why: "reporting only",
    how: "free text: whatever you call this cluster" },
  { key: "cluster.partitions", why: "preflight headroom check", when: isSlurm,
    how: "`scontrol show partition <name>` for caps; record cpu_limit / max_walltime_h / requires_qos per partition" },
  { key: "cluster.preflight.limits_cmd", why: "preflight (guard G3)", when: isSlurm,
    how: "your site's usage tool, e.g. `job-limits {account}`. **Set it to null** if the site has no such command — the preflight then reports SKIPPED instead of guessing" },
];

export function renderDoctorReport(
  cfg: MolagentConfig,
  probe: EnvironmentProbe,
  sourceFile: string | null,
  pkgRoot: string,
  userCfg: Record<string, any>,
  agentDir: string,
  work: { profile: ProfileState; loaded: string[] | null; notLoaded: string[] } | null = null,
  src: ConfigSources | null = null,
): string {
  const lines: string[] = [];
  const applicable = REQUIRED_KEYS.filter(k => !k.when || k.when(cfg));
  const missing    = applicable.filter(k => !isConfigured(userCfg, k.key));
  const notReady   = probe.skills.filter(s => s.status !== "ready");

  lines.push("# molagent:doctor");
  lines.push("");

  // ── The checklist comes first: what to do, not what is (R5.1) ─────────────
  if (!sourceFile) {
    lines.push("## ❌ No config file");
    lines.push("");
    lines.push("molagent is running on built-in defaults. Every site value is a guess,");
    lines.push("and the LigParGen-backed skills cannot run at all.");
    lines.push("");
    lines.push("**Do this first:** `/molagent:init --global`");
    lines.push(`It writes \`${userConfigPath(agentDir)}\`, which applies from every directory.`);
    lines.push("Then re-run `/molagent:doctor` and fill in what it lists below.");
    lines.push("");
  }

  if (missing.length === 0) {
    lines.push("## ✅ Configuration complete");
    lines.push("");
    lines.push("Every key the OPLS skills need is set. Run a skill.");
    lines.push("");
  } else {
    lines.push(`## Next actions — ${missing.length} key${missing.length === 1 ? "" : "s"} to set`);
    lines.push("");
    lines.push(`Edit \`${userConfigPath(agentDir)}\` (every folder) or this project's \`.pi/molagent.json\` (this folder only) and set each of these.`);
    lines.push("Do not invent a value: if you cannot determine one, ask the user.");
    lines.push("");
    for (const k of missing) {
      lines.push(`- [ ] **\`${k.key}\`** — needed by ${k.why}`);
      lines.push(`      *How to find it:* ${k.how}`);
    }
    lines.push("");
  }

  const leftOut = [...(probe.skillsError ? [probe.skillsError] : []), ...(probe.skillsProblems ?? [])];
  if (leftOut.length > 0) {
    lines.push("## Skills left out");
    lines.push("");
    lines.push("pi does not load these; fix the SKILL.md each line names.");
    for (const m of leftOut) lines.push(`- ${m}`);
    lines.push("");
  }

  if (notReady.length > 0) {
    lines.push("## Skills not ready");
    lines.push("");
    for (const s of notReady) {
      lines.push(`- \`${s.skill}\` — missing ${s.missing.join(", ")}`);
    }
    lines.push("");
  }

  // ── Current state, secondary to the checklist ─────────────────────────────
  lines.push("## Current state");
  lines.push("");
  lines.push(`**Package root:** \`${pkgRoot}\``);
  const files = src?.files.length ? src.files.map(f => `${f.layer} \`${f.file}\``).join(" · ")
              : sourceFile ? `\`${sourceFile}\`` : "*(none — built-in defaults)*";
  lines.push(`**Config files:** ${files}`);
  lines.push(`**Cluster:** ${cfg.cluster?.name ?? "unknown"} · scheduler ${(cfg.cluster as any)?.scheduler ?? "slurm"}`);
  lines.push(`**Runner mode:** ${cfg.runner?.mode ?? "?"}`);
  lines.push(`**Scheduler reachable:** ${probe.slurmAvailable ? "✅" : "❌ (sbatch/squeue not on PATH)"}`);
  lines.push(`**Rules injected from:** ${probe.agentsmdPath ? `✅ \`${probe.agentsmdPath}\`` : "❌ AGENTS.md not found at the package root — sessions lose RULE #0/#1/#2"}`);
  lines.push(`**RULE #0 policy:** ${cfg.cluster?.login_node_compute_policy ?? "auto"}`);
  lines.push("");

  if (src) {
    lines.push(...renderValueSources(cfg, src, applicable.map(k => k.key)));
    lines.push("");
  }

  // The work profile (/molagent:onboarding) and the fields it loads
  if (work) {
    const p = work.profile;
    lines.push("## Work profile");
    lines.push("");
    if (!p.profile) {
      lines.push(`No work profile in \`${p.file}\`: every skill loads. Run \`/molagent:onboarding\` to choose the skills for your work.`);
    } else {
      const labels = p.catalog ? workLabels(p.profile.work, p.profile.other, p.catalog) : p.profile.work;
      lines.push(`**Work:** ${labels.join(", ") || "none chosen"}${p.profile.date ? ` (chosen ${p.profile.date})` : ""} — from \`${p.file}\``);
    }
    for (const w of p.warnings) lines.push(`- ${w}`);
    const n = work.loaded ? `${work.loaded.length} of ${probe.skills.length} skills` : `every skill (${probe.skills.length})`;
    lines.push(`**Loaded fields:** ${p.all ? "every field" : p.fields.join(", ")} — ${n}`);
    if (work.notLoaded.length) lines.push(`**Not loaded:** ${work.notLoaded.join(", ")} — \`/molagent:onboarding\` adds them`);
    const share = p.sharing && typeof p.sharing.profile === "boolean" ? (p.sharing.profile ? "yes" : "no") : "no (not asked yet)";
    lines.push(`**Share the answers with the MolAgent team:** ${share}`);
    lines.push("");
  }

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
  lines.push("## Onboarding path");
  lines.push("");
  lines.push("```");
  lines.push(`1. /molagent:init --global     write ${userConfigPath(agentDir)}`);
  lines.push("2. /molagent:doctor            lists every key still unset, with how to find it");
  lines.push("3. edit the config             fill in what step 2 named");
  lines.push("4. /molagent:doctor            repeat until the checklist is empty");
  lines.push("5. /molagent:test forcefield-opls       first real run");
  lines.push("```");

  return lines.join("\n");
}

// ─── values and their sources ────────────────────────────────────────────────

/** How a source is named: the package's defaults, or the layer and its file. */
export function sourceLabel(s: Source | undefined): string {
  if (!s) return "unset";
  return s.layer === "package" ? "package default" : `${s.layer} ${s.file}`;
}

/**
 * Every value of the effective config with the layer and file it came from, one line each; the keys in
 * `wanted` that no layer sets read NOT CONFIGURED. For /molagent:config show and /molagent:doctor.
 */
export function renderValueSources(cfg: MolagentConfig, src: ConfigSources, wanted: string[] = []): string[] {
  const out = ["## Values and where each comes from", ""];
  out.push(`Files, lowest first (a later one wins key by key): ${src.files.length ? src.files.map(f => `${f.layer} \`${f.file}\``).join(", ") : "none"}`);
  out.push("");
  const shown = new Set<string>();
  const get = (path: string[]) => path.reduce<any>((n, k) => (n == null ? undefined : n[k]), cfg as any);
  for (const p of leafPaths(cfg).filter(p => !p[0].startsWith("_"))) {
    const key = p.join(".");
    shown.add(key);
    let text = JSON.stringify(get(p));
    if (text !== undefined && text.length > 100) text = text.slice(0, 97) + "...";
    out.push(`- \`${key}\` = ${text} — ${sourceLabel(src.sources[key])}`);
  }
  for (const key of wanted) {
    if (!shown.has(key) && !leafPaths(cfg).some(p => p.join(".").startsWith(key + "."))) out.push(`- \`${key}\` — NOT CONFIGURED`);
  }
  return out;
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

/**
 * Build a starter config from what was actually MEASURED (§5, R5.2).
 *
 * A value that could not be measured is OMITTED, never written as a placeholder. Writing
 * `"account": "<your-slurm-account>"` makes the key look configured: /molagent:doctor cannot flag it
 * as missing, the injected context renders it as a site fact, and the failure only surfaces when the
 * scheduler rejects the job. An absent key is flagged immediately and cannot be mistaken for an answer.
 *
 * No package default is copied either (walltimes, lammps_defaults, the ligpargen defaults, the
 * login-node policy, the module command): the package's defaults are a layer of their own, and a copy
 * in the user's file would never get a later fix of them. Only what this machine showed is written:
 * the programs found and whether a scheduler answers. `fromOtherFile(key)` is true for a key that another
 * config file than the one being written sets: it is left out (a project's init must not repeat the user's
 * paths or runner.mode: the copy would hide a later change of the user's file in that folder).
 */
export function buildInitConfig(probe: EnvironmentProbe, fromOtherFile: (key: string) => boolean = () => false): Record<string, unknown> {
  const slurmAvailable = probe.slurmAvailable;
  const found = (probeName: string, key: string) =>
    fromOtherFile(`binaries.${key}`) ? null : probe.binaries[probeName]?.resolvedPath ?? null;
  return {
    $schema: "https://molagent.dev/schema/v1.json",
    binaries: prune({
      vmd:       found("vmd", "vmd"),
      lammps:    found("lammps", "lammps"),
      gaussian:  found("gaussian", "gaussian"),
      // apptainer usually lives only on compute nodes, so a login-node probe
      // failing is not evidence of absence — keep a discovered path, omit
      // otherwise and let doctor ask.
      apptainer: found("apptainer", "apptainer"),
      python:    found("python3", "python"),
    }),
    ...(fromOtherFile("runner.mode")       ? {} : { runner:  { mode: slurmAvailable ? "slurm" : "local" } }),
    ...(fromOtherFile("cluster.scheduler") ? {} : { cluster: { scheduler: slurmAvailable ? "slurm" : "none" } }),
  };
}

// ─── smoke tests ─────────────────────────────────────────────────────────────

export async function runSmokeTest(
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
  const folder = skillFolder(pkgRoot, skill) ?? join(pkgRoot, "packs", "*", "*", skill);
  const skillMd = join(folder, "SKILL.md");
  if (!existsSync(skillMd)) {
    return { passed: false, message: `❌ SKILL.md not found at ${skillMd}` };
  }

  // Verify scripts/ directory exists for skills that have scripts
  const scriptsDir = join(folder, "scripts");
  const hasScripts = existsSync(scriptsDir);

  const noScriptSkills: string[] = [];
  if (!noScriptSkills.includes(skill) && !hasScripts) {
    return { passed: false, message: `❌ scripts/ directory not found at ${scriptsDir}` };
  }

  // forcefield-opls's parameterize.sh is the onboarding smoke test (R5.3). Checking that files
  // exist proves nothing about whether the config actually works, so drive the
  // real script in dry-run: it resolves every ligpargen.* key, computes the
  // container bind list and renders the scheduler directives, then stops
  // without submitting. That exercises the whole chain a first-time user needs
  // working, at no cluster cost.
  if (skill === "forcefield-opls") {
    return smokeLigpargen(pkgRoot);
  }

  return {
    passed: true,
    message: `✅ ${skill}: SKILL.md found${hasScripts ? " + scripts/" : ""}. Status: ${skillInfo.status}.`,
  };
}

/** Dry-run parameterize.sh on ethanol and check the generated job script. */
function smokeLigpargen(pkgRoot: string): { passed: boolean; message: string } {
  const cfgPath = process.env.MOLAGENT_EFFECTIVE_CONFIG;
  if (!cfgPath || !existsSync(cfgPath)) {
    return { passed: false, message: "❌ MOLAGENT_EFFECTIVE_CONFIG not set — is the extension loaded?" };
  }

  let tmp: string;
  try {
    // Copy the effective config with runner.mode forced to dry-run, so the real
    // configured values are exercised but nothing is submitted.
    const cfg = JSON.parse(readFileSync(cfgPath, "utf8"));
    cfg.runner = { ...(cfg.runner ?? {}), mode: "dry-run" };
    tmp = join(mkdtempSync(join(tmpdir(), "molagent-smoke-")), "config.json");
    writeFileSync(tmp, JSON.stringify(cfg), "utf8");
  } catch (err) {
    return { passed: false, message: `❌ could not prepare dry-run config: ${(err as Error).message}` };
  }

  const outdir = mkdtempSync(join(tmpdir(), "molagent-smoke-out-"));
  const script = join(skillFolder(pkgRoot, "forcefield-opls") ?? join(pkgRoot, "packs", "*", "*", "forcefield-opls"),
                      "scripts", "parameterize.sh");

  try {
    const out = execFileSync("bash", [
      script, "--smiles", "CCO", "--molname", "smoketest",
      "--resname", "ETH", "--formats", "lammps", "--outdir", outdir,
    ], {
      encoding: "utf8", timeout: 30000, stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, MOLAGENT_EFFECTIVE_CONFIG: tmp, MOLAGENT_PKG_ROOT: pkgRoot },
    });

    const checks: string[] = [];
    if (!/DRY_RUN=1/.test(out)) return { passed: false, message: `❌ dry-run did not report DRY_RUN=1:\n${out.slice(0, 400)}` };
    checks.push("ligpargen.* keys resolved");
    if (/#SBATCH --partition=\S/.test(out)) checks.push("partition directive rendered");
    if (/--bind \S/.test(out))              checks.push("container bind list computed");
    if (/-m ligpargen\.ligpargen/.test(out)) checks.push("LigParGen invocation built");

    return {
      passed: true,
      message: `✅ forcefield-opls (parameterize.sh): dry-run OK — ${checks.join(", ")}. Nothing was submitted.`,
    };
  } catch (err) {
    const e = err as { stderr?: string; stdout?: string; message: string };
    const detail = (e.stderr || e.stdout || e.message).trim().split("\n").slice(0, 6).join("\n");
    return {
      passed: false,
      message: `❌ forcefield-opls (parameterize.sh) dry-run failed:\n${detail}\n\nFix the named config key, then re-run /molagent:doctor.`,
    };
  }
}

// ─── registerCommands ────────────────────────────────────────────────────────

export function registerCommands(
  pi: ExtensionAPI,
  pkgRoot: string,
  getProbe: () => { cfg: MolagentConfig; probe: EnvironmentProbe; sourceFile: string | null; userConfig?: Record<string, unknown> } | null,
  agentDir: string,
): void {

  // Skill names for /molagent:test autocomplete: every skill of the package
  let ALL_SKILL_NAMES: string[] = [];
  try {
    ALL_SKILL_NAMES = listSkills(pkgRoot).map(s => s.name);
  } catch {
    // the session start reports a package whose skills cannot be listed
  }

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
      const st = state as any;
      const report = renderDoctorReport(cfg, probe, sourceFile, pkgRoot, st.userConfig ?? {}, agentDir,
                                        st.profile ? { profile: st.profile, loaded: st.loaded ?? null, notLoaded: st.notLoaded ?? [] } : null,
                                        st.sources ? { files: st.files ?? [], sources: st.sources } : null);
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
        dest = userConfigPath(agentDir);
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

      const sources: Record<string, Source> = (state as any)?.sources ?? {};
      const initCfg = buildInitConfig(probe as EnvironmentProbe,
                                      key => !!sources[key] && sources[key].layer !== "package" && sources[key].file !== dest);
      // The answers of /molagent:onboarding (profile, sharing) are the user's, not a starter value: an
      // overwritten global file keeps them.
      if (isGlobal && existsSync(dest)) {
        try {
          const had = JSON.parse(readFileSync(dest, "utf8"));
          for (const k of ["profile", "sharing"]) if (had && typeof had === "object" && k in had) initCfg[k] = had[k];
        } catch { /* not plain JSON: nothing to keep */ }
      }
      writeFileSync(dest, JSON.stringify(initCfg, null, 2) + "\n", "utf8");
      const scope = isGlobal
        ? "the user's file: applies from every directory"
        : `applies under ${ctx.cwd} only, over the user's file key by key (it hides none of its keys) — use --global to cover every directory`;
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

      const state = getProbe() as any;
      if (arg === "edit") {
        const files: Source[] = state?.files ?? [];
        if (!files.length) {
          ctx.ui.notify(
            `No molagent.json found. Run /molagent:init --global to create ${userConfigPath(agentDir)}.`,
            "info",
          );
          return;
        }
        ctx.ui.notify(`Config files, lowest first: ${files.map(f => `${f.layer} ${f.file}`).join(", ")}`, "info");
        return;
      }

      // Default: every value of the effective config with its source
      const cfgPath = process.env.MOLAGENT_EFFECTIVE_CONFIG;
      if (!state?.sources || !cfgPath || !existsSync(cfgPath)) {
        ctx.ui.notify("Effective config not available — reload session.", "error");
        return;
      }
      const lines = renderValueSources(state.cfg, { files: state.files ?? [], sources: state.sources },
                                       REQUIRED_KEYS.filter(k => !k.when || k.when(state.cfg)).map(k => k.key));
      pi.sendMessage(
        {
          customType: "molagent-config",
          content: `**Effective molagent config** (the file the scripts read: \`${cfgPath}\`)\n\n${lines.join("\n")}`,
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
