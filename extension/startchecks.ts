/**
 * molagent — startchecks.ts
 *
 * The session start's part of /molagent:init's check of the programs (lib/checkjob.mjs) and its open items
 * (lib/openitems.mjs), called from one line of extension/index.ts, after the probe and before status.json is written:
 *
 * 1. The last check (<agent folder>/molagent/checks/<stamp>/result.json) is folded into this session's program states
 *    when it was made on this cluster (lib/checkjob.mjs sameCluster), for the config as it is now: a place that passed its check where the jobs run is found, with its version, where
 *    and the date; one that failed is broken, with the reason. status.json, the doctor and the chat's NOT ready lines then use it.
 * 2. A check job that ended after init (its result not yet said): the changes are said once, as a notice.
 * 3. After the reload that ends an init, its open items are handed to the model in one message (triggerTurn).
 *
 * It never stops the session.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { listTools } from "../lib/tools.mjs";
import { skillStates } from "../lib/status.mjs";
import { scanSkills } from "../lib/skills_view.mjs";
import { applyChecks, changeText, lastCheck, markAnnounced, sameCluster, thisMachine } from "../lib/checkjob.mjs";
import { takePending } from "../lib/openitems.mjs";

export async function startChecks(pi: ExtensionAPI, event: any, ctx: any,
                                  o: { pkgRoot: string; agentDir: string; cfg: any; probe: any; here?: { cluster: string | null; host: string | null } }): Promise<void> {
  try {
    const last = lastCheck(o.agentDir);
    // only a check of this cluster is folded in (the agent folder may be shared by several clusters); its date is
    // kept for the doctor and status.json (probe.lastCheck); nothing expires
    const sc = last?.result ? sameCluster(last.result, o.here ?? thisMachine()) : null;
    if (last?.result && o.probe) {
      o.probe.lastCheck = { date: last.result.ended ?? null, cluster: last.result.cluster ?? null, host: last.result.host ?? null,
                            where: last.result.where ?? null, job: last.result.job?.id ?? last.jobId ?? null, used: Boolean(sc?.same),
                            why: sc?.same ? null : sc?.why ?? null, dir: last.dir };
    }
    if (last?.result && sc && !sc.same) {
      if (!last.announced) {
        if (ctx?.hasUI) ctx.ui.notify(`molagent: the last check of the programs (${last.result.ended}) is not used here: ${sc.why}. /molagent:init on this cluster makes a new one.`, "info");
        markAnnounced(last.dir);
      }
    } else if (last?.result && Array.isArray(o.probe?.tools)) {
      const changes = applyChecks({ result: last.result, toolDefs: listTools(o.pkgRoot, o.agentDir), cfg: o.cfg ?? {}, states: o.probe.tools });
      if (changes.length) {
        // the skills' readiness from the new states (as env-check computes it)
        const scanned = scanSkills(o.pkgRoot, o.agentDir).skills;
        const states = skillStates(scanned, o.probe.tools);
        o.probe.skills = states.map((s: any, i: number) => ({
          skill: s.name, status: s.state === "ready" ? "ready" : "blocked", missing: s.waiting_for,
          resolved: s.requires.filter((id: string) => !s.waiting_for.includes(id) && !s.unknown.includes(id)),
          field: s.field, pack: s.pack, requires: s.requires, optional: s.optional ?? [],
          ...((scanned[i] as any).user_pack ? { user_pack: (scanned[i] as any).user_pack } : {}),
        }));
      }
      if (!last.announced) {
        const where = last.result.where === "job" ? `The check job ${last.result.job?.id ?? last.jobId ?? ""} on ${last.result.host}` : `The checks on ${last.result.host}`;
        const text = changes.length
          ? `molagent: ${where} ended ${last.result.ended}, after /molagent:init. It changed: ${changes.map(changeText).join("; ")}.`
          : `molagent: ${where} ended ${last.result.ended}, after /molagent:init; it changed no program's state.`;
        if (ctx?.hasUI) ctx.ui.notify(text, "info");
        markAnnounced(last.dir);
      }
    }
  } catch (e: any) {
    try { if (ctx?.hasUI) ctx.ui.notify(`molagent: the last check of the programs could not be read (${e?.message ?? e}).`, "warning"); } catch { /* no UI */ }
  }
  try {
    // the open items of the init this reload ends; at any other start a left-over file is dropped
    const text = takePending(o.agentDir);
    if (text && event?.reason === "reload") {
      setTimeout(() => pi.sendMessage({ customType: "molagent-init-open", content: text, display: true }, { triggerTurn: true }), 0);
    }
  } catch { /* the next init asks again */ }
}
