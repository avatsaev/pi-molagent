// skill-feedback: one check per fixed problem (the problem id is in each description).
import { mkdirSync, writeFileSync, readFileSync, existsSync, readdirSync, rmSync, realpathSync, unlinkSync,
  chmodSync, symlinkSync } from "node:fs";
import { join } from "node:path";
import { createHash } from "node:crypto";
import { spawn } from "node:child_process";
import { PKG, check, assert, run, tempDir, report, skillDir, skillNames } from "../lib.mjs";

const SCRIPT = join(skillDir("skill-feedback"), "scripts", "skill_feedback.py");
const SK = "skill-feedback";
const root = tempDir("feedback");
const log = join(root, "log");
const pkg = join(root, "pkg");
mkdirSync(join(pkg, "packs", "core", "meta", SK), { recursive: true });
writeFileSync(join(pkg, "packs", "core", "meta", SK, "SKILL.md"), "---\nname: skill-feedback\n---\n");
writeFileSync(join(pkg, "package.json"), '{"version": "0.0.0"}');
const git = (...a) => run("git", ["-C", pkg, "-c", "user.name=t", "-c", "user.email=t@t", ...a]);
git("init", "-q"); git("add", "-A"); git("commit", "-qm", "base");

const fb = (...args) => run("python3", [SCRIPT, ...args], { MOLAGENT_FEEDBACK_DIR: log });
const add = (problem, ...extra) => fb("add", SK, "--type", "bug", "--problem", problem, "--fix", "Fix it.", ...extra);
const idOf = (out) => (out.match(/ID=(\S+)/) || [])[1];
// an id in its shared form (the export's and FIXES.md's): the user name as the first 6 hex of its sha256
const shared = (id) => id.replace(/^(\d{8})-([a-z0-9]+)-/, (m, d, u) => `${d}-${createHash("sha256").update(u).digest("hex").slice(0, 6)}-`);
// the file of a record: in open/ or in done/
const where = (id, dir = log, skill = SK) => [join(dir, skill, "open", `${id}.md`), join(dir, skill, "done", `${id}.md`)]
  .find(p => existsSync(p)) || join(dir, skill, "open", `${id}.md`);
const rec = (id, dir = log) => Object.fromEntries(readFileSync(where(id, dir), "utf8").trim().split("\n")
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
  const s6 = fb("summary", "--package", pkg);
  check("skill-feedback-6", "b644: a fixed problem is closed as verified with its proof; close needs a proof and stores it", () => {
    const fix = rec(a1).fixed_by;
    assert(where(a1).includes("/done/") && rec(a1).closed.startsWith("verified ") && fix.startsWith("F-") &&
      rec(a1).proof === `fixed by ${fix} in the installed package`, `${s6.out}${s6.err} ${JSON.stringify(rec(a1))}`);
    const id = idOf(add("Closed with a proof.").out);
    assert(fb("close", id, "--reason", "not-a-problem").code === 2, "closed without proof");
    const r = fb("close", id, "--reason", "not-a-problem", "--proof", "Check 6 passes.");
    assert(r.code === 0 && rec(id).proof === "Check 6 passes." && rec(id).closed.startsWith("not-a-problem "),
      `exit ${r.code}, record ${JSON.stringify(rec(id))}`);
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
    writeFileSync(join(log, SK, "open", "20261101-old-0001.md"), old);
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
  check("skill-feedback-9", "3d72: sweep closes a problem right after fixed, with no summary between", () => {
    const id = idOf(add("Ninth problem.").out);
    assert(fb("fixed", SK, "--change", "ninth change", "--ids", id, "--package", pkg).code === 0, "fixed failed");
    git("add", "-A"); git("commit", "-qm", "fix 9");
    const r = fb("sweep", "--package", pkg);
    assert(r.code === 0 && rec(id).status === "closed" && where(id).includes("/done/") && rec(id).fixed_by.startsWith("F-"),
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
    const files = readdirSync(join(lc, SK, "open"));
    assert(logged === 1 && dup === 7 && files.length === 2, `LOGGED ${logged}, DUPLICATE ${dup}, files ${files}`);
    const c = fbIn(lc, "check", SK, "--package", pkg);
    assert(c.code === 0, `check after the race: ${c.out}`);
  });

  check("skill-feedback-12", "9a3d: check <skill> and check change no record, of that skill or another", () => {
    const l = logOf("c12");
    const mine = idOf(addIn(l, "A problem of this skill.").out);
    const other = idOf(fbIn(l, "add", "wrap-unwrap", "--type", "bug", "--problem", "A problem of another skill.",
      "--fix", "F.").out);
    mkdirSync(join(pkg, "packs", "building-analysis", "structures", "wrap-unwrap"), { recursive: true });
    writeFileSync(join(pkg, "packs", "building-analysis", "structures", "wrap-unwrap", "SKILL.md"), "---\nname: wrap-unwrap\n---\n");
    writeFileSync(join(pkg, "FIXES.md"), readFileSync(join(pkg, "FIXES.md"), "utf8") +
      `| F-${other.slice(0, 8)}-abcd | ${other.slice(0, 4)}-${other.slice(4, 6)}-${other.slice(6, 8)} | wrap-unwrap | ${other} |  | c |\n`);
    git("add", "-A"); git("commit", "-qm", "fix of the other skill");
    const otherFile = join(l, "wrap-unwrap", "open", `${other}.md`);
    const before = readFileSync(otherFile, "utf8");
    const one = fbIn(l, "check", SK, "--package", pkg);
    assert(readFileSync(otherFile, "utf8") === before, `check ${SK} rewrote ${other}`);
    const all = fbIn(l, "check", "--package", pkg);
    assert(readFileSync(otherFile, "utf8") === before, `check rewrote ${other}`);
    assert(all.code === 6 && all.out.includes(`STALE ${other}: open, but FIXES.md row F-${other.slice(0, 8)}-abcd fixes it: run sweep`), all.out);
    assert(one.code === 0 && rec(mine, l).status === "open", `check ${SK}: ${one.out}`);
  });

  check("skill-feedback-13", "ed92: a record edited by hand: no crash, every line kept, each odd line listed", () => {
    const l = logOf("c13");
    const id = idOf(addIn(l, "Edited by hand.").out);
    const p = join(l, SK, "open", `${id}.md`);
    writeFileSync(p, readFileSync(p, "utf8").replace("problem: Edited by hand.", "problem: Edited by hand.\n  second line")
      .replace("seen: 1", "seen: two") + "note: keep this\n");
    const noSkill = join(l, SK, "open", "20261127-hand-0001.md");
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
    const f = idOf(addIn(l, "Closed with a proof.").out);
    for (const proof of ["Permanent check skill-feedback-99 passes.", "It works in commit deadbee."]) {
      const r = fbIn(l, "close", f, "--reason", "not-a-problem", "--proof", proof, "--package", pkg);
      assert(r.code === 2, `close with proof "${proof}": exit ${r.code}`);
    }
    const ok = fbIn(l, "close", f, "--reason", "not-a-problem", "--proof", `It works in commit ${sha}.`, "--package", pkg);
    assert(ok.code === 0, `close with a commit that exists: ${ok.err}`);
    const v = idOf(addIn(l, "Verified, its proof edited.").out);
    assert(fbIn(l, "fixed", SK, "--change", "c14", "--ids", v, "--package", pkg).code === 0, "fixed failed");
    git("add", "-A"); git("commit", "-qm", "fix 14");
    assert(fbIn(l, "sweep", "--package", pkg).code === 0 && where(v, l).includes("/done/"), "sweep");
    const pv = where(v, l), pf = where(f, l);
    writeFileSync(pv, readFileSync(pv, "utf8").replace(/^proof: .*$/m, "proof: Permanent check skill-feedback-1 passes."));
    writeFileSync(pf, readFileSync(pf, "utf8").replace(/^closed: .*$/m, "closed: fixed-it"));
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(c.code === 6 && c.out.includes(`STALE ${f}: closed is 'fixed-it'`) &&
      c.out.includes(`STALE ${v}: the proof names check skill-feedback-1, which does not name ${v.slice(-4)}`), c.out);
  });

  check("skill-feedback-15", "93b6: a closed problem that happens again is found by add; not-a-problem opens again", () => {
    const l = logOf("c15");
    const v = idOf(addIn(l, "Fixed, then back.").out);
    fbIn(l, "fixed", SK, "--change", "c15", "--ids", v, "--package", pkg);
    git("add", "-A"); git("commit", "-qm", "fix 15");
    assert(fbIn(l, "sweep", "--package", pkg).code === 0 && where(v, l).includes("/done/"), "sweep failed");
    const again = addIn(l, "Fixed, then back.");
    assert(again.code === 3 && again.out.includes(`STATE=DUPLICATE ID=${v}`), `add again: exit ${again.code}: ${again.out}`);
    assert(fbIn(l, "seen", v).out.includes("STATE=CAME_BACK") && where(v, l).includes("/open/"), "seen after verified");
    const nap = idOf(addIn(l, "Not a problem, then again.").out);
    fbIn(l, "close", nap, "--reason", "not-a-problem", "--proof", "Works as it should.", "--package", pkg);
    const s = fbIn(l, "seen", nap);
    assert(s.out.includes(`STATE=SEEN ID=${nap} SEEN=2`) && rec(nap, l).status === "open" && where(nap, l).includes("/open/"),
      `${s.out} ${rec(nap, l).status}`);
  });

  check("skill-feedback-16", "9389: check lists an open problem that a check names and no FIXES.md row does", () => {
    const l = logOf("c16");
    const id = idOf(addIn(l, "Fixed without a FIXES.md row.").out);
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
    assert(b.code === 2 && !existsSync(where("20261127-zed-0001", l)), `type oops: exit ${b.code}`);
  });

  check("skill-feedback-18", "4b1c: a check(...) text inside a string of check.mjs is not read as a check", () => {
    const l = logOf("c18");
    const id = idOf(addIn(l, "Named by a real check.").out);
    writeFileSync(join(pkg, "test", "skills", SK, "check.mjs"),
      `  writeFileSync(p, 'check("skill-feedback-2", "0000: a string", () => {});');\n` +
      `  check("skill-feedback-2", "${id.slice(-4)}: the real check", () => {});\n`);
    assert(fbIn(l, "fixed", SK, "--change", "c18", "--ids", id, "--package", pkg).code === 0, "fixed failed");
    git("add", "-A"); git("commit", "-qm", "fix 18");
    assert(fbIn(l, "sweep", "--package", pkg).code === 0 && where(id, l).includes("/done/"), "sweep failed");
    const p = where(id, l);
    writeFileSync(p, readFileSync(p, "utf8").replace(/^proof: .*$/m, "proof: Permanent check skill-feedback-2 passes."));
    const r = fbIn(l, "check", SK, "--package", pkg);
    assert(r.code === 0 && r.out.includes("STATE=CLEAN"), `check: exit ${r.code}: ${r.out}${r.err}`);
  });

  check("skill-feedback-19", "3346: seen, close and check --repair keep every line of a hand-edited record, except the lines they set", () => {
    const l = logOf("c19");
    const id = idOf(addIn(l, "Kept byte for byte.").out);
    const p = join(l, SK, "open", `${id}.md`);
    const text = ("free text above the fields\n" + readFileSync(p, "utf8"))
      .replace("problem: Kept byte for byte.\n", "problem: Kept byte for byte.\n  and a second line\nnote: kept\n")
      .replace("fixed_by: \n", "fixed_by:\n\n").replace(/^found: use\n/m, "").replace(/\n/g, "\r\n");
    writeFileSync(p, text);
    const lost = (sets) => text.split("\r\n").filter(x => x && !sets.some(k => x.startsWith(k + ":")))
      .filter(x => !readFileSync(where(id, l), "utf8").split("\r\n").includes(x));
    assert(fbIn(l, "check", SK, "--repair", "--package", pkg).code === 6, "check --repair");
    const repaired = readFileSync(p, "utf8");
    assert(repaired === text.replace("type: bug\r\n", "type: bug\r\nfound: use\r\n"), `--repair changed more: ${repaired}`);
    assert(fbIn(l, "seen", id).code === 0 && lost(["seen", "last", "version"]).length === 0, `seen lost ${lost(["seen", "last", "version"])}`);
    assert(fbIn(l, "close", id, "--reason", "not-a-problem", "--proof", "Kept.", "--package", pkg).code === 0, "close");
    assert(lost(["seen", "last", "version", "status", "closed", "proof"]).length === 0 &&
      readFileSync(where(id, l), "utf8").startsWith("free text above the fields\r\n"), readFileSync(where(id, l), "utf8"));
    const q = join(l, SK, "open", "20261127-hand-0002.md");
    writeFileSync(q, readFileSync(where(id, l), "utf8").replace(/^skill: .*\r\n/m, "").replace(id, "20261127-hand-0002"));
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
    const t = join(l, SK, "open", `${id}.md.0123abcd.tmp`);
    writeFileSync(t, "half");
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(c.code === 6 && c.out.includes(`TMP ${SK}/open/${id}.md.0123abcd.tmp: left by a command that stopped`), c.out);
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
    const tree = (mode) => { for (const d of [dir, l, join(l, SK), join(l, SK, "open")]) chmodSync(d, mode); };
    try {
      chmodSync(join(l, SK, "open"), 0o555); chmodSync(join(l, SK), 0o555); chmodSync(l, 0o555);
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
    const before = readFileSync(join(l, SK, "open", `${id}.md`), "utf8"), index = readFileSync(join(l, SK, "INDEX.md"), "utf8");
    const c = fbIn(l, "close", id, "--reason", "not-a-problem", "--package", pkg);
    assert(c.code === 2 && readFileSync(join(l, SK, "open", `${id}.md`), "utf8") === before && !existsSync(join(l, SK, "done")) &&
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
    const xid = (t.match(/^id: (\S+)$/m) || [])[1];
    writeFileSync(e, t + t.slice(t.indexOf("\n=== ")).replace("seen: 1\n", "seen: 5\n"));
    const r = fbIn(logOf("c27b"), "import", e);
    assert(xid.endsWith(id.slice(-4)) && r.out.includes("STATE=IMPORTED NEW=1 UPDATED=1") && rec(xid, logOf("c27b")).seen === "5",
      `${r.out}${r.err} seen ${rec(xid, logOf("c27b")).seen}`);
  });

  check("skill-feedback-28", "2597: summary shows an unreadable or empty record as not readable, and its totals agree", () => {
    const l = logOf("c28");
    addIn(l, "A good record.");
    writeFileSync(join(l, SK, "open", "20261127-hand-0003.md"), "");
    writeFileSync(join(l, SK, "open", "20261127-hand-0004.md"), Buffer.from("id: 20261127-hand-0004\nproblem: caf\xe9\n", "latin1"));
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
    const fx = join(pkg, "FIXES.md");
    writeFileSync(fx, readFileSync(fx, "utf8") + `| F-${one.slice(0, 8)}-abcd | 2026-11-27 | wrap-unwrap | ${two} |  | c |\n`);
    const f = fbWith(l, forced(["abcd", "beef"]), "fixed", SK, "--change", "c29", "--ids", one, "--package", pkg);
    assert(f.out.includes(`FIX=F-${one.slice(0, 8)}-beef`), `fixed: ${f.out}${f.err}`);
    const clash = join(l, "wrap-unwrap", "open", `${one}.md`);
    writeFileSync(clash, readFileSync(join(l, SK, "open", `${one}.md`), "utf8").replace(`skill: ${SK}`, "skill: wrap-unwrap"));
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
    mkdirSync(join(l, "wrap-unwrap", "open"), { recursive: true });
    writeFileSync(join(l, "wrap-unwrap", "open", `${id}.md`), readFileSync(join(l, SK, "open", `${id}.md`), "utf8")
      .replace(`skill: ${SK}`, "skill: wrap-unwrap"));
    const e = join(root, "c31.export");
    assert(fbIn(l, "export", "--all", "--out", e).code === 0, "export");
    const xid = (readFileSync(e, "utf8").match(/^id: (\S+)$/m) || [])[1];
    const r = fbIn(l, "import", e);
    assert(r.code === 0 && r.out.includes("STATE=IMPORTED NEW=2 UPDATED=0"), `import: exit ${r.code}: ${r.out}${r.err}`);
    const other = join(logOf("c31b"), "wrap-unwrap", "open");
    mkdirSync(other, { recursive: true });
    writeFileSync(join(other, `${xid}.md`), readFileSync(join(l, "wrap-unwrap", "open", `${id}.md`), "utf8").replaceAll(id, xid));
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
    const p = join(l, SK, "open", `${id}.md`);
    writeFileSync(p, readFileSync(p, "utf8").replace("status: open\n", "status: open\na note of the user\n"));
    const c = fbIn(l, "check", SK, "--package", pkg);
    assert(!c.out.includes("status is") && c.out.includes("is not 'key: value'"), c.out);
    assert(fbIn(l, "close", id, "--reason", "not-a-problem", "--proof", "Free line test.", "--package", pkg).code === 0, "close");
    const text = readFileSync(where(id, l), "utf8");
    assert(text.includes("status: closed\na note of the user\n"), text);
  });

  check("skill-feedback-34", "layout: add writes <skill>/open/<id>.md; close moves it to done/<id>.md with its reason, proof and fix; seen moves it back to open/", () => {
    const l = logOf("c34");
    const id = idOf(addIn(l, "Layout open.").out);
    const o = join(l, SK, "open", `${id}.md`), d = join(l, SK, "done", `${id}.md`);
    assert(existsSync(o) && !existsSync(join(l, SK, `${id}.md`)), `after add: ${readdirSync(join(l, SK))}`);
    const c = fbIn(l, "close", id, "--reason", "not-a-problem", "--proof", "Layout proof.", "--package", pkg);
    const done = existsSync(d) ? readFileSync(d, "utf8") : "";
    assert(c.code === 0 && !existsSync(o) && /^closed: not-a-problem /m.test(done) && done.includes("proof: Layout proof.\n") &&
      done.includes("fix: Fix it.\n") && done.includes("status: closed\n"), `after close: ${c.out}${c.err} ${done}`);
    const s = fbIn(l, "seen", id);
    assert(s.code === 0 && existsSync(o) && !existsSync(d) && rec(id, l).status === "open", `after seen: ${s.out}${s.err}`);
  });

  check("skill-feedback-35", "index: INDEX.md of the skill and of the log list the open problems only, and one count line for done/", () => {
    const l = logOf("c35");
    const a = idOf(addIn(l, "Index open.").out), b = idOf(addIn(l, "Index closed.").out);
    fbIn(l, "close", b, "--reason", "not-a-problem", "--proof", "Index.", "--package", pkg);
    for (const [f, line] of [[join(l, SK, "INDEX.md"), "Closed problems in done/: 1."],
                             [join(l, "INDEX.md"), "Closed problems in the done/ folders: 1."]]) {
      const t = readFileSync(f, "utf8");
      assert(t.includes(a) && !t.includes(b) && t.split("\n").filter(x => x.startsWith("Closed problems")).length === 1 &&
        t.includes(line), `${f}:\n${t}`);
    }
  });

  check("skill-feedback-36", "ideas: add --type idea writes one line, date and text, to <skill>/ideas.md and makes no record", () => {
    const l = logOf("c36");
    const r = fbIn(l, "add", SK, "--type", "idea", "--problem", "A better default.", "--fix", "Use 42.");
    const f = join(l, SK, "ideas.md");
    const lines = existsSync(f) ? readFileSync(f, "utf8").split("\n").filter(x => x.startsWith("- ")) : [];
    const files = ["open", "done", ""].flatMap(d => existsSync(join(l, SK, d)) ?
      readdirSync(join(l, SK, d)).filter(x => /^\d{8}-.*\.md$/.test(x)) : []);
    assert(r.code === 0 && r.out.includes(`STATE=IDEA FILE=${f}`) && lines.length === 1 &&
      /^- \d{4}-\d\d-\d\d: A better default\. Use 42\.$/.test(lines[0]) && files.length === 0,
      `exit ${r.code}: ${r.out}${r.err} lines ${JSON.stringify(lines)} records ${files}`);
  });

  check("skill-feedback-37", "FIXES.md: fixed writes its row, with the skill and the id in its shared form, to the package's FIXES.md; the package holds FIXES.md and no fixes.md in a skill's folder", () => {
    const l = logOf("c37");
    const id = idOf(addIn(l, "A row of FIXES.md.").out);
    const r = fbIn(l, "fixed", SK, "--change", "c37 change", "--ids", id, "--error", "c37 error", "--package", pkg);
    const fix = (r.out.match(/FIX=(\S+)/) || [])[1];
    const rows = (existsSync(join(pkg, "FIXES.md")) ? readFileSync(join(pkg, "FIXES.md"), "utf8") : "").split("\n")
      .filter(x => x.startsWith(`| ${fix} |`));
    assert(r.code === 0 && r.out.includes(`FILE=${join(pkg, "FIXES.md")}`) && rows.length === 1 &&
      rows[0].endsWith(`| ${SK} | ${shared(id)} | c37 error | c37 change |`) && !existsSync(join(pkg, "packs", "core", "meta", SK, "fixes.md")),
      `exit ${r.code}: ${r.out}${r.err} rows ${rows}`);
    const real = existsSync(join(PKG, "FIXES.md")) ? readFileSync(join(PKG, "FIXES.md"), "utf8").split("\n") : [];
    const perSkill = skillNames().filter(x => existsSync(join(skillDir(x), "fixes.md")));
    const bad = real.filter(x => x.startsWith("| F-") && x.split(/(?<!\\)\|/).length !== 8);
    assert(real.includes("| fix | date | skill | problem ids | error removed | change |") && perSkill.length === 0 &&
      bad.length === 0 && real.some(x => x.startsWith("| F-")), `package FIXES.md: ${real.length} lines, ` +
      `rows with another cell count ${bad.length}; <skill>/fixes.md in ${perSkill}`);
  });

  check("skill-feedback-38", "sweep: an open problem whose id or error a FIXES.md row names, last seen on a version without the row, is closed as verified with the proof 'fixed by <fix> in the installed package' and moved to done/; one seen on a version with the row, or come back after it, stays open; summary sweeps too; SKILL.md runs sweep first", () => {
    const l = logOf("c38");
    const version = (id, v) => { const p = where(id, l); writeFileSync(p, readFileSync(p, "utf8").replace(/^version: .*$/m, `version: ${v}`)); };
    const byId = idOf(addIn(l, "Swept by its id.").out);
    const byErr = idOf(addIn(l, "Swept by its error.", "--error", "Boom: c38 went wrong at line 3").out);
    const anchor = idOf(addIn(l, "Named with the error row.").out);
    const withRow = idOf(addIn(l, "Seen on a version with the row.").out);
    const before = git("rev-parse", "HEAD").out.trim();
    const f1 = (fbIn(l, "fixed", SK, "--change", "c38 one", "--ids", `${byId},${withRow}`, "--package", pkg).out.match(/FIX=(\S+)/) || [])[1];
    const f2 = (fbIn(l, "fixed", SK, "--change", "c38 two", "--ids", anchor, "--error", "c38 went wrong", "--package", pkg).out.match(/FIX=(\S+)/) || [])[1];
    git("add", "-A"); git("commit", "-qm", "fix 38");
    const after = git("rev-parse", "HEAD").out.trim();
    for (const id of [byId, byErr, anchor]) version(id, `0.0.0+${before}`);
    version(withRow, `0.0.0+${after}`);
    const s = fbIn(l, "sweep", "--package", pkg);
    assert(s.code === 0 && s.out.includes("STATE=SWEPT CLOSED=3 OPEN=1"), `sweep: ${s.code} ${s.out}${s.err}`);
    for (const [id, fix] of [[byId, f1], [byErr, f2], [anchor, f2]]) {
      const r = rec(id, l);
      assert(where(id, l).includes("/done/") && r.closed.startsWith("verified ") && r.fixed_by === fix &&
        r.proof === `fixed by ${fix} in the installed package` && r.status === "closed", `${id}: ${JSON.stringify(r)}`);
    }
    assert(where(withRow, l).includes("/open/"), "seen on a version with the row, but closed");
    const back = fbIn(l, "seen", byId);
    const again = fbIn(l, "sweep", "--package", pkg);
    assert(back.out.includes(`STATE=CAME_BACK ID=${byId}`) && again.out.includes("STATE=SWEPT CLOSED=0") &&
      where(byId, l).includes("/open/"), `came back: ${back.out}${again.out}`);
    const viaSummary = idOf(addIn(l, "Swept by summary.").out);
    version(viaSummary, `0.0.0+${after}`);
    const f3 = (fbIn(l, "fixed", SK, "--change", "c38 three", "--ids", viaSummary, "--package", pkg).out.match(/FIX=(\S+)/) || [])[1];
    git("add", "-A"); git("commit", "-qm", "fix 38 summary");
    const m = fbIn(l, "summary", SK, "--package", pkg);
    assert(m.out.includes(`CLOSED ${viaSummary} | ${SK} | fixed by ${f3} in the installed package`) &&
      where(viaSummary, l).includes("/done/"), `summary: ${m.out}${m.err}`);
    const steps = readFileSync(join(skillDir(SK), "SKILL.md"), "utf8").split("\n## Steps")[1] || "";
    const first = (steps.match(/```bash\n([^`]*)```/) || [])[1] || "";
    assert(first.includes("skill_feedback.py sweep"), `the first command of Steps: ${first}`);
  });

  check("skill-feedback-39", "export: the user name in ids and in the user field becomes a short hash and each absolute path <path>; it prints where the file is; the file imports", () => {
    const l = logOf("c39");
    const me = run("python3", ["-c", "import getpass, re; print(re.sub(r'[^a-z0-9]', '', getpass.getuser().lower()) or 'user')"]).out.trim();
    const id = idOf(addIn(l, "Export of /home/someone/data/x.xyz failed.", "--project", "/home/someone/proj", "--command",
      "python3 /opt/tools/run.py --in /home/someone/a.xyz", "--error", "No such file: '/home/someone/data/x.xyz'").out);
    const e = join(root, "c39.export");
    const r = fbIn(l, "export", "--out", e);
    const t = existsSync(e) ? readFileSync(e, "utf8") : "";
    const xid = (t.match(/^id: (\S+)$/m) || [])[1] || "";
    assert(r.code === 0 && r.out.includes(`STATE=EXPORTED COUNT=1 FILE=${e}`), `export: ${r.code} ${r.out}${r.err}`);
    assert(id.includes(`-${me}-`) && !t.includes(`-${me}-`) && !new RegExp(`^user: ${me}$`, "m").test(t) &&
      /^user: [0-9a-f]{6}$/m.test(t) && /^\d{8}-[0-9a-f]{6}-[0-9a-f]{4}$/.test(xid) && xid.slice(0, 8) === id.slice(0, 8) &&
      xid.slice(-4) === id.slice(-4) && t.includes(`=== ${xid} ===`), `ids and user:\n${t}`);
    assert(!/\/home|\/opt/.test(t) && t.includes("project: <path>\n") && t.includes("command: python3 <path> --in <path>\n") &&
      t.includes("error: No such file: '<path>'\n") && t.includes("problem: Export of <path> failed.\n"), `paths:\n${t}`);
    const i = fbIn(logOf("c39b"), "import", e);
    assert(i.code === 0 && i.out.includes("STATE=IMPORTED NEW=1") && existsSync(join(logOf("c39b"), SK, "open", `${xid}.md`)),
      `import: ${i.code} ${i.out}${i.err}`);
  });

  check("skill-feedback-40", "migrate: a log of the old layout: closed records to done/ unchanged, open and fixed to open/ then sweep, ideas to lines of ideas.md, every record in one place and the counts printed; other commands stop with STATE=OLD_LAYOUT", () => {
    const l = logOf("c40");
    mkdirSync(join(l, SK), { recursive: true });
    const KEYS = ["id", "skill", "type", "found", "status", "seen", "first", "last", "user", "model", "version", "project",
      "command", "error", "problem", "fix", "fixed_by", "closed", "proof"];
    const text = (id, f) => KEYS.map(k => `${k}: ${f[k] ?? ({ id, skill: SK, type: "bug", found: "use", seen: "1",
      first: "2026-11-27T10:00-0700", last: "2026-11-27T10:00-0700", user: "u", model: "m", version: "0.0.0", project: "/p",
      problem: `Problem of ${id}.`, fix: "F." })[k] ?? ""}`).join("\n") + "\n";
    const before = git("rev-parse", "HEAD").out.trim();
    const recs = {
      "20261127-mig-0c01": { status: "closed", fixed_by: "F-20261127-0001", closed: "verified 2026-11-28T10:00-0700", proof: "Checked." },
      "20261127-mig-0c02": { status: "closed", closed: "not-a-problem 2026-11-28T10:00-0700", proof: "Works." },
      "20261127-mig-0001": { status: "open" },
      "20261127-mig-0f01": { status: "fixed", fixed_by: "F-20261127-0f01", version: `0.0.0+${before}` },
      "20261127-mig-01d1": { type: "idea", status: "open", problem: "An open idea." },
      "20261127-mig-01d2": { type: "idea", status: "closed", problem: "A closed idea.", closed: "not-a-problem 2026-11-28T10:00-0700", proof: "Done." },
    };
    for (const [id, f] of Object.entries(recs)) writeFileSync(join(l, SK, `${id}.md`), text(id, f));
    writeFileSync(join(pkg, "FIXES.md"), readFileSync(join(pkg, "FIXES.md"), "utf8") +
      "| F-20261127-0f01 | 2026-11-27 | skill-feedback | 20261127-mig-0f01 |  | c40 |\n");
    git("add", "-A"); git("commit", "-qm", "fix 40");
    const gate = fbIn(l, "summary", "--package", pkg);
    assert(gate.code === 7 && gate.out.includes("STATE=OLD_LAYOUT COUNT=6"), `summary on the old layout: ${gate.code} ${gate.out}${gate.err}`);
    const m = fbIn(l, "migrate", "--package", pkg);
    assert(m.code === 0 && m.out.includes("BEFORE RECORDS=6 idea_closed=1 idea_open=1 problem_closed=2 problem_fixed=1 problem_open=1") &&
      m.out.includes("MOVED OPEN=2 DONE=2 IDEAS=2") && m.out.includes("STATE=MIGRATED RECORDS=6 OPEN=1 DONE=3 IDEAS=2 SWEPT=1"),
      `migrate: ${m.code} ${m.out}${m.err}`);
    const left = readdirSync(join(l, SK)).filter(x => /^\d{8}-.*\.md$/.test(x));
    const open = readdirSync(join(l, SK, "open")), done = readdirSync(join(l, SK, "done"));
    const ideas = readFileSync(join(l, SK, "ideas.md"), "utf8").split("\n").filter(x => x.startsWith("- "));
    assert(left.length === 0 && open.length + done.length + ideas.length === 6, `left ${left}, open ${open}, done ${done}, ideas ${ideas}`);
    for (const id of ["20261127-mig-0c01", "20261127-mig-0c02"]) {
      assert(readFileSync(join(l, SK, "done", `${id}.md`), "utf8") === text(id, recs[id]), `${id} changed`);
    }
    assert(readFileSync(join(l, SK, "open", "20261127-mig-0001.md"), "utf8") === text("20261127-mig-0001", recs["20261127-mig-0001"]),
      "the open record changed");
    const x = rec("20261127-mig-0f01", l);
    assert(existsSync(join(l, SK, "done", "20261127-mig-0f01.md")) && x.fixed_by === "F-20261127-0f01" &&
      x.proof === "fixed by F-20261127-0f01 in the installed package" && x.closed.startsWith("verified "), JSON.stringify(x));
    assert(ideas.includes("- 2026-11-27: An open idea. F.") &&
      ideas.includes("- 2026-11-27: A closed idea. F. Closed not-a-problem 2026-11-28T10:00-0700: Done."), ideas.join("\n"));
    const after = fbIn(l, "summary", "--package", pkg);
    assert(after.code === 0 && after.out.includes("STATE=SUMMARY SKILLS=1 OPEN=1 DONE=3"), `summary after: ${after.out}${after.err}`);
  });
  check("skill-feedback-41", "the log's place: $MOLAGENT_FEEDBACK_DIR, else <agent folder>/molagent/feedback, else <agent folder>/skill-feedback while it holds the log and the new folder does not; SKILL.md names the new place", () => {
    const placeOf = (agent, env = {}) => {
      const r = run("python3", ["-c", "import runpy, sys\nsys.argv = sys.argv[1:]\nm = runpy.run_path(sys.argv[0])\nprint(m['log_dir']())", SCRIPT],
                    { PI_CODING_AGENT_DIR: agent, MOLAGENT_FEEDBACK_DIR: "", ...env });
      return r.out.trim();
    };
    const ag = join(root, "c41");
    mkdirSync(ag, { recursive: true });
    const fresh = placeOf(ag);
    mkdirSync(join(ag, "skill-feedback"));
    const oldOnly = placeOf(ag);
    mkdirSync(join(ag, "molagent", "feedback"), { recursive: true });
    const both = placeOf(ag);
    const env = placeOf(ag, { MOLAGENT_FEEDBACK_DIR: join(root, "elsewhere") });
    assert(fresh === join(ag, "molagent", "feedback") && oldOnly === join(ag, "skill-feedback") && both === join(ag, "molagent", "feedback") &&
           env === join(root, "elsewhere"), `fresh ${fresh}, old only ${oldOnly}, both ${both}, env ${env}`);
    const md = readFileSync(join(skillDir(SK), "SKILL.md"), "utf8");
    assert(md.includes("`<agent folder>/molagent/feedback`") && !md.includes("~/.pi/agent/skill-feedback"), "SKILL.md names the old place");
  });
  check("skill-feedback-42", "move: once, <agent folder>/skill-feedback to <agent folder>/molagent/feedback after a backup archive; the archive and the new folder hold each file with the same name and bytes, the old folder goes; summary of the new place counts the same SKILLS, OPEN and DONE; a second move has nothing to move; a file only in the old folder: nothing moves or goes (exit 2), and no advice to delete either", () => {
    const ag = join(root, "c42");
    const old = join(ag, "skill-feedback");
    mkdirSync(old, { recursive: true });   // the log in the old place: add writes there while the new one is absent
    const env = { PI_CODING_AGENT_DIR: ag, MOLAGENT_FEEDBACK_DIR: "" };
    const ids = [1, 2, 3].map(k => idOf(run("python3", [SCRIPT, "add", SK, "--type", "bug", "--problem", `Move ${k}.`, "--fix", "Fix it."], env).out));
    run("python3", [SCRIPT, "close", ids[2], "--reason", "not-a-problem", "--proof", "It works as it should."], env);
    run("python3", [SCRIPT, "add", SK, "--type", "idea", "--problem", "An idea."], env);
    const counts = r => (/STATE=SUMMARY (SKILLS=\d+ OPEN=\d+ DONE=\d+)/.exec(r.out) ?? [])[1] ?? `none: ${r.out}${r.err}`;
    const before = counts(run("python3", [SCRIPT, "summary"], env));
    assert(before === "SKILLS=1 OPEN=2 DONE=1" && existsSync(join(old, SK, "done", `${ids[2]}.md`)), `the old log: ${before}`);
    const files = {};
    const walk = (d, r) => { for (const n of readdirSync(d).sort()) { const p = join(d, n), q = r ? `${r}/${n}` : n; if (existsSync(join(p, "."))) { try { readdirSync(p); walk(p, q); continue; } catch { /* a file */ } } files[q] = readFileSync(p, "utf8"); } };
    walk(old, "");
    const r = run("python3", [SCRIPT, "move"], env);
    const n = Object.keys(files).length;
    assert(r.code === 0 && new RegExp(`^STATE=MOVED FROM=\\S+ TO=\\S+ FILES=${n} RECORDS=3 BACKUP=\\S+\\.tar\\.gz$`, "m").test(r.out), `move: ${r.code} ${r.out}${r.err}`);
    const nw = join(ag, "molagent", "feedback");
    for (const [f, x] of Object.entries(files)) assert(readFileSync(join(nw, f), "utf8") === x, `${f} differs`);
    assert(!existsSync(old), "the old folder is still there");
    const arch = /BACKUP=(\S+)/.exec(r.out)[1];
    const listed = run("tar", ["-tzf", arch]).out.split("\n").filter(l => l && !l.endsWith("/"));
    assert(listed.sort().join() === Object.keys(files).map(f => `skill-feedback/${f}`).sort().join(), `archive ${listed}`);
    const after = counts(run("python3", [SCRIPT, "summary"], env));
    assert(after === before, `summary of the new place: ${after}, before the move ${before}`);
    const again = run("python3", [SCRIPT, "move"], env);
    assert(again.code === 0 && again.out.includes("STATE=NOTHING_TO_MOVE"), `again: ${again.out}${again.err}`);
    mkdirSync(join(old, "s2"), { recursive: true }); writeFileSync(join(old, "s2", "ideas.md"), "- other\n");
    const two = run("python3", [SCRIPT, "move"], env);
    assert(two.code === 2 && two.err.includes("s2/ideas.md") && two.err.includes("Nothing was moved or removed") && !/delete|keep one/i.test(two.err) &&
           existsSync(join(old, "s2", "ideas.md")) && !existsSync(join(nw, "s2")), `two: ${two.code} ${two.err}`);
    return `${n} files, ${before} before and after`;
  });

  check("skill-feedback-43", "move cut short: the new folder holds every file of the old one with the same bytes and more (a record added since): a second move finishes it, the old folder goes after a complete backup archive; with $MOLAGENT_FEEDBACK_DIR set, move moves nothing (exit 2); sweep --lock-wait gives up on a held lock within its wait", () => {
    const ag = join(root, "c43");
    const old = join(ag, "skill-feedback"), nw = join(ag, "molagent", "feedback");
    mkdirSync(old, { recursive: true });
    const env = { PI_CODING_AGENT_DIR: ag, MOLAGENT_FEEDBACK_DIR: "" };
    const ids = [1, 2].map(k => idOf(run("python3", [SCRIPT, "add", SK, "--type", "bug", "--problem", `Cut ${k}.`, "--fix", "Fix it."], env).out));
    // the move stopped part way: the new folder in place, the old one partly removed; then a record added (to the new place)
    mkdirSync(join(ag, "molagent"), { recursive: true }); run("cp", ["-a", old, nw]);
    rmSync(join(old, SK, "open", `${ids[0]}.md`));
    const id3 = idOf(run("python3", [SCRIPT, "add", SK, "--type", "bug", "--problem", "Cut 3.", "--fix", "Fix it."], env).out);
    assert(id3 && existsSync(join(nw, SK, "open", `${id3}.md`)) && !existsSync(join(old, SK, "open", `${id3}.md`)), "record 3 is not in the new place");
    const set = run("python3", [SCRIPT, "move"], { ...env, MOLAGENT_FEEDBACK_DIR: old });
    assert(set.code === 2 && set.err.includes("MOLAGENT_FEEDBACK_DIR is set") && existsSync(old), `with the variable: ${set.code} ${set.err}`);
    const r = run("python3", [SCRIPT, "move"], env);
    assert(r.code === 0 && r.out.includes("STATE=MOVED") && r.out.includes("cut short before is finished") && !existsSync(old), `finish: ${r.code} ${r.out}${r.err}`);
    const arch = /BACKUP=(\S+)/.exec(r.out)[1];
    const listed = run("tar", ["-tzf", arch]).out.split("\n");
    assert(listed.includes(`skill-feedback/${SK}/open/${ids[1]}.md`) && !listed.includes(`skill-feedback/${SK}/open/${ids[0]}.md`), `archive ${listed}`);
    assert(/OPEN=3 /.test(run("python3", [SCRIPT, "summary"], env).out + " "), "summary does not count 3 open problems");
    // a held lock: sweep --lock-wait 1 gives up after about 1 s with the lock error
    const lock = join(ag, "molagent", "feedback.lock");
    const t0 = Date.now();
    const held = run("flock", [lock, "python3", SCRIPT, "sweep", "--lock-wait", "1"], env);   // flock holds it, the sweep waits for it
    const ms = Date.now() - t0;
    assert(held.code === 2 && held.err.includes("another command has held") && held.err.includes("for 1 s") && ms < 20000, `held lock: ${held.code} ${held.err} ${ms} ms`);
    return `finished with ${id3} added since; the lock given up in ${ms} ms`;
  });
  check("skill-feedback-44", "worked: one line per call in <skill>/worked.md (time, version+commit, shipped, the comment, '-' without one); check lists a broken line; sweep and summary leave worked.md as it is; export holds it only with sharing.feedback true, cleaned", () => {
    const ag = join(root, "c44"), l = join(ag, "molagent", "feedback");
    const env = { PI_CODING_AGENT_DIR: ag, MOLAGENT_FEEDBACK_DIR: "" };
    const w1 = run("python3", [SCRIPT, "worked", SK, "--comment", "right for /home/someone/a.xyz"], env);
    const w2 = run("python3", [SCRIPT, "worked", SK], env);
    const f = join(l, SK, "worked.md"), t = readFileSync(f, "utf8"), lines = t.split("\n").filter(x => x.startsWith("- "));
    assert(w1.code === 0 && w1.out.includes(`STATE=WORKED SKILL=${SK} VERSION=`) && w1.out.includes("COPY=shipped") && lines.length === 2 &&
      /^- \d{4}-\d\d-\d\dT\d\d:\d\d[+-]\d{4} \| \S+ \| shipped \| right for \/home\/someone\/a\.xyz$/.test(lines[0]) && lines[1].endsWith(" | shipped | -"), `worked: ${w1.out}${w1.err}\n${t}`);
    assert(run("python3", [SCRIPT, "check", SK], env).out.includes("STATE=CLEAN"), "check after worked");
    for (const c of [["sweep"], ["summary"]]) run("python3", [SCRIPT, ...c], env);
    assert(readFileSync(f, "utf8") === t, "sweep or summary changed worked.md");
    const e = join(root, "c44.export");
    const off = run("python3", [SCRIPT, "export", "--out", e, "--all"], env);
    assert(off.out.includes("WORKED RECORDS=0 SHARING=off") && !readFileSync(e, "utf8").includes("worked:"), `off: ${off.out}`);
    writeFileSync(join(ag, "molagent.json"), '{"sharing": {"feedback": true}}');
    const on = run("python3", [SCRIPT, "export", "--out", e], env);
    const et = readFileSync(e, "utf8");
    assert(on.out.includes("WORKED RECORDS=2 SHARING=on") && et.includes(" | shipped | right for <path>\n") && !et.includes("/home/someone"), `on: ${on.out}\n${et}`);
    writeFileSync(f, t + "- a line of another form\n");
    const bad = run("python3", [SCRIPT, "check", SK], env);
    assert(bad.code === 6 && bad.out.includes(`STALE ${SK}/worked.md line 5: not '- <time> | <version> | <copy> | <comment>'`), `broken line: ${bad.out}`);
  });

  check("skill-feedback-45", "add --answer-no: the user's words as the problem, the placeholder fix, listed by check until complete sets the fields; complete of a closed problem is refused", () => {
    const l = logOf("c45");
    const r = fbIn(l, "add", SK, "--type", "bug", "--problem", "It did not do what I needed.", "--answer-no");
    const id = idOf(r.out);
    assert(r.code === 0 && /^fix: Not known yet: the user answered No/m.test(readFileSync(where(id, l), "utf8")), `add: ${r.out}${r.err}`);
    assert(fbIn(l, "add", SK, "--type", "bug", "--problem", "x", "--fix", "y", "--answer-no").code === 2, "--answer-no with --fix");
    const c1 = fbIn(l, "check", SK);
    assert(c1.code === 6 && c1.out.includes(`STALE ${id}: opened by the user's No and not completed: run complete`), `check: ${c1.out}`);
    assert(fbIn(l, "complete", id).code === 2, "complete with no field");
    const c = fbIn(l, "complete", id, "--type", "wrong", "--fix", "Say the box first.", "--command", "run.py a", "--error", "E1");
    const rr = rec(id, l);
    assert(c.code === 0 && c.out.includes(`STATE=COMPLETED ID=${id}`) && rr.type === "wrong" && rr.fix === "Say the box first." && rr.command === "run.py a" &&
      rr.error === "E1" && rr.problem === "It did not do what I needed." && fbIn(l, "check", SK).out.includes("STATE=CLEAN"), `complete: ${c.out}${c.err} ${JSON.stringify(rr)}`);
    fbIn(l, "close", id, "--reason", "not-a-problem", "--proof", "The user read the wrong file.");
    const cc = fbIn(l, "complete", id, "--error", "E2");
    assert(cc.code === 2 && cc.err.includes("is closed"), `closed: ${cc.code} ${cc.err}`);
  });

  check("skill-feedback-46", "history: per skill and package version the times it worked and failed (a problem closed as not-a-problem is no failure); REGRESSION when it worked on another version and fails on the package's; it takes no lock", () => {
    const ag = join(root, "c46"), l = join(ag, "molagent", "feedback");
    const env = { PI_CODING_AGENT_DIR: ag, MOLAGENT_FEEDBACK_DIR: "" };
    mkdirSync(join(l, SK), { recursive: true });
    writeFileSync(join(l, SK, "worked.md"), `# ${SK}: worked\n\n- 2026-01-01T10:00+0000 | 0.0.0+aaaaaaa | shipped | -\n`);
    const p1 = idOf(run("python3", [SCRIPT, "add", SK, "--type", "bug", "--problem", "Fails now.", "--fix", "Fix it."], env).out);
    const p2 = idOf(run("python3", [SCRIPT, "add", SK, "--type", "bug", "--problem", "Not one.", "--fix", "Fix it."], env).out);
    run("python3", [SCRIPT, "close", p2, "--reason", "not-a-problem", "--proof", "It works as it should."], env);
    const lock = join(ag, "molagent", "feedback.lock");
    const t0 = Date.now();
    const h = run("flock", [lock, "python3", SCRIPT, "history"], env);
    const ver = /VERSION=(\S+)/.exec(run("python3", [SCRIPT, "worked", SK], { ...env, PI_CODING_AGENT_DIR: join(root, "c46v") }).out)?.[1];
    assert(h.code === 0 && Date.now() - t0 < 20000 && h.out.includes(`HISTORY ${SK} | 0.0.0+aaaaaaa | worked 1 | failed 0`) && h.out.includes(`HISTORY ${SK} | ${ver} | worked 0 | failed 1`) &&
      h.out.includes(`REGRESSION ${SK} WORKED=0.0.0+aaaaaaa FAILED=${ver}`) && h.out.includes("STATE=HISTORY SKILLS=1 WORKED=1 FAILED=1 REGRESSIONS=1"), `history: ${h.out}${h.err}`);
    run("python3", [SCRIPT, "worked", SK], env);
    assert(run("python3", [SCRIPT, "history"], env).out.includes("REGRESSIONS=0"), "worked on this version too: still named");
    return `${p1}: worked on 0.0.0+aaaaaaa, failed on ${ver}`;
  });

  check("skill-feedback-47", "FIXES.md ids carry no user name: fixed writes an own id in its shared form (the export's) and an imported id as it is; sweep closes a problem whose id a row names in either form; the export of the own record gives the row's id", () => {
    const l = logOf("c47");
    const own = idOf(addIn(l, "Own, row in shared form.").out);
    const raw = idOf(addIn(l, "Own, row in the raw form of an older FIXES.md.").out);
    const theirs = "20260101-user1-c47b";
    // the other user's record as an export carries it: its id in the shared form
    const x = join(root, "c47.export");
    writeFileSync(x, `# export\n\n=== ${shared(theirs)} ===\nid: ${shared(theirs)}\nskill: ${SK}\ntype: bug\nfound: use\nstatus: open\nseen: 1\n` +
      `first: 2026-01-01T00:00+0000\nlast: 2026-01-01T00:00+0000\nuser: 0a1b2c\nmodel: t\nversion: 0.0.0\nproblem: Imported.\nfix: Fix it.\n`);
    const im = fbIn(l, "import", x);
    const f = fbIn(l, "fixed", SK, "--change", "c47 change", "--ids", `${own},${shared(theirs)}`, "--package", pkg);
    const fix = (f.out.match(/FIX=(\S+)/) || [])[1];
    const row = readFileSync(join(pkg, "FIXES.md"), "utf8").split("\n").find(r => r.startsWith(`| ${fix} |`)) || "";
    assert(im.out.includes("STATE=IMPORTED NEW=1") && f.code === 0 && row.includes(`| ${shared(own)}, ${shared(theirs)} |`) && !row.includes(own),
      `import ${im.out}${im.err}; fixed ${f.out}${f.err}; row ${row}`);
    // an older row that names the raw id
    writeFileSync(join(pkg, "FIXES.md"), readFileSync(join(pkg, "FIXES.md"), "utf8") + `| F-20260101-c47a | 2026-01-01 | ${SK} | ${raw} |  | c47 raw |\n`);
    for (const id of [own, raw, shared(theirs)]) {
      const p = where(id, l);
      writeFileSync(p, readFileSync(p, "utf8").replace(/^last: .*$/m, "last: 2025-12-31T00:00+0000").replace(/^version: .*$/m, "version: 0.0.0"));
    }
    const e = join(root, "c47b.export");
    fbIn(l, "export", "--out", e);
    const exported = [...readFileSync(e, "utf8").matchAll(/^=== (\S+) ===$/gm)].map(m => m[1]);
    const s = fbIn(l, "sweep", SK, "--package", pkg);
    const closed = [...s.out.matchAll(/^CLOSED (\S+) \|/gm)].map(m => m[1]).sort();
    assert(exported.includes(shared(own)) && s.out.includes("STATE=SWEPT CLOSED=3") &&
      JSON.stringify(closed) === JSON.stringify([own, raw, shared(theirs)].sort()) && rec(own, l).fixed_by === fix && rec(raw, l).fixed_by === "F-20260101-c47a",
      `export ${exported}; sweep ${s.out}${s.err}`);
    return `row ${fix} names ${shared(own)} (own) and ${shared(theirs)} (imported); sweep closed ${closed.length} of 3`;
  });

  check("skill-feedback-48", "a678: a problem of a skill of the user's own pack closes through the pack's own FIXES.md: fixed --own <pack> writes the row there and not into the package's, sweep closes it (fixed_by the row, proof in <pack>), check names no STALE for it; a proof's check <skill>-<n> is looked up in the pack's tests/*.mjs (one there passes, one missing is refused); --own of another folder is refused", () => {
    const l = logOf("c48"), ag = join(root, "c48agent"), pack = join(ag, "molagent", "packs", "f48", "p48");
    mkdirSync(join(pack, "tests"), { recursive: true });
    writeFileSync(join(pack, "pack.json"), '{"pack": 1, "field": "f48", "name": "p48", "skills": []}\n');
    writeFileSync(join(pack, "tests", "own.mjs"), `check("${SK}-901", "c48: a check of the user's own pack", () => {});\n`);
    const env = { MOLAGENT_FEEDBACK_DIR: l, PI_CODING_AGENT_DIR: ag };
    const sf = (...a) => run("python3", [SCRIPT, ...a], env);
    const id = idOf(sf("add", SK, "--type", "bug", "--problem", "c48 fixed in the own pack.", "--fix", "Fix it.").out);
    const id2 = idOf(sf("add", SK, "--type", "bug", "--problem", "c48 no problem.", "--fix", "Fix it.").out);
    const before = existsSync(join(pkg, "FIXES.md")) ? readFileSync(join(pkg, "FIXES.md"), "utf8") : "";
    const bad = sf("fixed", SK, "--ids", id, "--change", "c48", "--package", pkg, "--own", join(root, "c48elsewhere"));
    const f = sf("fixed", SK, "--ids", id, "--change", "c48 change", "--package", pkg, "--own", pack);
    const fix = (f.out.match(/FIX=(\S+)/) || [])[1];
    const s = sf("sweep", SK, "--package", pkg);
    const r = rec(id, l);
    const c = sf("check", SK, "--package", pkg);
    const missing = sf("close", id2, "--reason", "not-a-problem", "--proof", `check ${SK}-902 shows it works.`, "--package", pkg);
    const found = sf("close", id2, "--reason", "not-a-problem", "--proof", `check ${SK}-901 shows it works.`, "--package", pkg);
    assert(bad.code === 2 && /is no pack of yours .*no local version .*no skill of yours/.test(bad.err), `--own elsewhere: ${bad.code} ${bad.out}${bad.err}`);
    assert(f.code === 0 && fix && f.out.includes(`FILE=${join(pack, "FIXES.md")}`) && readFileSync(join(pack, "FIXES.md"), "utf8").includes(`| ${fix} |`) &&
      (existsSync(join(pkg, "FIXES.md")) ? readFileSync(join(pkg, "FIXES.md"), "utf8") : "") === before, `fixed: ${f.out}${f.err}`);
    assert(s.out.includes(`CLOSED ${id} |`) && r.fixed_by === fix && r.proof === `fixed by ${fix} in ${pack}` && where(id, l).includes("/done/"), `sweep: ${s.out}${s.err} ${JSON.stringify(r)}`);
    assert(!c.out.includes(`STALE ${id}`), `check: ${c.out}`);
    assert(missing.code === 2 && missing.err.includes(`${SK}-902`) && found.code === 0 && found.out.includes(`STATE=CLOSED ID=${id2}`), `close: ${missing.err} / ${found.out}${found.err}`);
    return `row ${fix} in the pack's FIXES.md; ${id} closed by sweep; check ${SK}-901 found in the pack's tests`;
  });

  check("skill-feedback-49", "a local version starts with an empty log: while <agent folder>/skills/<name>-local/SKILL.md is there, add, run and worked of <name> write to <log>/<name>-local/, and the log of <name> keeps its records as they are", () => {
    const l = logOf("c49"), ag = join(root, "c49agent");
    const env = { MOLAGENT_FEEDBACK_DIR: l, PI_CODING_AGENT_DIR: ag };
    const sf = (...a) => run("python3", [SCRIPT, ...a], env);
    const old = idOf(sf("add", SK, "--type", "bug", "--problem", "c49 before the local version.", "--fix", "Fix it.").out);
    mkdirSync(join(ag, "skills", `${SK}-local`), { recursive: true });
    writeFileSync(join(ag, "skills", `${SK}-local`, "SKILL.md"), `---\nname: ${SK}-local\ndescription: A local version. Use when testing.\n---\n`);
    const a = sf("add", SK, "--type", "bug", "--problem", "c49 with the local version.", "--fix", "Fix it.");
    const n = idOf(a.out);
    const r1 = sf("run", SK, "--script", "x.py", "--exit", "0");
    const w = sf("worked", SK);
    const local = join(l, `${SK}-local`);
    assert(existsSync(join(l, SK, "open", `${old}.md`)) && !existsSync(join(l, SK, "open", `${n}.md`)), `the log of ${SK}: ${readdirSync(join(l, SK, "open"))}`);
    assert(a.out.includes(`FILE=${join(local, "open", `${n}.md`)}`) && existsSync(join(local, "open", `${n}.md`)), `add: ${a.out}${a.err}`);
    assert(r1.code === 0 && existsSync(join(local, "runs.md")) && !existsSync(join(l, SK, "runs.md")), `run: ${r1.out}${r1.err}`);
    assert(w.code === 0 && existsSync(join(local, "worked.md")) && !existsSync(join(l, SK, "worked.md")), `worked: ${w.out}${w.err}`);
    return `${old} stays in ${SK}/; ${n}, a run and a Yes in ${SK}-local/`;
  });
  // ── rules: the misses of no skill's text; the type ignored; the field text ──
  const R = "rules";
  const TEXT = "AGENTS.md: - Skills are building blocks: a step a skill already does is done by calling that skill's script.";
  const recIn = (dir, id, skill = R) => Object.fromEntries(readFileSync(where(id, dir, skill), "utf8").trim().split("\n")
    .map(l => { const i = l.indexOf(": "); return i < 0 ? [l.replace(/:$/, ""), ""] : [l.slice(0, i), l.slice(i + 2)]; }));
  const addR = (dir, type, problem, ...extra) => fbIn(dir, "add", R, "--type", type, "--problem", problem, ...extra);
  const opens = (dir, skill = R) => existsSync(join(dir, skill, "open")) ? readdirSync(join(dir, skill, "open")).length : 0;

  check("skill-feedback-50", "add rules: wrong, unclear and ignored with --text, missing without, each a record of rules/open/ with its type and its text on the line after error; idea a line of rules/ideas.md; ignored taken for a skill too", () => {
    const l = logOf("c50"), got = [];
    for (const t of ["wrong", "unclear", "ignored"]) {
      const r = addR(l, t, `c50 ${t}: the AI joined a new job to a pack.`, "--fix", "Rewrite the line.", "--text", `${TEXT} (${t})`);
      const id = idOf(r.out), x = r.code === 0 && id ? recIn(l, id) : {};
      assert(r.out.includes("STATE=LOGGED") && x.skill === R && x.type === t && x.text === `${TEXT} (${t})` && x.status === "open", `${t}: ${r.code} ${r.out}${r.err} ${JSON.stringify(x)}`);
      const lines = readFileSync(where(id, l, R), "utf8").split("\n").map(s => s.split(":")[0]);
      assert(lines.indexOf("text") === lines.indexOf("error") + 1, `${t}: the fields ${lines.join(",")}`);
      got.push(t);
    }
    const m = addR(l, "missing", "c50 missing: no text covers a job of its own.", "--fix", "Add a line to AGENTS.md.");
    assert(m.code === 0 && recIn(l, idOf(m.out)).type === "missing" && recIn(l, idOf(m.out)).text === "", `missing: ${m.code} ${m.out}${m.err}`);
    const i = addR(l, "idea", "c50: a rule for small skills.");
    const ideas = existsSync(join(l, R, "ideas.md")) ? readFileSync(join(l, R, "ideas.md"), "utf8") : "";
    assert(i.code === 0 && i.out.includes("STATE=IDEA") && ideas.includes("c50: a rule for small skills.") && opens(l) === 4, `idea: ${i.code} ${i.out}${i.err}`);
    const s = fbIn(l, "add", SK, "--type", "ignored", "--problem", "c50: the step of SKILL.md was skipped.", "--fix", "Move the step up.");
    assert(s.code === 0 && recIn(l, idOf(s.out), SK).type === "ignored", `ignored for ${SK}: ${s.code} ${s.out}${s.err}`);
    return `${got.join(", ")} and missing logged under rules; an idea in rules/ideas.md; ignored for ${SK}`;
  });

  check("skill-feedback-51", "add rules refuses bug and workaround (a usage line that names wrong, unclear, missing and ignored), wrong, unclear and ignored without --text, missing with --text, a text over 400 characters and a problem without --fix; nothing is written", () => {
    const l = logOf("c51");
    const cases = [
      ["bug", ["--fix", "F.", "--text", TEXT], "wrong, unclear, missing or ignored"],
      ["workaround", ["--fix", "F.", "--text", TEXT], "wrong, unclear, missing or ignored"],
      ["wrong", ["--fix", "F."], "needs --text"],
      ["unclear", ["--fix", "F."], "needs --text"],
      ["ignored", ["--fix", "F."], "needs --text"],
      ["missing", ["--fix", "F.", "--text", TEXT], "takes no --text"],
      ["wrong", ["--fix", "F.", "--text", "x".repeat(401)], "limit is 400"],
      ["wrong", ["--text", TEXT], "--problem and --fix"],
    ];
    const bad = cases.map(([t, extra, want]) => [t, addR(l, t, "c51 refused.", ...extra), want])
      .filter(([, r, want]) => !(r.code === 2 && r.err.includes(want))).map(([t, r, want]) => `${t}: exit ${r.code}, ${r.err.trim()} (wanted ${want})`);
    assert(!bad.length, bad.join("; "));
    assert(opens(l) === 0, `records written: ${opens(l)}`);
    return `${cases.length} refusals, exit 2, nothing written`;
  });

  check("skill-feedback-52", "rules: an entry with the type and the text of an open one is the same problem (STATE=DUPLICATE, exit 3, its id); the same text with another type is a new entry; seen counts it", () => {
    const l = logOf("c52");
    const a = idOf(addR(l, "ignored", "c52: the AI proposed a pack for a new job.", "--fix", "A sharper line.", "--text", TEXT).out);
    const again = addR(l, "ignored", "c52: the AI joined the monitor to a skill.", "--fix", "A sharper line.", "--text", TEXT);
    const other = addR(l, "unclear", "c52: the line reads as reuse only.", "--fix", "Say small.", "--text", TEXT);
    const s = fbIn(l, "seen", a);
    assert(again.code === 3 && again.out.includes(`STATE=DUPLICATE ID=${a}`), `again: ${again.code} ${again.out}${again.err}`);
    assert(other.code === 0 && other.out.includes("STATE=LOGGED"), `another type: ${other.code} ${other.out}${other.err}`);
    assert(s.code === 0 && s.out.includes(`STATE=SEEN ID=${a} SEEN=2`) && recIn(l, a).seen === "2" && opens(l) === 2, `seen: ${s.code} ${s.out}${s.err}`);
    return `the repeat answered with ${a}; seen 2`;
  });

  check("skill-feedback-53", "summary rules lists the open entries of rules, each with its text on the line below; close takes an entry of rules to done/", () => {
    const l = logOf("c53");
    const a = idOf(addR(l, "wrong", "c53: the AI proposed a pack.", "--fix", "Rewrite the line.", "--text", TEXT).out);
    const b = idOf(addR(l, "missing", "c53: no text covers a job of its own.", "--fix", "Add a line.").out);
    const s = fbIn(l, "summary", R, "--package", pkg);
    const lines = s.out.split("\n");
    const at = lines.findIndex(x => x.startsWith(`  ${a} | wrong |`));
    assert(s.code === 0 && s.out.includes(`SKILL ${R}: open=2 done=0`) && at >= 0 && lines[at + 1] === `    text: ${TEXT}` &&
      lines.some(x => x.startsWith(`  ${b} | missing |`)) && s.out.includes("STATE=SUMMARY SKILLS=1 OPEN=2 DONE=0"), `summary: ${s.code} ${s.out}${s.err}`);
    const c = fbIn(l, "close", b, "--reason", "not-a-problem", "--proof", "The user meant another folder.", "--package", pkg);
    assert(c.code === 0 && c.out.includes(`STATE=CLOSED ID=${b}`) && where(b, l, R).includes("/done/") && recIn(l, b).status === "closed", `close: ${c.code} ${c.out}${c.err}`);
    return `${a} with its text; ${b} closed`;
  });

  check("skill-feedback-54", "check on a log with rules in it: the folder rules is no stale skill folder, check and check rules are clean, check rules on a log without it is clean", () => {
    const l = logOf("c54");
    addR(l, "ignored", "c54: the rule was not followed.", "--fix", "A sharper line.", "--text", TEXT);
    addR(l, "idea", "c54: an idea of a rule.");
    addIn(l, "c54 a problem of the skill.");
    const all = fbIn(l, "check", "--package", pkg), one = fbIn(l, "check", R, "--package", pkg);
    const none = fbIn(logOf("c54b"), "check", R, "--package", pkg);
    assert(all.code === 0 && all.out.trim() === "STATE=CLEAN", `check: ${all.code} ${all.out}${all.err}`);
    assert(one.code === 0 && one.out.trim() === "STATE=CLEAN", `check rules: ${one.code} ${one.out}${one.err}`);
    assert(none.code === 0 && none.out.trim() === "STATE=CLEAN", `check rules, no folder: ${none.code} ${none.out}${none.err}`);
    const top = readFileSync(join(l, "INDEX.md"), "utf8");
    assert(top.includes(`| ${R} |`) && readFileSync(join(l, R, "INDEX.md"), "utf8").includes("c54: the rule was not followed."), top);
    return "clean three times; rules in both INDEX.md";
  });

  check("skill-feedback-55", "export of a log with rules, then import into an empty log: the entries of rules come back with their type and their text", () => {
    const l = logOf("c55"), l2 = logOf("c55b"), e = join(root, "c55.txt");
    const a = idOf(addR(l, "ignored", "c55: the AI joined a job to a pack.", "--fix", "A sharper line.", "--text", TEXT).out);
    const b = idOf(addR(l, "missing", "c55: no line covers it.", "--fix", "Add a line.").out);
    const x = fbIn(l, "export", "--out", e), i = fbIn(l2, "import", e);
    assert(x.code === 0 && x.out.includes("STATE=EXPORTED COUNT=2") && readFileSync(e, "utf8").includes(`text: ${TEXT}\n`), `export: ${x.code} ${x.out}${x.err}`);
    assert(i.code === 0 && i.out.includes("STATE=IMPORTED NEW=2"), `import: ${i.code} ${i.out}${i.err}`);
    const ra = recIn(l2, shared(a)), rb = recIn(l2, shared(b));
    assert(ra.text === TEXT && ra.type === "ignored" && rb.text === "" && rb.type === "missing" && where(shared(a), l2, R).includes("/open/"), `imported: ${JSON.stringify(ra)} ${JSON.stringify(rb)}`);
    assert(fbIn(l2, "check", "--package", pkg).out.trim() === "STATE=CLEAN", "check of the imported log");
    return `${shared(a)} and ${shared(b)} imported, text equal`;
  });

  check("skill-feedback-56", "fixed rules writes a row of FIXES.md for rules; sweep then closes the entry as verified", () => {
    const l = logOf("c56");
    const a = idOf(addR(l, "wrong", "c56: the line led to a pack.", "--fix", "Rewrite the line.", "--text", TEXT).out);
    const f = fbIn(l, "fixed", R, "--change", "c56: the line says one skill, one job.", "--ids", a, "--package", pkg);
    git("add", "-A"); git("commit", "-qm", "fix 56");
    const s = fbIn(l, "sweep", "--package", pkg);
    const r = recIn(l, a);
    assert(f.code === 0 && f.out.includes("STATE=FIX_ADDED") && readFileSync(join(pkg, "FIXES.md"), "utf8").includes(`| ${R} |`), `fixed: ${f.code} ${f.out}${f.err}`);
    assert(s.code === 0 && s.out.includes(`CLOSED ${a} | ${R} |`) && where(a, l, R).includes("/done/") && r.closed.startsWith("verified ") && r.fixed_by.startsWith("F-"), `sweep: ${s.code} ${s.out}${s.err} ${JSON.stringify(r)}`);
    assert(fbIn(l, "check", "--package", pkg).out.trim() === "STATE=CLEAN", "check after the sweep");
    return `${a} closed by ${r.fixed_by}`;
  });

  check("skill-feedback-57", "a record without the field text is whole: check reports nothing, seen and summary keep it so, check --repair adds the line text empty after error and changes no other line", () => {
    const l = logOf("c57"), id = "20261201-old-0057";
    const head = `id: ${id}\nskill: ${R}\ntype: missing\nfound: use\nstatus: open\nseen: 1\nfirst: ${new Date().toISOString().slice(0, 10)}T10:00-0700\n` +
      `last: ${new Date().toISOString().slice(0, 10)}T10:00-0700\nuser: u\nmodel: m\nversion: v\nproject: p\ncommand:\nerror:\n`;
    const tail = "problem: c57 an old record.\nfix: Add a line.\nfixed_by:\nclosed:\nproof:\n";
    mkdirSync(join(l, R, "open"), { recursive: true });
    writeFileSync(join(l, R, "open", `${id}.md`), head + tail);
    fbIn(l, "check", "--repair", "--package", pkg);  // the INDEX.md files first
    const before = readFileSync(join(l, R, "open", `${id}.md`), "utf8");
    writeFileSync(join(l, R, "open", `${id}.md`), head + tail);
    const c = fbIn(l, "check", "--package", pkg), s = fbIn(l, "summary", R, "--package", pkg);
    const unchanged = readFileSync(join(l, R, "open", `${id}.md`), "utf8") === head + tail;
    const n = fbIn(l, "seen", id), seen = readFileSync(join(l, R, "open", `${id}.md`), "utf8"), c2 = fbIn(l, "check", "--package", pkg);
    writeFileSync(join(l, R, "open", `${id}.md`), head + tail);
    const f = fbIn(l, "check", "--repair", "--package", pkg);
    const after = readFileSync(join(l, R, "open", `${id}.md`), "utf8");
    assert(before === head + "text: \n" + tail, `the first repair: ${before}`);
    assert(c.code === 0 && c.out.trim() === "STATE=CLEAN" && unchanged, `check: ${c.code} ${c.out}${c.err}`);
    assert(s.code === 0 && s.out.includes(`  ${id} | missing |`) && !s.err.trim(), `summary: ${s.code} ${s.out}${s.err}`);
    assert(n.code === 0 && seen.includes("seen: 2\n") && !/^text:/m.test(seen) && c2.out.trim() === "STATE=CLEAN", `seen: ${n.out}${n.err}${c2.out}\n${seen}`);
    assert(f.code === 0 && /STATE=CLEAN\s*$/.test(f.out) && !/^OLD /m.test(f.out) && after === head + "text: \n" + tail, `repair: ${f.code} ${f.out}${f.err}\n${after}`);
    return "check clean, the record untouched, seen keeps it without text; --repair: text added after error";
  });

  check("skill-feedback-59", "close --reason fixed: an entry of rules goes to done/ with closed fixed and its proof (the file and the new line), check clean; without --proof refused; seen opens it again as CAME_BACK, the proof in fixed_by; for a skill's problem refused with a line that points to sweep", () => {
    const l = logOf("c59");
    const a = idOf(addR(l, "unclear", "c59: the AI read reuse as join.", "--fix", "Reword the line.", "--text", TEXT).out);
    const p = idOf(addIn(l, "c59 a problem of the skill.").out);
    const proof = "AGENTS.md of the project: the line reads - One skill, one job.";
    const none = fbIn(l, "close", a, "--reason", "fixed", "--package", pkg), stays = where(a, l, R).includes("/open/");
    const c = fbIn(l, "close", a, "--reason", "fixed", "--proof", proof, "--package", pkg);
    const r = recIn(l, a), k = fbIn(l, "check", "--package", pkg);
    const sk = fbIn(l, "close", p, "--reason", "fixed", "--proof", proof, "--package", pkg);
    assert(none.code === 2 && none.err.includes("--reason fixed needs --proof") && stays, `no proof: ${none.code} ${none.err}`);
    assert(c.code === 0 && c.out.trim() === `STATE=CLOSED ID=${a}` && where(a, l, R).includes("/done/") && /^fixed \d{4}-\d\d-\d\dT/.test(r.closed) &&
      r.proof === proof && r.status === "closed" && r.fixed_by === "", `close: ${c.code} ${c.out}${c.err} ${JSON.stringify(r)}`);
    assert(k.code === 0 && k.out.trim() === "STATE=CLEAN", `check: ${k.out}${k.err}`);
    assert(sk.code === 2 && /for rules only/.test(sk.err) && /sweep/.test(sk.err) && where(p, l, SK).includes("/open/"), `a skill's problem: ${sk.code} ${sk.out}${sk.err}`);
    const n = fbIn(l, "seen", a);
    assert(n.code === 0 && n.out.trim() === `STATE=CAME_BACK ID=${a} SEEN=2 FIXED_BY=${proof}` && where(a, l, R).includes("/open/") &&
      recIn(l, a).closed === "" && recIn(l, a).fixed_by === proof, `seen: ${n.out}${n.err}`);
    return `${c.out.trim()}; refused for ${SK}; seen opened it again as CAME_BACK`;
  });

  check("skill-feedback-60", "a miss of rules closed as fixed that happens again: summary rules lists it after the open entries, with its text and its fix, and the open entries and the STATE line as before; add of the same miss on the line the fix wrote, or on the old line, answers STATE=DUPLICATE with its id (exit 3) and writes nothing; seen opens it again as CAME_BACK with the fix in fixed_by, check clean; a skill's problem closed as verified comes back as before; SKILL.md and misses.md say so", () => {
    const l = logOf("c60");
    const OLD = "Answer in tables when numbers are compared.", NEW = "Answer in plain text; a table only when the user asks.";
    const open = idOf(addR(l, "ignored", "c60: an open entry.", "--fix", "A sharper line.", "--text", TEXT).out);
    const a = idOf(addR(l, "wrong", "c60: answered with a table, the user wanted plain text.", "--fix", "Rewrite the line of the user's AGENTS.md.",
      "--text", `${OLD} (the user's AGENTS.md)`).out);
    const proof = `the user's AGENTS.md: ${NEW}`;
    const c = fbIn(l, "close", a, "--reason", "fixed", "--proof", proof, "--package", pkg);
    const day = recIn(l, a).closed.slice(6, 16);
    const s = fbIn(l, "summary", R, "--package", pkg), lines = s.out.split("\n");
    const o = lines.indexOf(`  ${open} | ignored | seen 1 | last ${recIn(l, open).last} | c60: an open entry.`);
    const at = lines.indexOf(`  ${a} | fixed ${day} | wrong | seen 1 | c60: answered with a table, the user wanted plain text.`);
    assert(c.code === 0 && s.code === 0 && lines.includes(`SKILL ${R}: open=1 done=1  FILES=${join(l, R)}`) && o >= 0 &&
      lines[o + 1] === `    text: ${TEXT}` && at === o + 2 && lines[at + 1] === `    text: ${OLD} (the user's AGENTS.md)` &&
      lines[at + 2] === `    fix: ${proof}` && lines[at + 3] === "STATE=SUMMARY SKILLS=1 OPEN=1 DONE=1", `summary: ${s.code} ${s.out}${s.err}`);
    const again = addR(l, "wrong", "c60: a table again although the rule says plain text.", "--fix", "Rewrite the line again.",
      "--text", `${NEW} (the user's AGENTS.md)`);
    const before = addR(l, "wrong", "c60: a table, the old line in a project's file.", "--fix", "Rewrite it there.",
      "--text", `AGENTS.md of the project: ${OLD}`);
    for (const [tag, r] of [["the new line", again], ["the old line", before]]) {
      assert(r.code === 3 && r.out.trim() === `STATE=DUPLICATE ID=${a} FILE=${join(l, R, "done", `${a}.md`)}`, `${tag}: ${r.code} ${r.out}${r.err}`);
    }
    assert(opens(l) === 1, `records written: ${readdirSync(join(l, R, "open"))}`);
    const n = fbIn(l, "seen", a), r = recIn(l, a), k = fbIn(l, "check", "--package", pkg);
    assert(n.code === 0 && n.out.trim() === `STATE=CAME_BACK ID=${a} SEEN=2 FIXED_BY=${proof}` && where(a, l, R).includes("/open/") &&
      r.status === "open" && r.fixed_by === proof && r.closed === "" && r.proof === "" && r.text === `${OLD} (the user's AGENTS.md)`,
      `seen: ${n.code} ${n.out}${n.err} ${JSON.stringify(r)}`);
    assert(k.code === 0 && k.out.trim() === "STATE=CLEAN", `check: ${k.code} ${k.out}${k.err}`);
    const s2 = fbIn(l, "summary", R, "--package", pkg);
    assert(s2.out.includes(`  ${a} | wrong | seen 2 | last `) && !s2.out.includes("| fixed ") && s2.out.includes("STATE=SUMMARY SKILLS=1 OPEN=2 DONE=0"),
      `summary after seen: ${s2.out}${s2.err}`);
    // a skill's problem closed as verified: as before
    const v = idOf(addIn(l, "c60 a problem of the skill, fixed, then back.").out);
    const f = fbIn(l, "fixed", SK, "--change", "c60", "--ids", v, "--package", pkg), fid = (f.out.match(/FIX=(\S+)/) || [])[1];
    git("add", "-A"); git("commit", "-qm", "fix 60");
    const w = fbIn(l, "sweep", "--package", pkg), vb = fbIn(l, "seen", v);
    assert(w.out.includes(`CLOSED ${v} |`) && vb.out.trim() === `STATE=CAME_BACK ID=${v} SEEN=2 FIXED_BY=${fid}` && rec(v, l).fixed_by === fid &&
      where(v, l).includes("/open/"), `verified: ${w.out}${vb.out}${vb.err}`);
    const md = readFileSync(join(skillDir(SK), "SKILL.md"), "utf8"), ms = readFileSync(join(skillDir(SK), "references", "misses.md"), "utf8");
    assert(md.includes("`CAME_BACK`, a problem closed as `verified` or an entry of `rules` closed as `fixed`") &&
      md.includes("`summary rules` lists after them each entry closed as `fixed`") && ms.includes("a miss listed as fixed has come back") &&
      ms.includes("`STATE=DUPLICATE` from `add` (step 4) names the entry to count"), "SKILL.md or misses.md does not name the entries fixed");
    return `${a}: listed as fixed, the new and the old line DUPLICATE, CAME_BACK with its fix; ${v} CAME_BACK FIXED_BY=${fid}`;
  });

  check("skill-feedback-61", "add rules compares the lines without case, spaces at the ends, quotes and a note in brackets that names the file: the three ways of writing the file note answer STATE=DUPLICATE for an open entry and for one closed as fixed; a line under 6 words that differs, a part of the fixed line, another type and an entry closed as not-a-problem are new entries", () => {
    const l = logOf("c61");
    const LINE = "Submit every job as a script file from the folder it runs in.", F = "Answer in plain text; a table only when the user asks.";
    const NOTES = ["(molagent rules, AGENTS.md)", "(file: /work/agent/AGENTS.md)", "(AGENTS.md of the package)"];
    const o = idOf(addR(l, "unclear", "c61: an open entry.", "--fix", "Say which folder.", "--text", `AGENTS.md: - ${LINE}`).out);
    const fx = idOf(addR(l, "wrong", "c61: answered with a table.", "--fix", "Rewrite the line.", "--text", "AGENTS.md: - Answer in tables when numbers are compared.").out);
    const c = fbIn(l, "close", fx, "--reason", "fixed", "--proof", `/work/agent/AGENTS.md: - ${F}`, "--package", pkg);
    assert(c.code === 0, `close: ${c.out}${c.err}`);
    const bad = [];
    NOTES.forEach((note, k) => {
      const r1 = addR(l, "unclear", `c61 open ${k}: the same line again.`, "--fix", "Say which folder.", "--text", `  "${LINE.toUpperCase()}" ${note}  `);
      const r2 = addR(l, "wrong", `c61 fixed ${k}: a table again.`, "--fix", "Rewrite it.", "--text", `'${F}' ${note}`);
      if (!(r1.code === 3 && r1.out.includes(`STATE=DUPLICATE ID=${o} `))) bad.push(`open, ${note}: ${r1.code} ${r1.out}${r1.err}`);
      if (!(r2.code === 3 && r2.out.includes(`STATE=DUPLICATE ID=${fx} `))) bad.push(`fixed, ${note}: ${r2.code} ${r2.out}${r2.err}`);
    });
    assert(!bad.length, bad.join(" / "));
    const short = idOf(addR(l, "wrong", "c61: short names.", "--fix", "Say how short.", "--text", "AGENTS.md: - Use short names.").out);
    const same = addR(l, "wrong", "c61: short names, the same text.", "--fix", "Say how short.", "--text", "agents.md: - use short names.");
    assert(same.code === 3 && same.out.includes(`ID=${short} `), `the same short text: ${same.code} ${same.out}${same.err}`);
    const npa = idOf(addR(l, "ignored", "c61: not a problem.", "--fix", "None.", "--text", `AGENTS.md: - ${F}`).out);
    fbIn(l, "close", npa, "--reason", "not-a-problem", "--proof", "The user changed their mind.", "--package", pkg);
    const n0 = opens(l);
    const fresh = [
      ["a short line in another form", "wrong", "Use short names. (AGENTS.md of the package)"],
      ["a part of the fixed line", "wrong", "a table only when the user asks. (AGENTS.md)"],
      ["the fixed line under another type", "unclear", `${F} (AGENTS.md)`],
      ["the line of an entry closed as not-a-problem", "ignored", `${F} (AGENTS.md of the package)`],
    ].map(([tag, type, text], k) => [tag, addR(l, type, `c61 new ${k}: ${tag}.`, "--fix", "A fix.", "--text", text)])
      .filter(([, r]) => !(r.code === 0 && r.out.startsWith("STATE=LOGGED"))).map(([tag, r]) => `${tag}: ${r.code} ${r.out}${r.err}`);
    assert(!fresh.length && opens(l) === n0 + 4, fresh.join(" / "));
    return `3 notes x (open, fixed) DUPLICATE; 4 look-alikes logged as new entries`;
  });

  check("skill-feedback-62", "an old record (no field text) of rules closed as fixed: check clean and the file unchanged; summary rules lists it with its fix and no text line; seen opens it again as CAME_BACK and adds no text line; check clean", () => {
    const l = logOf("c62"), id = "20261201-old-0062", day = new Date().toISOString().slice(0, 10);
    const proof = "AGENTS.md: - Name each job after the folder it runs in.";
    const body = `id: ${id}\nskill: ${R}\ntype: missing\nfound: use\nstatus: closed\nseen: 1\nfirst: ${day}T10:00-0700\nlast: ${day}T10:00-0700\n` +
      `user: u\nmodel: m\nversion: v\nproject: p\ncommand:\nerror:\nproblem: c62 an old record.\nfix: Add a line.\nfixed_by:\n` +
      `closed: fixed ${day}T11:00-0700\nproof: ${proof}\n`;
    const file = join(l, R, "done", `${id}.md`);
    mkdirSync(join(l, R, "done"), { recursive: true });
    writeFileSync(file, body);
    fbIn(l, "check", "--repair", "--package", pkg);  // the INDEX.md files first
    writeFileSync(file, body);
    const c = fbIn(l, "check", "--package", pkg), s = fbIn(l, "summary", R, "--package", pkg);
    const lines = s.out.split("\n"), at = lines.indexOf(`  ${id} | fixed ${day} | missing | seen 1 | c62 an old record.`);
    assert(c.code === 0 && c.out.trim() === "STATE=CLEAN" && readFileSync(file, "utf8") === body, `check: ${c.code} ${c.out}${c.err}`);
    assert(s.code === 0 && at >= 0 && lines[at + 1] === `    fix: ${proof}` && s.out.includes("STATE=SUMMARY SKILLS=0 OPEN=0 DONE=1"), `summary: ${s.out}${s.err}`);
    const n = fbIn(l, "seen", id), open = join(l, R, "open", `${id}.md`);
    const text = existsSync(open) ? readFileSync(open, "utf8") : "";
    assert(n.code === 0 && n.out.trim() === `STATE=CAME_BACK ID=${id} SEEN=2 FIXED_BY=${proof}` && !existsSync(file) &&
      !/^text:/m.test(text) && text.includes(`fixed_by: ${proof}\n`), `seen: ${n.out}${n.err}\n${text}`);
    const k = fbIn(l, "check", "--package", pkg);
    assert(k.code === 0 && k.out.trim() === "STATE=CLEAN", `check after seen: ${k.out}${k.err}`);
    return `${id}: listed as fixed, CAME_BACK, no text line added`;
  });

  check("skill-feedback-63", "rules: two texts that name their files by two different paths are two lines: the same line missed in the files of two projects logs a second entry; missed in file two after file one's entry was closed as fixed, logs an entry and leaves the fixed one closed; the same file in another form (a note or a prefix, ~/ or its absolute form) and a text without a path answer STATE=DUPLICATE as before", () => {
    const l = logOf("c63"), l2 = logOf("c63b"), l3 = logOf("c63c"), home = join(root, "c63home");
    const LINE = "Run every test of a change inside a batch job, never on the login node.";
    const ONE = "/work/project-one/AGENTS.md", TWO = "/work/project-two/AGENTS.md";
    const add = (dir, problem, text) => run("python3", [SCRIPT, "add", R, "--type", "ignored", "--problem", problem, "--fix", "A sharper line.",
      "--text", text], { MOLAGENT_FEEDBACK_DIR: dir, HOME: home });
    // two open misses of one line in two files
    const a = idOf(add(l, "c63: a test on the login node in project one.", `${LINE} (${ONE})`).out);
    const b = add(l, "c63: a test on the login node in project two.", `${LINE} (${TWO})`);
    assert(a && b.code === 0 && b.out.startsWith("STATE=LOGGED") && opens(l) === 2, `file two: ${b.code} ${b.out}${b.err}`);
    const same = add(l, "c63: file one again, in another form.", `"${LINE}" (file: ${ONE})`);
    const before = add(l, "c63: file one again, named before the line.", `${ONE}: - ${LINE}`);
    const none = add(l, "c63: the line again, no path.", `${LINE} (the project's AGENTS.md)`);
    for (const [tag, r] of [["a note", same], ["a prefix", before]]) {
      assert(r.code === 3 && r.out.includes(`STATE=DUPLICATE ID=${a} `), `file one, ${tag}: ${r.code} ${r.out}${r.err}`);
    }
    assert(none.code === 3 && none.out.startsWith("STATE=DUPLICATE ID=") && opens(l) === 2, `no path: ${none.code} ${none.out}${none.err}`);
    // a line number after the path names the same file
    for (const n of [":12", ":12-14", ":12:5"]) {
      const r = add(l, `c63: file one again, at line ${n}.`, `${LINE} (${ONE}${n})`);
      assert(r.code === 3 && r.out.includes(`STATE=DUPLICATE ID=${a} `), `file one${n}: ${r.code} ${r.out}${r.err}`);
      const g = add(l, `c63: file one again, as grep -n gives it at ${n}.`, `${ONE}${n}: - ${LINE}`);
      assert(g.code === 3 && g.out.includes(`STATE=DUPLICATE ID=${a} `), `${ONE}${n}: before the line: ${g.code} ${g.out}${g.err}`);
    }
    // ~/ and its absolute form
    const t = idOf(add(l2, "c63: a test on the login node.", `${LINE} (~/proj/AGENTS.md)`).out);
    const abs = add(l2, "c63: the same, the absolute form.", `${join(home, "proj", "AGENTS.md")}: ${LINE}`);
    assert(t && abs.code === 3 && abs.out.includes(`STATE=DUPLICATE ID=${t} `) && opens(l2) === 1, `~/: ${abs.code} ${abs.out}${abs.err}`);
    // a link to the folder names the same file
    mkdirSync(join(home, "proj"), { recursive: true }); symlinkSync(join(home, "proj"), join(home, "proj-link"));
    const ln = add(l2, "c63: the same, through a link.", `${LINE} (${join(home, "proj-link", "AGENTS.md")})`);
    assert(ln.code === 3 && ln.out.includes(`STATE=DUPLICATE ID=${t} `) && opens(l2) === 1, `a link: ${ln.code} ${ln.out}${ln.err}`);
    // file one fixed, file two missed
    const f = idOf(add(l3, "c63: a test on the login node in project one.", `${LINE} (${ONE})`).out);
    const c = fbIn(l3, "close", f, "--reason", "fixed", "--proof", `${ONE}: Every test of a change runs inside a batch job; the login node runs none.`, "--package", pkg);
    const g = add(l3, "c63: a test on the login node in project two.", `${LINE} (${TWO})`);
    assert(c.code === 0 && g.code === 0 && g.out.startsWith("STATE=LOGGED") && opens(l3) === 1 && where(f, l3, R).includes("/done/") &&
      recIn(l3, f).closed.startsWith("fixed "), `file two after the fix: ${c.out}${c.err}${g.code} ${g.out}${g.err}`);
    const ctl = add(l3, "c63: file one again.", `"${LINE}" (file: ${ONE})`);
    assert(ctl.code === 3 && ctl.out.includes(`STATE=DUPLICATE ID=${f} `), `file one after the fix: ${ctl.code} ${ctl.out}${ctl.err}`);
    return `two files: two entries; one file in 3 forms, 3 line numbers after it and before the line, and no path: DUPLICATE; ~/ = absolute = a link; file two after file one's fix: LOGGED, ${f} stays fixed`;
  });

  check("skill-feedback-64", "rules: an entry closed as fixed that comes back twice keeps every fix: after two fixes and two returns its fixed_by and FIXED_BY= hold both proofs, in their order, joined by '; '; a close with a proof already there adds it not again; check clean", () => {
    const l = logOf("c64");
    const P1 = "/work/project-one/AGENTS.md: - Every test of a change runs inside a batch job.";
    const P2 = "/work/project-one/AGENTS.md: - No test on the login node; a batch job runs it.";
    const a = idOf(addR(l, "ignored", "c64: a test on the login node.", "--fix", "A sharper line.", "--text",
      "Run every test of a change inside a batch job, never on the login node. (/work/project-one/AGENTS.md)").out);
    const back = proof => { fbIn(l, "close", a, "--reason", "fixed", "--proof", proof, "--package", pkg); return fbIn(l, "seen", a); };
    const n1 = back(P1), n2 = back(P2), r2 = recIn(l, a), n3 = back(P1), r3 = recIn(l, a);
    assert(n1.out.trim() === `STATE=CAME_BACK ID=${a} SEEN=2 FIXED_BY=${P1}`, `first return: ${n1.out}${n1.err}`);
    assert(n2.out.trim() === `STATE=CAME_BACK ID=${a} SEEN=3 FIXED_BY=${P1}; ${P2}` && r2.fixed_by === `${P1}; ${P2}`,
      `second return: ${n2.out}${n2.err} ${JSON.stringify(r2)}`);
    assert(n3.out.trim() === `STATE=CAME_BACK ID=${a} SEEN=4 FIXED_BY=${P1}; ${P2}` && r3.fixed_by === `${P1}; ${P2}` &&
      where(a, l, R).includes("/open/") && r3.closed === "" && r3.proof === "", `the first fix again: ${n3.out}${n3.err} ${JSON.stringify(r3)}`);
    const k = fbIn(l, "check", "--package", pkg);
    assert(k.code === 0 && k.out.trim() === "STATE=CLEAN", `check: ${k.out}${k.err}`);
    return `${a}: FIXED_BY=<P1>; <P2> after two returns, the same after P1 again`;
  });

  check("skill-feedback-58", "tool_pack.mjs name rules: STATE=TAKEN NAME=rules, exit 5: no skill takes the name", () => {
    const ag = join(root, "c58agent");
    mkdirSync(ag, { recursive: true });
    const r = run(process.execPath, [join(skillDir("tool-pack"), "scripts", "tool_pack.mjs"), "name", R], { PI_CODING_AGENT_DIR: ag, MOLAGENT_EFFECTIVE_CONFIG: "" });
    assert(r.code === 5 && r.out.split("\n")[0] === `STATE=TAKEN NAME=${R}`, `${r.code} ${r.out}${r.err}`);
    return r.out.split("\n")[0];
  });

} finally {
  rmSync(root, { recursive: true, force: true });
}
report();
