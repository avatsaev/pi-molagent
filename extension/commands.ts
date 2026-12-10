/**
 * molagent — commands.ts
 *
 * Registers three /molagent:* slash commands (/molagent:onboarding is in onboarding.ts, /molagent:init in
 * init.ts):
 *
 *   /molagent:doctor   — environment status table
 *   /molagent:config   — show / open effective config
 *   /molagent:test     — run a skill smoke-test
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { writeFileSync, existsSync, readFileSync, mkdtempSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { execFileSync } from "node:child_process";
import type { EnvironmentProbe } from "./env-check.js";
import type { MolagentConfig, Source } from "./config.js";
import { userConfigPath, isConfigured, leafPaths } from "./config.js";
import type { ConfigSources } from "./context.js";
import { extractRules, rulesOff } from "./context.js";
import { probeEnvironment } from "./env-check.js";
import { listSkills, piSkillCheck } from "../lib/skills_view.mjs";
import type { SkillEntry } from "../lib/skills_view.mjs";
import { keyHelp, neededBy } from "../lib/status.mjs";
import { checkUserTools, userPacks } from "../lib/tools.mjs";
import { isAvoided } from "../lib/partitions.mjs";
import { updateNotes } from "../lib/updates.mjs";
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
 * The site's config keys, each with a way to FIND its value. The programs' keys are not here: each program
 * names its own in tools/<id>.md, and the checklist lists those of the programs a loaded skill waits for
 * (programEntries).
 *
 * A checklist entry that only says "missing" leaves the user searching. Every
 * entry here answers "so how do I get it?", because the alternative is the user
 * asking the model, and the model guessing.
 */
interface KeySpec { key: string; why: string; how: string; when?: (c: MolagentConfig) => boolean }

const isSlurm = (c: MolagentConfig) =>
  (c.cluster as any)?.scheduler !== "none" && (c.runner as any)?.mode !== "local";

const REQUIRED_KEYS: KeySpec[] = [
  { key: "runner.slurm.account", why: "every submitted job", when: isSlurm,
    how: "`sacctmgr show associations user=$USER format=Account` — omit the key entirely if your site does not use accounts" },
  { key: "runner.slurm.default_partition", why: "every submitted job", when: isSlurm,
    how: "`sinfo -o \"%P %l %c %m\"` lists partitions with their walltime, cores and memory" },
  { key: "runner.slurm.qos", why: "partitions that require a QOS", when: isSlurm,
    how: "`sacctmgr show associations user=$USER format=QOS` — omit if your partition needs none" },
  { key: "cluster.name", why: "reporting only",
    how: "free text: whatever you call this cluster" },
  { key: "cluster.partitions", why: "the caps of the default partition, named at the start of each chat", when: isSlurm,
    how: "`scontrol show partition <name>` for caps; record cpu_limit / max_walltime_h / requires_qos per partition" },
  { key: "cluster.preflight.limits_cmd", why: "the allocation and limits check the model runs before the first submission of a chat", when: isSlurm,
    how: "your site's command that shows the account's limits and use ({account} and {user} stand for the account and your user name). **Set it to null** if the site has no such command" },
];

/** The skills that load: every one when loaded is null. */
const isLoadedIn = (loaded: string[] | null) => (name: string) => loaded === null || loaded.includes(name);

/**
 * The programs a loaded skill waits for (missing or broken), each with the skills that wait for it and its
 * config keys that the user's files do not set: one checklist entry each.
 */
export function programEntries(probe: EnvironmentProbe, userCfg: Record<string, any>, loaded: string[] | null) {
  const on = isLoadedIn(loaded);
  const out: Array<{ tool: EnvironmentProbe["tools"][number]; skills: string[]; unset: string[]; keys: string[] }> = [];
  for (const t of probe.tools ?? []) {
    const skills = probe.skills.filter(s => (on(s.skill) || s.user_pack || s.field === null) && s.missing.includes(t.id)).map(s => s.skill);
    if (!skills.length) continue;
    const keys = toolKeys(t);
    out.push({ tool: t, skills, keys, unset: keys.filter(k => !isConfigured(userCfg, k)) });
  }
  return out;
}

/** The programs only one mode of a loaded skill needs (metadata optional) that are missing or broken here. */
export function optionalEntries(probe: EnvironmentProbe, loaded: string[] | null) {
  const on = isLoadedIn(loaded);
  const out: Array<{ tool: EnvironmentProbe["tools"][number]; skills: string[] }> = [];
  for (const t of probe.tools ?? []) {
    if (t.state !== "missing" && t.state !== "broken") continue;
    const skills = probe.skills.filter(s => (on(s.skill) || s.user_pack || s.field === null) && (s.optional ?? []).includes(t.id) && !(s.requires ?? []).includes(t.id)).map(s => s.skill);
    if (skills.length) out.push({ tool: t, skills });
  }
  return out;
}

/** The config keys of a program's entry: tools/<id>.md's config line (fix.config first), from keyHelp's table. */
function toolKeys(t: EnvironmentProbe["tools"][number]): string[] {
  const all = Object.keys(KEY_HELP.get(t.fix.guide) ?? {});
  return t.fix.config ? [t.fix.config, ...all.filter(k => k !== t.fix.config)] : all;
}
const KEY_HELP = new Map<string, Record<string, string>>();
function loadKeyHelp(pkgRoot: string, agentDir: string | null = null) {
  try { for (const [guide, keys] of Object.entries(keyHelp(pkgRoot, agentDir))) KEY_HELP.set(guide, keys); } catch { /* no tools/ */ }
}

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
  loadKeyHelp(pkgRoot, agentDir);
  const loaded     = work?.loaded ?? null;
  const applicable = REQUIRED_KEYS.filter(k => !k.when || k.when(cfg));
  const missing    = applicable.filter(k => !isConfigured(userCfg, k.key));
  const programs   = programEntries(probe, userCfg, loaded);
  const notReady   = probe.skills.filter(s => s.status !== "ready");
  const tools      = new Map((probe.tools ?? []).map(t => [t.id, t]));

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

  const todo = missing.length + programs.reduce((n, p) => n + Math.max(1, (p.unset.length ? p.unset : p.keys).length), 0);
  if (todo === 0) {
    lines.push("## ✅ Configuration complete");
    lines.push("");
    lines.push("Every site key is set and no loaded skill waits for a program. Run a skill.");
    lines.push("");
  } else {
    lines.push(`## Next actions — ${todo} item${todo === 1 ? "" : "s"}`);
    lines.push("");
    lines.push(`Each of these is set in \`${userConfigPath(agentDir)}\` (every folder) or in this project's \`.pi/molagent.json\` (this folder only).`);
    lines.push(`Ask the user for each value; after the user's yes, write it to \`${userConfigPath(agentDir)}\` with the tool \`molagent_config_write\`, or the user edits the file. Never edit a molagent.json yourself.`);
    lines.push("Do not invent a value: if you cannot determine one, ask the user.");
    lines.push("");
    for (const k of missing) {
      lines.push(`- [ ] **\`${k.key}\`** — needed by ${k.why}`);
      lines.push(`      *How to find it:* ${k.how}`);
    }
    // one entry per key of a program a loaded skill waits for; a program reached through keys that must all be
    // set (tools/<id>.md need) asks for each, any other for one of them; a Python package for its Python
    const managedPython = Boolean(process.env.PI_STUDIO_PYTHON);
    for (const p of programs) {
      const t = p.tool, help = KEY_HELP.get(t.fix.guide) ?? {};
      const all = Array.isArray((t as any).need);
      const head = `${t.name} (\`${t.id}\`) is ${t.state}${t.note ? `: ${t.note}` : ""} — needed by ${p.skills.join(", ")}`;
      const guide = `\`${t.fix.guide}\`, section Find; installing follows its section Install, only after the user's yes`;
      if (!p.keys.length) {
        lines.push(`- [ ] **${t.id}** — ${head}`);
        lines.push(`      *How to find it:* ${managedPython ? "Pi-Studio manages this Python: ask the user to open Settings → Extensions and use Try again on the Python row, or else " : ""}it comes with the Python of \`binaries.python\`: install it there, or set \`binaries.python\` to a Python that has it; ${guide}.`);
        continue;
      }
      const keys = p.unset.length ? p.unset : p.keys;
      const one = !all && p.keys.length > 1 ? ` (one of ${p.keys.map(k => `\`${k}\``).join(", ")} is enough)` : "";
      for (const k of keys) {
        lines.push(`- [ ] **\`${k}\`** — ${head}${one}`);
        lines.push(`      *How to find it:* ${help[k] ? `${help[k]}; ` : ""}${guide}.`);
      }
    }
    lines.push("");
  }

  // a default partition that is also avoided (the rule: lib/partitions.mjs)
  const dpart = (cfg.runner?.slurm as any)?.default_partition;
  if (isAvoided(cfg, dpart)) {
    lines.push("## ❌ Default partition avoided");
    lines.push("");
    lines.push(`runner.slurm.default_partition is \`${dpart}\`, and runner.slurm.avoid_partitions also lists it: a job without a partition ` +
               "of its own goes to a partition never to use. Remove it from one of the two (`/molagent:init` asks the partition again).");
    lines.push("");
  }

  // the user's own packs (<agent folder>/molagent/packs, made by tool-pack): what is there, and what is wrong
  let packs: ReturnType<typeof userPacks> = [];
  let packProblems: string[] = [];
  try { packs = userPacks(agentDir); packProblems = checkUserTools(pkgRoot, agentDir); }
  catch (e: any) { packProblems = [`the user's packs could not be read (${e?.message ?? e})`]; }
  // a pack.json that does not parse is named once, under "Your own packs"
  const brokenPacks = packs.filter(up => up.manifest === null).map(up => `${join(up.dir, "pack.json")}:`)
    .filter(f => packProblems.some(p => p.startsWith(f)));
  const scanned = [...(probe.skillsError ? [probe.skillsError] : []), ...(probe.skillsProblems ?? [])];
  const leftOut = scanned.filter(m => !brokenPacks.some(f => m.startsWith(f)));
  // its line there is the scan's, which also says what that means for its skill folders
  packProblems = packProblems.map(p => {
    const f = brokenPacks.find(b => p.startsWith(b));
    return (f && scanned.find(m => m.startsWith(f) && m.startsWith(p))) ?? p;
  });
  if (leftOut.length > 0) {
    lines.push("## Skill problems");
    lines.push("");
    lines.push("Each line names its file and what to do.");
    for (const m of leftOut) lines.push(`- ${m}`);
    lines.push("");
  }

  let notes: string[] = [];
  try { notes = updateNotes(pkgRoot, agentDir); } catch (e: any) { notes = [`the own versions and the update state could not be read (${e?.message ?? e})`]; }
  if (notes.length > 0) {
    lines.push("## Own versions and the last update");
    lines.push("");
    for (const m of notes) lines.push(`- ${m}`);
    lines.push("");
  }

  if (notReady.length > 0) {
    lines.push("## Skills waiting");
    lines.push("");
    const on = isLoadedIn(loaded);
    for (const s of notReady) {
      const what = s.missing.map(id => `${id} (${tools.get(id)?.state ?? `no tools file for ${id}`})`).join(", ");
      lines.push(`- \`${s.skill}\`${on(s.skill) || s.user_pack || s.field === null ? "" : " (outside your profile)"} — waits for ${what}`);
    }
    lines.push("");
  }

  // the programs only one mode of a loaded skill needs (metadata optional), missing or broken here: never blocking
  const optional = optionalEntries(probe, loaded);
  if (optional.length > 0) {
    lines.push("## Optional programs not found");
    lines.push("");
    lines.push("Only some modes of these skills start them; the skills are ready, and those modes stop until the program is set.");
    for (const o of optional) {
      const t = o.tool;
      lines.push(`- \`${t.id}\` ${t.name} is ${t.state}${t.note ? `: ${t.note}` : ""} — optional for ${o.skills.join(", ")}; ` +
                 `config key ${t.fix.config ? `\`${t.fix.config}\`` : "none"}, guide \`${t.fix.guide}\``);
    }
    lines.push("");
  }

  // the user's own packs: what is there, and what is wrong
  if (packs.length > 0 || packProblems.length > 0) {
    lines.push("## Your own packs");
    lines.push("");
    for (const up of packs) {
      // a program not working names its config key; a skill not ready names what it waits for
      const ids = (probe.tools ?? []).filter(t => t.user_pack === `${up.field}/${up.pack}`)
        .map(t => `${t.id} (${t.state}${["found", "configured"].includes(t.state) ? "" : `; config key ${t.fix?.config ? `\`${t.fix.config}\`` : "none"}`})`);
      const sk = probe.skills.filter(s => s.user_pack === `${up.field}/${up.pack}`)
        .map(s => `${s.skill} (${s.status}${s.status !== "ready" && s.missing?.length ? `: needs ${s.missing.join(", ")}` : ""})`);
      lines.push(`- \`${up.field}/${up.pack}\` (\`${up.dir}\`) — programs: ${ids.join(", ") || "none"}; skills: ${sk.join(", ") || "none"}`);
    }
    for (const m of packProblems) lines.push(`- ${m}`);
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
  lines.push(`**Jobs run:** ${probe.jobsElsewhere ? "on other nodes (this is a login node): a program the jobs start is checked inside a job (/molagent:init)" : "here"}`);
  lines.push(`**Rules injected from:** ${probe.agentsmdPath ? `✅ \`${probe.agentsmdPath}\`` : "❌ AGENTS.md not found at the package root — sessions lose RULE #0/#1/#2"}`);
  // the rules the user switched off (rules.off): the lines left out, and each entry that left everything in
  const offList = (cfg as any).rules?.off;
  if (Array.isArray(offList) && offList.length) {
    const ro = rulesOff(extractRules(pkgRoot) ?? "", offList);
    lines.push(`**Rules switched off (rules.off):** ${ro.off.length ? ro.off.map(o => `\`${o.line.replace(/^- /, "")}\``).join(" · ") : "none"}`);
    for (const p of ro.problems) lines.push(`  - ${p}`);
    lines.push("  A rule's text switched off does not switch off molagent's one code guard: an edit or write inside the package folder stays blocked.");
  } else {
    lines.push("**Rules switched off (rules.off):** none");
  }
  lines.push(`**Question after a skill's work:** ${(cfg as any).feedback?.ask === false ? "off (feedback.ask is false; set it to true to be asked again)" : "on (feedback.ask)"}`);
  lines.push(`**Run count of skills:** ${(cfg as any).feedback?.count_runs === false ? "off (feedback.count_runs is false; set it to true to count again)" : "on (feedback.count_runs): each run of a skill's script, ok or failed, in <log>/<skill>/runs.md"}`);
  // the last check of the programs where the jobs run (/molagent:init): used only on the cluster it was made on
  const lcheck = (probe as any).lastCheck;
  if (lcheck) {
    lines.push(`**Last check of the programs:** ${lcheck.date ?? "date not known"}${lcheck.cluster ? ` on ${lcheck.cluster}` : ""} — ` +
               (lcheck.used ? "used here" : `not used here: ${lcheck.why}. Run \`/molagent:init\` on this cluster for a new one`));
  }
  lines.push("");

  if (src) {
    lines.push(...renderValueSources(cfg, src, applicable.map(k => k.key)));
    lines.push("");
  }

  // The work profile (/molagent:onboarding) and the fields the skill map names
  if (work) {
    const p = work.profile;
    lines.push("## Work profile");
    lines.push("");
    if (!p.profile) {
      lines.push(`No work profile in \`${p.file}\`: the skill map names every skill. Run \`/molagent:onboarding\` to choose the skills for your work.`);
    } else {
      const labels = p.catalog ? workLabels(p.profile.work, p.profile.other, p.catalog) : p.profile.work;
      lines.push(`**Work:** ${labels.join(", ") || "none chosen"}${p.profile.date ? ` (chosen ${p.profile.date})` : ""} — from \`${p.file}\``);
    }
    for (const w of p.warnings) lines.push(`- ${w}`);
    const n = work.loaded ? `${work.loaded.length} of ${probe.skills.length} skills` : `every skill (${probe.skills.length})`;
    lines.push(`**Fields in the skill map:** ${p.all ? "every field" : p.fields.join(", ")} — ${n}`);
    if (work.notLoaded.length) lines.push(`**Outside your profile:** ${work.notLoaded.join(", ")} — loaded, not named in the skill map: the model finds one of their skills when a request needs it; \`/molagent:onboarding\` adds them to the map`);
    const share = p.sharing && typeof p.sharing.profile === "boolean" ? (p.sharing.profile ? "yes" : "no") : "no (not asked yet)";
    lines.push(`**Share the answers with the MolAgent team:** ${share}`);
    lines.push("");
  }

  // Programs: every tools/<id>.md with its state here
  lines.push("## Programs");
  lines.push("found = seen here and usable · configured = set in molagent.json, checked only inside a job · " +
             "unchecked = seen only where the jobs run, nothing set · missing · broken. Only missing and broken block a skill.");
  lines.push("");
  lines.push("| Program | State | Path or module | Version | Source | Needed by |");
  lines.push("|---------|-------|----------------|---------|--------|-----------|");
  const on = isLoadedIn(loaded);
  const needs = neededBy(probe.skills.map(s => ({ name: s.skill, requires: s.requires ?? [], optional: s.optional ?? [] })) as any, probe.tools ?? []);
  const mine = new Set(probe.skills.filter(s => s.user_pack || s.field === null).map(s => s.skill));
  for (const t of probe.tools ?? []) {
    const mark  = t.state === "found" ? "✅" : t.state === "missing" || t.state === "broken" ? "❌" : "·";
    const where = t.path ? `\`${t.path}\`` : t.module ? `module \`${t.module}\`` : "—";
    const need  = (needs[t.id] ?? []).map(n => `${n.skill}${n.via ? ` (via ${n.via})` : ""}${(n as any).optional ? " (optional)" : ""}${on(n.skill) || mine.has(n.skill) ? "" : " (outside your profile)"}`);
    lines.push(`| \`${t.id}\` ${t.name} | ${mark} ${t.state}${t.note ? ` — ${t.note}` : ""} | ${where} | ${t.version ?? "—"} | ${t.source ?? "—"} | ${need.join(", ") || "—"} |`);
  }
  lines.push("");

  // Skills
  lines.push("## Skill Readiness");
  lines.push("| Skill | Status | Waits for |");
  lines.push("|-------|--------|-----------|");
  for (const s of probe.skills) {
    const emoji = s.status === "ready" ? "✅" : "❌";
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
  lines.push("3. set the values              the user answers; molagent_config_write writes each after the user's yes");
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

// ─── smoke tests ─────────────────────────────────────────────────────────────

export async function runSmokeTest(
  skill: string,
  pkgRoot: string,
  probe: EnvironmentProbe,
  agentDir: string | null = null,
): Promise<{ passed: boolean; message: string }> {
  // Smoke tests are read-only / dry-run. Skills that need external binaries
  // report "blocked" rather than failing hard when the binary is missing.
  const skillInfo = probe.skills.find(s => s.skill === skill);

  if (!skillInfo) {
    return { passed: false, message: `Unknown skill: ${skill}` };
  }

  if (skillInfo.status !== "ready") {
    return {
      passed: false,
      message: `❌ Blocked — waits for: ${skillInfo.missing.join(", ")}. /molagent:doctor names each one's config key and guide.`,
    };
  }

  // The folder in use: the user's own version (or a kept skill of the user's pack) when pi loads it, else the shipped one
  let entry: SkillEntry | undefined;
  try { entry = listSkills(pkgRoot, agentDir).find(s => s.name === skill); } catch { entry = undefined; }
  const folder = entry?.dir ?? skillFolder(pkgRoot, skill) ?? join(pkgRoot, "packs", "*", "*", skill);
  const label = entry?.own ? `${skill} (your own version, ${folder})`
    : entry?.user_pack ? `${skill} (your pack ${entry.user_pack}, ${folder})` : skill;
  const skillMd = join(folder, "SKILL.md");
  if (!existsSync(skillMd)) {
    return { passed: false, message: `❌ ${label}: SKILL.md not found at ${skillMd}` };
  }
  const loads = piSkillCheck(folder, skill);
  if (!loads.skill || !loads.ok) {
    return { passed: false, message: `❌ ${label}: pi does not load ${skillMd} as ${skill}${loads.reason ? `: ${loads.reason}` : ""}` };
  }

  // forcefield-opls's parameterize.sh is the onboarding smoke test (R5.3). Checking that files
  // exist proves nothing about whether the config actually works, so drive the
  // real script in dry-run: it resolves every ligpargen.* key, computes the
  // container bind list and renders the scheduler directives, then stops
  // without submitting. That exercises the whole chain a first-time user needs
  // working, at no cluster cost.
  if (skill === "forcefield-opls") {
    return smokeLigpargen(pkgRoot, folder, label);
  }

  // A skill with no scripts/ (only instructions) is tested on its SKILL.md alone
  const hasScripts = existsSync(join(folder, "scripts"));
  return {
    passed: true,
    message: hasScripts
      ? `✅ ${label}: SKILL.md found, pi loads it, + scripts/. Status: ${skillInfo.status}.`
      : `✅ ${label}: tested on its SKILL.md only (it has no scripts/): found, pi loads it. Status: ${skillInfo.status}.`,
  };
}

/** Dry-run parameterize.sh on ethanol and check the generated job script. */
function smokeLigpargen(pkgRoot: string, folder: string, label = "forcefield-opls"): { passed: boolean; message: string } {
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
  const script = join(folder, "scripts", "parameterize.sh");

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
      message: `✅ ${label} (parameterize.sh): dry-run OK — ${checks.join(", ")}. Nothing was submitted.`,
    };
  } catch (err) {
    const e = err as { stderr?: string; stdout?: string; message: string };
    const detail = (e.stderr || e.stdout || e.message).trim().split("\n").slice(0, 6).join("\n");
    return {
      passed: false,
      message: `❌ ${label} (parameterize.sh) dry-run failed:\n${detail}\n\nFix the named config key, then re-run /molagent:doctor.`,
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

  // Skill names for /molagent:test: every skill of the package, of the user's own packs and in no pack, read when asked, so a
  // pack installed during the session counts
  const skillNames = (): string[] => {
    try { return listSkills(pkgRoot, agentDir).map(s => s.name); }
    catch { return []; }   // the session start reports a package whose skills cannot be listed
  };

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
      loadKeyHelp(pkgRoot, agentDir);
      const programKeys = programEntries(state.probe, state.userConfig ?? {}, state.loaded ?? null).flatMap(p => p.keys);
      const lines = renderValueSources(state.cfg, { files: state.files ?? [], sources: state.sources },
                                       [...REQUIRED_KEYS.filter(k => !k.when || k.when(state.cfg)).map(k => k.key), ...programKeys]);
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
      const filtered = skillNames().filter(n => n.startsWith(prefix));
      return filtered.length > 0 ? filtered.map(n => ({ value: n, label: n })) : null;
    },
    handler: async (args, ctx) => {
      const skill = (args ?? "").trim();

      if (!skill) {
        // Show a skill picker
        const choice = await ctx.ui.select(
          "Select skill to test",
          skillNames(),
        );
        if (!choice) return;
        return runAndReport(choice, ctx);
      }

      const names = skillNames();
      if (!names.includes(skill)) {
        ctx.ui.notify(
          `Unknown skill: "${skill}". Valid: ${names.join(", ")}`,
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
    const probe = state?.probe ?? (await probeEnvironment({}, pkgRoot, process.env, agentDir));
    const result = await runSmokeTest(skill, pkgRoot, probe as EnvironmentProbe, agentDir);
    ctx.ui.notify(result.message, result.passed ? "info" : "error");
  }
}
