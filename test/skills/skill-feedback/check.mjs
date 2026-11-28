// skill-feedback: one check per fixed problem (the problem id is in each description).
import { mkdirSync, writeFileSync, readFileSync, existsSync, readdirSync, rmSync, realpathSync, unlinkSync,
  chmodSync } from "node:fs";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const SCRIPT = join(PKG, "skills", "skill-feedback", "scripts", "skill_feedback.py");
const SK = "skill-feedback";
const root = tempDir("feedback");
const log = join(root, "log");
const pkg = join(root, "pkg");
mkdirSync(join(pkg, "skills", SK), { recursive: true });
writeFileSync(join(pkg, "skills", SK, "SKILL.md"), "---\nname: skill-feedback\n---\n");
writeFileSync(join(pkg, "package.json"), '{"version": "0.0.0"}');
const git = (...a) => run("git", ["-C", pkg, "-c", "user.name=t", "-c", "user.email=t@t", ...a]);
git("init", "-q"); git("add", "-A"); git("commit", "-qm", "base");

const fb = (...args) => run("python3", [SCRIPT, ...args], { MOLAGENT_FEEDBACK_DIR: log });
const add = (problem, ...extra) => fb("add", SK, "--type", "bug", "--problem", problem, "--fix", "Fix it.", ...extra);
const idOf = (out) => (out.match(/ID=(\S+)/) || [])[1];
const rec = (id, dir = log) => Object.fromEntries(readFileSync(join(dir, SK, `${id}.md`), "utf8").trim().split("\n")
  .map(l => { const i = l.indexOf(": "); return i < 0 ? [l.replace(/:$/, ""), ""] : [l.slice(0, i), l.slice(i + 2)]; }));
// a log of its own for each later check
const logOf = (name) => join(root, name);
const fbIn = (dir, ...args) => run("python3", [SCRIPT, ...args], { MOLAGENT_FEEDBACK_DIR: dir });
const addIn = (dir, problem, ...extra) => fbIn(dir, "add", SK, "--type", "bug", "--problem", problem, "--fix", "Fix it.", ...extra);
// n copies of one command, all started at the same moment
const together = (dir, n, args) => {
  const t = Date.now() / 1000 + 1.5;
  const code = `import time,sys,runpy; time.sleep(max(0, ${t} - time.time())); sys.argv = sys.argv[1:]; ` +
    `runpy.run_path(sys.argv[0], run_name="__main__")`;
  return Promise.all(Array.from({ length: n }, () => new Promise(res => {
    const p = spawn("python3", ["-c", code, SCRIPT, ...args], { env: { ...process.env, MOLAGENT_FEEDBACK_DIR: dir } });
    let out = "", err = "";
    p.stdout.on("data", d => { out += d; });
    p.stderr.on("data", d => { err += d; });
    p.on("close", c => res({ code: c, out, err }));
  })));
};
// a process started now: its output, its end time, and a promise for the line "held"
const started = (args, env = {}) => {
  const p = spawn("python3", args, { env: { ...process.env, ...env } });
  const r = { out: "", end: null, code: null };
  r.ready = new Promise(res => p.stdout.on("data", d => { r.out += d; if (r.out.includes("held")) res(); }));
  r.done = new Promise(res => p.on("close", c => { r.end = Date.now(); r.code = c; res(); }));
  return r;
};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const HOLD = "import fcntl,os,sys,time\nfd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)\n" +
  "fcntl.flock(fd, fcntl.LOCK_EX)\nprint('held', flush=True)\ntime.sleep(float(sys.argv[2]))\n";
// the script run with one change: python code run first (fcntl hidden, secrets.token_hex forced)
const fbWith = (dir, pre, ...args) => run("python3", ["-c", `${pre}\nimport runpy, sys\nsys.argv = sys.argv[1:]\n` +
  "runpy.run_path(sys.argv[0], run_name='__main__')", SCRIPT, ...args], { MOLAGENT_FEEDBACK_DIR: dir });
const forced = (hexes) => `import secrets\n_seq = ${JSON.stringify(hexes)}\n_orig = secrets.token_hex\n` +
  "secrets.token_hex = lambda n=None: _seq.pop(0) if n == 2 and _seq else _orig(n)";

try {
  const a1 = idOf(add("First problem.").out);
  check("skill-feedback-1", "0fe3: add stores date and time with the UTC offset", () => {
    assert(/^\d{4}-\d\d-\d\dT\d\d:\d\d[+-]\d{4}$/.test(rec(a1).first), `first is ${rec(a1).first}`);
  });
  check("skill-feedback-2", "3181: add --found test is stored", () => {
    const id = idOf(add("Second problem.", "--found", "test").out);
    assert(rec(id).found === "test", `found is ${rec(id).found}`);
  });
  check("skill-feedback-3", "0851: a value over its limit is refused, not cut", () => {
    const r = add("x".repeat(401));
    assert(r.code === 2 && r.err.includes("limit is 400"), `exit ${r.code}: ${r.err}`);
  });
  check("skill-feedback-4", "9e8b: INDEX.md of the skill and of the log list the records", () => {
    assert(readFileSync(join(log, SK, "INDEX.md"), "utf8").includes(a1), "skill INDEX.md lacks the record");
    assert(readFileSync(join(log, "INDEX.md"), "utf8").includes(SK), "log INDEX.md lacks the skill");
  });
  check("skill-feedback-5", "3006: fixed needs --ids of logged problems", () => {
    const none = fb("fixed", SK, "--change", "c", "--error", "e", "--package", pkg);
    assert(none.code === 2 && none.err.includes("--ids is required"), `no ids: exit ${none.code}`);
    const bad = fb("fixed", SK, "--change", "c", "--ids", "20991231-nobody-0000", "--package", pkg);
    assert(bad.code === 2 && bad.err.includes("no logged problem"), `unknown id: exit ${bad.code}`);
    const ok = fb("fixed", SK, "--change", "c", "--ids", a1, "--package", pkg);
    assert(ok.code === 0 && ok.out.includes("STATE=FIX_ADDED"), `logged id: exit ${ok.code}`);
  });
  git("add", "-A"); git("commit", "-qm", "fix");
  fb("summary", "--package", pkg);
  check("skill-feedback-6", "b644: close --reason verified needs a fixed problem and a proof, and stores it", () => {
    assert(rec(a1).status === "fixed", `status is ${rec(a1).status}`);
    assert(fb("close", a1, "--reason", "verified").code === 2, "closed without proof");
    const r = fb("close", a1, "--reason", "verified", "--proof", "Check 6 passes.");
    assert(r.code === 0 && rec(a1).proof === "Check 6 passes." && rec(a1).closed.startsWith("verified "),
      `exit ${r.code}, record ${JSON.stringify(rec(a1))}`);
  });
  check("skill-feedback-8", "62ae, 560c: check <skill> reports only that skill", () => {
    mkdirSync(join(log, "other"), { recursive: true });
    writeFileSync(join(log, "other", "stray.txt"), "x");
    const one = fb("check", SK, "--package", pkg);
    const all = fb("check", "--package", pkg);
    rmSync(join(log, "other"), { recursive: true, force: true });
    assert(one.code === 0 && one.out.includes("STATE=CLEAN"), `check ${SK}: exit ${one.code}: ${one.out}${one.err}`);
    assert(!one.out.includes("other"), `check ${SK} reports another folder: ${one.out}`);
    assert(all.code === 6 && all.out.includes("other"), `check of all misses the stray folder: ${all.out}`);
    const typo = fb("check", "no-such-skill", "--package", pkg);
    assert(typo.code === 2, `check of an unknown skill: exit ${typo.code}`);
  });
  check("skill-feedback-7", "06eb: check lists stale entries (exit 6), --repair repairs old records losslessly", () => {
    const old = "id: 20261101-old-0001\nskill: " + SK + "\ntype: bug\nstatus: open\nseen: 1\nfirst: 2026-11-01\n" +
      "last: 2026-11-01\nuser: u\nmodel: m\nversion: v\nproject: /p\ncommand:\nerror:\nproblem: Old record.\nfix: f\n" +
      "fixed_by:\nclosed:\n";
    writeFileSync(join(log, SK, "20261101-old-0001.md"), old);
    writeFileSync(join(log, SK, "stray.txt"), "x");
    const r = fb("check", "--package", pkg);
    assert(r.code === 6 && r.out.includes("fields missing") && r.out.includes("stray.txt: not a record"), r.out);
    rmSync(join(log, SK, "stray.txt"));
    const f = fb("check", "--repair", "--package", pkg);
    const after = rec("20261101-old-0001");
    assert(after.problem === "Old record." && after.first === "2026-11-01" && after.found === "use" && "proof" in after,
      JSON.stringify(after));
    assert(!f.out.split("\n").some(l => l.startsWith("OLD ") || l.startsWith("INDEX ")), f.out);
  });
  check("skill-feedback-9", "3d72: close --reason verified works right after fixed, with no summary between", () => {
    const id = idOf(add("Ninth problem.").out);
    assert(fb("fixed", SK, "--change", "ninth change", "--ids", id, "--package", pkg).code === 0, "fixed failed");
    git("add", "-A"); git("commit", "-qm", "fix 9");
    const r = fb("close", id, "--reason", "verified", "--proof", "Check 9 passes.", "--package", pkg);
    assert(r.code === 0 && rec(id).status === "closed" && rec(id).fixed_by.startsWith("F-"),
      `exit ${r.code}: ${r.err} ${JSON.stringify(rec(id))}`);
  });
  check("skill-feedback-10", "e8d9, 560c: the check option is --repair; --fix is refused", () => {
    const r = fb("check", "--repair", "--package", pkg);
    assert([0, 6].includes(r.code) && /STATE=(CLEAN|STALE)/.test(r.out), `check --repair: exit ${r.code}: ${r.err}`);
    const f = fb("check", "--fix", "--package", pkg);
    assert(f.code === 2 && f.err.includes("--fix"), `check --fix: exit ${f.code}`);
  });

  const lc = logOf("c11");
  const one = idOf(addIn(lc, "Seen by eight at once.").out);
  const seen8 = await together(lc, 8, ["seen", one]);
  const add8 = await together(lc, 8, ["add", SK, "--type", "bug", "--problem", "Added by eight at once.", "--fix", "F."]);
  check("skill-feedback-11", "74d5: eight seen and eight add at the same moment: no crash, no lost count, one record", () => {
    assert(seen8.every(r => r.code === 0 && r.out.includes("STATE=SEEN")), seen8.map(r => r.code + r.err).join(" | "));
    assert(rec(one, lc).seen === "9", `seen is ${rec(one, lc).seen}, not 9`);
    const logged = add8.filter(r => r.code === 0 && r.out.includes("STATE=LOGGED")).length;
    const dup = add8.filter(r => r.code === 3 && r.out.includes("STATE=DUPLICATE")).length;
    const files = readdirSync(join(lc, SK)).filter(f => f !== "INDEX.md");
    assert(logged === 1 && dup === 7 && files.length === 2, `LOGGED ${logged}, DUPLICATE ${dup}, files ${files}`);
    const c = fbIn(lc, "check", SK, "--package", pkg);
    assert(c.code === 0, `check after the race: ${c.out}`);
  });

  check("skill-feedback-12", "9a3d: check <skill> and check change no record, of that skill or another", () => {
    const l = logOf("c12");
    const mine = idOf(addIn(l, "A problem of this skill.").out);
    const other = idOf(fbIn(l, "add", "wrap-unwrap", "--type", "bug", "--problem", "A problem of another skill.",
      "--fix", "F.").out);
    mkdirSync(join(pkg, "skills", "wrap-unwrap"), { recursive: true });
    writeFileSync(join(pkg, "skills", "wrap-unwrap", "SKILL.md"), "---\nname: wrap-unwrap\n---\n");
    writeFileSync(join(pkg, "skills", "wrap-unwrap", "fixes.md"), "# Fixes: wrap-unwrap\n\n" +
      "| fix | date | problem ids | error removed | change |\n|---|---|---|---|---|\n" +
      `| F-${other.slice(0, 8)}-abcd | ${other.slice(0, 4)}-${other.slice(4, 6)}-${other.slice(6, 8)} | ${other} |  | c |\n`);
    git("add", "-A"); git("commit", "-qm", "fix of the other skill");
    const otherFile = join(l, "wrap-unwrap", `${other}.md`);
    const before = readFileSync(otherFile, "utf8");
    const one = fbIn(l, "check", SK, "--package", pkg);
    assert(readFileSync(otherFile, "utf8") === before, `check ${SK} rewrote ${other}`);
    const all = fbIn(l, "check", "--package", pkg);
    assert(readFileSync(otherFile, "utf8") === before, `check rewrote ${other}`);
    assert(all.code === 6 && all.out.includes(`STALE ${other}: fixed by F-${other.slice(0, 8)}-abcd, not verified`), all.out);
    assert(one.code === 0 && rec(mine, l).status === "open", `check ${SK}: ${one.out}`);
  });

  check("skill-feedback-13", "ed92: a record edited by hand: no crash, every line kept, each odd line listed", () => {
    const l = logOf("c13");
    const id = idOf(addIn(l, "Edited by hand.").out);
    const p = join(l, SK, `${id}.md`);
    writeFileSync(p, readFileSync(p, "utf8").replace("problem: Edited by hand.", "problem: Edited by hand.\n  second line")
      .replace("seen: 1", "seen: two") + "note: keep this\n");
    const noSkill = join(l, SK, "20261127-hand-0001.md");
    writeFileSync(noSkill, readFileSync(p, "utf8").replace(/^skill: .*\n/m, "").replace(id, "20261127-hand-0001"));
    const s = fbIn(l, "summary", SK, "--package", pkg);
    assert(s.code === 0, `summary: exit ${s.code}: ${s.err}`);
    const c = fbIn(l, "check", SK, "--package", pkg);
    for (const want of ["seen is 'two'", "unknown field 'note'", "problem runs over more than one line", "no skill line"]) {
      assert(c.code === 6 && c.out.includes(want), `check lacks "${want}": ${c.out}${c.err}`);
    }
    const r = fbIn(l, "check", SK, "--repair", "--package", pkg);
    assert([0, 6].includes(r.code), `check --repair: exit ${r.code}: ${r.err}`);
    writeFileSync(p, readFileSync(p, "utf8").replace("seen: two", "seen: 2"));
    assert(fbIn(l, "seen", id).code === 0, "seen failed");
    const text = readFileSync(p, "utf8");
    assert(text.includes("note: keep this\n") && text.includes("problem: Edited by hand.\n  second line\n") &&
      /seen: 3\n/.test(text), text);
  });

  check("skill-feedback-14", "5bca: close needs a proof for every reason, and checks the checks and commits it names", () => {
    const l = logOf("c14");
    mkdirSync(join(pkg, "test", "skills", SK), { recursive: true });
    writeFileSync(join(pkg, "test", "skills", SK, "check.mjs"), 'check("skill-feedback-1", "0000: another problem", () => {});\n');
    git("add", "-A"); git("commit", "-qm", "checks");
    const sha = git("rev-parse", "--short", "HEAD").out.trim();
    const n = idOf(addIn(l, "Closed without a reason.").out);
    assert(fbIn(l, "close", n, "--reason", "not-a-problem", "--package", pkg).code === 2, "not-a-problem without proof");
    assert(fbIn(l, "close", n, "--reason", "duplicate", "--proof", "Same as before.", "--package", pkg).code === 2,
      "duplicate without the other id");
    const f = idOf(addIn(l, "Fixed and checked.").out);
    assert(fbIn(l, "fixed", SK, "--change", "c14", "--ids", f, "--package", pkg).code === 0, "fixed failed");
    git("add", "-A"); git("commit", "-qm", "fix 14");
    for (const proof of ["Permanent check skill-feedback-99 passes.", "Permanent check skill-feedback-1 passes.",
      "It works in commit deadbee."]) {
      const r = fbIn(l, "close", f, "--reason", "verified", "--proof", proof, "--package", pkg);
      assert(r.code === 2, `close verified with proof "${proof}": exit ${r.code}`);
    }
    const ok = fbIn(l, "close", f, "--reason", "verified", "--proof", `It works in commit ${sha}.`, "--package", pkg);
    assert(ok.code === 0, `close with a commit that exists: ${ok.err}`);
    const p = join(l, SK, `${f}.md`);
    writeFileSync(p, readFileSync(p, "utf8").replace(/^closed: .*$/m, "closed: fixed-it"));
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(c.code === 6 && c.out.includes(`STALE ${f}: closed is 'fixed-it'`), c.out);
  });

  check("skill-feedback-15", "93b6: a closed problem that happens again is found by add; not-a-problem opens again", () => {
    const l = logOf("c15");
    const v = idOf(addIn(l, "Fixed, then back.").out);
    fbIn(l, "fixed", SK, "--change", "c15", "--ids", v, "--package", pkg);
    git("add", "-A"); git("commit", "-qm", "fix 15");
    assert(fbIn(l, "close", v, "--reason", "verified", "--proof", "Checked.", "--package", pkg).code === 0, "close failed");
    const again = addIn(l, "Fixed, then back.");
    assert(again.code === 3 && again.out.includes(`STATE=DUPLICATE ID=${v}`), `add again: exit ${again.code}: ${again.out}`);
    assert(fbIn(l, "seen", v).out.includes("STATE=CAME_BACK"), "seen after verified");
    const nap = idOf(addIn(l, "Not a problem, then again.").out);
    fbIn(l, "close", nap, "--reason", "not-a-problem", "--proof", "Works as it should.", "--package", pkg);
    const s = fbIn(l, "seen", nap);
    assert(s.out.includes(`STATE=SEEN ID=${nap} SEEN=2`) && rec(nap, l).status === "open", `${s.out} ${rec(nap, l).status}`);
  });

  check("skill-feedback-16", "9389: check lists an open problem that a check names and no fixes.md row does", () => {
    const l = logOf("c16");
    const id = idOf(addIn(l, "Fixed without a fixes.md row.").out);
    writeFileSync(join(pkg, "test", "skills", SK, "check.mjs"),
      `check("skill-feedback-1", "${id.slice(-4)}: the fix", () => {});\n`);
    git("add", "-A"); git("commit", "-qm", "fix 16 without its row");
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(c.code === 6 && c.out.includes(`STALE ${id}: open, but check skill-feedback-1 names it`), c.out);
  });

  check("skill-feedback-17", "9cbb: import of a missing file or of a value outside the lists is refused", () => {
    const l = logOf("c17");
    const m = fbIn(l, "import", join(root, "no_such.export"));
    assert(m.code === 2 && m.err.startsWith("ERROR: cannot read"), `missing file: exit ${m.code}: ${m.err}`);
    const bad = join(root, "bad.export");
    writeFileSync(bad, "# x\n\n=== 20261127-zed-0001 ===\nid: 20261127-zed-0001\nskill: skill-feedback\ntype: oops\n" +
      "status: open\nseen: 1\nfirst: 2026-11-27\nlast: 2026-11-27\nproblem: P.\nfix: F.\n");
    const b = fbIn(l, "import", bad);
    assert(b.code === 2 && !existsSync(join(l, SK, "20261127-zed-0001.md")), `type oops: exit ${b.code}`);
  });

  check("skill-feedback-18", "4b1c: a check(...) text inside a string of check.mjs is not read as a check", () => {
    const l = logOf("c18");
    const id = idOf(addIn(l, "Named by a real check.").out);
    writeFileSync(join(pkg, "test", "skills", SK, "check.mjs"),
      `  check("skill-feedback-2", "${id.slice(-4)}: the real check", () => {});\n` +
      `  writeFileSync(p, 'check("skill-feedback-2", "0000: a string", () => {});');\n`);
    assert(fbIn(l, "fixed", SK, "--change", "c18", "--ids", id, "--package", pkg).code === 0, "fixed failed");
    git("add", "-A"); git("commit", "-qm", "fix 18");
    const r = fbIn(l, "close", id, "--reason", "verified", "--proof", "Permanent check skill-feedback-2 passes.",
      "--package", pkg);
    assert(r.code === 0, `close: exit ${r.code}: ${r.err}`);
  });

  check("skill-feedback-19", "3346: seen, close and check --repair keep every line of a hand-edited record, except the lines they set", () => {
    const l = logOf("c19");
    const id = idOf(addIn(l, "Kept byte for byte.").out);
    const p = join(l, SK, `${id}.md`);
    const text = ("free text above the fields\n" + readFileSync(p, "utf8"))
      .replace("problem: Kept byte for byte.\n", "problem: Kept byte for byte.\n  and a second line\nnote: kept\n")
      .replace("fixed_by: \n", "fixed_by:\n\n").replace(/^found: use\n/m, "").replace(/\n/g, "\r\n");
    writeFileSync(p, text);
    const lost = (sets) => text.split("\r\n").filter(x => x && !sets.some(k => x.startsWith(k + ":")))
      .filter(x => !readFileSync(p, "utf8").split("\r\n").includes(x));
    assert(fbIn(l, "check", SK, "--repair", "--package", pkg).code === 6, "check --repair");
    const repaired = readFileSync(p, "utf8");
    assert(repaired === text.replace("type: bug\r\n", "type: bug\r\nfound: use\r\n"), `--repair changed more: ${repaired}`);
    assert(fbIn(l, "seen", id).code === 0 && lost(["seen", "last", "version"]).length === 0, `seen lost ${lost(["seen", "last", "version"])}`);
    assert(fbIn(l, "close", id, "--reason", "not-a-problem", "--proof", "Kept.", "--package", pkg).code === 0, "close");
    assert(lost(["seen", "last", "version", "status", "closed", "proof"]).length === 0 &&
      readFileSync(p, "utf8").startsWith("free text above the fields\r\n"), readFileSync(p, "utf8"));
    const q = join(l, SK, "20261127-hand-0002.md");
    writeFileSync(q, readFileSync(p, "utf8").replace(/^skill: .*\r\n/m, "").replace(id, "20261127-hand-0002"));
    const before = readFileSync(q, "utf8");
    const s = fbIn(l, "seen", "20261127-hand-0002"), c = fbIn(l, "close", "20261127-hand-0002", "--reason",
      "not-a-problem", "--proof", "No.", "--package", pkg);
    assert(s.code === 2 && c.code === 2 && readFileSync(q, "utf8") === before, `no skill line: seen ${s.code}, close ${c.code}`);
  });

  const l20 = logOf("c20");
  const id20 = idOf(addIn(l20, "Lock file removed while waiting.").out);
  const lock20 = join(realpathSync(root), "c20.lock");
  const holder = started(["-c", HOLD, lock20, "3"]);
  await holder.ready;
  const waiter = started([SCRIPT, "seen", id20], { MOLAGENT_FEEDBACK_DIR: l20 });
  await sleep(1500);
  unlinkSync(lock20);
  const second = started(["-c", HOLD, lock20, "3"]);
  await second.ready;
  await Promise.all([holder.done, waiter.done, second.done]);
  const probe = run("python3", ["-c", "import importlib.util, os, sys\n" +
    "spec = importlib.util.spec_from_file_location('sf', sys.argv[1]); sf = importlib.util.module_from_spec(spec)\n" +
    "spec.loader.exec_module(sf); sf.lock_log(); os.remove(sf.LOCK['path'])\n" +
    "try:\n    sf.replace_file(os.path.join(sys.argv[2], 'probe.txt'), 'x'); print('WROTE')\n" +
    "except sf.Usage as e:\n    print('REFUSED', e)", SCRIPT, root], { MOLAGENT_FEEDBACK_DIR: logOf("c20b") });
  check("skill-feedback-20", "99b5: a command waiting on a removed lock file locks the new one; a command whose lock file is removed writes nothing", () => {
    assert(waiter.code === 0 && waiter.end >= second.end - 300, `seen ended ${second.end - waiter.end} ms before the new lock was free`);
    assert(rec(id20, l20).seen === "2", `seen is ${rec(id20, l20).seen}`);
    assert(probe.out.startsWith("REFUSED") && !existsSync(join(root, "probe.txt")), `holder: ${probe.out}${probe.err}`);
  });

  check("skill-feedback-21", "55bc: a temporary file left by a stopped command is listed, and check --repair removes it", () => {
    const l = logOf("c21");
    const id = idOf(addIn(l, "Temporary file left.").out);
    const t = join(l, SK, `${id}.md.0123abcd.tmp`);
    writeFileSync(t, "half");
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(c.code === 6 && c.out.includes(`TMP ${SK}/${id}.md.0123abcd.tmp: left by a command that stopped`), c.out);
    const r = fbIn(l, "check", SK, "--repair", "--package", pkg);
    assert(!existsSync(t) && r.out.includes("STATE=CLEAN"), `after --repair: ${existsSync(t)} ${r.out}`);
  });

  check("skill-feedback-22", "6bea: a command that runs without the lock says so", () => {
    const l = logOf("c22");
    addIn(l, "No fcntl.");
    const r = fbWith(l, "import sys\nsys.modules['fcntl'] = None", "summary", SK);
    assert(r.code === 0 && r.err.includes("WARNING:") && r.err.includes("without the lock"), `exit ${r.code}: ${r.err}`);
  });

  check("skill-feedback-23", "4a8d: on a log it cannot write, check, export and summary read it; a write ends with exit 2, not a traceback", () => {
    const dir = join(root, "c23");
    const l = join(dir, "log");
    const id = idOf(addIn(l, "Read only.").out);
    const tree = (mode) => { for (const d of [dir, l, join(l, SK)]) chmodSync(d, mode); };
    try {
      chmodSync(join(l, SK), 0o555); chmodSync(l, 0o555);
      const w = fbIn(l, "seen", id);
      assert(w.code === 2 && w.err.startsWith("ERROR: cannot write") && !w.err.includes("Traceback"), `log read-only, seen: ${w.code} ${w.err}`);
      const s1 = fbIn(l, "summary");
      assert(s1.code === 0 && s1.out.includes(id) && s1.err.includes("WARNING: cannot write the log"), `log read-only, summary: ${s1.code} ${s1.err}`);
      chmodSync(join(l + ".lock"), 0o444); chmodSync(dir, 0o555);
      const s = fbIn(l, "summary"), c = fbIn(l, "check", "--package", pkg);
      const e = fbIn(l, "export", "--out", join(root, "c23.export"));
      assert(s.code === 0 && s.out.includes(id) && s.err.includes("WARNING: cannot"), `summary: ${s.code} ${s.err}`);
      assert([0, 6].includes(c.code) && e.code === 0, `check ${c.code} ${c.err}, export ${e.code} ${e.err}`);
      const a = fbIn(l, "seen", id);
      assert(a.code === 2 && a.err.includes("cannot open the lock file"), `log and parent read-only, seen: ${a.code} ${a.err}`);
    } finally {
      tree(0o755); chmodSync(join(l + ".lock"), 0o644);
    }
  });

  check("skill-feedback-24", "08b2: seen on a record closed as duplicate counts on the record its proof names", () => {
    const l = logOf("c24");
    const orig = idOf(addIn(l, "The original record.").out);
    const dup = idOf(addIn(l, "The same problem in other words.").out);
    assert(fbIn(l, "close", dup, "--reason", "duplicate", "--proof", `Same as ${orig}.`, "--package", pkg).code === 0, "close");
    const s = fbIn(l, "seen", dup);
    assert(s.out.includes(`STATE=SEEN ID=${orig} SEEN=2`) && rec(dup, l).status === "closed", `${s.out} ${rec(dup, l).status}`);
  });

  check("skill-feedback-25", "af3c: a close that is refused writes nothing", () => {
    const l = logOf("c25");
    const id = idOf(addIn(l, "Refused close.").out);
    assert(fbIn(l, "fixed", SK, "--change", "c25", "--ids", id, "--package", pkg).code === 0, "fixed");
    git("add", "-A"); git("commit", "-qm", "fix 25");
    const before = readFileSync(join(l, SK, `${id}.md`), "utf8"), index = readFileSync(join(l, SK, "INDEX.md"), "utf8");
    const c = fbIn(l, "close", id, "--reason", "verified", "--package", pkg);
    assert(c.code === 2 && readFileSync(join(l, SK, `${id}.md`), "utf8") === before &&
      readFileSync(join(l, SK, "INDEX.md"), "utf8") === index, `exit ${c.code}; record or INDEX.md written`);
  });

  check("skill-feedback-26", "56fb: words that only look like a commit or a check pass; a commit marked so must exist", () => {
    const l = logOf("c26");
    const a = idOf(addIn(l, "Proof words one.").out), b = idOf(addIn(l, "Proof words two.").out);
    const ok = fbIn(l, "close", a, "--reason", "not-a-problem", "--proof",
      "The defaced input, cafebabe and md5 3f2a9c1e of opls-pipeline-2026 read right.", "--package", pkg);
    assert(ok.code === 0, `plain words refused: ${ok.err}`);
    const bad = fbIn(l, "close", b, "--reason", "not-a-problem", "--proof", "It works in the package (deadbee).",
      "--package", pkg);
    assert(bad.code === 2 && bad.err.includes("commit deadbee"), `marked commit accepted: exit ${bad.code}`);
  });

  check("skill-feedback-27", "ae88: an export that holds one record twice imports as one record, the second block updating it", () => {
    const l = logOf("c27");
    const id = idOf(addIn(l, "Imported twice.").out);
    const e = join(root, "c27.export");
    fbIn(l, "export", "--all", "--out", e);
    const t = readFileSync(e, "utf8");
    writeFileSync(e, t + t.slice(t.indexOf("\n=== ")).replace("seen: 1\n", "seen: 5\n"));
    const r = fbIn(logOf("c27b"), "import", e);
    assert(r.out.includes("STATE=IMPORTED NEW=1 UPDATED=1") && rec(id, logOf("c27b")).seen === "5", `${r.out} seen ${rec(id, logOf("c27b")).seen}`);
  });

  check("skill-feedback-28", "2597: summary shows an unreadable or empty record as not readable, and its totals agree", () => {
    const l = logOf("c28");
    addIn(l, "A good record.");
    writeFileSync(join(l, SK, "20261127-hand-0003.md"), "");
    writeFileSync(join(l, SK, "20261127-hand-0004.md"), Buffer.from("id: 20261127-hand-0004\nproblem: caf\xe9\n", "latin1"));
    const s = fbIn(l, "summary", SK);
    const open = (s.out.match(/open=(\d+)/) || [])[1], total = (s.out.match(/OPEN=(\d+)/) || [])[1];
    assert(s.code === 0 && !s.out.includes("None") && (s.out.match(/not readable/g) || []).length === 2 && open === total,
      `exit ${s.code}: ${s.out}`);
  });

  check("skill-feedback-29", "f650: add and fixed take ids no record or fix holds; check lists an id two records hold; seen and close need --skill then", () => {
    const l = logOf("c29");
    const one = idOf(fbWith(l, forced(["abcd"]), "add", SK, "--type", "bug", "--problem", "First of a forced id.", "--fix", "F.").out);
    const two = idOf(fbWith(l, forced(["abcd", "beef"]), "add", "wrap-unwrap", "--type", "bug", "--problem",
      "Second of a forced id.", "--fix", "F.").out);
    assert(one.endsWith("-abcd") && two.endsWith("-beef"), `ids ${one} ${two}`);
    const fx = join(pkg, "skills", "wrap-unwrap", "fixes.md");
    writeFileSync(fx, readFileSync(fx, "utf8") + `| F-${one.slice(0, 8)}-abcd | 2026-11-27 | ${two} |  | c |\n`);
    const f = fbWith(l, forced(["abcd", "beef"]), "fixed", SK, "--change", "c29", "--ids", one, "--package", pkg);
    assert(f.out.includes(`FIX=F-${one.slice(0, 8)}-beef`), `fixed: ${f.out}${f.err}`);
    const clash = join(l, "wrap-unwrap", `${one}.md`);
    writeFileSync(clash, readFileSync(join(l, SK, `${one}.md`), "utf8").replace(`skill: ${SK}`, "skill: wrap-unwrap"));
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(c.code === 6 && c.out.includes(`STALE ${one}: 2 records have this id`), c.out);
    const s = fbIn(l, "seen", one);
    assert(s.code === 2 && rec(one, l).seen === "1" && readFileSync(clash, "utf8").includes("seen: 1\n"), `seen without --skill: ${s.code}`);
    const t = fbIn(l, "seen", one, "--skill", "wrap-unwrap");
    assert(t.code === 0 && rec(one, l).seen === "1" && readFileSync(clash, "utf8").includes("seen: 2\n"), `seen --skill: ${t.code} ${t.err}`);
    const x = fbIn(l, "close", one, "--reason", "not-a-problem", "--proof", "Test.", "--skill", SK, "--package", pkg);
    assert(x.code === 0 && rec(one, l).status === "closed" && readFileSync(clash, "utf8").includes("status: open\n"), `close --skill: ${x.err}`);
  });

  check("skill-feedback-30", "b6ea: summary, check and export on a log that does not exist create nothing", () => {
    const dir = join(root, "c30");
    mkdirSync(dir);
    const l = join(dir, "none", "log");
    const r = [fbIn(l, "summary"), fbIn(l, "check", "--package", pkg), fbIn(l, "export", "--out", join(root, "c30.export"))];
    assert(r.every(x => x.code === 0) && readdirSync(dir).length === 0, `exits ${r.map(x => x.code)}; made ${readdirSync(dir)}`);
  });

  check("skill-feedback-31", "9965: import of an export of the same log works while two records of two skills share an id", () => {
    const l = logOf("c31");
    const id = idOf(addIn(l, "Shared id.").out);
    mkdirSync(join(l, "wrap-unwrap"), { recursive: true });
    writeFileSync(join(l, "wrap-unwrap", `${id}.md`), readFileSync(join(l, SK, `${id}.md`), "utf8")
      .replace(`skill: ${SK}`, "skill: wrap-unwrap"));
    const e = join(root, "c31.export");
    assert(fbIn(l, "export", "--all", "--out", e).code === 0, "export");
    const r = fbIn(l, "import", e);
    assert(r.code === 0 && r.out.includes("STATE=IMPORTED NEW=0 UPDATED=2"), `import: exit ${r.code}: ${r.out}${r.err}`);
    const other = join(logOf("c31b"), "wrap-unwrap");
    mkdirSync(other, { recursive: true });
    writeFileSync(join(other, `${id}.md`), readFileSync(join(l, "wrap-unwrap", `${id}.md`), "utf8"));
    writeFileSync(e, readFileSync(e, "utf8").split("\n=== ").filter(b => !b.includes("skill: wrap-unwrap")).join("\n=== "));
    const x = fbIn(logOf("c31b"), "import", e);
    assert(x.code === 2 && x.err.includes("is already the id of"), `import of an id held by another skill only: exit ${x.code}`);
  });

  check("skill-feedback-32", "c8c5: a command whose lock file is removed says that the files written before stay", () => {
    const probe = run("python3", ["-c", "import importlib.util, os, sys\n" +
      "spec = importlib.util.spec_from_file_location('sf', sys.argv[1]); sf = importlib.util.module_from_spec(spec)\n" +
      "spec.loader.exec_module(sf); sf.lock_log(); os.remove(sf.LOCK['path'])\n" +
      "try:\n    sf.replace_file(os.path.join(sys.argv[2], 'probe32.txt'), 'x'); print('WROTE')\n" +
      "except sf.Usage as e:\n    print('REFUSED', e)", SCRIPT, root], { MOLAGENT_FEEDBACK_DIR: logOf("c32") });
    assert(probe.out.startsWith("REFUSED") && probe.out.includes("the files written before it stay") &&
      probe.out.includes("look at the record before you run the command again"), `${probe.out}${probe.err}`);
  });

  check("skill-feedback-33", "251b: a free line under a field line stays where it is and does not change the field", () => {
    const l = logOf("c33");
    const id = idOf(addIn(l, "Free line under status.").out);
    const p = join(l, SK, `${id}.md`);
    writeFileSync(p, readFileSync(p, "utf8").replace("status: open\n", "status: open\na note of the user\n"));
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(!c.out.includes("status is") && c.out.includes("is not 'key: value'"), c.out);
    assert(fbIn(l, "close", id, "--reason", "not-a-problem", "--proof", "Free line test.", "--package", pkg).code === 0, "close");
    const text = readFileSync(p, "utf8");
    assert(text.includes("status: closed\na note of the user\n"), text);
  });
} finally {
  rmSync(root, { recursive: true, force: true });
}
report();
