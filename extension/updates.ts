/**
 * molagent — updates.ts
 *
 * The first session after a package update (lib/updates.mjs does the work), and /molagent:update.
 *
 *   session start      before the config is loaded: when state.json names another package commit, the sweep of the
 *                      problem log, the renamed config keys, what is new in CHANGELOG.md and the links into the
 *                      package that no longer exist, as one chat message that also names the questions waiting
 *                      (in RPC mode also as a notification: pi sends no session events before session_start ends).
 *   /molagent:update   asks them: each own version whose shipped skill changed (keep, take, merge), each own version
 *                      that equals the shipped one (drop), each such link (remove), the problem log's one move.
 *
 * The questions are asked by the command, not at the session start: in RPC mode (the app) pi emits session_start
 * before it reads its input, so a dialog there would wait for an answer that cannot arrive.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { atSessionStart, runUpdate } from "../lib/updates.mjs";

export function registerUpdates(pi: ExtensionAPI, pkgRoot: string, agentDir: string): void {
  // Registered before the extension's own session_start handler, so the moved keys are in place when it loads them.
  pi.on("session_start", async (_event, ctx: any) => {
    try {
      const r = atSessionStart({ pkgRoot, agentDir, env: process.env });
      if (!r.text) return;
      // Kept in the session, so the terminal shows it in the chat and an RPC client finds it with get_messages.
      pi.sendMessage({ customType: "molagent-update", content: r.text, display: true });
      // RPC mode starts writing session events to stdout only after session_start, so the message above is not
      // sent live there; a notification is (extension_ui_request, method notify).
      if (ctx?.mode === "rpc") { try { ctx.ui.notify(r.text, "info"); } catch { /* no UI */ } }
    } catch (e: any) {
      try { ctx.ui.notify(`molagent: the update check failed (${e?.message ?? e}).`, "warning"); } catch { /* no UI */ }
    }
  });

  pi.registerCommand("molagent:update", {
    description: "After a package update: your own versions of changed skills (keep, take, merge), old links, the problem log's move",
    handler: async (_args, ctx: any) => {
      const say = (text: string, level: "info" | "warning" | "error" = "info") => {
        pi.sendMessage({ customType: "molagent-update", content: text, display: true });
        if (level !== "info") { try { ctx.ui.notify(text.split("\n")[0], level); } catch { /* no UI */ } }
      };
      if (!ctx.hasUI) {
        const text = "molagent:update asks questions, so it needs a dialog. Run /molagent:update in pi's terminal " +
                     "or in the MolAgent app. Nothing was changed.\n";
        (ctx.mode === "json" ? process.stderr : process.stdout).write(text);
        return;
      }
      try {
        const r = await runUpdate({
          pkgRoot, agentDir, say, env: process.env,
          ui: {
            select: (title: string, options: string[]) => ctx.ui.select(title, options),
            confirm: (title: string, message: string) => ctx.ui.confirm(title, message),
          },
        });
        if (r.changedSkills) {
          if (typeof ctx.reload === "function") {
            say("The session reloads now, so pi uses the skills as they are now.");
            try { await ctx.reload(); } catch (e: any) { say(`molagent: the reload failed (${e?.message ?? e}); run /reload.`, "warning"); }
          } else {
            say("Run /reload, so pi uses the skills as they are now.");
          }
        }
      } catch (e: any) {
        say(`molagent:update failed: ${e?.message ?? e}.`, "error");
      }
    },
  });
}
