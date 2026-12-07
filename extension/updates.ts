/**
 * molagent — updates.ts
 *
 * The first session after a package update (lib/updates.mjs does the work): before the config is loaded, when
 * state.json names another package commit, the sweep of the problem log, the renamed config keys, what is new in
 * CHANGELOG.md, own versions handled (lib/updates.mjs settle) and the user's versions of skills whose package version
 * changed, as one chat message (in RPC mode also as a notification: pi sends no session events before session_start
 * ends). Nothing here asks.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { atSessionStart } from "../lib/updates.mjs";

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
}
