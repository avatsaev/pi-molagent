// skill-feedback: one check per fixed problem (the problem id is in each description).
import { mkdirSync, writeFileSync, readFileSync, existsSync, readdirSync, rmSync } from "node:fs";
import { join } from "node:path";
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
const rec = (id) => Object.fromEntries(readFileSync(join(log, SK, `${id}.md`), "utf8").trim().split("\n")
  .map(l => { const i = l.indexOf(": "); return i < 0 ? [l.replace(/:$/, ""), ""] : [l.slice(0, i), l.slice(i + 2)]; }));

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
  check("skill-feedback-8", "62ae: check <skill> reports only that skill", () => {
    mkdirSync(join(log, "other"), { recursive: true });
    writeFileSync(join(log, "other", "stray.txt"), "x");
    const one = fb("check", SK, "--package", pkg);
    const all = fb("check", "--package", pkg);
    rmSync(join(log, "other"), { recursive: true, force: true });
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
} finally {
  rmSync(root, { recursive: true, force: true });
}
report();
