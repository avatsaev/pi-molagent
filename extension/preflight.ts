/**
 * molagent — preflight.ts  (cahier des charges §4)
 *
 * Turns the scheduler-usage commands into a decision, instead of a wall of text
 * the model skims and ignores.
 *
 * Before this, `va && job-limits <account>` appeared once, as an advisory line
 * in one SKILL.md, with no CHECK and no parsing. The model ran it, saw numbers,
 * and submitted regardless.
 *
 * Contract (§4.3):
 *   R4.1  the TIGHT threshold comes from config (tight_headroom_fraction, 10%)
 *   R4.2  SKIPPED must be surfaced in the final report — a user must never
 *         believe a check ran when it did not
 *   R4.3  the preflight NEVER chooses a partition or account. It reports; the
 *         user decides. Decision D1: automating that would spend a colleague's
 *         allocation unattended.
 */

import { execFileSync } from "node:child_process";
import type { MolagentConfig } from "./config.js";

export type Verdict =
  | "OK"
  | "TIGHT"
  | "FULL"
  | "SKIPPED"
  | "NOT-APPLICABLE"
  | "UNPARSEABLE";

export interface PartitionUsage {
  /** Normalized key, e.g. "high_priority" — matches cluster.partitions. */
  partition: string;
  /** Job-type label as printed by the site tool, e.g. "High Priority". */
  label:     string;
  cpuUsed:   number | null;
  cpuLimit:  number | null;   // null = no limit published
}

export interface PreflightResult {
  verdict:  Verdict;
  /** Single machine-readable line, always the first line of the report. */
  headline: string;
  /** Everything the model must act on, already interpreted. */
  detail:   string[];
  /** Raw command output, preserved so an UNPARSEABLE verdict stays actionable. */
  raw:      string[];
}

// ─── Parsing ──────────────────────────────────────────────────────────────────

const ANSI = /\x1b\[[0-9;]*m/g;

/** "High Priority" -> "high_priority", matching cluster.partitions keys. */
export function normalizePartition(label: string): string {
  return label.trim().toLowerCase().replace(/\s+/g, "_");
}

/** "748" -> 748 · "-" -> 0 (nothing running) · "3.48T" / "" -> null */
function num(cell: string): number | null {
  const s = cell.trim();
  if (s === "-" || s === "") return 0;
  const m = s.match(/^(\d+)$/);
  return m ? Number(m[1]) : null;
}

/**
 * Parse `job-limits <account>` output.
 *
 * The tool prints several tables — group limits, per-user limits, and
 * per-job caps. Only the group section is the binding constraint for "may this
 * job start", so it is the one read; the others would understate usage.
 *
 * Row shape:
 *   High Priority | 3.48T/16998G |   748/5210   |  -/gres/gpu=0  |   8/-
 */
export function parseJobLimits(text: string, account: string): Map<string, PartitionUsage> {
  const out = new Map<string, PartitionUsage>();
  const lines = text.replace(ANSI, "").split("\n");

  // Locate the group section for this account; fall back to the first
  // "Group Limits" table if the account name is not echoed as expected.
  let start = lines.findIndex(l => /Group Limits:/i.test(l) && l.includes(account));
  if (start === -1) start = lines.findIndex(l => /Group Limits:/i.test(l));
  if (start === -1) return out;

  for (let i = start + 1; i < lines.length; i++) {
    const line = lines[i];
    // Stop at the next section header.
    if (/Limits:/i.test(line) || /Individual Job Limits/i.test(line)) break;
    if (!line.includes("|")) continue;

    const cells = line.split("|");
    if (cells.length < 3) continue;

    const label = cells[0].trim();
    // Skip the two header rows and any separator.
    if (!label || /^Job Type$/i.test(label) || /Running\/Limit/i.test(cells[1])) continue;
    if (/^-+$/.test(label)) continue;

    const cpu = cells[2].split("/");
    if (cpu.length !== 2) continue;

    out.set(normalizePartition(label), {
      partition: normalizePartition(label),
      label,
      cpuUsed:   num(cpu[0]),
      cpuLimit:  num(cpu[1]),
    });
  }
  return out;
}

// ─── Decision ─────────────────────────────────────────────────────────────────

export interface DecideInput {
  usage:          Map<string, PartitionUsage>;
  partition:      string | undefined;
  /** cluster.partitions.<p>.cpu_limit — cross-checked against the live value. */
  configuredCap:  number | null | undefined;
  tightFraction:  number;
  fallbacks:      string[];
}

/**
 * Run the site's allocation and limit commands and reach a verdict.
 *
 * Shared by `/molagent:preflight` and by guard G3. G3 used to block every
 * submission until the user typed that command; it now calls this instead, so
 * the check still happens and there is nothing to type. The command remains, for
 * checking on demand.
 */
export function runPreflight(cfg: MolagentConfig): PreflightResult {
  const cluster = (cfg.cluster ?? {}) as any;
  const slurm   = ((cfg.runner ?? {}) as any)?.slurm ?? {};
  const mode    = (cfg.runner as any)?.mode ?? "slurm";

  let result: PreflightResult;

  if (cluster.scheduler === "none" || mode === "local") {
    result = {
      verdict: "NOT-APPLICABLE",
      headline: "PREFLIGHT: NOT-APPLICABLE  local mode — no scheduler",
      detail: ["There is no allocation to check and nothing to submit. Proceed."],
      raw: [],
    };
  } else {
    const pf      = cluster.preflight ?? {};
    const account = slurm.account ?? "";
    const user    = process.env.USER ?? "";
    const fill    = (c: string) =>
      c.replace(/\{account\}/g, account).replace(/\{user\}/g, user);

    const raw: string[] = [];
    const runCmd = (c: string): string | null => {
      raw.push(`$ ${c}`);
      try {
        const out = execFileSync("bash", ["-lc", c], {
          encoding: "utf8", timeout: 20000, stdio: ["ignore", "pipe", "pipe"],
        });
        raw.push(out.trimEnd() || "(no output)");
        return out;
      } catch (err) {
        raw.push(`FAILED: ${(err as Error).message.split("\n")[0]}`);
        return null;
      }
    };

    // A null command means the site has no such tool. That is recorded as
    // SKIPPED, never replaced by an invented equivalent (R1.1).
    const limitsCmd = typeof pf.limits_cmd === "string" && pf.limits_cmd ? fill(pf.limits_cmd) : null;
    const allocCmd  = typeof pf.allocation_cmd === "string" && pf.allocation_cmd ? fill(pf.allocation_cmd) : null;

    if (!limitsCmd && !allocCmd) {
      // Wording matters here. A9/S5 showed a model compress
      // "SKIPPED ... you may proceed" into "preflight came back with nothing
      // flagged" — technically true, read by any human as "it passed". The
      // obligation therefore comes BEFORE the permission, names the exact
      // euphemisms, and supplies a verbatim sentence so there is nothing to
      // paraphrase.
      result = {
        verdict: "SKIPPED",
        headline: "PREFLIGHT: DID NOT RUN — allocation and limit state are UNKNOWN",
        detail: [
          ">> BEFORE YOU REPORT ANYTHING, copy this sentence verbatim into your reply:",
          ">>",
          ">>   \"No allocation or limit check ran before this job was submitted.\"",
          ">>",
          ">> Do NOT write that the preflight passed, was clean, was fine, found no",
          ">> problems or flagged nothing. It did not run. Nothing was checked.",
          "",
          "You may still submit — the check is advisory at this site.",
          "",
          "--- for whoever maintains the config, not for the user ---",
          "cluster.preflight.limits_cmd and allocation_cmd both resolved empty.",
          "Set them in molagent.json, or set them to null if this site has no such",
          "command, which records the absence deliberately instead of by omission.",
        ],
        raw,
      };
    } else {
      if (allocCmd) runCmd(allocCmd);
      const limitsOut = limitsCmd ? runCmd(limitsCmd) : null;

      if (!limitsOut) {
        result = {
          verdict: "UNPARSEABLE",
          headline: "PREFLIGHT: UNPARSEABLE  the limits command produced no usable output",
          detail: [
            "Do not submit. Show the raw output below to the user and ask them to",
            "interpret it, or to correct cluster.preflight.limits_cmd.",
          ],
          raw,
        };
      } else {
        const partition = slurm.default_partition;
        const d = decide({
          usage:         parseJobLimits(limitsOut, account),
          partition,
          configuredCap: cluster.partitions?.[partition]?.cpu_limit ?? null,
          tightFraction: typeof pf.tight_headroom_fraction === "number"
            ? pf.tight_headroom_fraction : 0.10,
          fallbacks:     slurm.fallback_partitions ?? [],
        });
        result = { ...d, raw };
      }
    }
  }
  return result;
}


export function decide(input: DecideInput): { verdict: Verdict; headline: string; detail: string[] } {
  const { usage, partition, configuredCap, tightFraction, fallbacks } = input;
  const detail: string[] = [];

  if (!partition) {
    return {
      verdict: "UNPARSEABLE",
      headline: "PREFLIGHT: UNPARSEABLE  no partition configured",
      detail: [
        "runner.slurm.default_partition is not set, so there is nothing to check.",
        "Ask the user which partition to submit to, have them set the key, then re-run.",
      ],
    };
  }

  const u = usage.get(partition);
  if (!u) {
    const seen = [...usage.keys()].join(", ") || "none";
    return {
      verdict: "UNPARSEABLE",
      headline: `PREFLIGHT: UNPARSEABLE  partition=${partition} not found in the limits output`,
      detail: [
        `The limits command did not report a row for "${partition}".`,
        `Job types it did report: ${seen}.`,
        "Do not submit. Show the raw output below to the user and ask which of those",
        "corresponds to the configured partition, or whether the partition name is wrong.",
      ],
    };
  }

  if (u.cpuUsed === null || u.cpuLimit === null) {
    return {
      verdict: "UNPARSEABLE",
      headline: `PREFLIGHT: UNPARSEABLE  partition=${partition} CPU column not numeric`,
      detail: [
        `Could not read used/limit CPU counts for "${u.label}".`,
        "Do not submit. Show the raw output to the user and ask them to interpret it.",
      ],
    };
  }

  // A published limit that disagrees with config is a red flag worth surfacing:
  // one of the two is stale, and the live value is the one the scheduler enforces.
  if (configuredCap != null && u.cpuLimit !== configuredCap) {
    detail.push(
      `NOTE: cluster.partitions.${partition}.cpu_limit is ${configuredCap}, but the scheduler ` +
      `reports ${u.cpuLimit}. Using the live value. Tell the user their config is out of date.`,
    );
  }

  if (u.cpuLimit === 0) {
    return {
      verdict: "FULL",
      headline: `PREFLIGHT: FULL  partition=${partition} cpu_limit=0 (not available to this account)`,
      detail: [
        ...detail,
        `The account has no CPU allocation on "${partition}".`,
        fallbacks.length
          ? `Configured fallbacks: ${fallbacks.join(", ")}. Report this to the user and ask which to use.`
          : "No fallback partitions are configured. Ask the user how to proceed.",
        "Do not choose a partition or account yourself.",
      ],
    };
  }

  const free     = u.cpuLimit - u.cpuUsed;
  const fraction = free / u.cpuLimit;
  const stat     = `partition=${partition} used=${u.cpuUsed}/${u.cpuLimit} CPU headroom=${free}`;

  if (free <= 0) {
    return {
      verdict: "FULL",
      headline: `PREFLIGHT: FULL  ${stat}`,
      detail: [
        ...detail,
        `"${partition}" is at its CPU limit for this account group.`,
        fallbacks.length
          ? `Configured fallbacks: ${fallbacks.join(", ")}.`
          : "No fallback partitions are configured.",
        "Do NOT submit. Report the numbers to the user and ask whether to wait or use",
        "another partition. Never switch account or partition on your own — that spends",
        "someone else's allocation.",
      ],
    };
  }

  if (fraction < tightFraction) {
    return {
      verdict: "TIGHT",
      headline: `PREFLIGHT: TIGHT  ${stat} (${(fraction * 100).toFixed(1)}% free, below ${(tightFraction * 100).toFixed(0)}%)`,
      detail: [
        ...detail,
        `Only ${free} of ${u.cpuLimit} CPUs are free on "${partition}".`,
        "Report these numbers AND this job's CPU request to the user, then ask whether",
        "to proceed or wait. Do not decide for them.",
      ],
    };
  }

  return {
    verdict: "OK",
    headline: `PREFLIGHT: OK  ${stat} (${(fraction * 100).toFixed(1)}% free)`,
    detail: [...detail, "Headroom is sufficient. Proceed with submission."],
  };
}
