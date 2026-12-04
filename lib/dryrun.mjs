// dryrun.mjs — /molagent:init's dry run (PLAN step 7): the settings init wrote, tried with the scheduler's test mode
// (sbatch --test-only), so no job is made. One try of the base settings (account, partition, qos, the default time,
// 1 core) and one per job header of the loaded skills that lib/dryrun_headers.py can render as the skill renders it
// (lib/dryrun_headers.json); the other skills that submit are named. A refusal names the key to change; nothing here
// changes the config. Plain Node (ESM, node: modules only).
//
// No job is ever made: each script tried holds only the #SBATCH lines and "exit 0", never a skill's commands; it runs
// with the scheduler's own sbatch as the probe found it (an absolute path), never runner.slurm.submitter (a wrapper may
// drop --test-only); and only an answer of --test-only's form ("Job N to start at") counts as accepted. An answer
// "Submitted batch job N" means a job was made: it is cancelled at once (scancel next to that sbatch) and the rest is
// not tried; any other answer that is not a refusal stops the rest too.

import { execFile } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, isAbsolute, join } from "node:path";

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

/** An answer of sbatch --test-only: the scheduler's estimate. */
export const TEST_ONLY_FORM = /\bJob \d+ to start at\b/;

/**
 * One sbatch --test-only: { ok, text, key?, made?, stop? }. ok: the answer has --test-only's form. made: the job id
 * of "Submitted batch job N" (a job was made: the caller cancels it). stop: the answer is neither an estimate nor a
 * refusal, so no more requests are tried.
 */
export async function testOnly({ sbatch, script, args = [], cwd, env }) {
  const r = await run(sbatch, ["--test-only", ...args, script], { cwd, env });
  if (r.missing) return { ok: false, text: `${sbatch} not found`, stop: true };
  const lines = r.text.split("\n").map(l => l.trim()).filter(Boolean);
  const made = /Submitted batch job (\d+)/.exec(r.text)?.[1] ?? null;
  if (made) return { ok: false, text: lines.find(l => /Submitted batch job/.test(l)), made, stop: true };
  const est = lines.find(l => TEST_ONLY_FORM.test(l));
  if (r.code === 0 && est) return { ok: true, text: est };
  const err = lines.filter(l => /error|invalid|denied|not permitted|unable/i.test(l)).pop() ?? lines.pop() ?? `exit ${r.code}`;
  if (r.code === 0) return { ok: false, text: `the answer is not of --test-only's form: ${err}`, stop: true };
  return { ok: false, text: err, key: keyOfRefusal(err) };
}

/** Cancel a job the dry run made, with the scancel next to that sbatch: { ok, text }. */
async function cancelMade(sbatch, id, { cwd, env }) {
  const scancel = join(dirname(sbatch), "scancel");
  const r = await run(scancel, [id], { cwd, env });
  return r.code === 0 && !r.missing ? { ok: true, text: `job ${id} cancelled (${scancel} ${id})` }
                                    : { ok: false, text: `job ${id} could not be cancelled (${scancel} ${id}: ${r.missing ? "not found" : r.text || `exit ${r.code}`}); cancel it by hand` };
}

/** A script that holds only the shebang, the #SBATCH lines of a job script (before its first command) and "exit 0". */
export function headerOnly(text) {
  const out = ["#!/bin/bash"];
  for (const ln of String(text).split("\n")) {
    const t = ln.trim();
    if (t.startsWith("#SBATCH")) { out.push(t); continue; }
    if (t === "" || t.startsWith("#")) continue;
    break;
  }
  out.push("exit 0", "");
  return out.join("\n");
}

/** The base script: the settings with 1 core; partition: the one the jobs go to (lib/partitions.mjs jobPartition). */
export function baseScript(cfg, partition = cfg?.runner?.slurm?.default_partition) {
  const sl = cfg?.runner?.slurm ?? {};
  const L = ["#!/bin/bash", "#SBATCH --job-name=molagent-dryrun"];
  if (sl.account) L.push(`#SBATCH --account=${sl.account}`);
  if (partition) L.push(`#SBATCH --partition=${partition}`);
  if (sl.qos) L.push(`#SBATCH --qos=${sl.qos}`);
  L.push("#SBATCH --nodes=1", "#SBATCH --ntasks=1");
  const t = slurmTime(sl.request_walltime_h);
  if (t) L.push(`#SBATCH --time=${t}`);
  L.push("#SBATCH --output=/dev/null", "exit 0", "");
  return { text: L.join("\n"), what: [sl.account && `account ${sl.account}`, partition && `partition ${partition}`,
                                       sl.qos && `qos ${sl.qos}`, t && `time ${t}`, "1 core"].filter(Boolean).join(", ") };
}

/** Try one script; a job made is cancelled at once. */
async function tryOne(o, what) {
  const t = await testOnly(o);
  const line = { what, ...t };
  if (t.made) line.cancel = await cancelMade(o.sbatch, t.made, o);
  return line;
}

/**
 * The dry run: { lines: [{ what, ok, text, key?, made?, cancel? }], named: [{ skill, why }], dir, sbatch, submitter,
 * stopped }. sbatch: the scheduler's own, an absolute path (probe.scheduler.commands.sbatch). cfg: the effective config
 * as written, also saved as <dir>/config.json for the renderer; loaded: the loaded skills ([{ name, pack, field }]);
 * baseOnly: only the base settings (init's try before the check job). The folder holds only the last dry run.
 */
export async function dryRun({ pkgRoot, agentDir, cfg, loaded, sbatch, partition, env = process.env, python = "python3", baseOnly = false }) {
  const dir = dryRunDir(agentDir);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  const submitter = cfg?.runner?.slurm?.submitter && cfg.runner.slurm.submitter !== "sbatch" ? cfg.runner.slurm.submitter : null;
  const lines = [], named = [];
  let stopped = null;
  const done = () => {
    writeFileSync(join(dir, "dryrun.json"), JSON.stringify({ sbatch: sbatch ?? null, submitter, lines, named, stopped }, null, 1) + "\n");
    return { lines, named, dir, sbatch: sbatch ?? null, submitter, stopped };
  };
  if (!sbatch || !isAbsolute(sbatch)) {
    stopped = "the probe found no sbatch of the scheduler (an absolute path), so nothing was tried";
    return done();
  }
  const configFile = join(dir, "config.json");
  writeFileSync(configFile, JSON.stringify({ ...cfg, _pkgRoot: pkgRoot }, null, 2) + "\n");
  const base = baseScript(cfg, partition ?? cfg?.runner?.slurm?.default_partition);
  writeFileSync(join(dir, "base.sh"), base.text);
  const b = await tryOne({ sbatch, script: join(dir, "base.sh"), cwd: dir, env }, `the settings (${base.what})`);
  lines.push(b);
  if (b.stop) stopped = stopText(b);
  if (baseOnly) return done();
  const table = JSON.parse(readFileSync(join(pkgRoot, "lib", "dryrun_headers.json"), "utf8")).skills;
  const want = [];
  for (const s of loaded) {
    const e = table[s.name];
    if (!e || e.none) continue;
    if (e.render) want.push({ skill: s.name, pack: `${s.field}/${s.pack}`, render: e.render, what: e.what });
    else named.push({ skill: s.name, why: e.not });
  }
  if (stopped) {
    for (const w of want) named.push({ skill: w.skill, why: "not tried: the dry run stopped before it" });
    return done();
  }
  if (want.length) {
    const rdir = join(dir, "rendered");
    const r = await run(python, ["-B", join(pkgRoot, "lib", "dryrun_headers.py"), rdir, ...want.map(w => w.render)],
                        { cwd: dir, env: { ...env, MOLAGENT_EFFECTIVE_CONFIG: configFile, MOLAGENT_PKG_ROOT: pkgRoot }, timeoutMs: 60000 });
    const recs = r.text.split("\n").filter(l => l.startsWith("{")).map(l => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
    for (const w of want) {
      const rec = recs.find(x => x.render === w.render);
      if (!rec || rec.error || !rec.script) {
        named.push({ skill: w.skill, why: `its header could not be rendered: ${rec?.error ?? (r.text.split("\n").pop() || "no answer")}` });
        continue;
      }
      if (stopped) { named.push({ skill: w.skill, why: "not tried: the dry run stopped before it" }); continue; }
      // the script tried: the header's #SBATCH lines and "exit 0", never the skill's commands
      const script = join(dir, `${w.render}.sh`);
      writeFileSync(script, headerOnly(readFileSync(rec.script, "utf8")));
      const t = await tryOne({ sbatch, script, args: rec.args, cwd: dir, env }, `${w.skill}'s job (${w.pack}: ${w.what})`);
      lines.push(t);
      if (t.stop) stopped = stopText(t);
    }
    rmSync(rdir, { recursive: true, force: true });
  }
  return done();
}

function stopText(l) {
  return l.made ? `${l.what} made job ${l.made} instead of a test (${l.text}): ${l.cancel?.text ?? "not cancelled"}; the other requests were not tried`
                : `${l.what}: ${l.text}; the other requests were not tried`;
}

/** The dry run in plain words. */
export function describeDryRun(d) {
  const L = [`molagent:init, the dry run (${d.sbatch ?? "sbatch"} --test-only: the scheduler checks each request and makes no job; each script holds only its #SBATCH lines; the scripts are in ${d.dir}).`];
  if (d.submitter) L.push(`runner.slurm.submitter (${d.submitter}) was not tried: the dry run uses the scheduler's own sbatch.`);
  for (const l of d.lines) {
    if (l.ok) { L.push(`- ${l.what}: accepted (${l.text}).`); continue; }
    if (l.made) { L.push(`- ${l.what}: NOT a test: the scheduler made job ${l.made} (${l.text}); ${l.cancel?.text ?? "it was not cancelled"}.`); continue; }
    if (l.stop) { L.push(`- ${l.what}: failed (${l.text}).`); continue; }
    L.push(`- ${l.what}: refused (${l.text}).${l.key ? ` Change ${l.key}: run /molagent:init again and pick another, or ask molagent to change it.` : " The message names no key of molagent.json."}`);
  }
  for (const n of d.named) L.push(`- ${n.skill}: not tried: ${n.why}.`);
  if (d.stopped) L.push(`The dry run stopped: ${d.stopped}.`);
  return L.join("\n");
}
