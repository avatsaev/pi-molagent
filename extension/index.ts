/**
 * molagent — extension/index.ts
 *
 * Pi coding agent extension for the molagent molecular simulation package.
 *
 * Responsibilities
 * ────────────────
 * 1. The skills        — pi's own: package.json declares packs/, pi loads each skill and its settings switch
 *                         it on or off. The extension hands pi none.
 * 2. session_start      — load molagent.json, probe environment, write the
 *                         effective config to a tempfile, build the skill view
 *                         (MOLAGENT_SKILLS), set env vars, write
 *                         <agent folder>/molagent/status.json (lib/status.mjs).
 * 3. tool_call          — the one block (G6, guards.ts): the edit and write tools inside the package folder; and
 *                         $MOLAGENT_SKILLS/<name> of bash and bg_start commands when there is no skill view.
 * 4. before_agent_start — the rules (AGENTS.md), the site facts and the skill map (context.ts,
 *                         skillmap.ts), as the system prompt section CONTEXT_SECTION; the map takes
 *                         the place of pi's list of every skill. The tool molagent_skills finds the
 *                         skills the map does not name.
 * 5. Commands           — /molagent:doctor, :config, :test (commands.ts), :onboarding (onboarding.ts),
 *                         :init (init.ts, lib/init.mjs)
 * 6. The session start of updates.ts (lib/updates.mjs): run before this one.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { isToolCallEventType, getAgentDir, parseFrontmatter } from "@earendil-works/pi-coding-agent";
import { writeFileSync, mkdtempSync } from "node:fs";
import { join }   from "node:path";
import { tmpdir } from "node:os";

import { loadConfig }         from "./config.js";
import type { MolagentConfig, Source } from "./config.js";
import { probeEnvironment, envSummary } from "./env-check.js";
import type { EnvironmentProbe }         from "./env-check.js";
import { registerCommands }   from "./commands.js";
import { buildContextBlock, extractRules, rulesOff, CONTEXT_SECTION }  from "./context.js";
import { evaluateToolGuards } from "./guards.js";
import { getPkgRoot, scriptSkill, expandSkillsVar } from "./paths.js";
import { listSkills, scanSkills, ensureView, setFrontmatterParser } from "../lib/skills_view.mjs";
import { buildStatus, writeStatus, readStatus, statusPath } from "../lib/status.mjs";
import { createJobWatch }    from "./jobwatch.js";
import type { JobWatch }      from "./jobwatch.js";
import { readProfile, loadedSkills, notLoadedKinds, registerOnboarding } from "./onboarding.js";
import { registerInit }       from "./init.js";
import { startChecks }        from "./startchecks.js";
import { registerUpdates }    from "./updates.js";
import { newerShipped }       from "../lib/updates.mjs";
import { registerAfterSkill } from "./afterskill.js";
import { registerReload }     from "./reload.js";
import { mapOn, mapBudget, registerSkillsTool } from "./skillmap.js";
import { buildEntries, renderMap } from "../lib/skill_map.mjs";
import { typedAnswerNote }   from "../lib/typed_answer.mjs";
import type { MapEntry }      from "../lib/skill_map.mjs";
import type { ProfileState }  from "./onboarding.js";

// ─── failed skill scripts ─────────────────────────────────────────────────────
// A failing skill script is a problem worth keeping, so the result the model reads
// says to log it while the details are at hand. Exit 10 is a NEED question, part of
// normal work; skill-feedback and skill-standard fail as part of their own output.
// The skill is the first <name>/scripts/ of a known skill name, whatever path comes before it.
function skillFailureNote(event: any, cmd: string, output: string, names: readonly string[]) {
  const skill = scriptSkill(cmd, names);
  if (!skill || skill === "skill-feedback" || skill === "skill-standard") return undefined;
  const code = /exited with code (\d+)/.exec(output)?.[1];
  if (code === "10" || !(event.isError || (code && code !== "0"))) return undefined;
  return {
    content: [...(event.content ?? []), {
      type: "text" as const,
      text: `[molagent] a script of ${skill} failed. If the skill is at fault (not a NEED, ` +
        `not a wrong input), log it now: python3 $MOLAGENT_SKILLS/skill-feedback/` +
        `scripts/skill_feedback.py summary ${skill}, then seen or add (skill-feedback).`,
    }],
  };
}

// ─── Extension factory ────────────────────────────────────────────────────────

export default function molagentExtension(pi: ExtensionAPI) {

  const pkgRoot = getPkgRoot();
  // pi's agent folder: $PI_CODING_AGENT_DIR, else ~/.pi/agent
  const agentDir = getAgentDir();
  // an own version of a shipped skill counts only when this pi loads it: check it with this pi's frontmatter parser
  setFrontmatterParser(parseFrontmatter);
  // every skill of the package, for the failure note's match
  let skillNames: string[] = [];
  try { skillNames = listSkills(pkgRoot).map(s => s.name); } catch { /* reported at session start */ }
  // updates.ts: its session_start runs before this file's
  registerUpdates(pi, pkgRoot, agentDir);
  registerAfterSkill(pi, pkgRoot, agentDir);   // the question after a skill's work (afterskill.ts)
  registerReload(pi);                          // /reload in the app, where pi has none (reload.ts)
  let skillsView: string | null = null;
  // with no view: each skill's folder, put in place of $MOLAGENT_SKILLS/<name> in bash commands
  let skillDirs = new Map<string, string>();
  // Messages already shown this process: the view and the probe read the same skills, so a SKILL.md
  // left out is said once.
  const told = new Set<string>();
  const tell = (ctx: any, m: string, level: "error" | "warning" = "error") => {
    if (told.has(m) || !ctx?.ui) return;
    told.add(m);
    ctx.ui.notify(m, level);
  };

  // Session-scoped state (reset on every session_start)
  let sessionState: {
    cfg:         MolagentConfig;
    probe:       EnvironmentProbe;
    sourceFile:  string | null;
    userConfig:  Record<string, unknown>;  // what the files set, before the defaults: set values vs defaults
    userFile:    string;                    // the user's file ($MOLAGENT_CONFIG, else <agent folder>/molagent.json)
    files:       Source[];                  // the files read, lowest layer first
    sources:     Record<string, Source>;    // every value's layer and file
    profile:    ProfileState;              // the work profile of the global config (onboarding)
    loaded:      string[] | null;           // the skills the profile names in the skill map; null: every skill
    notLoaded:   string[];                  // the kinds of work whose skills the map does not name
    newer:       { name: string; dir: string }[];  // own versions pi uses while the package's changed since
    locals:      Map<string, string>;       // skill -> the name pi gives the user's local version of it
  } | null = null;

  // Expose state to commands module via a getter
  const getState = () => sessionState;
  // The skills pi has on, as of the chat's last request: what molagent_skills searches.
  let skillEntries: MapEntry[] | null = null;
  registerSkillsTool(pi, () => skillEntries);


  // ── session_start ──────────────────────────────────────────────────────────
  pi.on("session_start", async (_event, ctx) => {
    // Reset state
    sessionState = null;
    skillEntries = null;
    told.clear();

    const { config: cfg, sourceFile, warnings, userConfig, userFile, files, sources } = await loadConfig(ctx.cwd, agentDir);

    if (warnings.length > 0) {
      for (const w of warnings) ctx.ui.notify(`molagent: ${w}`, "error");
    }
    // rules.off: an entry that matches no rule of the package's AGENTS.md, or several, switches nothing off
    const offList = (cfg as any).rules?.off;
    if (Array.isArray(offList) && offList.length) {
      for (const p of rulesOff(extractRules(pkgRoot) ?? "", offList).problems) ctx.ui.notify(`molagent: ${p}`, "warning");
    }

    const probe = await probeEnvironment(cfg, pkgRoot, process.env, agentDir);
    await startChecks(pi, _event, ctx, { pkgRoot, agentDir, cfg, probe });   // /molagent:init's last check, its open items

    // Write effective config to tempfile so Python scripts can read it
    const tmpDir  = mkdtempSync(join(tmpdir(), "molagent-"));
    const cfgPath = join(tmpDir, "config.json");
    const effectiveCfg: MolagentConfig = {
      ...cfg,
      _pkgRoot:     pkgRoot,
      _resolvedEnv: probe,
    };
    writeFileSync(cfgPath, JSON.stringify(effectiveCfg, null, 2) + "\n", "utf8");

    // Publish env vars for shell/Python scripts
    process.env.MOLAGENT_EFFECTIVE_CONFIG = cfgPath;
    process.env.MOLAGENT_PKG_ROOT         = pkgRoot;

    // The skill view: one link per skill, <view>/<name> -> its folder. Scripts find another skill
    // through it ($MOLAGENT_SKILLS). It goes in the agent folder, else in a temporary folder of this
    // user; with neither, MOLAGENT_SKILLS stays unset, the scripts use their own package, and the
    // tool_call hook puts each skill's folder in place of $MOLAGENT_SKILLS/<name>. It never stops the session.
    skillsView = null;
    skillDirs = new Map();
    try {
      const r = ensureView(agentDir, pkgRoot);
      skillNames = listSkills(pkgRoot).map(s => s.name);
      if (r.view && r.built) {
        process.env.MOLAGENT_SKILLS = r.view;
        skillsView = r.view;
        for (const p of r.built.problems) tell(ctx, `molagent: skills: ${p}`);
        if (r.place === "temp") {
          tell(ctx, `molagent: the skill view could not be made in the agent folder (${r.errors.join("; ")}); it is in ${r.view} instead.`, "warning");
        }
        if (r.built.foreign.length > 0) {
          tell(ctx, `molagent: ${r.view} holds entries that are no skill link, left alone: ${r.built.foreign.join(", ")}`, "warning");
        }
      } else {
        delete process.env.MOLAGENT_SKILLS;
        skillDirs = new Map(listSkills(pkgRoot, agentDir).map(s => [s.name, s.dir] as [string, string]));
        tell(ctx, `molagent: the skill view could not be made (${r.errors.join("; ")}); scripts find other skills in ` +
                  `their own package, and $MOLAGENT_SKILLS/<name> in a command is replaced by that skill's folder.`);
      }
    } catch (e: any) {
      delete process.env.MOLAGENT_SKILLS;
      tell(ctx, `molagent: the skill view could not be made (${e?.message ?? e}); scripts find other skills in their own package.`);
    }
    if (probe.skillsError) tell(ctx, `molagent: ${probe.skillsError}`);
    for (const p of probe.skillsProblems ?? []) tell(ctx, `molagent: skills: ${p}`);

    // The work profile (/molagent:onboarding), from the user's file only, whatever project files there are.
    const profile = readProfile(agentDir, pkgRoot);
    for (const w of profile.warnings) tell(ctx, w, "warning");
    let loaded: string[] | null = null, notLoaded: string[] = [];
    const locals = new Map<string, string>();
    try {
      const all = listSkills(pkgRoot);
      if (!profile.all) loaded = loadedSkills(all, profile).map(s => s.name);
      notLoaded = notLoadedKinds(all, profile);
      for (const s of listSkills(pkgRoot, agentDir)) if (s.local) locals.set(s.name, s.local);
    } catch { /* the skill list's error is shown above */ }
    let newer: { name: string; dir: string }[] = [];
    try { newer = newerShipped(pkgRoot, agentDir); } catch { /* named by the doctor */ }
    if (!profile.profile && ctx.hasUI) ctx.ui.notify("Run /molagent:onboarding to choose the skills for your work.", "info");

    sessionState = { cfg, probe, sourceFile, userConfig, userFile, files, sources,
                     profile, loaded, notLoaded, newer, locals };

    // status.json: every program and skill with its state, for the app's tools window; rewritten at every start,
    // atomically (a reader sees the old file or the new one). It never stops the session.
    try {
      writeStatus(agentDir, buildStatus({ pkgRoot, tools: probe.tools, skills: scanSkills(pkgRoot, agentDir).skills, loaded,
                                          work: profile.profile?.work ?? null, previous: readStatus(agentDir),
                                          lastCheck: (probe as any).lastCheck ?? null }));
    } catch (e: any) {
      tell(ctx, `molagent: ${statusPath(agentDir)} could not be written (${e?.message ?? e}).`, "warning");
    }

    // Footer status
    ctx.ui.setStatus("molagent", envSummary(probe, cfg));
  });

  // ─── job watch ────────────────────────────────────────────────────────────
  // A submitted job used to end in silence: the only way to learn the outcome
  // was for a person to run qstat and relay it. The watcher records the ids
  // this package submits and speaks when one reaches a terminal state.
  let jobWatch: JobWatch | null = null;

  pi.on("tool_result", async (event, ctx) => {
    // Everything here is wrapped: a throw in this handler is indistinguishable
    // from the watcher simply not noticing, and one of those is a bug while the
    // other is not.
    try {
      // a typed answer to a question: a note to log it when it shows the proposal did not fit
      if ((event as any).toolName === "ask_user_question") return typedAnswerNote(event);
      if ((event as any).toolName !== "bash") return;
      const cmd = String((event.input as any)?.command ?? "");
      if (!cmd) return;
      const output = (event.content ?? [])
        .map((c: any) => c?.type === "text" ? String(c.text ?? "") : "")
        .join("\n");
      if (!jobWatch) {
        jobWatch = createJobWatch(pi, m => { if (ctx.hasUI) ctx.ui.notify(m, "info"); }, () => skillNames);
      }
      jobWatch.noteResult(cmd, output);
      return skillFailureNote(event, cmd, output, skillNames);
    } catch (e: any) {
      if (ctx.hasUI) ctx.ui.notify(`job watch hook failed: ${e?.message ?? e}`, "error");
    }
  });

  pi.on("tool_call", async (event, ctx) => {
    // G6: the edit and write tools inside the package folder
    if (event.toolName === "edit" || event.toolName === "write") {
      const verdict = evaluateToolGuards(event.toolName, (event as any).input, { pkgRoot, agentDir, cwd: ctx.cwd });
      if (verdict) {
        ctx.ui.notify(`${verdict.guard} blocked — see reason`, "error");
        return { block: true, reason: `[molagent ${verdict.guard}] ${verdict.reason}` };
      }
    }

    // bash and bg_start: with no skill view, $MOLAGENT_SKILLS/<name> is replaced by that skill's folder.
    if ((event as any).toolName === "bg_start") {
      const input = (event as any).input ?? {};
      if (!skillsView && skillDirs.size && typeof input.command === "string") input.command = expandSkillsVar(input.command, skillDirs);
      return;
    }

    if (!isToolCallEventType("bash", event)) return;

    if (!skillsView && skillDirs.size && event.input.command) {
      event.input.command = expandSkillsVar(event.input.command, skillDirs);
    }
  });

  // ── before_agent_start ────────────────────────────────────────────────────
  // The rules, the resolved site facts and the ask-don't-guess directive reach the model without
  // a command: everything a weak model needs in order to act correctly must be in context BEFORE it acts.
  // The block is a section of the system prompt: pi sends a section once, and again only when its
  // text changes. The skill map is part of it and takes the place of pi's list of every skill
  // (skill_map.on false: pi's list stays). A pi with no editable sections, or a prompt an earlier
  // extension forced whole, takes the block as a message of the run instead, beside pi's list.
  pi.on("before_agent_start", async (event: any, _ctx) => {
    const state = sessionState;
    if (!state) return;
    const { cfg, probe, sourceFile, userConfig, loaded, notLoaded, newer, files, sources } = state;
    const opts = event?.systemPromptOptions;
    const sections = Boolean(opts?.sections && typeof opts.sections === "object" && opts.forceSystemPrompt === undefined);
    let map: string[] | null = null;
    if (Array.isArray(opts?.skills)) {
      skillEntries = buildEntries({ piSkills: opts.skills, skills: probe.skills, locals: state.locals, view: skillsView,
                                    listed: loaded ? new Set(loaded) : null });
      if (sections && mapOn(cfg)) {
        const fieldOrder = (state.profile.catalog?.fields ?? []).map(f => f.folder.replace(/^packs\//, "").replace(/\/+$/, ""));
        map = renderMap(skillEntries, { budget: mapBudget(cfg), fieldOrder });
      }
    }
    const content = buildContextBlock(cfg, probe, pkgRoot, sourceFile, userConfig, _ctx?.cwd, skillsView,
                                      { loaded, notLoaded, newer, map }, { files, sources });
    if (sections) {
      opts.sections[CONTEXT_SECTION] = content;
      if (map) opts.skills = [];
      return;
    }
    return { message: { customType: "molagent-context", content, display: false } };
  });

  registerCommands(pi, pkgRoot, getState, agentDir);
  registerOnboarding(pi, pkgRoot, agentDir);
  registerInit(pi, pkgRoot, agentDir);
}
