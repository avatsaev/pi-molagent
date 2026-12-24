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
 *                           started with --model, --models, --provider or --thinking; /reload leaves the model
 *   thinking_level_select   an effort the user chose is saved. pi's own reset is told apart by the change of model just
 *                           before it: pi has the new model already, or, when the same model was chosen again (no
 *                           model_select then), a new model_change in the session and the level is pi's default
 *   model_select            sets the chat's effort again and saves the choice; a level that --models or enabledModels
 *                           gives a model stands when cycling to it
 *
 * A model without the chosen effort runs with the nearest one; the chosen one is kept in the session (EFFORT_ENTRY).
 * Only in pi's terminal and RPC mode: subagents and scripts have a model of their own.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { SettingsManager } from "@earendil-works/pi-coding-agent";
import { clampThinkingLevel } from "@earendil-works/pi-ai";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { loadConfig } from "./config.js";

type Choice = { provider?: string; model?: string; effort?: any };

export const EFFORT_ENTRY = "molagent.effort";

/** The model and effort a branch records: the later of the last model_change and the last answer's model, as pi has it
 *  (a virtual model's answers name another model, so its model_change holds). */
export function chatChoice(branch: any[], find: (provider: string, id: string) => any): Choice {
  const want: Choice = {};
  let virtual = false;
  for (const e of branch) {
    if (e.type === "model_change") {
      Object.assign(want, { provider: e.provider, model: e.modelId });
      virtual = find(e.provider, e.modelId)?.api === "pi-virtual";
    } else if (e.type === "message" && e.message?.role === "assistant" && !virtual && e.message.api !== "pi-virtual") {
      Object.assign(want, { provider: e.message.provider, model: e.message.model });
    } else if (e.type === "thinking_level_change") want.effort = e.thinkingLevel;
    else if (e.type === "custom" && e.customType === EFFORT_ENTRY && e.data?.effort) want.effort = e.data.effort;
  }
  return want;
}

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
  let own = false;        // while this file sets a model or a level: no choice of the user
  let effort: any;        // the effort chosen in this chat
  let model: string;      // the model of the last model_select or start
  let change: any;        // the last model_change of the session that was dealt with

  const key = (m: any) => m ? `${m.provider}/${m.id}` : "";
  const lastChange = (ctx: any) => {
    const all = ctx.sessionManager.getEntries();
    for (let i = all.length - 1; i >= 0; i--) if (all[i].type === "model_change") return all[i].id;
    return undefined;
  };
  const setEffort = (ctx: any) => {
    const was = own;
    own = true;
    try { if (effort && effort !== pi.getThinkingLevel()) pi.setThinkingLevel(effort); } finally { own = was; }
    if (effort && effort !== pi.getThinkingLevel() && chatChoice(ctx.sessionManager.getBranch(), () => undefined).effort !== effort)
      pi.appendEntry(EFFORT_ENTRY, { effort });
  };
  /** The level pi's own reset gives this model. */
  const isDefault = (ctx: any, level: any) => {
    try {
      const s = SettingsManager.create(ctx.cwd, agentDir);
      const d = s.getModelThinkingLevel(ctx.model.provider, ctx.model.id) ?? s.getDefaultThinkingLevel() ?? "medium";
      return level === clampThinkingLevel(ctx.model, d as any);
    } catch { return false; }
  };

  pi.on("resources_discover", async (event: any, ctx: any) => {
    on = false;
    if (ctx?.mode !== "rpc" && ctx?.mode !== "tui") return;
    if (((await loadConfig(ctx.cwd, agentDir)).config as any).model?.remember === false) return;
    on = true;
    const find = (p: string, id: string) => ctx.modelRegistry.find(p, id);
    const branch: any[] = ctx.sessionManager.getBranch();
    let want: Choice = {};
    if (event.reason === "reload") want = { effort: chatChoice(branch, find).effort };
    else if (!process.argv.some(a => /^--(model|models|provider|thinking)$/.test(a)))
      want = branch.some(e => e.type === "message") ? chatChoice(branch, find) : load();
    effort = want.effort ?? pi.getThinkingLevel();
    own = true;
    try {
      const m = want.provider && want.model ? find(want.provider, want.model) : undefined;
      if (m && key(m) !== key(ctx.model)) await pi.setModel(m);
      setEffort(ctx);
    } finally { own = false; }
    model = key(ctx.model);
    change = lastChange(ctx);
  });

  pi.on("thinking_level_select", (event: any, ctx: any) => {
    if (!on || own || key(ctx.model) !== model) return;   // another model: model_select comes next
    if (event.level !== pi.getThinkingLevel()) return;    // changed again since
    const last = lastChange(ctx), again = last !== change;
    change = last;
    if (event.level === clampThinkingLevel(ctx.model, effort)) return;   // the chat's own effort, set by this file
    if (again && isDefault(ctx, event.level)) { setEffort(ctx); return; }
    effort = event.level;
    save({ effort });
  });

  pi.on("model_select", (event: any, ctx: any) => {
    if (!on || own) return;
    model = key(event.model);
    change = lastChange(ctx);
    if (event.source === "restore") return;
    const given = event.source === "cycle" &&
      (ctx.scopedModels ?? []).some((s: any) => key(s.model) === model && s.thinkingLevel !== undefined);
    if (given) effort = pi.getThinkingLevel();
    else setEffort(ctx);
    save({ provider: event.model.provider, model: event.model.id, effort });
  });
}
