/**
 * molagent — extension/index.ts
 *
 * Pi coding agent extension for the molagent molecular simulation package.
 *
 * Responsibilities
 * ────────────────
 * 1. resources_discover — add skills/ and prompts/ to pi's resource paths.
 * 2. session_start      — load molagent.json, probe environment, write the
 *                         effective config to a tempfile, set env vars.
 * 3. tool_call          — RULE #0 login-node budget (G5) and the G1-G4 guards.
 * 4. before_agent_start — inject a short context header so the LLM knows
 *                         which skills are ready and which slash commands exist;
 *                         also append the MOLAGENT_PROFILE about.md to the system prompt.
 * 5. Commands           — /molagent:doctor, :init, :config, :test
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { isToolCallEventType }  from "@earendil-works/pi-coding-agent";
import { writeFileSync, mkdtempSync, existsSync, readFileSync } from "node:fs";
import { join }   from "node:path";
import { tmpdir } from "node:os";

import { loadConfig }         from "./config.js";
import type { MolagentConfig } from "./config.js";
import { probeEnvironment, envSummary } from "./env-check.js";
import type { EnvironmentProbe }         from "./env-check.js";
import { registerCommands }   from "./commands.js";
import { buildContextBlock }  from "./context.js";
import { evaluateGuards, isSubmission } from "./guards.js";
import { loginGuardActive, judgeLoginCommand, budgetKillNote, BUDGET_MARK } from "./loginguard.js";
import { runPreflight }      from "./preflight.js";
import { getPkgRoot, getSkillsRoot } from "./paths.js";
import { createJobWatch }    from "./jobwatch.js";
import type { JobWatch }      from "./jobwatch.js";

// ─── failed skill scripts ─────────────────────────────────────────────────────
// A failing skill script is a problem worth keeping, so the result the model reads
// says to log it while the details are at hand. Exit 10 is a NEED question, part of
// normal work; skill-feedback and skill-standard fail as part of their own output.
const SKILL_SCRIPT = /skills\/([a-z0-9-]+)\/scripts\//;

function skillFailureNote(event: any, cmd: string, output: string) {
  const m = SKILL_SCRIPT.exec(cmd);
  if (!m || m[1] === "skill-feedback" || m[1] === "skill-standard") return undefined;
  const code = /exited with code (\d+)/.exec(output)?.[1];
  if (code === "10" || !(event.isError || (code && code !== "0"))) return undefined;
  return {
    content: [...(event.content ?? []), {
      type: "text" as const,
      text: `[molagent] a script of ${m[1]} failed. If the skill is at fault (not a NEED, ` +
        `not a wrong input), log it now: python3 $MOLAGENT_PKG_ROOT/skills/skill-feedback/` +
        `scripts/skill_feedback.py summary ${m[1]}, then seen or add (skill-feedback).`,
    }],
  };
}

// ─── Extension factory ────────────────────────────────────────────────────────

export default function molagentExtension(pi: ExtensionAPI) {

  const pkgRoot = getPkgRoot();

  // Session-scoped state (reset on every session_start)
  let sessionState: {
    cfg:         MolagentConfig;
    probe:       EnvironmentProbe;
    sourceFile:  string | null;
    profileText: string | null;  // content of examples/about.<profile>.md, if any
    userConfig:  Record<string, unknown>;  // pre-merge, to distinguish set values from defaults
    preflightDone: boolean;                // the allocation check has run; gates G3
    preflightVerdict: string | null;       // FULL / UNPARSEABLE block submission outright
  } | null = null;

  // Expose state to commands module via a getter
  const getState = () => sessionState;


  // ── session_start ──────────────────────────────────────────────────────────
  pi.on("session_start", async (_event, ctx) => {
    // Reset state
    sessionState = null;

    const { config: cfg, sourceFile, warnings, userConfig } = await loadConfig(ctx.cwd);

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

    sessionState = { cfg, probe, sourceFile, profileText, userConfig, preflightDone: false, preflightVerdict: null };

    // Footer status
    ctx.ui.setStatus("molagent", envSummary(probe, cfg));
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
        jobWatch = createJobWatch(pi, m => { if (ctx.hasUI) ctx.ui.notify(m, "info"); });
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
      return skillFailureNote(event, cmd, output);
    } catch (e: any) {
      if (ctx.hasUI) ctx.ui.notify(`job watch hook failed: ${e?.message ?? e}`, "error");
    }
  });

  pi.on("tool_call", async (event, ctx) => {
    // bg_start runs a shell command too; RULE #0 holds for it (run in the
    // background is still run on the login node).
    if ((event as any).toolName === "bg_start") {
      const input = (event as any).input ?? {};
      if (!sessionState || !loginGuardActive(sessionState.cfg)) return;
      const v = judgeLoginCommand(String(input.command ?? ""), sessionState.cfg);
      if (v.block) return { block: true, reason: v.reason };
      input.command = v.command;
      return;
    }

    if (!isToolCallEventType("bash", event)) return;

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
    if (!sessionState || !loginGuardActive(sessionState.cfg)) return;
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

    const { cfg, probe, profileText, sourceFile, userConfig } = state;

    // §2 — the rules, the resolved site facts and the ask-don't-guess directive
    // reach the model automatically. Everything a weak model needs in order to
    // act correctly must be in context BEFORE it acts; advertising a slash
    // command it will never invoke is not delivery.
    const content = buildContextBlock(cfg, probe, pkgRoot, sourceFile, userConfig, _ctx?.cwd);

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
  registerCommands(pi, pkgRoot, getState);
}
