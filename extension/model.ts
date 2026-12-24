/**
 * molagent — model.ts
 *
 * A chat keeps the model and effort chosen in it; a new chat starts with the last ones chosen in any chat
 * (<agent folder>/molagent/model.json). Off with model.remember false in the user's file.
 *
 * pi alone loses both: a chat that is opened again gets pi's default model when a provider adds the chat's model only
 * at session_start (pi-claude-subscription does so with the newest models), and each change of model puts the effort
 * back to pi's default.
 *
 *   resources_discover      comes after every session_start, so the models added there are known: sets the chat's own
 *                           model and effort, or the last choice in a chat without messages; nothing when pi was
 *                           started with --model, --models, --provider or --thinking
 *   model_select            sets the chat's effort again and saves the choice
 *   thinking_level_select   saves the effort a moment later: pi's own reset comes just before model_select, which drops it
 *
 * Only in pi's terminal and RPC mode: subagents and scripts have a model of their own.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { loadConfig } from "./config.js";

type Choice = { provider?: string; model?: string; effort?: any };

export const SAVE_AFTER_MS = 200;

export function registerModel(pi: ExtensionAPI, agentDir: string): void {
  const file = join(agentDir, "molagent", "model.json");
  const load = (): Choice => {
    try { return JSON.parse(readFileSync(file, "utf8")) ?? {}; } catch { return {}; }
  };
  const save = (change: Choice) => {
    try {
      mkdirSync(dirname(file), { recursive: true });
      const tmp = `${file}.${process.pid}`;
      writeFileSync(tmp, `${JSON.stringify({ ...load(), ...change }, null, 2)}\n`);
      renameSync(tmp, file);
    } catch { /* an agent folder that cannot be written: the chat goes on, the choice is not kept */ }
  };

  let on = false;         // set at resources_discover: the mode and model.remember
  let restoring = false;
  let effort: any;        // the effort chosen in this chat
  let setting = false;    // while this file sets a level: its event is no choice of the user
  let ownLevel: any;      // that level, when its event has still to come
  let waiting: { level: any; timer: NodeJS.Timeout } | undefined;

  const setEffort = (level: any) => {
    const before = pi.getThinkingLevel();
    if (!level || level === before) return;
    setting = true;
    try { pi.setThinkingLevel(level); } finally {
      const now = pi.getThinkingLevel();   // a model without that level takes the nearest one
      if (setting && now !== before) ownLevel = now;
      setting = false;
    }
  };
  const drop = () => {
    if (waiting) clearTimeout(waiting.timer);
    waiting = undefined;
  };
  const keep = () => {
    if (!waiting) return;
    effort = waiting.level;
    drop();
    save({ effort });
  };

  pi.on("resources_discover", async (_event, ctx: any) => {
    on = false;
    if (ctx?.mode !== "rpc" && ctx?.mode !== "tui") return;
    if (((await loadConfig(ctx.cwd, agentDir)).config as any).model?.remember === false) return;
    on = true;
    const want: Choice = {};
    if (!process.argv.some(a => /^--(model|models|provider|thinking)$/.test(a))) {
      const branch: any[] = ctx.sessionManager.getBranch();
      if (branch.some(e => e.type === "message")) {
        for (const e of branch) {
          if (e.type === "model_change") Object.assign(want, { provider: e.provider, model: e.modelId });
          if (e.type === "thinking_level_change") want.effort = e.thinkingLevel;
        }
      } else Object.assign(want, load());
    }
    effort = want.effort ?? pi.getThinkingLevel();
    restoring = true;
    try {
      const model = want.provider && want.model ? ctx.modelRegistry.find(want.provider, want.model) : undefined;
      if (model && (ctx.model?.provider !== model.provider || ctx.model?.id !== model.id)) await pi.setModel(model);
      setEffort(effort);
    } finally { restoring = false; }
  });

  pi.on("model_select", (event: any) => {
    if (!on) return;
    drop();
    if (restoring || event.source === "restore") return;
    setEffort(effort);
    save({ provider: event.model.provider, model: event.model.id, effort });
  });

  pi.on("thinking_level_select", (event: any) => {
    if (!on) return;
    drop();
    if (setting) { setting = false; return; }
    if (event.level === ownLevel) { ownLevel = undefined; return; }
    if (restoring) return;
    waiting = { level: event.level, timer: setTimeout(keep, SAVE_AFTER_MS) };
  });

  pi.on("session_shutdown", () => keep());
}
