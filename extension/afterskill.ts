/**
 * molagent — afterskill.ts
 *
 * The question after a skill's work: "Did <skill> do what you needed?" Yes, No, Skip, Stop asking; after Yes or No
 * one input for an optional comment, each waiting at most ASK_TIMEOUT_MS (then Skip, or no comment). Yes keeps a "worked"
 * line in the user's log, No opens a problem with the comment that the model completes with the user's next prompt
 * (deliverAs nextTurn: no run of its own), Skip keeps nothing, Stop asking writes feedback.ask = false (init's one-key writer,
 * with its backup and init.json record). lib/after_skill.mjs decides when a skill's work counts.
 *
 *   tool_result          a bash result that ran a skill's script: done (a result), a job (waits for the job watch),
 *                        or nothing
 *   before_agent_start,  the job watch's message (customType molagent-job) of a job that ended: that skill counts
 *   message_end
 *   ui_prompt_start/end  a dialog of another command is open: no question then
 *   agent_settled        the questions, one per skill whose work counted, once per skill in the session (the task);
 *                        only with a dialog UI (the terminal and RPC), never in print or JSON mode, never while a
 *                        job of a skill waits, never after a run the user stopped
 *
 * Asked at agent_settled: pi's docs/extensions.md, "Run notification work after automatic processing has stopped |
 * agent_settled". pi awaits the handler before it reports the run as settled, so the dialog comes before RPC's
 * agent_settled event and while the terminal waits for the user's next input.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { loadConfig, userConfigPath } from "./config.js";
import { listSkills } from "../lib/skills_view.mjs";
import { writeConfigValue } from "../lib/init.mjs";
import { ASKED_ENTRY, ASK_KEY, ASK_TIMEOUT_MS, COMMENT, OPTIONS, QUESTION, completeMessage, createTracker, endedJobs, judge, keepAnswer } from "../lib/after_skill.mjs";

const textOf = (c: any): string =>
  typeof c === "string" ? c : Array.isArray(c) ? c.map((x: any) => (x?.type === "text" ? String(x.text ?? "") : "")).join("\n") : "";

export function registerAfterSkill(pi: ExtensionAPI, pkgRoot: string, agentDir: string, opts: { timeoutMs?: number } = {}): void {
  const timeout = opts.timeoutMs ?? ASK_TIMEOUT_MS;
  let tracker = createTracker();
  let names: string[] = [];
  const started = new Map<string, number>();
  const mine = new Set<string>();     // titles of this module's dialogs (its own questions; no other command uses them)
  let others = 0;                      // dialogs of other commands open now
  let asking = false;
  const on = pi.on.bind(pi) as (ev: string, h: (e: any, ctx: any) => any) => void;

  on("session_start", async (_e, ctx) => {
    tracker = createTracker();
    started.clear();
    try { names = listSkills(pkgRoot).map(s => s.name); } catch { names = []; }
    // the skills asked in this session before a reload or a resume
    try {
      for (const en of ctx?.sessionManager?.getBranch?.() ?? []) {
        if (en?.type === "custom" && en.customType === ASKED_ENTRY && typeof en.data?.skill === "string") tracker.markAsked(en.data.skill);
      }
    } catch { /* no session entries */ }
  });

  on("tool_call", async (e) => { if (e?.toolName === "bash") started.set(String(e.toolCallId), Date.now()); });

  on("tool_result", async (e, ctx) => {
    try {
      if (e?.toolName !== "bash") return;
      const cmd = String(e.input?.command ?? "");
      const since = started.get(String(e.toolCallId)) ?? Date.now();
      started.delete(String(e.toolCallId));
      if (!cmd || !names.length) return;
      tracker.note(judge({ cmd, output: textOf(e.content), isError: !!e.isError, names, cwd: ctx?.cwd ?? process.cwd(), since }));
    } catch { /* never in the way of a result */ }
  });

  const jobMessage = (m: any) => {
    if (m?.customType !== "molagent-job") return;
    for (const id of endedJobs(textOf(m.content))) tracker.jobEnded(id);
  };
  on("before_agent_start", async (e) => { if (e?.messageType === "custom") jobMessage(e.message); });
  on("message_end", async (e) => { if (e?.message?.role === "custom") jobMessage(e.message); });

  on("ui_prompt_start", async (e) => { if (!mine.has(String(e?.title ?? ""))) others++; });
  on("ui_prompt_end", async (e) => { if (!mine.has(String(e?.title ?? "")) && others > 0) others--; });

  const dialog = async <T>(title: string, open: () => Promise<T>): Promise<T> => {
    mine.add(title);
    return await open();
  };

  on("agent_settled", async (e, ctx) => {
    if (asking || e?.aborted || !ctx?.hasUI || (ctx.mode !== "tui" && ctx.mode !== "rpc") || others > 0) return;
    const due = tracker.due();
    if (!due.length) return;
    asking = true;
    try {
      const cwd = ctx.cwd ?? process.cwd();
      const lc = await loadConfig(cwd, agentDir);
      if ((lc.config as any)?.feedback?.ask === false) return;
      for (const skill of due) {
        if (others > 0) break;
        tracker.markAsked(skill);
        const q = QUESTION(skill);
        const pick = (await dialog(q, () => ctx.ui.select(q, OPTIONS, { timeout }))) ?? "Skip";
        let comment = "";
        if (pick === "Yes" || pick === "No") {
          const t = COMMENT(skill);
          comment = String((await dialog(t, () => ctx.ui.input(t, "", { timeout }))) ?? "");
        }
        try { pi.appendEntry(ASKED_ENTRY, { skill, answer: pick }); } catch { /* no session file */ }
        if (pick === "Stop asking") {
          const file = userConfigPath(agentDir);
          const r = await writeConfigValue({
            agentDir, file, key: ASK_KEY, value: false, question: q, answer: "Stop asking", by: "user",
            meaning: "Ask after a skill's work whether it did what you needed",
            confirm: async () => true, check: async () => (await loadConfig(cwd, agentDir)).warnings,
          });
          ctx.ui.notify(r.status === "written" || r.status === "unchanged"
            ? `molagent: no more questions after a skill's work: ${ASK_KEY} is false in ${file}${r.backup ? ` (the file as it was is in ${r.backup})` : ""}. Set it to true to be asked again.`
            : `molagent: ${ASK_KEY} could not be written (${r.why}); the question stays on.`, r.status === "refused" ? "warning" : "info");
          break;
        }
        if (pick !== "Yes" && pick !== "No") continue;
        const k = keepAnswer({ pkgRoot, agentDir, skill, answer: pick, comment, cwd, model: ctx.model?.id ?? process.env.PI_MODEL });
        if (!k.ok) {
          ctx.ui.notify(`molagent: your answer on ${skill} could not be kept in the log (${String(k.err).trim().split("\n").pop() || k.state}).`, "warning");
          continue;
        }
        if (pick === "Yes") { ctx.ui.notify(`molagent: kept: ${skill} did what you needed (${k.file}).`, "info"); continue; }
        ctx.ui.notify(`molagent: logged: ${skill} did not do what you needed (${k.id}); the model completes it with your next message.`, "info");
        pi.sendMessage({ customType: "molagent-feedback", content: completeMessage(skill, k), display: true }, { deliverAs: "nextTurn" });
      }
    } catch (err: any) {
      try { ctx.ui.notify(`molagent: the question after ${due.join(", ")} failed (${err?.message ?? err}).`, "warning"); } catch { /* no UI */ }
    } finally {
      asking = false;
    }
  });
}
