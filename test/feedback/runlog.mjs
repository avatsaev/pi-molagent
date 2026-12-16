// The run count of skills (lib/after_skill.mjs runOf, countRun; extension/afterskill.ts; skill_feedback.py run, history,
// export, check): A220 to A229. Run from test/acceptance.mjs with its check and assert. Every case works in a package of
// its own making (a git repository with commits A and B) and in agent folders of its own under a temporary folder;
// nothing outside them is written.
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { spawn, spawnSync } from "node:child_process";

export async function run({ check, assert, PKG, MIRROR, renderDoctorReport = null }) {
  const lib = n => import(pathToFileURL(join(PKG, "lib", n)).href);
  const AS = await lib("after_skill.mjs");
  const UP = await lib("updates.mjs");
  const SV = await lib("skills_view.mjs");
  const { registerAfterSkill } = await import(join(MIRROR, "afterskill.mts"));
  const CFGM = await import(join(MIRROR, "config.mts"));
  const T = mkdtempSync(join(tmpdir(), "molagent-runlog-"));
  const P = join(T, "pkg");
  const saved = {};
  for (const k of ["MOLAGENT_FEEDBACK_DIR", "MOLAGENT_CONFIG", "MOLAGENT_SKILLS", "PI_CODING_AGENT_DIR"]) { saved[k] = process.env[k]; delete process.env[k]; }
  const sh = (cmd, args, opts = {}) => { const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 120000, ...opts }); return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" }; };
  const git = (...a) => sh("git", ["-C", P, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", ...a]);
  const read = p => readFileSync(p, "utf8");
  const write = (p, t, mode) => { mkdirSync(join(p, ".."), { recursive: true }); writeFileSync(p, t); if (mode) chmodSync(p, mode); return p; };
  const ag = name => { const d = join(T, name, "agent"); mkdirSync(d, { recursive: true }); return d; };
  const FB = join(P, "packs", "core", "meta", "skill-feedback", "scripts", "skill_feedback.py");
  const envOf = agent => ({ ...process.env, PI_CODING_AGENT_DIR: agent, MOLAGENT_PKG_ROOT: P });
  const fb = (agent, ...args) => sh("python3", [FB, ...args], { cwd: agent, env: envOf(agent) });
  const fbAsync = (agent, ...args) => new Promise(res => {
    const c = spawn("python3", [FB, ...args], { cwd: agent, env: envOf(agent) });
    let out = "", err = ""; c.stdout.on("data", d => { out += d; }); c.stderr.on("data", d => { err += d; });
    c.on("close", code => res({ code, out, err }));
  });
  const log = agent => join(agent, "molagent", "feedback");
  const runsOf = (agent, skill = "alpha") => { const f = join(log(agent), skill, "runs.md"); return existsSync(f) ? read(f).split("\n").filter(l => l.startsWith("- ")) : []; };
  const LINE = /^- \d{4}-\d\d-\d\dT\d\d:\d\d[+-]\d{4} \| 1\.4\.0\+[0-9a-f]{7,} \| (shipped|own@[0-9a-f]{7}|own@unknown) \| (ok|failed) \| (exit \d+|job [A-Z_]+) \| [A-Za-z0-9_][A-Za-z0-9._+-]*$/;

  // ── the package at commit A: lib, skill-feedback, two skills alpha and beta ──
  cpSync(join(PKG, "lib"), join(P, "lib"), { recursive: true });
  cpSync(join(PKG, "catalog.json"), join(P, "catalog.json"));
  cpSync(SV.scanSkills(PKG).skills.find(s => s.name === "skill-feedback").dir, join(P, "packs", "core", "meta", "skill-feedback"), { recursive: true });
  for (const n of ["alpha", "beta"]) {
    write(join(P, "packs", "building-analysis", "structures", n, "SKILL.md"), `---\nname: ${n}\ndescription: A test skill. Use when testing.\n---\n\n# ${n}\n`);
    write(join(P, "packs", "building-analysis", "structures", n, "scripts", "run.sh"), "#!/bin/bash\necho STATE=DONE\n", 0o755);
    write(join(P, "packs", "building-analysis", "structures", n, "scripts", "submit.sh"), "#!/bin/bash\necho JOB=1\n", 0o755);
  }
  write(join(P, "package.json"), '{"name": "molagent", "version": "1.4.0", "type": "module"}\n');
  write(join(P, ".gitignore"), "node_modules\n__pycache__\n");
  git("init", "-q"); git("add", "-A"); git("commit", "-qm", "A");
  const A = git("rev-parse", "--short", "HEAD").out.trim();
  const NAMES = ["alpha", "beta", "skill-feedback"];
  const script = (s, f = "run.sh") => join(P, "packs", "building-analysis", "structures", s, "scripts", f);

  // ─── A220: which bash results give a line, and what it holds ───────────────
  check("A220", "a script call gives one run (ok at exit 0, failed otherwise, the script's file name only); a job's submission and a NEED question give none; the job watch's end message gives the job's end state", () => {
    const j = (cmd, output, isError = false) => AS.judge({ cmd, output, isError, names: NAMES, cwd: T, since: Date.now() }).map(AS.runOf);
    const cases = [
      [`python3 ${script("alpha", "run.py")} --in /home/someone/x.xyz -o out.xyz`, "STATE=DONE", false, "alpha run.py exit 0"],
      [`bash ${script("alpha")}`, "Traceback\n\nCommand exited with code 3", true, "alpha run.sh exit 3"],
      [`bash ${script("alpha")}`, "no STATE line", false, "alpha run.sh exit 0"],
      [`bash ${script("alpha")} > out.log`, "", false, "alpha run.sh exit 0"],
      [`bash ${script("alpha")}>out.log`, "", false, "alpha run.sh exit 0"],
      [`bash ${script("alpha", "submit.sh")}`, "JOB=4242\nSTATE=SUBMITTED", false, "null"],
      [`python3 ${script("alpha", "run.py")}`, "NEED: which box?\n\nCommand exited with code 10", true, "null"],
      [`python3 ${script("alpha", "run.py")}`, "NEED: which box?", false, "null"],
      [`python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py summary`, "STATE=SUMMARY", false, ""],
      [`cat ${join(P, "packs", "building-analysis", "structures", "alpha", "SKILL.md")}`, "---", false, ""],
      [`bash ${script("alpha")} && bash ${script("beta")}`, "STATE=DONE", false, "alpha run.sh exit 0,beta run.sh exit 0"],
    ];
    const show = rs => rs.map(r => r === null ? "null" : `${r.skill} ${r.script} exit ${r.exit}`).join(",");
    const bad = cases.filter(([c, o, e, want]) => show(j(c, o, e)) !== want).map(([c, o, e, want]) => `${c}: ${show(j(c, o, e))}, not ${want}`);
    assert(!bad.length, bad.join("; "));
    const ends = AS.jobEnds("Job 4242 (alpha) finished.\n\nNobody asked\nJob 7 (beta) ended TIMEOUT.\nJob 8 (beta) ended CANCELLED.");
    assert(ends.map(e => `${e.id}:${e.state}`).join() === "4242:COMPLETED,7:TIMEOUT,8:CANCELLED" && AS.endedJobs("Job 7 (alpha) ended FAILED.").join() === "7", `ends: ${JSON.stringify(ends)}`);
    return `${cases.length} commands: runs as expected; job ends COMPLETED, TIMEOUT, CANCELLED`;
  });

  // ─── A221: skill_feedback.py run writes one line, refuses anything else ─────
  check("A221", "skill_feedback.py run: one line per call (time, version+commit, shipped or own, ok or failed, exit N or job STATE, the script's name), the folder's INDEX.md written, check clean; a path, an argument, a bad exit or state refused with nothing written", () => {
    const a = ag("a221");
    const r1 = fb(a, "run", "alpha", "--script", "run.sh", "--exit", "0");
    const r2 = fb(a, "run", "alpha", "--script", "run.sh", "--exit", "3");
    const r3 = fb(a, "run", "alpha", "--script", "submit.sh", "--job", "TIMEOUT");
    const r4 = fb(a, "run", "alpha", "--script", "submit.sh", "--job", "COMPLETED");
    const l = runsOf(a);
    assert([r1, r2, r3, r4].every(r => r.code === 0 && r.out.includes("STATE=RUN SKILL=alpha")) && l.length === 4 && l.every(x => LINE.test(x)), `lines: ${JSON.stringify(l)} ${r1.err}`);
    assert(l[0].endsWith(`1.4.0+${A} | shipped | ok | exit 0 | run.sh`) && l[1].endsWith(" | failed | exit 3 | run.sh") && l[2].endsWith(" | failed | job TIMEOUT | submit.sh") &&
           l[3].endsWith(" | ok | job COMPLETED | submit.sh"), `fields: ${l.join(" / ")}`);
    assert(read(join(log(a), "alpha", "runs.md")).startsWith("# alpha: runs\n\n- ") && existsSync(join(log(a), "alpha", "INDEX.md")) && fb(a, "check").out.includes("STATE=CLEAN"), "header, INDEX.md or check");
    const refused = [["--script", "../run.sh", "--exit", "0"], ["--script", "/abs/run.sh", "--exit", "0"], ["--script", "run.sh --in x", "--exit", "0"],
                     ["--script", "run.sh", "--exit", "300"], ["--script", "run.sh", "--job", "CANCELLED by 12"], ["--script", "run.sh", "--exit", "0", "--job", "FAILED"],
                     ["--script", "run.sh"]].map(args => fb(a, "run", "alpha", ...args));
    const nos = fb(a, "run", "no-such-skill", "--script", "run.sh", "--exit", "0");
    assert(refused.every(r => r.code === 2 && /^ERROR: /m.test(r.err)) && nos.code === 2 && runsOf(a).length === 4 && !existsSync(join(log(a), "no-such-skill")),
           `refused: ${refused.map(r => r.code).join()} ${nos.code} ${runsOf(a).length}`);
    // an own version of beta, made from commit A
    write(join(a, "skills", "beta", "SKILL.md"), "---\nname: beta\ndescription: Mine. Use when testing.\n---\n");
    write(join(a, "skills", "beta", ".molagent-base.json"), JSON.stringify({ base: 1, name: "beta", package: { version: "1.4.0", commit: git("rev-parse", "HEAD").out.trim() } }));
    fb(a, "run", "beta", "--script", "run.sh", "--exit", "0");
    assert(runsOf(a, "beta")[0]?.endsWith(` | own@${A} | ok | exit 0 | run.sh`), `own: ${runsOf(a, "beta")}`);
    return `4 lines, e.g. "${l[2].slice(l[2].indexOf("|") - 1)}"; ${refused.length + 1} wrong calls refused; own@${A} for an own version`;
  });

  // ─── the extension module, driven as pi drives it ───────────────────────────
  const fakePi = () => {
    const h = {}, sent = [], entries = [];
    return { h, sent, entries, on(ev, f) { (h[ev] ??= []).push(f); }, appendEntry(t, d) { entries.push({ type: "custom", customType: t, data: d }); },
             sendMessage(m, o) { sent.push({ m, o }); }, registerCommand() {},
             async emit(ev, e, ctx) { for (const f of h[ev] ?? []) await f(e, ctx); } };
  };
  const ctxOf = (pi, answers, mode = "rpc", cwd = T) => {
    const dialogs = [], notes = [];
    return { dialogs, notes, cwd, mode, hasUI: mode === "rpc" || mode === "tui", model: { id: "stand-in" },
             sessionManager: { getBranch: () => pi.entries },
             ui: { select: async (t, o, op) => { dialogs.push({ t, o, op }); return answers.shift(); },
                   input: async (t, _p, op) => { dialogs.push({ t, op }); return answers.shift(); }, notify: m => notes.push(m) } };
  };
  let callN = 0;
  const bash = async (pi, ctx, command, output, isError = false) => {
    const id = `c${++callN}`;
    await pi.emit("tool_call", { toolName: "bash", toolCallId: id, input: { command } }, ctx);
    await pi.emit("tool_result", { toolName: "bash", toolCallId: id, input: { command }, content: [{ type: "text", text: output }], isError }, ctx);
  };
  const settle = (pi, ctx) => pi.emit("agent_settled", { type: "agent_settled", aborted: false }, ctx);
  const jobMsg = (id, end) => ({ customType: "molagent-job", content: `Job ${id} (alpha) ${end}.\n\nNobody asked for this` });
  const mk = (name, mode = "rpc", answers = []) => {
    const a = ag(name), pi = fakePi(), h = registerAfterSkill(pi, P, a), x = ctxOf(pi, answers, mode);
    return { a, pi, h, x };
  };
  const cases = {};
  {
    // ok, failed, a job that fails, a job that finishes (its end message seen twice), no answer to the question
    let c = mk("a222", "rpc", []);
    await c.pi.emit("session_start", {}, c.x);
    await bash(c.pi, c.x, `bash ${script("alpha")}`, "STATE=DONE"); await c.h.idle();
    cases.afterOk = runsOf(c.a).length;
    await bash(c.pi, c.x, `bash ${script("alpha")}`, "Traceback\n\nCommand exited with code 2", true); await c.h.idle();
    cases.afterFail = runsOf(c.a).length;
    await bash(c.pi, c.x, `bash ${script("alpha", "submit.sh")}`, "JOB=4242\nSTATE=SUBMITTED"); await c.h.idle();
    cases.afterSubmit = runsOf(c.a).length;
    await c.pi.emit("before_agent_start", { messageType: "custom", message: jobMsg("4242", "ended FAILED") }, c.x);
    await c.pi.emit("message_end", { message: { role: "custom", ...jobMsg("4242", "ended FAILED") } }, c.x); await c.h.idle();
    cases.afterEnd = runsOf(c.a).length;
    await bash(c.pi, c.x, `bash ${script("alpha", "submit.sh")}`, "Submitted batch job 4243"); await c.h.idle();
    await c.pi.emit("message_end", { message: { role: "custom", ...jobMsg("4243", "finished") } }, c.x);
    await c.pi.emit("before_agent_start", { messageType: "custom", message: jobMsg("4243", "finished") }, c.x); await c.h.idle();
    await settle(c.pi, c.x);   // the question: no answer (undefined: Skip)
    await bash(c.pi, c.x, `bash ${script("alpha")}`, "STATE=DONE"); await c.h.idle();   // alpha was asked: still counted
    await settle(c.pi, c.x);
    cases.a222 = { ...c, worked: existsSync(join(log(c.a), "alpha", "worked.md")) };
    // feedback.count_runs false in the user's file: no line; the question still comes
    c = mk("a223", "rpc", ["Yes", ""]);
    write(join(c.a, "molagent.json"), '{"feedback": {"count_runs": false}}\n');
    await c.pi.emit("session_start", {}, c.x);
    await bash(c.pi, c.x, `bash ${script("alpha")}`, "STATE=DONE"); await c.h.idle();
    await bash(c.pi, c.x, `bash ${script("alpha", "submit.sh")}`, "JOB=5\nSTATE=SUBMITTED"); await c.h.idle();
    await c.pi.emit("before_agent_start", { messageType: "custom", message: jobMsg("5", "finished") }, c.x); await c.h.idle();
    await settle(c.pi, c.x);
    cases.a223 = c;
    // a project file's count_runs false is ignored (the user's file only)
    c = mk("a223b", "rpc", []);
    const prj = join(T, "a223b", "prj"); write(join(prj, "molagent.json"), '{"feedback": {"count_runs": false}}\n'); c.x.cwd = prj;
    await c.pi.emit("session_start", {}, c.x);
    await bash(c.pi, c.x, `bash ${script("alpha")}`, "STATE=DONE"); await c.h.idle();
    cases.a223b = c;
    // the modes: print and json give no line (as no worked line: no question there), the terminal does
    for (const mode of ["print", "json", "tui"]) {
      c = mk(`a224-${mode}`, mode, []);
      await c.pi.emit("session_start", {}, c.x);
      await bash(c.pi, c.x, `bash ${script("alpha")}`, "STATE=DONE");
      await bash(c.pi, c.x, `bash ${script("alpha", "submit.sh")}`, "JOB=6\nSTATE=SUBMITTED");
      await c.pi.emit("before_agent_start", { messageType: "custom", message: jobMsg("6", "finished") }, c.x); await c.h.idle();
      cases[`a224-${mode}`] = c;
    }
    // a command with arguments and paths
    c = mk("a228", "rpc", []);
    await c.pi.emit("session_start", {}, c.x);
    await bash(c.pi, c.x, `cd ${join(T, "proj")} && MOLAGENT_X=1 python3 -u ${script("alpha", "wrap.py")} --in /home/someone/secret_box.lmp -o ${join(T, "proj", "out.lmp")} 2>&1 | tail -3`,
               "STATE=DONE FILE=/home/someone/out.lmp"); await c.h.idle();
    await bash(c.pi, c.x, `bash ${script("alpha", "run.sh")}>/home/someone/log.txt`, ""); await c.h.idle();
    cases.a228 = c;
  }

  check("A222", "the extension counts each run with no answer needed: ok and failed calls one line each at their end; a submission none until the job watch reports the end (one line with its state, the message seen twice counts once); an asked skill still counted; no worked line without a Yes", () => {
    const c = cases.a222, l = runsOf(c.a);
    assert(cases.afterOk === 1 && cases.afterFail === 2 && cases.afterSubmit === 2 && cases.afterEnd === 3, `counts: ${cases.afterOk} ${cases.afterFail} ${cases.afterSubmit} ${cases.afterEnd}`);
    assert(l.length === 5 && l.every(x => LINE.test(x)) && l[0].endsWith(" | ok | exit 0 | run.sh") && l[1].endsWith(" | failed | exit 2 | run.sh") &&
           l[2].endsWith(" | failed | job FAILED | submit.sh") && l[3].endsWith(" | ok | job COMPLETED | submit.sh") && l[4].endsWith(" | ok | exit 0 | run.sh"), `lines: ${l.join(" / ")}`);
    assert(c.x.dialogs.length === 1 && !c.worked && !c.x.notes.some(n => /could not be counted/.test(n)), `dialogs ${c.x.dialogs.length}, worked ${c.worked}, ${c.x.notes}`);
    return "5 lines: ok exit 0, failed exit 2, failed job FAILED, ok job COMPLETED, ok exit 0 (after the question, unanswered)";
  });

  const lc223 = await CFGM.loadConfig(join(T, "a223"), cases.a223.a);
  check("A223", "feedback.count_runs false in the user's molagent.json: no line, of a call or of a job, and the question is still asked; in a project file it is ignored (the user's file only); the schema knows the key; doctor shows it on and off", () => {
    const c = cases.a223, b = cases.a223b, lc = lc223;
    assert(!runsOf(c.a).length && c.x.dialogs.length === 2 && existsSync(join(log(c.a), "alpha", "worked.md")), `off: ${runsOf(c.a).length} lines, ${c.x.dialogs.length} dialogs`);
    assert(runsOf(b.a).length === 1, `a project file's count_runs: ${runsOf(b.a).length} lines`);
    assert(lc.config.feedback?.count_runs === false && !lc.warnings.some(w => /unknown key|count_runs/.test(w)), `schema: ${JSON.stringify(lc.config.feedback)} ${lc.warnings}`);
    if (renderDoctorReport) {
      const probe = { tools: [], skills: [], skillsProblems: [], slurmAvailable: false, jobsElsewhere: false, agentsmdPath: null };
      const on = renderDoctorReport({}, probe, null, P, {}, c.a), off = renderDoctorReport({ feedback: { count_runs: false } }, probe, null, P, {}, c.a);
      assert(on.includes("**Run count of skills:** on (feedback.count_runs)") && off.includes("**Run count of skills:** off (feedback.count_runs is false"), "doctor");
    }
    return "off: 0 lines, 2 dialogs, a worked line; a project file's false: 1 line; doctor on and off";
  });

  check("A224", "print and JSON mode: no line, as no worked line there (no question in those modes); the terminal (tui): one line per run", () => {
    const p = cases["a224-print"], j = cases["a224-json"], t = cases["a224-tui"];
    assert(!existsSync(log(p.a)) && !existsSync(log(j.a)), "a line in print or json mode");
    const l = runsOf(t.a);
    assert(l.length === 2 && l[0].endsWith(" | ok | exit 0 | run.sh") && l[1].endsWith(" | ok | job COMPLETED | submit.sh"), `tui: ${l.join(" / ")}`);
    return "print 0, json 0, tui 2";
  });

  // ─── A225: two writers at once ───────────────────────────────────────────────
  const a225 = ag("a225");
  const N = 20;
  const both = await Promise.all([...Array(2 * N).keys()].map(i => fbAsync(a225, "run", i % 2 ? "alpha" : "beta", "--script", `w${i % 2}.sh`, "--exit", String(i % 3 ? 0 : 1))));
  // the lock held by another process: a writer waits for it, then writes
  const lockFile = join(a225, "molagent", "feedback.lock");
  const holder = spawn("python3", ["-c", "import fcntl,os,sys,time\nfd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\nfcntl.flock(fd,fcntl.LOCK_EX)\nprint('held',flush=True)\ntime.sleep(2)", lockFile]);
  await new Promise(res => holder.stdout.once("data", res));
  const t0 = Date.now();
  const waited = await fbAsync(a225, "run", "alpha", "--script", "late.sh", "--exit", "0");
  const waitMs = Date.now() - t0;
  const held2 = spawn("python3", ["-c", "import fcntl,os,sys,time\nfd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\nfcntl.flock(fd,fcntl.LOCK_EX)\nprint('held',flush=True)\ntime.sleep(3)", lockFile]);
  await new Promise(res => held2.stdout.once("data", res));
  const gaveUp = await fbAsync(a225, "run", "alpha", "--script", "never.sh", "--exit", "0", "--lock-wait", "0.5");
  await new Promise(res => held2.on("close", res));
  // the time one line takes: 5 calls in a row
  const times = [];
  for (let i = 0; i < 5; i++) { const s = Date.now(); fb(a225, "run", "beta", "--script", "time.sh", "--exit", "0"); times.push(Date.now() - s); }
  times.sort((x, y) => x - y);
  check("A225", "two writers at once (2 x 20 calls in parallel): every line kept, each well formed, check clean; a writer waits while another process holds feedback.lock, and with --lock-wait 0.5 it gives up and writes nothing", () => {
    const la = runsOf(a225, "alpha"), lb = runsOf(a225, "beta");
    assert(both.every(r => r.code === 0), `exits: ${both.map(r => r.code).join()} ${both.find(r => r.code)?.err}`);
    assert(la.filter(l => / \| w1\.sh$/.test(l)).length === N && lb.filter(l => / \| w0\.sh$/.test(l)).length === N && [...la, ...lb].every(l => LINE.test(l)), `alpha ${la.length}, beta ${lb.length}`);
    assert(waited.code === 0 && waitMs >= 1000 && la.some(l => l.endsWith(" | late.sh")), `waited ${waitMs} ms: ${waited.code} ${waited.err}`);
    assert(gaveUp.code === 2 && /another command has held/.test(gaveUp.err) && !la.some(l => l.endsWith(" | never.sh")), `gave up: ${gaveUp.code} ${gaveUp.err}`);
    assert(fb(a225, "check").out.includes("STATE=CLEAN"), "check");
    return `${N} + ${N} lines kept; waited ${(waitMs / 1000).toFixed(1)} s for the lock; gave up after 0.5 s; one line takes ${times[2]} ms (median of 5; ${times[0]} to ${times[4]})`;
  });

  // ─── A226: history and the regression from the run counts ───────────────────
  const a226 = ag("a226");
  fb(a226, "run", "alpha", "--script", "run.sh", "--exit", "0"); fb(a226, "run", "alpha", "--script", "run.sh", "--exit", "0");
  fb(a226, "run", "alpha", "--script", "run.sh", "--exit", "1");
  fb(a226, "run", "beta", "--script", "run.sh", "--exit", "0");
  fb(a226, "worked", "beta", "--comment", "fine");
  const r0 = UP.regressions(P, a226);
  write(script("alpha"), "#!/bin/bash\necho STATE=DONE B\n", 0o755);
  git("add", "-A"); git("commit", "-qm", "B");
  const B = git("rev-parse", "--short", "HEAD").out.trim();
  fb(a226, "run", "alpha", "--script", "run.sh", "--exit", "2"); fb(a226, "run", "alpha", "--script", "submit.sh", "--job", "FAILED");
  fb(a226, "run", "beta", "--script", "run.sh", "--exit", "0"); fb(a226, "run", "beta", "--script", "run.sh", "--exit", "1");
  const r1 = UP.regressions(P, a226);
  check("A226", "history: per skill and version the Yes and No counts and the runs, ok and failed; REGRESSION from the run counts alone (ok on A, only failed on B); a skill with an ok run on B is none; the session start's regression check reads runs.md", () => {
    const h = fb(a226, "history"), ha = fb(a226, "history", "alpha");
    assert(h.code === 0 && h.out.includes(`HISTORY alpha | 1.4.0+${A} | worked 0 | failed 0 | runs 3: ok 2, failed 1`) && h.out.includes(`HISTORY alpha | 1.4.0+${B} | worked 0 | failed 0 | runs 2: ok 0, failed 2`) &&
           h.out.includes(`HISTORY beta | 1.4.0+${A} | worked 1 | failed 0 | runs 1: ok 1, failed 0`) && h.out.includes(`HISTORY beta | 1.4.0+${B} | worked 0 | failed 0 | runs 2: ok 1, failed 1`), `history: ${h.out}${h.err}`);
    assert(h.out.includes(`REGRESSION alpha WORKED=1.4.0+${A} FAILED=1.4.0+${B}`) && !h.out.includes("REGRESSION beta") &&
           h.out.includes("STATE=HISTORY SKILLS=2 WORKED=1 FAILED=0 REGRESSIONS=1 RUNS=8 RUNS_OK=4 RUNS_FAILED=4"), `regression: ${h.out}`);
    assert(ha.out.includes("STATE=HISTORY SKILLS=1 WORKED=0 FAILED=0 REGRESSIONS=1 RUNS=5 RUNS_OK=2 RUNS_FAILED=3") && !ha.out.includes("HISTORY beta"), `history alpha: ${ha.out}`);
    assert(!r0.length && r1.length === 1 && r1[0].skill === "alpha" && r1[0].worked === `1.4.0+${A}` && r1[0].failed === `1.4.0+${B}`, `regressions(): ${JSON.stringify(r0)} ${JSON.stringify(r1)}`);
    return `alpha: A runs 3 (ok 2), B runs 2 (failed 2): REGRESSION; beta: ok on B too: none`;
  });

  // ─── A227: the export and the sharing switch ─────────────────────────────────
  const a227 = ag("a227");
  fb(a227, "run", "alpha", "--script", "run.sh", "--exit", "0"); fb(a227, "run", "alpha", "--script", "submit.sh", "--job", "TIMEOUT");
  fb(a227, "add", "alpha", "--type", "bug", "--problem", "a wrong box", "--fix", "check the box", "--model", "stand-in");
  check("A227", "export: the runs.md lines only with sharing.feedback true in the user's molagent.json (run: <skill> | ... | <script>), none when it is off; the file still imports and the run lines stay out of the other log", () => {
    const off = fb(a227, "export", "--out", join(T, "a227", "off.txt"));
    write(join(a227, "molagent.json"), '{"sharing": {"feedback": true}}\n');
    const on = fb(a227, "export", "--out", join(T, "a227", "on.txt"));
    const tOff = read(join(T, "a227", "off.txt")), tOn = read(join(T, "a227", "on.txt"));
    assert(off.code === 0 && off.out.includes("RUN RECORDS=0 SHARING=off") && !/^run: /m.test(tOff) && /^=== \S+ ===$/m.test(tOff), `off: ${off.out}\n${tOff}`);
    const rl = tOn.split("\n").filter(l => l.startsWith("run: "));
    assert(on.code === 0 && on.out.includes("RUN RECORDS=2 SHARING=on") && rl.length === 2 && rl[0].startsWith("run: alpha | ") && rl[0].endsWith(" | shipped | ok | exit 0 | run.sh") &&
           rl[1].endsWith(" | failed | job TIMEOUT | submit.sh") && !tOn.includes(T), `on: ${on.out}\n${tOn}`);
    const b = ag("a227b");
    const im = fb(b, "import", join(T, "a227", "on.txt"));
    assert(im.code === 0 && im.out.includes("STATE=IMPORTED NEW=1") && !runsOf(b).length, `import: ${im.out}${im.err}`);
    return `off: 0 run lines; on: ${rl.length}, e.g. ${rl[1]}`;
  });

  check("A228", "the line holds no path and no argument: a call with options, absolute paths, a pipe and a redirection gives the script's file name only", () => {
    const l = runsOf(cases.a228.a);
    assert(l.length === 2 && l[0].endsWith(" | ok | exit 0 | wrap.py") && l[1].endsWith(" | ok | exit 0 | run.sh") &&
           l.every(x => !x.includes("/") && !/someone|secret|--in|out\.lmp|log\.txt|proj/.test(x)), `lines: ${l.join(" / ")}`);
    return l[0].slice(l[0].indexOf("|") + 2);
  });

  // ─── A229: check, sweep and move treat runs.md as worked.md ──────────────────
  check("A229", "check: a folder with only runs.md is clean, a broken line of it is STALE; sweep and summary leave runs.md byte for byte; the move of the log carries it", () => {
    const a = ag("a229");
    fb(a, "run", "alpha", "--script", "run.sh", "--exit", "0");
    const c1 = fb(a, "check");
    const n = fb(a, "add", "alpha", "--type", "bug", "--problem", "a wrong box", "--fix", "check the box", "--model", "stand-in");
    const id = /ID=(\S+)/.exec(n.out)?.[1];
    fb(a, "run", "alpha", "--script", "run.sh", "--exit", "1");
    const f = join(log(a), "alpha", "runs.md"), before = read(f);
    const P2 = join(T, "pkg-fixed"); cpSync(P, P2, { recursive: true });
    write(join(P2, "FIXES.md"), `# Fixes\n\n| fix | date | skill | problem ids | error removed | change |\n|---|---|---|---|---|---|\n| F-20000101-aaaa | 2000-01-01 | alpha | ${id} |  | the box |\n`);
    const sw = fb(a, "sweep", "--package", P2), su = fb(a, "summary");
    assert(c1.out.includes("STATE=CLEAN") && sw.out.includes("STATE=SWEPT CLOSED=1") && su.code === 0 && read(f) === before, `check ${c1.out}; sweep ${sw.out}${sw.err}`);
    writeFileSync(f, before + "- not a run line\n");
    const bad = fb(a, "check");
    assert(bad.code === 6 && bad.out.includes("STALE alpha/runs.md line 5: not '- <time> | <version> | <copy> | ok or failed | exit <code> or job <state> | <script>'"), `broken line: ${bad.out}`);
    writeFileSync(f, before);
    const b = ag("a229b"); cpSync(log(a), join(b, "skill-feedback"), { recursive: true });
    const mv = fb(b, "move");
    assert(mv.code === 0 && mv.out.includes("STATE=MOVED") && read(join(log(b), "alpha", "runs.md")) === before, `move: ${mv.out}${mv.err}`);
    return "clean with runs.md only; sweep closed 1 and left runs.md as it was; a broken line STALE; moved byte for byte";
  });

  // ─── A275: a skill of the user's own, in no pack ───────────────────────────
  {
    const c = mk("a275", "rpc", ["Yes", ""]);
    const g = join(c.a, "skills", "gamma");
    write(join(g, "SKILL.md"), "---\nname: gamma\ndescription: A test skill of the user's own. Use when testing.\n---\n\n# gamma\n");
    write(join(g, "scripts", "run.sh"), "#!/bin/bash\necho STATE=DONE\n", 0o755);
    process.env.MOLAGENT_SKILLS = SV.ensureView(c.a, P).view;
    await c.pi.emit("session_start", {}, c.x);
    await bash(c.pi, c.x, `bash ${join(g, "scripts", "run.sh")}`, "STATE=DONE"); await c.h.idle();
    await settle(c.pi, c.x); await c.h.idle();
    delete process.env.MOLAGENT_SKILLS;
    cases.a275 = c;
  }
  check("A275", "a skill of the user's own (<agent folder>/skills/<name>, in no pack) is counted like a shipped one: its run gives a line, and the question is asked after its work", () => {
    const c = cases.a275, l = runsOf(c.a, "gamma");
    assert(l.length === 1 && LINE.test(l[0]) && l[0].endsWith(" | ok | exit 0 | run.sh"), `runs of gamma: ${l.join(" / ") || "none"}`);
    assert(c.x.dialogs.length === 2 && /gamma/.test(c.x.dialogs[0].t) && existsSync(join(log(c.a), "gamma", "worked.md")), `dialogs ${c.x.dialogs.length}: ${c.x.dialogs.map(d => d.t).join(" | ")}`);
    return `1 line "${l[0].slice(l[0].indexOf("|") - 1)}", the question asked, Yes kept in worked.md`;
  });

  rmSync(T, { recursive: true, force: true });
  for (const [k, v] of Object.entries(saved)) if (v === undefined) delete process.env[k]; else process.env[k] = v;
}
