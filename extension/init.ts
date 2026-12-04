/**
 * molagent — init.ts
 *
 * /molagent:init (lib/init.mjs does the work): measure this machine, read the user's job scripts, find the programs
 * the loaded skills need, ask only what was not found or is a choice, show the changes, and write them after a yes
 * with a dated backup.
 *
 *   /molagent:init             the user's file (userConfigPath); --global is another name for it
 *   /molagent:init --project   this folder's .pi/molagent.json: only the answers that differ from the user's file,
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
import { ConfigSchema, loadConfig, userConfigPath } from "./config.js";
import { parseValue, runInit, writeConfigValue } from "../lib/init.mjs";

/** The schema node of a dotted key of molagent.json, or null when the schema has no such key. */
export function schemaNode(key: string): any {
  let n: any = ConfigSchema;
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
  pi.registerCommand("molagent:init", {
    description: "Measure this machine, read your job scripts, find the programs; write molagent.json after a yes (--project: this folder's .pi/molagent.json)",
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

  // A value of molagent.json the model asked the user about (init's open items): shown in a confirm, then written
  // through init's writer. Only the user's file; only a key the config's schema knows.
  pi.registerTool({
    name: "molagent_config_write",
    label: "molagent: write a config value",
    description: "Write one value of the user's molagent.json that the user has just confirmed in ask_user_question " +
      "(an open item of /molagent:init). molagent shows the change in a confirm dialog and writes it only after the " +
      "user's yes there, with a dated backup and the question and answer as its source. Never edit molagent.json " +
      "yourself; use this. Rules go through the skill rules-standard instead.",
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
      const node = schemaNode(String(params.key));
      if (!node) return text(`${params.key} is not a key of molagent.json (extension/config.ts); nothing was written.`);
      const value = parseValue(params.value);
      const file = userConfigPath(agentDir);
      const r = await writeConfigValue({
        agentDir, file, key: String(params.key), value, question: String(params.question), answer: String(params.answer),
        source: params.source ? String(params.source) : null,
        confirm: (title: string, message: string) => ctx.ui.confirm(title, message),
        check: async () => (await loadConfig(ctx.cwd ?? process.cwd(), agentDir)).warnings.filter((w: string) => w.includes(file)),
      });
      if (r.status === "written") return text(`Written: ${params.key} = ${JSON.stringify(value)} in ${file}${r.backup ? `; the file as it was is in ${r.backup}` : ""}. Run /reload to use it.`);
      if (r.status === "unchanged") return text(`${params.key} is already ${JSON.stringify(value)}; nothing was written.`);
      if (r.status === "stopped") return text(`The user said no in the dialog; ${params.key} was not written.`);
      return text(`Not written: ${r.why}.`);
    },
  } as any);
}
