/**
 * molagent — init.ts
 *
 * /molagent:init (lib/init.mjs does the work): measure this machine, read the user's job scripts, find the programs
 * the loaded skills need, ask only what was not found or is a choice, show the changes, and write them after a yes
 * with a dated backup.
 *
 *   /molagent:init             the user's files (userConfigPath, and site.json beside it for runner.* and cluster.*);
 *                              --global is another name for it
 *   /molagent:init --project   this folder's .pi/molagent.json and .pi/site.json: only the answers that differ from the user's file,
 *                              and what was measured for one of them; never the facts of the machine
 *
 * Dialogs are select, confirm and input only, so the steps are the same in the terminal and in RPC mode (the app).
 * Each step's result is one chat message (the app hides status lines).
 *
 * What init cannot settle by itself (site documents, job-script lines it does not understand, a program left unset
 * with two places found) goes to the model in one message after the summary (pi.sendMessage with triggerTurn); when
 * the session reloads first, the message waits in <agent folder>/molagent/open_items.json and the session start after
 * the reload sends it (extension/startchecks.ts). The model writes a value the user confirmed only through the tool
 * molagent_config_write registered here: it shows the change in a confirm dialog and writes through init's writer
 * (the dated backup, init.json with the question and the answer), so no value reaches molagent.json without the
 * user's yes in a dialog the model cannot answer, and none is written by editing the file.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { configSchemaFor, DEFAULTS, LAYER_ORDER, loadConfig, userConfigPath } from "./config.js";
import { parseValue, runInit, writeConfigValue } from "../lib/init.mjs";
import { unsafeKey } from "../lib/keys.mjs";

/** The schema node of a dotted key of molagent.json (with the keys of the user's packs), or null when it has no such key. */
export function schemaNode(key: string, agentDir: string | null = null): any {
  if (unsafeKey(key)) return null;
  let n: any = configSchemaFor(agentDir);
  for (const k of key.split(".")) {
    if (!n) return null;
    if (n.properties?.[k]) { n = n.properties[k]; continue; }
    const pat = n.patternProperties ? Object.values(n.patternProperties)[0] : null;
    if (pat) { n = pat; continue; }
    if (n.additionalProperties && typeof n.additionalProperties === "object") { n = n.additionalProperties; continue; }
    return null;
  }
  return n;
}

export const INIT_ARGS = ["--global", "--project"];

export function registerInit(pi: ExtensionAPI, pkgRoot: string, agentDir: string): void {
  let askToolOk = true;
  pi.registerCommand("molagent:init", {
    description: "Measure this machine, read your job scripts, find the programs; write molagent.json and site.json after a yes (--project: this folder's .pi/molagent.json and .pi/site.json)",
    getArgumentCompletions: (prefix: string) => {
      const filtered = INIT_ARGS.filter(o => o.startsWith(prefix));
      return filtered.length > 0 ? filtered.map(v => ({ value: v, label: v })) : null;
    },
    handler: async (args, ctx: any) => {
      const say = (text: string, level: "info" | "warning" | "error" = "info") => {
        pi.sendMessage({ customType: "molagent-init", content: text, display: true });
        if (level !== "info") { try { ctx.ui.notify(text.split("\n")[0], level); } catch { /* no UI */ } }
      };

      // Print and JSON mode have no dialogs: say what to run, write nothing.
      if (!ctx.hasUI) {
        const text = "molagent:init asks questions, so it needs a dialog. Run /molagent:init in pi's terminal " +
                     "or in the MolAgent app. Nothing was written.\n";
        (ctx.mode === "json" ? process.stderr : process.stdout).write(text);
        return;
      }

      const a = String(args ?? "").trim();
      if (a !== "" && !INIT_ARGS.includes(a)) {
        say(`molagent:init takes no argument, --global (the same: your file) or --project (this folder's ` +
            `.pi/molagent.json); "${a}" is none of them. Nothing was written.`, "error");
        return;
      }
      try {
        await runInit({
          pkgRoot, agentDir, cwd: ctx.cwd, target: a === "--project" ? "project" : "user",
          userFile: userConfigPath(agentDir),
          loadConfig: () => loadConfig(ctx.cwd, agentDir) as any,
          ui: {
            select: (title: string, options: string[]) => ctx.ui.select(title, options),
            confirm: (title: string, message: string) => ctx.ui.confirm(title, message),
            input: (title: string, placeholder?: string) => ctx.ui.input(title, placeholder),
          },
          say,
          env: process.env,
          reload: typeof ctx.reload === "function" ? () => ctx.reload() : null,
          // the open items are asked through ask_user_question when a tool of that name is loaded, else in plain text
          askTool: askToolOk && (() => { try { return pi.getAllTools().some((t: any) => t.name === "ask_user_question"); } catch { return false; } })(),
          // the open items, when the session does not reload first: one message that starts the model's turn
          handOff: (text: string) => {
            pi.sendMessage({ customType: "molagent-init-open", content: text, display: true }, { triggerTurn: true });
          },
        });
      } catch (e: any) {
        say(`molagent:init failed: ${e?.message ?? e}. Nothing more was written.`, "error");
      }
    },
  });

  // ask_user_question, for init's open items: pi itself has none, and another extension may give one (pi-studio's
  // rpiv-ask-user-question). This select-based one is registered at the session start only when no tool of that name
  // is loaded then (pi.getAllTools()): pi checks a clash of tool names only among the tools registered while the
  // extensions load, so a tool registered at the session start never clashes; with another one there, that one is
  // used. When it cannot be registered, init's open-item message asks in plain text instead.
  pi.on("session_start", async () => {
    try {
      if (pi.getAllTools().some((t: any) => t.name === "ask_user_question")) return;
      pi.registerTool({
        name: "ask_user_question",
        label: "Ask the user",
        description: "Ask the user one question with 2 to 4 options in a dialog, and get the answer. The user may also " +
          "type another answer. One question per call; ask the next after the answer.",
        parameters: Type.Object({
          question: Type.String({ description: "the question, with what was found first" }),
          options: Type.Array(Type.String(), { minItems: 1, maxItems: 4, description: "the answers to pick from, 2 to 4" }),
        }),
        async execute(_id: string, params: any, _signal: any, _onUpdate: any, ctx: any) {
          const text = (t: string) => ({ content: [{ type: "text" as const, text: t }], details: undefined });
          if (!ctx?.hasUI) return text("No dialog here: ask the user this question in plain text, with its options numbered, and wait for the answer.");
          const other = "Type another answer";
          const options = [...(params.options ?? []).map(String).slice(0, 4), other];
          const a = await ctx.ui.select(String(params.question), options);
          if (a === undefined || a === null) return text("The user closed the question without an answer (Escape). Do not act on it.");
          // details.answers as other ask_user_question tools give it, so one rule reads both (lib/typed_answer.mjs)
          const answered = (t: string, kind: "option" | "custom", answer: string) =>
            ({ ...text(t), details: { answers: [{ question: String(params.question), kind, answer }] } });
          if (a !== other) return answered(`The user answered: ${a}`, "option", String(a));
          const t = await ctx.ui.input(String(params.question), "");
          if (t === undefined || t === null || String(t).trim() === "") return text("The user gave no answer. Do not act on it.");
          return answered(`The user answered (typed): ${String(t).trim()}`, "custom", String(t).trim());
        },
      } as any);
      askToolOk = true;
    } catch { askToolOk = false; }
  });

  // A value of the user's settings the model asked the user about (init's open items): shown in a confirm, then written
  // through init's writer into its own file (runner.* and cluster.* in site.json, the rest in molagent.json). Only the
  // user's files; only a key the config's schema knows.
  pi.registerTool({
    name: "molagent_config_write",
    label: "molagent: write a config value",
    description: "Write one value of the user's settings that the user has just confirmed in ask_user_question " +
      "(an open item of /molagent:init): a key of runner.* or cluster.* goes to site.json, any other to molagent.json. " +
      "molagent shows the change in a confirm dialog and writes it only after the user's yes there, with a dated backup " +
      "and the question and answer as its source. Never edit molagent.json or site.json yourself; use this. Rules go " +
      "through the skill rules-standard instead; a rule of the package the user switches off is an entry of rules.off, " +
      "written with this tool.",
    parameters: Type.Object({
      key: Type.String({ description: "the dotted key, such as runner.slurm.qos or cluster.partitions.standard.max_walltime_h" }),
      value: Type.String({ description: "the value: JSON for a number, true/false or a list; plain text for a string" }),
      question: Type.String({ description: "the question asked to the user" }),
      answer: Type.String({ description: "the user's answer" }),
      source: Type.Optional(Type.String({ description: "the file and line, or the page, the value came from" })),
    }),
    async execute(_id: string, params: any, _signal: any, _onUpdate: any, ctx: any) {
      const text = (t: string) => ({ content: [{ type: "text" as const, text: t }], details: undefined });
      if (!ctx?.hasUI) return text("molagent_config_write needs a dialog for the user's yes; nothing was written. Tell the user the key and value to set.");
      const key = String(params.key);
      const bad = unsafeKey(key);
      if (bad) return text(`${key} has the segment "${bad}", which molagent never writes; nothing was written.`);
      const node = schemaNode(key, agentDir);
      if (!node) return text(`${key} is not a key of molagent's settings (extension/config.ts); nothing was written.`);
      const value = parseValue(params.value);
      const file = userConfigPath(agentDir);
      const cwd = ctx.cwd ?? process.cwd();
      // the value in effect now and the layer it comes from (the layered loader); a higher layer keeps its value
      const lc = await loadConfig(cwd, agentDir);
      const effValue = key.split(".").reduce((n: any, k: string) => (n && typeof n === "object" && Object.hasOwn(n, k) ? n[k] : undefined), lc.config as any);
      const srcs = Object.entries(lc.sources).filter(([k]) => k === key || k.startsWith(key + ".")).map(([, v]) => v);
      const top = srcs.sort((x, y) => LAYER_ORDER.indexOf(y.layer) - LAYER_ORDER.indexOf(x.layer))[0] ?? null;
      const effective = { value: effValue, layer: top?.layer ?? null, file: top?.file ?? null };
      const higher = top && LAYER_ORDER.indexOf(top.layer) > LAYER_ORDER.indexOf("user") ? { layer: top.layer, file: top.file, value: effValue } : null;
      const r = await writeConfigValue({
        agentDir, file, key, value, question: String(params.question), answer: String(params.answer),
        source: params.source ? String(params.source) : null, meaning: node.description ?? null, effective, higher,
        packageDefault: key.split(".").reduce((n: any, k: string) => (n && typeof n === "object" && Object.hasOwn(n, k) ? n[k] : undefined), DEFAULTS as any),
        confirm: (title: string, message: string) => ctx.ui.confirm(title, message),
        check: async () => (await loadConfig(cwd, agentDir)).warnings,
      });
      const stays = r.higher ? ` In this project the ${r.higher.layer} file ${r.higher.file} sets ${key} to ${JSON.stringify(r.higher.value)}, and that value stays in effect here.` : "";
      if (r.status === "written") return text(`Written: ${key} = ${JSON.stringify(value)} in ${r.file}${r.backups?.length ? `; the ${r.backups.length > 1 ? "files as they were are" : "file as it was is"} in ${r.backups.join(", ")}` : ""}. Run /reload to use it.${stays}`);
      if (r.status === "unchanged") return text(`${key} is already ${JSON.stringify(value)} in ${r.file}; nothing was written.${stays}`);
      if (r.status === "stopped") return text(`The user said no in the dialog; ${key} was not written.`);
      return text(`Not written: ${r.why}.`);
    },
  } as any);
}
