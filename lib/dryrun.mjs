// dryrun.mjs — /molagent:init's dry run (PLAN step 7): the settings init wrote, tried with the scheduler's test mode
// (sbatch --test-only through runner.slurm.submitter), so no job is made. One try of the base settings (account,
// partition, qos, the default time, 1 core) and one per job header of the loaded skills that lib/dryrun_headers.py can
// render as the skill renders it (lib/dryrun_headers.json); the other skills that submit are named. A refusal names
// the key to change; nothing here changes the config. Plain Node (ESM, node: modules only).

import { execFile } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

export function dryRunDir(agentDir) { return join(agentDir, "molagent", "dryrun"); }

/** A time in hours as SLURM's HH:MM:SS, to the minute (lib/molagent_config.py slurm_time, pad=True). */
export function slurmTime(h) {
  const n = Number(h);
  if (!Number.isFinite(n) || n <= 0) return null;
  if (Number.isInteger(n)) return `${String(n).padStart(2, "0")}:00:00`;
  const mins = Math.max(1, Math.round(n * 60));
  return `${String(Math.floor(mins / 60)).padStart(2, "0")}:${String(mins % 60).padStart(2, "0")}:00`;
}

/** The config key a refusal names, from the scheduler's message; null when the message names none of them. */
export function keyOfRefusal(msg) {
  const m = String(msg ?? "");
  if (/qos/i.test(m)) return "runner.slurm.qos";
  if (/account/i.test(m) && /partition/i.test(m)) return "runner.slurm.account (or runner.slurm.default_partition)";
  if (/account|association/i.test(m)) return "runner.slurm.account";
  if (/partition/i.test(m)) return "runner.slurm.default_partition";
  if (/time limit|time_limit|walltime/i.test(m)) return "runner.slurm.request_walltime_h";
  return null;
}

function run(cmd, args, { cwd, env, timeoutMs = 60000 }) {
  return new Promise(res => {
    execFile(cmd, args, { cwd, env, timeout: timeoutMs, encoding: "utf8", maxBuffer: 4 * 1024 * 1024 }, (err, out, errText) => {
      res({ code: err ? (typeof err.code === "number" ? err.code : 1) : 0, text: `${out ?? ""}${errText ?? ""}`.trim(),
            missing: err?.code === "ENOENT" });
    });
  });
}

/** One sbatch --test-only: { ok, text, key }. ok: the scheduler accepted the request (it gives its estimate). */
export async function testOnly({ submitter, script, args = [], cwd, env }) {
  const r = await run(submitter, ["--test-only", ...args, script], { cwd, env });
  if (r.missing) return { ok: false, text: `${submitter} not found`, key: "runner.slurm.submitter" };
  const lines = r.text.split("\n").map(l => l.trim()).filter(Boolean);
  const est = lines.find(l => /to start at|would start|Job \d+ to start/i.test(l));
  if (r.code === 0 && est) return { ok: true, text: est };
  const err = lines.filter(l => /error|invalid|denied|not permitted|unable/i.test(l)).pop() ?? lines.pop() ?? `exit ${r.code}`;
  if (r.code === 0) return { ok: true, text: err };
  return { ok: false, text: err, key: keyOfRefusal(err) };
}

/** The base script: the settings with 1 core. */
export function baseScript(cfg) {
  const sl = cfg?.runner?.slurm ?? {};
  const L = ["#!/bin/bash", "#SBATCH --job-name=molagent-dryrun"];
  if (sl.account) L.push(`#SBATCH --account=${sl.account}`);
  if (sl.default_partition) L.push(`#SBATCH --partition=${sl.default_partition}`);
  if (sl.qos) L.push(`#SBATCH --qos=${sl.qos}`);
  L.push("#SBATCH --nodes=1", "#SBATCH --ntasks=1");
  const t = slurmTime(sl.request_walltime_h);
  if (t) L.push(`#SBATCH --time=${t}`);
  L.push("#SBATCH --output=/dev/null", "# molagent:init's dry run: tried with sbatch --test-only, never submitted.", "true", "");
  return { text: L.join("\n"), what: [sl.account && `account ${sl.account}`, sl.default_partition && `partition ${sl.default_partition}`,
                                       sl.qos && `qos ${sl.qos}`, t && `time ${t}`, "1 core"].filter(Boolean).join(", ") };
}

/**
 * The dry run: { lines: [{ what, ok, text, key? }], named: [{ skill, why }], dir }. cfg: the effective config as
 * written, also saved as <dir>/config.json for the renderer; loaded: the loaded skills ([{ name, pack, field }]).
 * The folder holds only the last dry run.
 */
export async function dryRun({ pkgRoot, agentDir, cfg, loaded, env = process.env, python = "python3" }) {
  const dir = dryRunDir(agentDir);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  const configFile = join(dir, "config.json");
  writeFileSync(configFile, JSON.stringify({ ...cfg, _pkgRoot: pkgRoot }, null, 2) + "\n");
  const submitter = cfg?.runner?.slurm?.submitter || "sbatch";
  const lines = [], named = [];
  const base = baseScript(cfg);
  writeFileSync(join(dir, "base.sh"), base.text);
  const b = await testOnly({ submitter, script: join(dir, "base.sh"), cwd: dir, env });
  lines.push({ what: `the settings (${base.what})`, ...b });
  const table = JSON.parse(readFileSync(join(pkgRoot, "lib", "dryrun_headers.json"), "utf8")).skills;
  const want = [];
  for (const s of loaded) {
    const e = table[s.name];
    if (!e || e.none) continue;
    if (e.render) want.push({ skill: s.name, pack: `${s.field}/${s.pack}`, render: e.render, what: e.what });
    else named.push({ skill: s.name, why: e.not });
  }
  if (want.length) {
    const r = await run(python, ["-B", join(pkgRoot, "lib", "dryrun_headers.py"), dir, ...want.map(w => w.render)],
                        { cwd: dir, env: { ...env, MOLAGENT_EFFECTIVE_CONFIG: configFile, MOLAGENT_PKG_ROOT: pkgRoot }, timeoutMs: 60000 });
    const recs = r.text.split("\n").filter(l => l.startsWith("{")).map(l => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
    for (const w of want) {
      const rec = recs.find(x => x.render === w.render);
      if (!rec || rec.error || !rec.script) {
        named.push({ skill: w.skill, why: `its header could not be rendered: ${rec?.error ?? (r.text.split("\n").pop() || "no answer")}` });
        continue;
      }
      const t = await testOnly({ submitter, script: rec.script, args: rec.args, cwd: dir, env });
      lines.push({ what: `${w.skill}'s job (${w.pack}: ${w.what})`, ...t });
    }
  }
  writeFileSync(join(dir, "dryrun.json"), JSON.stringify({ submitter, lines, named }, null, 1) + "\n");
  return { lines, named, dir, submitter };
}

/** The dry run in plain words. */
export function describeDryRun(d) {
  const L = [`molagent:init, the dry run (${d.submitter} --test-only: the scheduler checks each request and makes no job; the scripts are in ${d.dir}).`];
  for (const l of d.lines) {
    L.push(l.ok ? `- ${l.what}: accepted (${l.text}).`
                : `- ${l.what}: refused (${l.text}).${l.key ? ` Change ${l.key}: run /molagent:init again and pick another, or ask molagent to change it.` : " The message names no key of molagent.json."}`);
  }
  for (const n of d.named) L.push(`- ${n.skill}: not tried: ${n.why}.`);
  return L.join("\n");
}
