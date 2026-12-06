/**
 * molagent — reload.ts
 *
 * /reload outside pi's terminal (RPC mode, as the MolAgent app and pi-studio run it; also print and json): reloads
 * extensions, skills, prompts, themes and the AGENTS.md files and keeps the conversation (ctx.reload). pi has its own
 * /reload only in the terminal (mode tui); there this command is not registered, so pi's own one runs.
 *
 *   session_start   registers /reload when the mode is not tui and no other extension has a command of that name
 *                   (two of one name become reload:1 and reload:2, and /reload would match neither); again after each
 *                   reload, in the new runtime
 *   /reload         during a run or a compaction: says to wait, as pi's terminal does, and reloads nothing
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export function registerReload(pi: ExtensionAPI): void {
  pi.on("session_start", async (_event, ctx: any) => {
    if (ctx?.mode === "tui") return;
    const taken = (pi.getCommands?.() ?? []).some((c: any) => c.name === "reload" || String(c.name).startsWith("reload:"));
    if (taken) return;
    pi.registerCommand("reload", {
      description: "Reload extensions, skills, prompts, themes and AGENTS.md files; the conversation stays",
      handler: async (_args, cctx) => {
        if (!cctx.isIdle()) {
          cctx.ui.notify("Wait for the current response to finish before reloading.", "warning");
          return;
        }
        await cctx.reload();
      },
    });
  });
}
