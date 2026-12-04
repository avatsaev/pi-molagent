/**
 * molagent — extension/index.ts
 *
 * Pi coding agent extension for the molagent molecular simulation package.
 *
 * Responsibilities
 * ────────────────
 * 1. resources_discover — hand pi the folder of each skill the work profile loads
 *                         (packs/<field>/<pack>/<skill>, lib/skills_view.mjs; the profile
 *                         and catalog.json, extension/onboarding.ts). No profile: every skill.
 * 2. session_start      — load molagent.json, probe environment, write the
 *                         effective config to a tempfile, build the skill view
 *                         (MOLAGENT_SKILLS), set env vars, write
 *                         <agent folder>/molagent/status.json (lib/status.mjs).
 * 3. tool_call          — RULE #0 login-node budget (G5) and the G1-G4 guards.
 * 4. before_agent_start — inject a short context header so the LLM knows
 *                         which skills are ready and which slash commands exist;
 *                         also append the MOLAGENT_PROFILE about.md to the system prompt.
 * 5. Commands           — /molagent:doctor, :init, :config, :test, :onboarding
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { isToolCallEventType, getAgentDir } from "@earendil-works/pi-coding-agent";
import { writeFileSync, mkdtempSync, existsSync, readFileSync } from "node:fs";
import { join }   from "node:path";
import { tmpdir } from "node:os";

import { loadConfig }         from "./config.js";
import type { MolagentConfig, Source } from "./config.js";
import { probeEnvironment, envSummary } from "./env-check.js";
import type { EnvironmentProbe }         from "./env-check.js";
import { registerCommands }   from "./commands.js";
import { buildContextBlock }  from "./context.js";
import { evaluateGuards, isSubmission } from "./guards.js";
import { loginGuardActive, judgeLoginCommand, budgetKillNote, BUDGET_MARK, readJobVars } from "./loginguard.js";
import { runPreflight }      from "./preflight.js";
import { getPkgRoot, scriptSkill, expandSkillsVar } from "./paths.js";
import { listSkills, scanSkills, ensureView } from "../lib/skills_view.mjs";
import { buildStatus, writeStatus, readStatus, statusPath } from "../lib/status.mjs";
import { createJobWatch }    from "./jobwatch.js";
import type { JobWatch }      from "./jobwatch.js";
import { readProfile, loadedSkills, notLoadedKinds, registerOnboarding } from "./onboarding.js";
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
  // every skill of the package, for the failure note's match
  let skillNames: string[] = [];
  try { skillNames = listSkills(pkgRoot).map(s => s.name); } catch { /* reported at session start */ }
  let skillsView: string | null = null;
  // with no view: each skill's folder, put in place of $MOLAGENT_SKILLS/<name> in bash commands
  let skillDirs = new Map<string, string>();
  // Messages already shown this process: the view, the probe and resources_discover read the same
  // skills, so a SKILL.md left out is said once.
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
    profileText: string | null;  // content of examples/about.<profile>.md, if any
    userConfig:  Record<string, unknown>;  // what the files set, before the defaults: set values vs defaults
    userFile:    string;                    // the user's file ($MOLAGENT_CONFIG, else <agent folder>/molagent.json)
    files:       Source[];                  // the files read, lowest layer first
    sources:     Record<string, Source>;    // every value's layer and file
    preflightDone: boolean;                // the allocation check has run; gates G3
    preflightVerdict: string | null;       // FULL / UNPARSEABLE block submission outright
    profile:     ProfileState;              // the work profile of the global config (onboarding)
    loaded:      string[] | null;           // the skills the profile loads; null: every skill
    notLoaded:   string[];                  // the kinds of work whose skills do not load
  } | null = null;

  // Expose state to commands module via a getter
  const getState = () => sessionState;


  // ── session_start ──────────────────────────────────────────────────────────
  pi.on("session_start", async (_event, ctx) => {
    // Reset state
    sessionState = null;
    told.clear();

    const { config: cfg, sourceFile, warnings, userConfig, userFile, files, sources } = await loadConfig(ctx.cwd, agentDir);

    if (warnings.length > 0) {
      for (const w of warnings) ctx.ui.notify(`molagent: ${w}`, "error");
    }

    const probe = await probeEnvironment(cfg, pkgRoot);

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
        for (const p of r.built.problems) tell(ctx, `molagent: skill left out: ${p}`);
        if (r.place === "temp") {
          tell(ctx, `molagent: the skill view could not be made in the agent folder (${r.errors.join("; ")}); it is in ${r.view} instead.`, "warning");
        }
        if (r.built.foreign.length > 0) {
          tell(ctx, `molagent: ${r.view} holds entries that are no skill link, left alone: ${r.built.foreign.join(", ")}`, "warning");
        }
      } else {
        delete process.env.MOLAGENT_SKILLS;
        skillDirs = new Map(listSkills(pkgRoot).map(s => [s.name, s.dir] as [string, string]));
        tell(ctx, `molagent: the skill view could not be made (${r.errors.join("; ")}); scripts find other skills in ` +
                  `their own package, and $MOLAGENT_SKILLS/<name> in a command is replaced by that skill's folder.`);
      }
    } catch (e: any) {
      delete process.env.MOLAGENT_SKILLS;
      tell(ctx, `molagent: the skill view could not be made (${e?.message ?? e}); scripts find other skills in their own package.`);
    }
    if (probe.skillsError) tell(ctx, `molagent: ${probe.skillsError}`);
    for (const p of probe.skillsProblems ?? []) tell(ctx, `molagent: skill left out: ${p}`);

    // Handle MOLAGENT_PROFILE: read examples/about.<profile>.md so we can
    // append it to the system prompt in before_agent_start.
    // (Pi only auto-loads AGENTS.md / CLAUDE.md from cwd-and-ancestors and the
    //  global agentDir, so we cannot rely on a symlink under .pi/.)
    let profileText: string | null = null;
    if (process.env.MOLAGENT_PROFILE) {
      try {
        const profileSrc = join(
          pkgRoot, "examples",
          `about.${process.env.MOLAGENT_PROFILE}.md`,
        );
        if (existsSync(profileSrc)) {
          profileText = readFileSync(profileSrc, "utf8").trim();
        } else {
          ctx.ui.notify(
            `molagent: MOLAGENT_PROFILE=${process.env.MOLAGENT_PROFILE} but ${profileSrc} not found.`,
            "warning",
          );
        }
      } catch {
        // Non-fatal; profile is a convenience feature
      }
    }

    // The work profile (/molagent:onboarding), from the user's file only, whatever project files there are.
    const profile = readProfile(agentDir, pkgRoot);
    for (const w of profile.warnings) tell(ctx, w, "warning");
    let loaded: string[] | null = null, notLoaded: string[] = [];
    try {
      const all = listSkills(pkgRoot);
      if (!profile.all) loaded = loadedSkills(all, profile).map(s => s.name);
      notLoaded = notLoadedKinds(all, profile);
    } catch { /* the skill list's error is shown above */ }
    if (!profile.profile && ctx.hasUI) ctx.ui.notify("Run /molagent:onboarding to choose the skills for your work.", "info");

    sessionState = { cfg, probe, sourceFile, profileText, userConfig, userFile, files, sources,
                     preflightDone: false, preflightVerdict: null, profile, loaded, notLoaded };

    // status.json: every program and skill with its state, for the app's tools window; rewritten at every start,
    // atomically (a reader sees the old file or the new one). It never stops the session.
    try {
      writeStatus(agentDir, buildStatus({ pkgRoot, tools: probe.tools, skills: scanSkills(pkgRoot).skills, loaded,
                                          work: profile.profile?.work ?? null, previous: readStatus(agentDir) }));
    } catch (e: any) {
      tell(ctx, `molagent: ${statusPath(agentDir)} could not be written (${e?.message ?? e}).`, "warning");
    }

    // Footer status
    ctx.ui.setStatus("molagent", envSummary(probe, cfg));
  });

  // ── resources_discover ─────────────────────────────────────────────────────
  // The folder of each skill the work profile loads, one entry per skill (package.json lists no
  // skills): the always fields of catalog.json and the chosen ones; no profile, or "everything",
  // every skill. Read from packs/ itself, so it does not depend on the view. None under --no-skills.
  // The profile is read here again, from the global config: a reload after onboarding sees the new one.
  pi.on("resources_discover", async (_event, ctx) => {
    // pi --no-skills (-ns) loads no skill it finds itself; these are found by the extension, so it
    // leaves them out too. The event does not carry the flag; pi's command line does.
    if (process.argv.slice(2).some(a => a === "--no-skills" || a === "-ns")) return {};
    try {
      const { skills, problems } = scanSkills(pkgRoot);
      for (const p of problems) tell(ctx, `molagent: skill left out: ${p}`);
      const profile = readProfile(agentDir, pkgRoot);
      for (const w of profile.warnings) tell(ctx, w, "warning");
      return { skillPaths: loadedSkills(skills, profile).map(s => s.dir) };
    } catch (e: any) {
      tell(ctx, `molagent: no skills loaded: ${e?.message ?? e}`);
      return {};
    }
  });

  // ── tool_call — §3 correctness guards, then RULE #0 policy guard ──────────
  // ─── job watch ────────────────────────────────────────────────────────────
  // A submitted job used to end in silence: the only way to learn the outcome
  // was for a person to run qstat and relay it. The watcher records the ids
  // this package submits and speaks when one reaches a terminal state.
  let jobWatch: JobWatch | null = null;
  // Tool calls G5 ran inside the login-node budget, so their results can be
  // read as "stopped by the budget" rather than "the script failed".
  const budgeted = new Set<string>();

  pi.on("tool_result", async (event, ctx) => {
    // Everything here is wrapped: a throw in this handler is indistinguishable
    // from the watcher simply not noticing, and one of those is a bug while the
    // other is not.
    try {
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
      // A command the login-node budget stopped is not a skill fault: say what
      // to do instead (submit it), and do not ask for a skill-feedback entry.
      const id = String((event as any).toolCallId ?? "");
      if (budgeted.delete(id) || cmd.includes(BUDGET_MARK)) {
        const note = budgetKillNote(output, sessionState?.cfg);
        if (note) {
          return { content: [...(event.content ?? []), { type: "text" as const, text: note }] };
        }
      }
      return skillFailureNote(event, cmd, output, skillNames);
    } catch (e: any) {
      if (ctx.hasUI) ctx.ui.notify(`job watch hook failed: ${e?.message ?? e}`, "error");
    }
  });

  pi.on("tool_call", async (event, ctx) => {
    // bg_start runs a shell command too; RULE #0 holds for it (run in the
    // background is still run on the login node).
    if ((event as any).toolName === "bg_start") {
      const input = (event as any).input ?? {};
      if (!skillsView && skillDirs.size && typeof input.command === "string") input.command = expandSkillsVar(input.command, skillDirs);
      if (!sessionState || !loginGuardActive(sessionState.cfg, process.env, readJobVars(pkgRoot))) return;
      const v = judgeLoginCommand(String(input.command ?? ""), sessionState.cfg);
      if (v.block) return { block: true, reason: v.reason };
      input.command = v.command;
      return;
    }

    if (!isToolCallEventType("bash", event)) return;

    if (!skillsView && skillDirs.size && event.input.command) {
      event.input.command = expandSkillsVar(event.input.command, skillDirs);
    }
    const cmd = event.input.command ?? "";

      // The allocation check, run once per session before the first
      // submission. It used to be a command a person had to type, which is not
      // something a person should have to do. The verdict reaches G3 either way,
      // so FULL still stops the submission and SKIPPED still has to be reported.
      if (sessionState && !sessionState.preflightDone && isSubmission(cmd)) {
        const cluster = (sessionState.cfg.cluster ?? {}) as any;
        const rmode   = (sessionState.cfg.runner as any)?.mode ?? "slurm";
        if (cluster.scheduler !== "none" && rmode !== "local") {
          try {
            const pf = runPreflight(sessionState.cfg);
            sessionState.preflightDone    = true;
            sessionState.preflightVerdict = pf.verdict;
            ctx.ui.notify(`Preflight: ${pf.verdict}`,
                          pf.verdict === "OK" ? "info" : "warning");
          } catch {
            // Leave preflightDone false. The guard then asks for the command,
            // which is the previous behaviour and the right thing to fall back to.
          }
        }
      }

    // G1-G4 protect correctness, not policy, so they are NOT configurable and
    // run before the RULE #0 check (R3.3).
    if (sessionState) {
      const verdict = evaluateGuards(cmd, {
        cfg:           sessionState.cfg,
        probe:         sessionState.probe,
        preflightDone: sessionState.preflightDone,
        preflightVerdict: sessionState.preflightVerdict,
      });
      if (verdict) {
        ctx.ui.notify(`${verdict.guard} blocked — see reason`, "error");
        return { block: true, reason: `[molagent ${verdict.guard}] ${verdict.reason}` };
      }
    }

    // G5 — the login-node budget. Decides on its own and never waits for a
    // person: a block reason tells the model to submit through SLURM.
    if (!sessionState || !loginGuardActive(sessionState.cfg, process.env, readJobVars(pkgRoot))) return;
    const v = judgeLoginCommand(cmd, sessionState.cfg);
    if (v.block) {
      ctx.ui.notify("RULE #0: sent to SLURM instead of the login node", "info");
      return { block: true, reason: v.reason };
    }
    event.input.command = v.command;
    budgeted.add(event.toolCallId);
  });

  // ── before_agent_start ────────────────────────────────────────────────────
  pi.on("before_agent_start", async (event, _ctx) => {
    const state = sessionState;
    if (!state) return;

    const { cfg, probe, profileText, sourceFile, userConfig, loaded, notLoaded, files, sources } = state;

    // §2 — the rules, the resolved site facts and the ask-don't-guess directive
    // reach the model automatically. Everything a weak model needs in order to
    // act correctly must be in context BEFORE it acts; advertising a slash
    // command it will never invoke is not delivery.
    const content = buildContextBlock(cfg, probe, pkgRoot, sourceFile, userConfig, _ctx?.cwd, skillsView,
                                      { loaded, notLoaded }, { files, sources });

    // If MOLAGENT_PROFILE loaded a profile, append it to the system prompt
    // (parallel to AGENTS.md context — pi will not auto-discover .pi/about.md).
    const systemPrompt = profileText
      ? `${event.systemPrompt}\n\n--- User profile (MOLAGENT_PROFILE=${process.env.MOLAGENT_PROFILE}) ---\n${profileText}\n--- end profile ---`
      : undefined;

    return {
      message: {
        customType: "molagent-context",
        content,
        display: false,
      },
      ...(systemPrompt ? { systemPrompt } : {}),
    };
  });

  // ── Register commands ─────────────────────────────────────────────────────
  registerCommands(pi, pkgRoot, getState, agentDir);
  registerOnboarding(pi, pkgRoot, agentDir);
}
