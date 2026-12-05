// The question after a skill's work (lib/after_skill.mjs, extension/afterskill.ts, skill-feedback's worked records,
// the regression note of lib/updates.mjs): A150 to A159. Run from test/acceptance.mjs with its check and assert.
// Every case works in a package of its own making (a git repository with commits A and B) and in agent folders of
// its own under a temporary folder; nothing outside them is written.
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";

export async function run({ check, assert, PKG, MIRROR, renderDoctorReport = null }) {
  const lib = n => import(pathToFileURL(join(PKG, "lib", n)).href);
  const AS = await lib("after_skill.mjs");
  const UP = await lib("updates.mjs");
  const SV = await lib("skills_view.mjs");
  const INIT = await lib("init.mjs");
  const { registerAfterSkill } = await import(join(MIRROR, "afterskill.mts"));
  const T = mkdtempSync(join(tmpdir(), "molagent-p6b-"));
  const P = join(T, "pkg");
  const saved = {};
  for (const k of ["MOLAGENT_FEEDBACK_DIR", "MOLAGENT_CONFIG", "MOLAGENT_SKILLS", "PI_CODING_AGENT_DIR"]) { saved[k] = process.env[k]; delete process.env[k]; }
  const sh = (cmd, args, opts = {}) => { const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 120000, ...opts }); return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" }; };
  const git = (...a) => sh("git", ["-C", P, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", ...a]);
  const read = p => readFileSync(p, "utf8");
  const write = (p, t, mode) => { mkdirSync(join(p, ".."), { recursive: true }); writeFileSync(p, t); if (mode) chmodSync(p, mode); return p; };
  const ag = name => { const d = join(T, name, "agent"); mkdirSync(d, { recursive: true }); return d; };
  const fb = (agent, ...args) => sh("python3", [join(P, "packs", "core", "meta", "skill-feedback", "scripts", "skill_feedback.py"), ...args],
                                    { cwd: agent, env: { ...process.env, PI_CODING_AGENT_DIR: agent, MOLAGENT_PKG_ROOT: P } });
  const log = agent => join(agent, "molagent", "feedback");
  const worked = (agent, skill = "alpha") => { const f = join(log(agent), skill, "worked.md"); return existsSync(f) ? read(f).split("\n").filter(l => l.startsWith("- ")) : []; };
  const opens = (agent, skill = "alpha") => { try { return readdirSync(join(log(agent), skill, "open")).map(f => read(join(log(agent), skill, "open", f))); } catch { return []; } };

  // ── the package at commit A: lib, skill-feedback, two skills alpha and beta ──
  cpSync(join(PKG, "lib"), join(P, "lib"), { recursive: true });
  cpSync(join(PKG, "catalog.json"), join(P, "catalog.json"));
  cpSync(SV.scanSkills(PKG).skills.find(s => s.name === "skill-feedback").dir, join(P, "packs", "core", "meta", "skill-feedback"), { recursive: true });
  for (const n of ["alpha", "beta"]) {
    write(join(P, "packs", "building-analysis", "structures", n, "SKILL.md"), `---\nname: ${n}\ndescription: A test skill. Use when testing.\n---\n\n# ${n}\n`);
    write(join(P, "packs", "building-analysis", "structures", n, "scripts", "run.sh"), "#!/bin/bash\necho STATE=DONE\n", 0o755);
  }
  write(join(P, "package.json"), '{"name": "molagent", "version": "1.4.0", "type": "module"}\n');
  write(join(P, ".gitignore"), "node_modules\n__pycache__\n");
  git("init", "-q"); git("add", "-A"); git("commit", "-qm", "A");
  const A = git("rev-parse", "--short", "HEAD").out.trim();
  const NAMES = ["alpha", "beta", "skill-feedback"];

  // ─── A150: when a skill's work counts ─────────────────────────────────────
  check("A150", "a skill's work counts: a final STATE, or exit 0 with a file written; not a job's submission, a NEED, a failure, a waiting state, SKILL.md read, ls of scripts/, or skill-feedback", () => {
    const d = join(T, "a150"); mkdirSync(d, { recursive: true });
    const since = Date.now();
    write(join(d, "out.xyz"), "1\n\nH 0 0 0\n");
    const j = (cmd, output, extra = {}) => AS.judge({ cmd, output, names: NAMES, cwd: d, since, ...extra });
    const kind = (cmd, output, extra) => j(cmd, output, extra).map(r => `${r.skill}:${r.kind}`).join(",");
    const cases = [
      ["python3 $MOLAGENT_SKILLS/alpha/scripts/run.py in.xyz", "STATE=DONE FILE=x", "alpha:done"],
      ["bash /p/packs/a/b/alpha/scripts/run.sh", "STATE=PREPARED\nSTATE=DONE", "alpha:done"],
      ["python3 $MOLAGENT_SKILLS/alpha/scripts/run.py -o out.xyz in.xyz", "wrote it", "alpha:done"],
      ["python3 $MOLAGENT_SKILLS/alpha/scripts/check.py in.xyz", "OK orthorhombic", "alpha:none"],
      ["bash $MOLAGENT_SKILLS/alpha/scripts/submit.sh", "JOB=4242\nSTATE=SUBMITTED", "alpha:job"],
      ["bash $MOLAGENT_SKILLS/alpha/scripts/submit.sh", "Submitted batch job 4243", "alpha:job"],
      ["bash $MOLAGENT_SKILLS/alpha/scripts/status.sh", "STATE=RUNNING", "alpha:none"],
      ["python3 $MOLAGENT_SKILLS/alpha/scripts/run.py", "NEED: which box?\n\nCommand exited with code 10", "alpha:none"],
      ["python3 $MOLAGENT_SKILLS/alpha/scripts/run.py", "STATE=NEEDS_INPUT", "alpha:none"],
      ["python3 $MOLAGENT_SKILLS/alpha/scripts/run.py", "Traceback\n\nCommand exited with code 1", "alpha:none"],
      ["cat $MOLAGENT_SKILLS/alpha/SKILL.md", "---\nname: alpha", ""],
      ["ls $MOLAGENT_SKILLS/alpha/scripts/", "run.sh", ""],
      ["python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py summary alpha", "STATE=SUMMARY SKILLS=0", ""],
      ["cd /x && python3 $MOLAGENT_SKILLS/alpha/scripts/run.py && bash $MOLAGENT_SKILLS/beta/scripts/run.sh", "STATE=DONE", "alpha:done,beta:done"],
      ["MOLAGENT_X=1 python3 -u $MOLAGENT_SKILLS/beta/scripts/run.py", "STATE=DONE", "beta:done"],
    ];
    const bad = cases.filter(([c, o, want]) => kind(c, o) !== want).map(([c, o, want]) => `${c} | ${JSON.stringify(o)}: ${kind(c, o)}, not ${want}`);
    assert(!bad.length, bad.join("; "));
    assert(j(cases[4][0], cases[4][1])[0].jobs.join() === "4242", "the job id");
    assert(AS.endedJobs("Job 4242 (alpha) finished.\n\nNobody asked").join() === "4242" && AS.endedJobs("Job 7 (alpha) ended FAILED.").join() === "7", "the job watch's message");
    return `${cases.length} commands judged as expected`;
  });

  // ─── A151: once per skill per task; none while a job waits ──────────────────
  check("A151", "the tracker: two skills give two questions, the same skill twice one; a waiting job holds every question until its end; an asked skill never again", () => {
    const t = AS.createTracker();
    t.note([{ skill: "alpha", kind: "done", jobs: [], why: "x" }]);
    t.note([{ skill: "alpha", kind: "done", jobs: [], why: "y" }, { skill: "beta", kind: "done", jobs: [], why: "z" }]);
    assert(t.due().join() === "alpha,beta", `due: ${t.due()}`);
    t.markAsked("alpha"); t.note([{ skill: "alpha", kind: "done", jobs: [], why: "again" }]);
    assert(t.due().join() === "beta", `after alpha was asked: ${t.due()}`);
    const u = AS.createTracker();
    u.note([{ skill: "alpha", kind: "job", jobs: ["11"], why: "job" }]);
    assert(!u.due().length && u.waitingJobs().join() === "11", "a submitted job counts");
    u.note([{ skill: "beta", kind: "done", jobs: [], why: "x" }]);
    assert(!u.due().length, "a question while a job waits");
    assert(u.jobEnded("99") === null && u.jobEnded("11") === "alpha" && u.due().join() === "beta,alpha", `after the job: ${u.due()}`);
    return "alpha,beta; then beta; a job: nothing until it ended, then beta,alpha";
  });

  // ─── A152 and A153: what Yes and No keep ─────────────────────────────────────
  check("A152", "Yes: one worked line (time, version+commit, shipped or own@<base commit>, comment); without a comment '-'; nothing in open/", () => {
    const a = ag("a152");
    const y1 = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "Yes", comment: "the box  is right" });
    const y2 = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "Yes", comment: "" });
    // an own version of beta, made from commit A
    write(join(a, "skills", "beta", "SKILL.md"), "---\nname: beta\ndescription: Mine. Use when testing.\n---\n");
    write(join(a, "skills", "beta", ".molagent-base.json"), JSON.stringify({ base: 1, name: "beta", package: { version: "1.4.0", commit: git("rev-parse", "HEAD").out.trim() } }));
    const y3 = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "beta", answer: "Yes", comment: "mine works" });
    const s = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "Skip" });
    const w = worked(a), wb = worked(a, "beta");
    const re = new RegExp(`^- \\d{4}-\\d\\d-\\d\\dT\\d\\d:\\d\\d[+-]\\d{4} \\| 1\\.4\\.0\\+${A} \\| shipped \\| the box is right$`);
    assert(y1.ok && y2.ok && y3.ok && s.state === "NONE" && w.length === 2 && re.test(w[0]) && w[1].endsWith(" | shipped | -"), `alpha: ${JSON.stringify(w)} ${y1.err}`);
    assert(wb.length === 1 && wb[0].endsWith(` | own@${A} | mine works`), `beta: ${wb}`);
    assert(!opens(a).length && fb(a, "check").out.includes("STATE=CLEAN"), "a problem or a stale entry");
    return `${w[0]}; ${wb[0]}`;
  });

  check("A153", "No: an open problem with the comment as its problem and the placeholder fix, listed by check until the model completes it; the same comment again counts it (seen); no comment: a line that names the answer", () => {
    const a = ag("a153");
    const n1 = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "No", comment: "the chains are cut at the box", model: "stand-in", cwd: join(T, "proj153") });
    const r1 = opens(a)[0] ?? "";
    assert(n1.ok && n1.state === "LOGGED" && /^problem: the chains are cut at the box$/m.test(r1) && /^fix: Not known yet: the user answered No/m.test(r1) &&
           /^model: stand-in$/m.test(r1) && r1.includes(`\nproject: ${join(T, "proj153")}\n`) && new RegExp(`^version: 1\\.4\\.0\\+${A}$`, "m").test(r1), `record: ${r1} ${n1.err}`);
    const c1 = fb(a, "check", "alpha");
    assert(c1.code === 6 && c1.out.includes(`STALE ${n1.id}: opened by the user's No and not completed: run complete`), `check before: ${c1.out}`);
    const msg = AS.completeMessage("alpha", n1);
    assert(msg.includes(`complete ${n1.id} --type <type> --fix "<fix>" --command "<command>" --error "<error>"`), msg);
    const done = fb(a, "complete", n1.id, "--type", "bug", "--fix", "Unwrap before the cut.", "--command", "python3 run.py", "--error", "cut");
    const r2 = opens(a)[0] ?? "";
    assert(done.code === 0 && done.out.includes(`STATE=COMPLETED ID=${n1.id}`) && /^fix: Unwrap before the cut\.$/m.test(r2) && /^command: python3 run.py$/m.test(r2) &&
           /^problem: the chains are cut at the box$/m.test(r2) && fb(a, "check", "alpha").out.includes("STATE=CLEAN"), `after complete: ${done.out}${done.err} ${r2}`);
    const n2 = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "No", comment: "the chains are cut at the box" });
    const n3 = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "No", comment: "" });
    const all = opens(a);
    assert(n2.state === "SEEN" && n2.id === n1.id && /^seen: 2$/m.test(read(join(log(a), "alpha", "open", `${n1.id}.md`))) && n3.state === "LOGGED" &&
           all.length === 2 && all.some(t => /^problem: The user answered No to "Did alpha do what you needed\?" on \d{4}-\d\d-\d\dT\d\d:\d\d, with no comment\.$/m.test(t)),
           `again and empty: ${n2.state} ${n3.state} ${all.length}`);
    assert(!worked(a).length, "a worked line after No");
    return `${n1.id} logged, completed, seen again; an empty comment: its own problem`;
  });

  // ─── A154: the sweep and the move leave worked records alone ─────────────────
  check("A154", "the sweep closes the problem a FIXES.md row fixes and never a worked line; the move of the log carries worked.md byte for byte", () => {
    const a = ag("a154");
    AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "Yes", comment: "fine" });
    const n = AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "No", comment: "a wrong box" });
    const before = read(join(log(a), "alpha", "worked.md"));
    const fixes = `# Fixes\n\n| fix | date | skill | problem ids | error removed | change |\n|---|---|---|---|---|---|\n| F-20000101-aaaa | 2000-01-01 | alpha | ${n.id} |  | the box |\n`;
    const P2 = join(T, "pkg-fixed"); cpSync(P, P2, { recursive: true }); write(join(P2, "FIXES.md"), fixes);
    const sw = fb(a, "sweep", "--package", P2);
    assert(sw.code === 0 && sw.out.includes("STATE=SWEPT CLOSED=1 OPEN=0") && read(join(log(a), "alpha", "worked.md")) === before, `sweep: ${sw.out}${sw.err}`);
    // the old place, then move
    const b = ag("a154b"); const old = join(b, "skill-feedback");
    cpSync(log(a), old, { recursive: true });
    const mv = fb(b, "move");
    assert(mv.code === 0 && mv.out.includes("STATE=MOVED") && read(join(log(b), "alpha", "worked.md")) === before && !existsSync(old), `move: ${mv.out}${mv.err}`);
    return "1 problem closed, worked.md unchanged; moved byte for byte";
  });

  // ─── A155: the export and the sharing switch ─────────────────────────────────
  check("A155", "export: worked lines only with sharing.feedback true in the user's molagent.json, cleaned as the export cleans (paths <path>); off: none; the file still imports", () => {
    const a = ag("a155");
    AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "Yes", comment: `right for ${join(T, "proj", "box.lmp")}` });
    AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer: "No", comment: "wrong for /home/someone/x.lmp" });
    const off = fb(a, "export", "--out", join(T, "a155", "off.txt"));
    write(join(a, "molagent.json"), '{"sharing": {"feedback": true}}\n');
    const on = fb(a, "export", "--out", join(T, "a155", "on.txt"));
    const tOff = read(join(T, "a155", "off.txt")), tOn = read(join(T, "a155", "on.txt"));
    assert(off.code === 0 && off.out.includes("WORKED RECORDS=0 SHARING=off") && !/^worked: /m.test(tOff) && /^=== \S+ ===$/m.test(tOff), `off: ${off.out}\n${tOff}`);
    const wl = tOn.split("\n").filter(l => l.startsWith("worked: "));
    assert(on.code === 0 && on.out.includes("WORKED RECORDS=1 SHARING=on") && wl.length === 1 && wl[0].startsWith(`worked: alpha | `) &&
           wl[0].endsWith(" | shipped | right for <path>") && !tOn.includes(T) && !tOn.includes("/home/someone"), `on: ${on.out}\n${tOn}`);
    const b = ag("a155b");
    const im = fb(b, "import", join(T, "a155", "on.txt"));
    assert(im.code === 0 && im.out.includes("STATE=IMPORTED NEW=1") && !worked(b).length, `import: ${im.out}${im.err}`);
    return `off: 0 worked lines; on: ${wl[0]}`;
  });

  // ─── A156: history, the regression note after an update ─────────────────────
  const ra = ag("a156");
  AS.keepAnswer({ pkgRoot: P, agentDir: ra, skill: "alpha", answer: "Yes", comment: "" });
  AS.keepAnswer({ pkgRoot: P, agentDir: ra, skill: "beta", answer: "Yes", comment: "" });
  const s0 = UP.atSessionStart({ pkgRoot: P, agentDir: ra, env: process.env });
  // the update: commit B changes alpha
  write(join(P, "packs", "building-analysis", "structures", "alpha", "scripts", "run.sh"), "#!/bin/bash\necho STATE=DONE B\n", 0o755);
  git("add", "-A"); git("commit", "-qm", "B");
  const B = git("rev-parse", "--short", "HEAD").out.trim();
  const s1 = UP.atSessionStart({ pkgRoot: P, agentDir: ra, env: process.env });
  AS.keepAnswer({ pkgRoot: P, agentDir: ra, skill: "alpha", answer: "No", comment: "fails since the update" });
  AS.keepAnswer({ pkgRoot: P, agentDir: ra, skill: "beta", answer: "Yes", comment: "" });
  AS.keepAnswer({ pkgRoot: P, agentDir: ra, skill: "beta", answer: "No", comment: "one bad run" });
  const s2 = UP.atSessionStart({ pkgRoot: P, agentDir: ra, env: process.env });
  const s3 = UP.atSessionStart({ pkgRoot: P, agentDir: ra, env: process.env });
  check("A156", "history: per skill and version the times it worked and failed; a skill that worked on A and fails on B is named once at the next session start, with the version pair; one that also worked on B is not", () => {
    const h = fb(ra, "history");
    assert(h.code === 0 && h.out.includes(`HISTORY alpha | 1.4.0+${A} | worked 1 | failed 0`) && h.out.includes(`HISTORY alpha | 1.4.0+${B} | worked 0 | failed 1`) &&
           h.out.includes(`HISTORY beta | 1.4.0+${B} | worked 1 | failed 1`) && h.out.includes(`REGRESSION alpha WORKED=1.4.0+${A} FAILED=1.4.0+${B}`) &&
           !h.out.includes("REGRESSION beta") && h.out.includes("STATE=HISTORY SKILLS=2 WORKED=3 FAILED=2 REGRESSIONS=1"), `history: ${h.out}${h.err}`);
    assert(s0.kind === "first" && !/regression/i.test(s0.text ?? "") && s1.kind === "update" && !/regression/i.test(s1.text ?? ""), `before the failure: ${s0.text} | ${s1.text}`);
    assert(s2.kind === "same" && (s2.text ?? "").includes(`- alpha: worked on 1.4.0+${A}, failed on 1.4.0+${B}`) && !(s2.text ?? "").includes("beta"), `the note: ${s2.text}`);
    assert(s3.text === null && UP.readState(ra).regressions.join() === `alpha 1.4.0+${A} 1.4.0+${B}`, `again: ${s3.text}`);
    return (s2.text ?? "").split("\n").slice(-2).join(" / ");
  });

  // ─── A157: Stop asking writes the key through init's one-key writer ──────────
  const a157 = ag("a157");
  const f157 = write(join(a157, "molagent.json"), '{\n  "cluster": {"name": "x"}\n}\n');
  const w157 = await INIT.writeConfigValue({ agentDir: a157, file: f157, key: AS.ASK_KEY, value: false, question: AS.QUESTION("alpha"), answer: "Stop asking", by: "user",
                                             confirm: async () => true });
  const again157 = await INIT.writeConfigValue({ agentDir: a157, file: f157, key: AS.ASK_KEY, value: false, question: "q", answer: "a", by: "user", confirm: async () => true });
  const CFGM = await import(join(MIRROR, "config.mts"));
  const lc157 = await CFGM.loadConfig(join(T, "a157"), a157);
  // feedback is read from the user's file only: a project file's feedback.ask is ignored, with the warning of profile and sharing
  const prj157 = join(T, "a157", "prj"); write(join(prj157, "molagent.json"), '{"feedback": {"ask": true}, "sharing": {"feedback": true}}\n');
  const lp157 = await CFGM.loadConfig(prj157, a157);
  const pf157 = join(T, "a157b", "prj"); const a157b = ag("a157b"); write(join(pf157, "molagent.json"), '{"feedback": {"ask": false}}\n');
  const lq157 = await CFGM.loadConfig(pf157, a157b);
  check("A157", "Stop asking: feedback.ask = false through writeConfigValue (backup, the text kept, init.json source kind user); the schema knows the key; doctor shows it; a project file's feedback is ignored with the user-only warning", () => {
    const r = w157, file = f157, a = a157;
    const j = JSON.parse(read(file)), rec = JSON.parse(read(join(a, "molagent", "init.json")));
    const src = rec.files[file].keys["feedback.ask"].source;
    assert(r.status === "written" && j.feedback.ask === false && j.cluster.name === "x" && r.backup && read(r.backup) === '{\n  "cluster": {"name": "x"}\n}\n', `written: ${JSON.stringify(r)} ${read(file)}`);
    assert(src.kind === "user" && src.answer === "Stop asking" && /molagent's own dialog/.test(src.given_by), `source: ${JSON.stringify(src)}`);
    assert(again157.status === "unchanged" && lc157.config.feedback.ask === false && !lc157.warnings.some(w => /feedback/.test(w)), `again: ${again157.status} ${lc157.warnings}`);
    const pw = lp157.warnings.filter(w => w.includes(join(prj157, "molagent.json")) && /sharing and feedback are read from the user's file only/.test(w));
    const qw = lq157.warnings.filter(w => w.includes(join(pf157, "molagent.json")) && /: feedback is read from the user's file only/.test(w));
    assert(lp157.config.feedback.ask === false && pw.length === 1 && lq157.config.feedback?.ask !== false && qw.length === 1,
           `project file: ${JSON.stringify(lp157.config.feedback)} ${lp157.warnings} / ${JSON.stringify(lq157.config.feedback)} ${lq157.warnings}`);
    if (renderDoctorReport) {
      const probe = { tools: [], skills: [], skillsProblems: [], slurmAvailable: false, jobsElsewhere: false, agentsmdPath: null };
      const on = renderDoctorReport({}, probe, null, P, {}, a), off = renderDoctorReport({ feedback: { ask: false } }, probe, null, P, {}, a);
      assert(on.includes("**Question after a skill's work:** on (feedback.ask)") && off.includes("**Question after a skill's work:** off (feedback.ask is false"), "doctor");
    }
    return `written with backup ${r.backup.split("/").pop()}; init.json source kind user; a project file's feedback.ask ignored with one warning`;
  });

  // ─── A158, A159: the extension module, driven as pi drives it ───────────────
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
  const run = (s) => `bash ${join(P, "packs", "building-analysis", "structures", s, "scripts", "run.sh")}`;
  const settle = (pi, ctx, aborted = false) => pi.emit("agent_settled", { type: "agent_settled", aborted }, ctx);
  const cases = {};
  {
    // one agent folder per case; the cases as in the pi runs, without pi; the run count is off here (test/feedback/runlog.mjs tests it)
    const mk = (name, opts) => { const a = ag(`a158-${name}`); write(join(a, "molagent.json"), '{"feedback": {"count_runs": false}}\n');
                                 const pi = fakePi(); registerAfterSkill(pi, P, a, opts); return { a, pi }; };
    let c = mk("once"); let x = ctxOf(c.pi, ["Yes", "looks right"]);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE"); await settle(c.pi, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE"); await settle(c.pi, x);
    cases.once = { x, a: c.a, pi: c.pi };
    c = mk("two"); x = ctxOf(c.pi, ["Yes", "", "Skip"]);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, `${run("alpha")} && ${run("beta")}`, "STATE=DONE"); await settle(c.pi, x);
    cases.two = { x, a: c.a, pi: c.pi };
    c = mk("job"); x = ctxOf(c.pi, ["No", "the job's output is empty"]);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "JOB=4242\nSTATE=SUBMITTED"); await settle(c.pi, x);
    cases.jobBefore = x.dialogs.length;
    await c.pi.emit("before_agent_start", { messageType: "custom", message: { customType: "molagent-job", content: "Job 4242 (alpha) finished.\n\nNobody asked for this" } }, x);
    await settle(c.pi, x);
    cases.job = { x, a: c.a, pi: c.pi };
    c = mk("read"); x = ctxOf(c.pi, ["Yes", ""]);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, `cat ${join(P, "packs", "building-analysis", "structures", "alpha", "SKILL.md")}`, "---\nname: alpha"); await settle(c.pi, x);
    cases.read = { x };
    c = mk("print"); x = ctxOf(c.pi, ["Yes", ""], "print");
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE"); await settle(c.pi, x);
    cases.print = { x, a: c.a };
    c = mk("other"); x = ctxOf(c.pi, ["Escape is undefined"]);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE");
    await c.pi.emit("ui_prompt_start", { kind: "select", title: "molagent:init: which partition?" }, x);
    await settle(c.pi, x);
    cases.otherOpen = x.dialogs.length;
    await settle(c.pi, x, true);   // a run the user stopped
    cases.otherAborted = x.dialogs.length;
    await c.pi.emit("ui_prompt_end", { kind: "select", title: "molagent:init: which partition?" }, x);
    x.ui.select = async (t, o) => { x.dialogs.push({ t, o }); return undefined; };   // Escape
    await settle(c.pi, x);
    cases.other = { x, a: c.a };
    c = mk("stop"); x = ctxOf(c.pi, ["Stop asking"]);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE"); await settle(c.pi, x);
    // a new session (a new task): beta's work counts, but feedback.ask is false now
    await c.pi.emit("session_start", {}, x); c.pi.entries.length = 0;
    await bash(c.pi, x, run("beta"), "STATE=DONE"); await settle(c.pi, x);
    cases.stop = { x, a: c.a };
    // a dialog nobody answers: pi resolves it undefined after the timeout (rpc-mode.js, the terminal's countdown); a short one here
    const late = x => { const at = Date.now(); x.waited = [];
      const wait = (op, d) => new Promise(res => { x.dialogs.push(d); setTimeout(() => { x.waited.push(Date.now() - at); res(undefined); }, op?.timeout ?? 60000); });
      x.ui.select = (t, o, op) => wait(op, { t, o, op }); x.ui.input = (t, _p, op) => wait(op, { t, op }); };
    c = mk("timeout", { timeoutMs: 150 }); x = ctxOf(c.pi, []); late(x);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE"); await settle(c.pi, x);
    cases.timeout = { x, a: c.a, entries: c.pi.entries };
    c = mk("timeout-input", { timeoutMs: 150 }); x = ctxOf(c.pi, []); late(x);
    x.ui.select = async (t, o, op) => { x.dialogs.push({ t, o, op }); return "Yes"; };
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE"); await settle(c.pi, x);
    cases.timeoutInput = { x, a: c.a };
    // A159: a reload in the same session: the asked skill is read back from the session's entries
    c = mk("reload"); x = ctxOf(c.pi, ["Skip", "Yes", ""]);
    await c.pi.emit("session_start", {}, x);
    await bash(c.pi, x, run("alpha"), "STATE=DONE"); await settle(c.pi, x);
    const pi2 = fakePi(); pi2.entries.push(...c.pi.entries); registerAfterSkill(pi2, P, c.a);
    const x2 = ctxOf(pi2, ["Yes", ""]);
    await pi2.emit("session_start", {}, x2);
    await bash(pi2, x2, run("alpha"), "STATE=DONE"); await bash(pi2, x2, run("beta"), "STATE=DONE"); await settle(pi2, x2);
    cases.reload = { x, x2, entries: pi2.entries };
  }
  const titles = x => x.dialogs.map(d => d.t);
  check("A158", "the extension at agent_settled: asked once per skill per task, one question per skill, after a job only when its end is reported, never for a SKILL.md read, in print mode, while another dialog is open or after a stopped run; Escape or a timeout (300 s) is Skip, at the input no comment; Yes and No keep their records, No asks the model to complete with the next prompt and starts no turn; Stop asking writes the key and no question comes after", () => {
    const Q = AS.QUESTION, C = AS.COMMENT;
    const o = cases.once;
    assert(titles(o.x).join("|") === `${Q("alpha")}|${C("alpha")}` && o.x.dialogs[0].o.join() === "Yes,No,Skip,Stop asking" && worked(o.a).length === 1 &&
           worked(o.a)[0].endsWith(" | looks right"), `once: ${JSON.stringify(o.x.dialogs)} ${worked(o.a)}`);
    const t = cases.two;
    assert(titles(t.x).join("|") === `${Q("alpha")}|${C("alpha")}|${Q("beta")}` && worked(t.a).length === 1 && !worked(t.a, "beta").length, `two: ${titles(t.x)}`);
    const j = cases.job;
    assert(cases.jobBefore === 0 && titles(j.x).join("|") === `${Q("alpha")}|${C("alpha")}` && opens(j.a).length === 1 &&
           /^problem: the job's output is empty$/m.test(opens(j.a)[0]) && j.pi.sent.length === 1 && j.pi.sent[0].o.deliverAs === "nextTurn" && !j.pi.sent[0].o.triggerTurn &&
           j.pi.sent[0].m.customType === "molagent-feedback" && /complete \S+ --type <type>/.test(j.pi.sent[0].m.content), `job: ${cases.jobBefore} ${titles(j.x)} ${JSON.stringify(j.pi.sent)}`);
    assert(!cases.read.x.dialogs.length && !cases.print.x.dialogs.length && !existsSync(log(cases.print.a)), "a question for a SKILL.md read or in print mode");
    const ot = cases.other;
    assert(cases.otherOpen === 0 && cases.otherAborted === 0 && titles(ot.x).join("|") === Q("alpha") && !existsSync(log(ot.a)), `other dialog, aborted, Escape: ${titles(ot.x)}`);
    const s = cases.stop;
    const sj = JSON.parse(read(join(s.a, "molagent.json")));
    assert(titles(s.x).join("|") === Q("alpha") && sj.feedback?.ask === false && s.x.notes.some(n => /no more questions after a skill's work: feedback\.ask is false/.test(n)) &&
           !existsSync(log(s.a)), `stop: ${titles(s.x)} ${JSON.stringify(sj)} ${s.x.notes}`);
    assert(o.x.dialogs.every(d => d.op?.timeout === AS.ASK_TIMEOUT_MS) && AS.ASK_TIMEOUT_MS === 300000, `the default timeout: ${JSON.stringify(o.x.dialogs.map(d => d.op))}`);
    const tm = cases.timeout, ti = cases.timeoutInput;
    assert(titles(tm.x).join("|") === Q("alpha") && tm.x.dialogs[0].op.timeout === 150 && tm.x.waited.length === 1 && !existsSync(log(tm.a)) &&
           tm.entries.map(e => `${e.data.skill}:${e.data.answer}`).join() === "alpha:Skip", `timeout at the select: ${titles(tm.x)} ${JSON.stringify(tm.entries)}`);
    assert(titles(ti.x).join("|") === `${Q("alpha")}|${C("alpha")}` && ti.x.waited.length === 1 && worked(ti.a).length === 1 && worked(ti.a)[0].endsWith(" | -"),
           `timeout at the input: ${titles(ti.x)} ${worked(ti.a)}`);
    return "once 2 dialogs (timeout 300 s each); two skills 3; job 0 then 2 and a message for the next prompt (no turn); read 0; print 0; other dialog 0, stopped run 0, then Escape 1; stop 1 then 0; the select timed out: Skip, nothing kept; the input timed out: a worked line with no comment";
  });
  check("A159", "a reload in the same task: the skills asked are read back from the session's entries (molagent-asked), so a skill is not asked twice; the others are", () => {
    const r = cases.reload;
    assert(titles(r.x).join("|") === AS.QUESTION("alpha") && titles(r.x2).join("|") === `${AS.QUESTION("beta")}|${AS.COMMENT("beta")}` &&
           r.entries.map(e => `${e.data.skill}:${e.data.answer}`).join() === "alpha:Skip,beta:Yes", `reload: ${titles(r.x)} / ${titles(r.x2)} / ${JSON.stringify(r.entries)}`);
    return "alpha asked before the reload, beta after; alpha not again";
  });

  rmSync(T, { recursive: true, force: true });
  for (const [k, v] of Object.entries(saved)) if (v === undefined) delete process.env[k]; else process.env[k] = v;
}
