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
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { loadConfig, userConfigPath } from "./config.js";
import { runInit } from "../lib/init.mjs";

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
        });
      } catch (e: any) {
        say(`molagent:init failed: ${e?.message ?? e}. Nothing more was written.`, "error");
      }
    },
  });
}
