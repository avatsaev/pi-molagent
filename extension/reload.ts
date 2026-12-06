/**
 * molagent — reload.ts
 *
 * /reload in the app (pi's RPC mode, as the MolAgent app and pi-studio run it): reloads extensions, skills, prompts,
 * themes and the AGENTS.md files and keeps the conversation (ctx.reload). pi has its own /reload only in the
 * terminal (mode tui); there this command is not registered, so pi's own one runs and no name is taken twice.
 *
 *   session_start   registers /reload when the mode is not tui; again after each reload, in the new runtime
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export function registerReload(pi: ExtensionAPI): void {
  pi.on("session_start", async (_event, ctx: any) => {
    if (ctx?.mode === "tui") return;
    pi.registerCommand("reload", {
      description: "Reload extensions, skills, prompts, themes and AGENTS.md files; the conversation stays",
      handler: async (_args, cctx) => {
        await cctx.waitForIdle();
        await cctx.reload();
      },
    });
  });
}
