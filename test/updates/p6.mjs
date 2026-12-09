// The user's own versions of shipped skills and the first session after an update (lib/user_skills.mjs,
// lib/updates.mjs, extension/updates.ts): A120 onward. Run from test/acceptance.mjs with its check and assert.
// Every case works in a package of its own making (a git repository with commits A and B) and in agent folders of
// its own under a temporary folder; nothing outside them is written.
import { chmodSync, cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, readlinkSync,
         renameSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";

export async function run({ check, assert, PKG, renderDoctorReport = null }) {
  const lib = n => import(pathToFileURL(join(PKG, "lib", n)).href);
  const US = await lib("user_skills.mjs");
  const UP = await lib("updates.mjs");
  const SV = await lib("skills_view.mjs");
  const ST = await lib("status.mjs");
  // pi's frontmatter parser, from the package's peer dependency (node_modules/@earendil-works/pi-coding-agent)
  const piParser = SV.loadPiParser ? await SV.loadPiParser() : false;
  const T = mkdtempSync(join(tmpdir(), "molagent-p6-"));
  const P = join(T, "pkg");
  const sh = (cmd, args, opts = {}) => {
    const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 120000, ...opts });
    return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" };
  };
  const git = (...a) => sh("git", ["-C", P, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", ...a]);
  const cleanEnv = extra => {
    const e = { ...process.env, ...extra };
    for (const k of ["MOLAGENT_FEEDBACK_DIR", "MOLAGENT_CONFIG", "MOLAGENT_SKILLS"]) if (!(k in (extra ?? {}))) delete e[k];
    return e;
  };
  const read = p => readFileSync(p, "utf8");
  const write = (p, t) => { mkdirSync(join(p, ".."), { recursive: true }); writeFileSync(p, t); };
  const ALPHA = ["---", "name: alpha", "description: A test skill. Use when testing.", "---", "", "# alpha", "",
                 "line 8 one", "line 9 two", "line 10 three", "line 11 four", "line 12 five", ""].join("\n");
  const alphaDir = join(P, "packs", "building-analysis", "structures", "alpha");
  const betaDir = join(P, "packs", "building-analysis", "structures", "beta");
  const edit = (file, from, to) => { const t = read(file); if (!t.includes(from)) throw new Error(`${file}: no ${from}`); writeFileSync(file, t.replace(from, to)); };
  const NEWS_A = "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- Entry one of A.\n  Its second line.\n- Entry two of A.\n\n## [1.0.0] — 2026-05-14\n\n### Fixed\n\n- An old fix.\n";

  // ── the package at commit A ────────────────────────────────────────────────
  cpSync(join(PKG, "lib"), join(P, "lib"), { recursive: true });
  cpSync(join(PKG, "tools"), join(P, "tools"), { recursive: true });
  cpSync(join(PKG, "catalog.json"), join(P, "catalog.json"));
  cpSync(SV.scanSkills(PKG).skills.find(s => s.name === "skill-feedback").dir, join(P, "packs", "core", "meta", "skill-feedback"), { recursive: true });
  write(join(alphaDir, "SKILL.md"), ALPHA);
  write(join(alphaDir, "scripts", "run.sh"), "#!/bin/bash\necho alpha\n");
  chmodSync(join(alphaDir, "scripts", "run.sh"), 0o755);
  write(join(betaDir, "SKILL.md"), "---\nname: beta\ndescription: Another test skill. Use when testing.\n---\n\n# beta\n");
  write(join(P, "package.json"), '{"name": "molagent", "version": "1.4.0", "type": "module"}\n');
  write(join(P, "CHANGELOG.md"), NEWS_A);
  write(join(P, "AGENTS.md"), "# rules\n");
  write(join(P, ".gitignore"), "node_modules\n");
  git("init", "-q"); git("add", "-A"); git("commit", "-qm", "A");
  const A = git("rev-parse", "HEAD").out.trim();
  const ag = name => { const d = join(T, name, "agent"); mkdirSync(d, { recursive: true }); return d; };

  // ─── A120: the folder hash ────────────────────────────────────────────────
  {
    const c = join(T, "hash", "alpha");
    cpSync(alphaDir, c, { recursive: true });
    const h0 = US.hashFolder(alphaDir);
    const same = [], differ = [], notUndone = [];
    const probe = (what, fn, undo) => {
      fn(); (US.hashFolder(c) === h0 ? same : differ).push(what); undo();
      if (US.hashFolder(c) !== h0) notUndone.push(what);
    };
    const results = [
      ["a copy", () => {}, () => {}, "same"],
      [".molagent-base.json at the top", () => write(join(c, ".molagent-base.json"), "{}"), () => rmSync(join(c, ".molagent-base.json")), "same"],
      ["__pycache__/x.pyc", () => write(join(c, "scripts", "__pycache__", "x.pyc"), "x"), () => rmSync(join(c, "scripts", "__pycache__"), { recursive: true }), "same"],
      ["an empty folder", () => mkdirSync(join(c, "empty")), () => rmSync(join(c, "empty"), { recursive: true }), "same"],
      ["one byte of SKILL.md", () => edit(join(c, "SKILL.md"), "line 8 one", "line 8 onE"), () => edit(join(c, "SKILL.md"), "line 8 onE", "line 8 one"), "differ"],
      ["the executable bit of run.sh", () => chmodSync(join(c, "scripts", "run.sh"), 0o644), () => chmodSync(join(c, "scripts", "run.sh"), 0o755), "differ"],
      ["a new file", () => write(join(c, "references", "x.md"), "x"), () => rmSync(join(c, "references"), { recursive: true }), "differ"],
      ["a .molagent-base.json below the top", () => write(join(c, "scripts", ".molagent-base.json"), "{}"), () => rmSync(join(c, "scripts", ".molagent-base.json")), "differ"],
    ];
    const got = results.map(([what, fn, undo, want]) => { probe(what, fn, undo); return [what, want]; });
    const cli = sh("node", [join(PKG, "lib", "user_skills.mjs"), "hash", c]);
    check("A120", "one folder hash (lib/user_skills.mjs hashFolder): a copy, a .molagent-base.json at the top, __pycache__ and an empty folder keep it; a byte, an executable bit or a new file change it; the command line prints the same", () => {
      assert(!notUndone.length, `not undone: ${notUndone}`);
      for (const [what, want] of got) assert((want === "same" ? same : differ).includes(what), `${what}: expected ${want}; same ${same.join(", ")}; differ ${differ.join(", ")}`);
      assert(/^sha256:[0-9a-f]{64}$/.test(h0), `hash ${h0}`);
      assert(cli.code === 0 && cli.out.trim() === h0, `cli: ${cli.code} ${cli.out}${cli.err}`);
      return `${same.length} kept it, ${differ.length} changed it; ${h0.slice(0, 19)}…`;
    });
  }

  // ─── A121: make it mine ──────────────────────────────────────────────────
  const mine = (agent, name, ...more) => sh("node", [join(P, "lib", "user_skills.mjs"), "mine", name, ...more],
                                           { env: cleanEnv({ PI_CODING_AGENT_DIR: agent }) });
  {
    const a = ag("mine");
    const r1 = mine(a, "alpha");
    const own = join(a, "skills", "alpha-local");
    const b = (() => { try { return JSON.parse(read(join(own, ".molagent-base.json"))); } catch { return null; } })();
    const r2 = mine(a, "alpha");
    const r3 = mine(a, "no-such-skill");
    const r4 = sh("node", [join(P, "lib", "user_skills.mjs"), "mine", "beta", "--agent", a]);
    const from = join(T, "mine-from", "beta"); cpSync(betaDir, from, { recursive: true }); write(join(from, "SKILL.md"), read(join(betaDir, "SKILL.md")) + "\nchanged\n");
    const a2 = ag("mine-from");
    const r5 = mine(a2, "beta", "--from", from);
    const b5 = JSON.parse(read(join(a2, "skills", "beta-local", ".molagent-base.json")));
    check("A121", "make it mine: the shipped folder copied to <agent>/skills/<name>-local/ (its SKILL.md named <name>-local) with .molagent-base.json {base, name, package {version, commit}, shipped, hash, date}; again: ALREADY_MINE exit 4; an unknown name: NO_SKILL exit 3; --from: that folder's files on the shipped base", () => {
      assert(r1.code === 0 && /^STATE=MINE NAME=alpha DIR=\S+ HASH=sha256:/m.test(r1.out), `mine: ${r1.code} ${r1.out}${r1.err}`);
      assert(US.ownHash(own, "alpha") === US.hashFolder(alphaDir) && US.hashFolder(own) !== US.hashFolder(alphaDir) && !existsSync(join(a, "molagent", "bases")), "own differs from the shipped folder, or a bases folder was made");
      assert(/^name: alpha-local$/m.test(read(join(own, "SKILL.md"))) && !existsSync(join(a, "skills", "alpha")), "SKILL.md not named alpha-local, or a folder skills/alpha made");
      assert(b && b.base === 1 && b.name === "alpha" && b.package?.version === "1.4.0" && b.package?.commit === A &&
             b.shipped === "packs/building-analysis/structures/alpha" && b.hash === US.hashFolder(alphaDir) && /^\d{4}-\d\d-\d\d$/.test(b.date) &&
             Object.keys(b).sort().join(",") === "base,date,hash,name,package,shipped", `base file ${JSON.stringify(b)}`);
      assert(r2.code === 4 && r2.out.includes("STATE=ALREADY_MINE NAME=alpha") && r2.out.includes("BASE=recorded"), `again: ${r2.code} ${r2.out}`);
      assert(r3.code === 3 && r3.out.includes("STATE=NO_SKILL NAME=no-such-skill"), `unknown: ${r3.code} ${r3.out}`);
      assert(r4.code === 0 && existsSync(join(a, "skills", "beta-local", ".molagent-base.json")), `--agent: ${r4.code} ${r4.out}${r4.err}`);
      assert(r5.code === 0 && US.ownHash(join(a2, "skills", "beta-local"), "beta") === US.hashFolder(from) && b5.hash === US.hashFolder(betaDir), `--from: ${r5.out}${r5.err}`);
      return "made, refused twice, made with --agent and with --from";
    });
  }

  // ─── A122: the own version in the skill list, the view and readiness ─────
  {
    const a = ag("scan");
    mine(a, "alpha");
    const own = join(a, "skills", "alpha-local");
    edit(join(own, "SKILL.md"), "description: A test skill. Use when testing.", "description: A test skill. Use when testing.\nmetadata:\n  requires: vmd");
    cpSync(betaDir, join(a, "skills", "beta"), { recursive: true });          // a hand copy: unknown base
    write(join(a, "skills", "gamma", "SKILL.md"), "---\nname: gamma\ndescription: A skill of the user's own. Use when testing.\n---\n");  // a skill of the user's own, in no pack
    write(join(a, "skills", "delta", "SKILL.md"), "---\nname: delta\n---\n");  // no description: pi does not load it
    const scanned = SV.scanSkills(P, a);
    const scan = scanned.skills, plain = SV.scanSkills(P).skills;
    const view = join(T, "scan", "view"), view0 = join(T, "scan", "view0");
    SV.buildView(view, P, a); SV.buildView(view0, P);
    const tools = await ST.toolStates(P, {}, { env: { PATH: "" }, elsewhere: false });
    const withOwn = ST.skillStates(scan, tools).find(s => s.name === "alpha");
    const without = ST.skillStates(plain, tools).find(s => s.name === "alpha");
    const status = ST.buildStatus({ pkgRoot: P, tools, skills: scan });
    check("A122", "scanSkills(pkg, agent): an own version takes the shipped one's place (folder, requires line, own based or unknown); the view links to it; readiness and status.json read its requires line; the user's own new skill is listed in no pack and linked, one pi does not load is left out with its line", () => {
      const al = scan.find(s => s.name === "alpha"), be = scan.find(s => s.name === "beta");
      assert(al.dir === own && al.shipped === alphaDir && al.own === "based" && al.requires.join(" ") === "vmd", `alpha ${JSON.stringify(al)}`);
      assert(be.dir === join(a, "skills", "beta") && be.own === "unknown", `beta ${JSON.stringify(be)}`);
      const ga = scan.find(s => s.name === "gamma");
      assert(ga && ga.dir === join(a, "skills", "gamma") && ga.field === null && ga.pack === null && !("own" in ga) && !scan.some(s => s.name === "delta") &&
             scan.length === plain.length + 1, `names ${scan.map(s => s.name)}; gamma ${JSON.stringify(ga)}`);
      assert(scanned.problems.filter(p => p.startsWith(join(a, "skills", "delta", "SKILL.md"))).length === 1 && !scanned.problems.some(p => p.includes("gamma")), `problems: ${scanned.problems.join(" | ")}`);
      assert(plain.find(s => s.name === "alpha").dir === alphaDir && !("own" in plain.find(s => s.name === "alpha")), "without agent the shipped folder");
      assert(readlinkSync(join(view, "alpha")) === own && readlinkSync(join(view, "alpha-local")) === own && al.local === "alpha-local" &&
             readlinkSync(join(view0, "alpha")) === alphaDir && !existsSync(join(view0, "alpha-local")) &&
             readlinkSync(join(view, "gamma")) === join(a, "skills", "gamma") && !existsSync(join(view, "delta")) && !existsSync(join(view0, "gamma")), "view links");
      assert(withOwn.state === "blocked" && withOwn.waiting_for.join() === "vmd" && without.state === "ready", `ready: ${JSON.stringify(withOwn)} / ${JSON.stringify(without)}`);
      const st = status.skills.find(s => s.name === "alpha");
      assert(st.state === "blocked" && st.waiting_for.join() === "vmd", `status ${JSON.stringify(st)}`);
      return "alpha own (based, requires vmd: blocked), beta own (unknown), gamma in no pack and linked, delta left out";
    });
  }

  // ─── the agent folders of the update cases, made at A ────────────────────
  const cases = {};
  for (const c of ["edited", "unedited", "equal", "unknown", "switch", "pinned", "stuck"]) {
    const a = ag(`u-${c}`);
    cases[c] = a;
    UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    if (c === "unknown") { cpSync(alphaDir, join(a, "skills", "alpha"), { recursive: true }); edit(join(a, "skills", "alpha", "SKILL.md"), "line 12 five", "line 12 five (hand)"); continue; }
    mine(a, "alpha");
    const f = join(a, "skills", "alpha-local", "SKILL.md");
    if (c === "edited" || c === "switch") edit(f, "line 12 five", "line 12 five (mine)");
    if (c === "equal") { edit(f, "line 9 two", "line 9 TWO (B)"); write(join(a, "skills", "alpha-local", "references", "new.md"), "# new in B\n"); }
    if (c === "pinned") US.useVersion(P, a, "alpha", "mine");         // unedited, kept by the user's choice
    if (c === "stuck") write(join(a, "molagent", "backups"), "a file where the backups folder goes\n");
  }
  // the sweep case: a state at A, two problems logged at A
  const aS = ag("sweep");
  const first = UP.atSessionStart({ pkgRoot: P, agentDir: aS, env: cleanEnv({}) });
  const fbScript = join(P, "packs", "core", "meta", "skill-feedback", "scripts", "skill_feedback.py");
  const fb = (...args) => sh("python3", [fbScript, ...args], { env: cleanEnv({ PI_CODING_AGENT_DIR: aS }) });
  const id1 = /ID=(\S+)/.exec(fb("add", "alpha", "--type", "bug", "--problem", "First.", "--fix", "Fix it.", "--model", "t").out)?.[1];
  const id2 = /ID=(\S+)/.exec(fb("add", "alpha", "--type", "bug", "--problem", "Second.", "--fix", "Fix it.", "--model", "t").out)?.[1];

  // ── commit B: alpha changed, a new reference file, a FIXES.md row, a CHANGELOG entry
  edit(join(alphaDir, "SKILL.md"), "line 9 two", "line 9 TWO (B)");
  write(join(alphaDir, "references", "new.md"), "# new in B\n");
  const fixed = fb("fixed", "alpha", "--ids", `${id1},${id2}`, "--change", "Fixed in B.", "--package", P);
  write(join(P, "CHANGELOG.md"), NEWS_A.replace("### Added\n\n", "### Added\n\n- Entry of B.\n"));
  git("add", "-A"); git("commit", "-qm", "B");
  const B = git("rev-parse", "HEAD").out.trim();
  // pi's update: reset --hard, clean -fdx
  git("reset", "-q", "--hard", B); git("clean", "-qfdx");

  // ─── A123: the session start at A and after the update; the sweep once ───
  {
    const recFile = (id, place) => join(aS, "molagent", "feedback", "alpha", place, `${id}.md`);
    const hold = join(T, "sweep", "held.md");
    const okLogged = existsSync(recFile(id1, "open")) && existsSync(recFile(id2, "open"));
    renameSync(recFile(id2, "open"), hold);          // logged at A, put back only after the update's session
    const s1 = readFileSync(UP.statePath(aS), "utf8");
    const up = UP.atSessionStart({ pkgRoot: P, agentDir: aS, env: cleanEnv({}) });
    const afterUp = JSON.parse(read(UP.statePath(aS)));
    renameSync(hold, recFile(id2, "open"));
    const again = UP.atSessionStart({ pkgRoot: P, agentDir: aS, env: cleanEnv({}) });
    const afterAgain = JSON.parse(read(UP.statePath(aS)));
    check("A123", "state.json: the first session writes {state, package {version, commit}, onboarding, init, update, changelog, sweep}; a new commit is the first session after an update: the sweep runs once and closes the problem B fixed; the next session runs nothing, so a problem B fixes put back after it stays open", () => {
      assert(okLogged && fixed.code === 0, `log: ${okLogged}; fixed: ${fixed.out}${fixed.err}`);
      const s = JSON.parse(s1);
      assert(first.kind === "first" && s.state === 1 && s.package.commit === A && s.package.version === "1.4.0" && s.update === null &&
             "onboarding" in s && "init" in s && Array.isArray(s.changelog) && s.sweep?.commit === A, `first ${first.kind} ${s1}`);
      assert(up.kind === "update" && up.from.commit === A && up.to.commit === B && afterUp.package.commit === B && /^\d{4}-\d\d-\d\d$/.test(afterUp.update), `update ${up.kind}`);
      assert(up.sweep.rec.closed === 1 && afterUp.sweep.commit === B && afterUp.sweep.closed === 1, `sweep ${JSON.stringify(up.sweep)}`);
      assert(existsSync(recFile(id1, "done")) && read(recFile(id1, "done")).includes("proof: fixed by F-"), "id1 not closed");
      assert(up.text.includes("The update fixed one of your logged problems, now closed") && up.text.includes(id1), `text: ${up.text}`);
      assert(again.kind === "same" && again.text === null && afterAgain.sweep.time === afterUp.sweep.time, `again ${again.kind}`);
      assert(existsSync(recFile(id2, "open")) && !existsSync(recFile(id2, "done")), "id2 was swept at the second session");
      return `first, update (closed ${id1}), same (${id2} stays open)`;
    });
    check("A124", "what is new: after the update only the CHANGELOG.md entry not seen yet, in one message; the first session marks every entry seen and says nothing; entries keep their id when their release heading changes", () => {
      assert(up.text.includes("What is new in molagent (1 entry you have not seen") && up.text.includes("- Entry of B.") &&
             !up.text.includes("Entry one of A") && !up.text.includes("An old fix"), `news: ${up.text}`);
      assert(first.text === null && first.state.changelog.length === 3, `first: ${first.text} ${JSON.stringify(first.state.changelog)}`);
      const e1 = UP.changelogEntries(NEWS_A), e2 = UP.changelogEntries(NEWS_A.replace("## [Unreleased]", "## [1.5.0] — 2026-12-04"));
      assert(e1.length === 3 && e1.map(e => e.id).join() === e2.map(e => e.id).join() && e1[0].text === "- Entry one of A.\n  Its second line." &&
             e1[0].release === "[Unreleased]" && e1[0].section === "Added", JSON.stringify(e1));
      const many = "# C\n\n## [9]\n\n### Added\n\n" + Array.from({ length: 40 }, (_, i) => `- e${i}.\n`).join("");
      const m = UP.newsMessage(UP.changelogEntries(many), P);
      assert(m.split("\n").filter(l => l.startsWith("- e")).length === UP.NEWS_MAX && m.includes(`and ${40 - UP.NEWS_MAX} more in CHANGELOG.md`), m);
      return `1 new entry shown of ${UP.changelogEntries(read(join(P, "CHANGELOG.md"))).length}; at most ${UP.NEWS_MAX} entries in one message`;
    });
  }

  // ─── A125-A126: own versions after the update, and the user's switch ────
  {
    const own = c => join(cases[c], "skills", c === "unknown" ? "alpha" : "alpha-local");   // unknown: a hand copy under the shipped name
    const before = Object.fromEntries(Object.keys(cases).map(c => [c, US.hashFolder(own(c))]));
    const states = Object.fromEntries(Object.keys(cases).map(c => [c, US.ownStates(P, cases[c]).find(s => s.name === "alpha")?.state]));
    const ups = Object.fromEntries(Object.keys(cases).map(c => [c, UP.atSessionStart({ pkgRoot: P, agentDir: cases[c], env: cleanEnv({}) })]));
    const next = UP.atSessionStart({ pkgRoot: P, agentDir: cases.edited, env: cleanEnv({}) });
    const used = c => SV.scanSkills(P, cases[c]).skills.find(s => s.name === "alpha")?.dir;
    const backupOf = c => ups[c].settled?.dropped.find(d => d.name === "alpha")?.backup;
    check("A125", "the first session after an update, by itself: an own version the user edited stays in use and is named with the switch (and by newerShipped at the next sessions, not in their message); one never edited, or equal to the new shipped one, goes to the backups and pi uses the shipped one; one copied by hand stays, named as made by hand; an unedited one the user chose with use <name> mine stays and is named; one that cannot be moved to the backups stays, named with the error", () => {
      assert(states.edited === "changed" && states.unedited === "changed" && states.equal === "equal" && states.unknown === "unknown", `states ${JSON.stringify(states)}`);
      assert(US.hashFolder(own("edited")) === before.edited && used("edited") === own("edited"), "edited: not kept in use");
      const t = ups.edited.text ?? "";
      assert(t.includes("pi uses your own version of a skill whose package version changed") && t.includes(`alpha: ${own("edited")}`) &&
             t.includes("user_skills.mjs use <name> ours") && t.includes("use <name> mine"), `edited text: ${t}`);
      assert(next.kind === "same" && !(next.text ?? "").includes("alpha") && UP.newerShipped(P, cases.edited).map(n => n.name).join() === "alpha", `next: ${next.text}`);
      for (const c of ["unedited", "equal"]) {
        assert(!existsSync(own(c)) && backupOf(c) && US.hashFolder(backupOf(c)) === before[c] && used(c) === alphaDir, `${c}: ${JSON.stringify(ups[c].settled)}`);
        assert((ups[c].text ?? "").includes("pi uses the package's new version of alpha") && UP.newerShipped(P, cases[c]).length === 0, `${c} text: ${ups[c].text}`);
      }
      assert(ups.unedited.settled.dropped[0].why === "unchanged since you made it" && ups.equal.settled.dropped[0].why === "the same as the package's", "why");
      assert(US.hashFolder(own("unknown")) === before.unknown && (ups.unknown.text ?? "").includes("made by hand"), `unknown: ${ups.unknown.text}`);
      assert(states.pinned === "changed" && used("pinned") === own("pinned") && !ups.pinned.settled.dropped.length &&
             (ups.pinned.text ?? "").includes(`alpha: ${own("pinned")}`) && UP.newerShipped(P, cases.pinned).length === 1, `pinned: ${ups.pinned.text}`);
      assert(used("stuck") === own("stuck") && ups.stuck.settled.failed.length === 1 && ups.stuck.settled.failed[0].path === own("stuck") &&
             (ups.stuck.text ?? "").includes(`These could not be moved to the backups and stay as they are (pi uses what is there):\n- ${own("stuck")}: `) &&
             UP.newerShipped(P, cases.stuck).length === 1, `stuck: ${JSON.stringify(ups.stuck.settled)} ${ups.stuck.text}`);
      assert(!existsSync(join(cases.edited, "molagent", "bases")) && !existsSync(join(cases.edited, "molagent", "merges")), "a bases or merges folder");
      return "edited, hand copy and the one kept by use mine stay and are named; unedited and equal to the backups; a move that fails is named";
    });
    // a move across file systems (EXDEV): a copy, links kept as links, then the original removed
    const other = existsSync("/dev/shm") && statSync("/dev/shm").dev !== statSync(T).dev ? mkdtempSync("/dev/shm/molagent-p6-") : null;
    let moved = null;
    if (other) {
      const src = join(other, "alpha");
      cpSync(alphaDir, src, { recursive: true });
      symlinkSync("SKILL.md", join(src, "link.md"));
      const want = US.hashFolder(src), to = join(T, "moved-alpha");
      US.moveTo(src, to);
      moved = { gone: !existsSync(src), same: US.hashFolder(to) === want, link: lstatSync(join(to, "link.md")).isSymbolicLink() && readlinkSync(join(to, "link.md")) === "SKILL.md" };
      rmSync(other, { recursive: true, force: true });
    }
    check("A125b", "a move to the backups or your-versions across file systems: a copy with its links kept as links, then the original removed", () => {
      if (!other) return "skipped: /dev/shm is not a second file system here";
      assert(moved.gone && moved.same && moved.link, JSON.stringify(moved));
      return "moved from /dev/shm: same hash, the link kept, the source gone";
    });
    const use = (which, a = cases.switch) => sh("node", [join(P, "lib", "user_skills.mjs"), "use", "alpha", which], { env: cleanEnv({ PI_CODING_AGENT_DIR: a }) });
    const aside = join(cases.switch, "molagent", "your-versions", "alpha-local");
    const steps = [];
    const look = what => steps.push({ what, used: used("switch"), mine: existsSync(own("switch")), aside: existsSync(aside),
                                     newer: UP.newerShipped(P, cases.switch).length });
    const o1 = use("ours"); look("ours");
    const o2 = use("ours"); look("ours again");
    const m1 = use("mine"); look("mine");
    const m2 = use("mine"); look("mine again");
    const o3 = use("ours"); look("ours 2");
    mine(cases.switch, "alpha"); edit(join(own("switch"), "SKILL.md"), "line 8 one", "line 8 one (second)");
    const o4 = use("ours"); look("a second version, ours");
    const olderBackups = readdirSync(join(cases.switch, "molagent", "backups", "your-versions")).filter(n => n.startsWith("alpha-local."));
    const none = use("mine", ag("switch-none")), noSkill = sh("node", [join(P, "lib", "user_skills.mjs"), "use", "nope", "ours"], { env: cleanEnv({ PI_CODING_AGENT_DIR: cases.switch }) });
    check("A126", "the user's switch, both ways and again: use <name> ours sets the own version aside in molagent/your-versions/<name> (pi uses the shipped one); use <name> mine brings it back and stops the newer-package note; twice the same is harmless; a second version set aside sends the first to the backups; nothing to bring back: NONE; no shipped skill: NO_SKILL", () => {
      const want = [["ours", alphaDir, false, true, 0], ["ours again", alphaDir, false, true, 0], ["mine", own("switch"), true, false, 0],
                    ["mine again", own("switch"), true, false, 0], ["ours 2", alphaDir, false, true, 0], ["a second version, ours", alphaDir, false, true, 0]];
      for (const [i, [what, u, m, as, n]] of want.entries()) {
        const g = steps[i];
        assert(g.what === what && g.used === u && g.mine === m && g.aside === as && g.newer === n, `${what}: ${JSON.stringify(g)}`);
      }
      assert(o1.code === 0 && o1.out.startsWith(`STATE=OURS NAME=alpha ASIDE=${aside}`) && o2.code === 0 && o2.out.startsWith("STATE=OURS NAME=alpha;"), `ours: ${o1.out}${o1.err} / ${o2.out}`);
      assert(m1.code === 0 && m1.out.startsWith(`STATE=MINE NAME=alpha DIR=${own("switch")}`) && m2.code === 0, `mine: ${m1.out}${m1.err} / ${m2.out}`);
      assert(o3.code === 0 && o4.code === 0 && olderBackups.length === 1 && read(join(aside, "SKILL.md")).includes("line 8 one (second)") &&
             existsSync(join(aside, ".molagent-aside.json")), `second aside: ${olderBackups} ${o4.out}`);
      assert(none.code === 3 && none.out.startsWith("STATE=NONE") && noSkill.code === 3 && noSkill.out.startsWith("STATE=NO_SKILL"), `none: ${none.out} / ${noSkill.out}`);
      return `${steps.length} switches, each as intended`;
    });
  }

  // ─── A127: renamed config keys ────────────────────────────────────────────
  {
    const a = ag("moves");
    const file = join(a, "molagent.json");
    const raw = '{\n    "cluster": {\n        "name": "café",\n        "old_key": [1, 2],\n        "keep": true\n    },\n    "runner": {"mode": "slurm"},\n    "ligpargen": {"x": "/a/b"}\n}\n';
    writeFileSync(file, raw);
    write(join(a, "molagent", "init.json"), JSON.stringify({ init: 1, files: { [file]: { time: "2026-12-01T10:00:00.000Z", keys: {
      "cluster.old_key": { value: [1, 2], source: { kind: "answer", question: "q" }, date: "2026-12-01" },
      "cluster.keep": { value: true, source: { kind: "answer", question: "k" }, date: "2026-12-01" } }, answers: {} } } }, null, 2));
    const table = [{ old: "cluster.old_key", new: "cluster.new_key", since: "9.9.9" },
                   { old: "ligpargen.x", new: "tools.ligpargen.x", since: "9.9.9" },
                   { old: "runner.gone", new: "runner.there", since: "9.9.9" }];
    const r = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}), table });
    const after = read(file), obj = JSON.parse(after);
    const backups = readdirSync(join(a, "molagent", "backups")).filter(n => n.startsWith("molagent."));
    const rec = JSON.parse(read(join(a, "molagent", "init.json"))).files[file].keys;
    const r2 = UP.applyMoves({ agentDir: a, file, table });
    const both = join(T, "moves-both.json"); writeFileSync(both, '{"cluster": {"old_key": 1, "new_key": 2}}\n');
    const rb = UP.applyMoves({ agentDir: a, file: both, table });
    let real = null; try { real = UP.readMoves(PKG); } catch (e) { real = e.message; }
    check("A127", "renamed config keys: with a table, each old key in the user's file moves to its new name through init's text-keeping writer, every value kept, the other lines as they were, a dated backup equal to the old file byte for byte, its init.json record moved; nothing at a second run; a file with both names is not changed; the package's table reads", () => {
      assert(r.moves.moved.length === 2 && obj.cluster.new_key.join() === "1,2" && !("old_key" in obj.cluster) && obj.tools.ligpargen.x === "/a/b" &&
             JSON.stringify(obj.ligpargen) === "{}" && obj.cluster.name === "café" && obj.cluster.keep === true && obj.runner.mode === "slurm" && !("there" in obj.runner), after);
      for (const ln of raw.split("\n").filter(l => !l.includes("old_key") && !l.includes('"x"'))) assert(after.includes(ln), `line lost: ${ln}`);
      assert(after.includes('\n        "new_key": ['), `indentation: ${after}`);
      assert(backups.length === 1 && readFileSync(join(a, "molagent", "backups", backups[0])).equals(Buffer.from(raw)), `backups ${backups}`);
      assert(rec["cluster.new_key"]?.date === "2026-12-01" && !rec["cluster.old_key"] && rec["cluster.keep"], JSON.stringify(rec));
      assert(r.text.includes("cluster.old_key is now cluster.new_key (since 9.9.9)") && r.text.includes(backups[0]), r.text);
      assert(r2.moved.length === 0 && r2.backup === null && rb.moved.length === 0 && rb.both.length === 1 && read(both) === '{"cluster": {"old_key": 1, "new_key": 2}}\n', `second ${JSON.stringify(r2)} both ${JSON.stringify(rb)}`);
      assert(Array.isArray(real), `lib/config_moves.json: ${real}`);
      return `2 of 3 moved, backup ${backups[0]}; the package's table has ${real.length} entries`;
    });
  }

  // ─── A128: links into the package that no longer exist ───────────────────
  {
    const a = ag("links");
    symlinkSync(join(P, "steering", "AGENTS.md"), join(a, "AGENTS.md"));
    mkdirSync(join(a, "skills"), { recursive: true });
    symlinkSync(join(P, "skills", "beta"), join(a, "skills", "beta"));
    symlinkSync(join(T, "elsewhere"), join(a, "skills", "outside"));
    symlinkSync(alphaDir, join(a, "skills", "alpha"));
    const found = UP.brokenLinks(P, a);
    const r = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    const r2 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    check("A128", "links in the agent folder into the package at a path that no longer exists (AGENTS.md to steering/AGENTS.md, skills/beta to skills/beta) go to the backups at the session start, named with what replaced them; a link to the package's own skill folder goes to the backups as the same as the package's; a link outside the package stays", () => {
      const by = Object.fromEntries(found.map(l => [relative(a, l.link), l]));
      assert(found.length === 2 && by["AGENTS.md"]?.replaced === join(P, "AGENTS.md") && by["skills/beta"]?.replaced === betaDir, JSON.stringify(found));
      assert(r.settled?.links.length === 2 && !lstatOk(join(a, "AGENTS.md")) && !lstatOk(join(a, "skills", "beta")) && lstatOk(join(a, "skills", "outside")) &&
             readdirSync(join(a, "molagent", "backups", "links")).length === 2, `settled: ${JSON.stringify(r.settled)}`);
      assert(r.settled.dropped.length === 1 && r.settled.dropped[0].name === "alpha" && r.settled.dropped[0].why === "the same as the package's" &&
             !lstatOk(join(a, "skills", "alpha")) && lstatSync(r.settled.dropped[0].backup).isSymbolicLink(), `dropped: ${JSON.stringify(r.settled.dropped)}`);
      assert((r.text ?? "").includes("Links into the package at a path that no longer exists went to the backups") && (r.text ?? "").includes(join(P, "AGENTS.md")), `text: ${r.text}`);
      assert(r2.kind === "same" && !(r2.text ?? "").includes("Links into"), `next: ${r2.text}`);
      return "2 broken links and the alpha link to the backups, the outside link kept";
    });
  }

  // ─── A129: the problem log moves once ────────────────────────────────────
  {
    const a = ag("logmove");
    const old = join(a, "skill-feedback");
    mkdirSync(old, { recursive: true });   // the log in the old place: add writes there while the new one is absent
    const fbA = (...args) => sh("python3", [fbScript, ...args], { env: cleanEnv({ PI_CODING_AGENT_DIR: a }) });
    const lid = [1, 2, 3].map(k => /ID=(\S+)/.exec(fbA("add", "alpha", "--type", "bug", "--problem", `Log move ${k}.`, "--fix", "Fix it.", "--model", "t").out)?.[1]);
    fbA("close", lid[2], "--reason", "not-a-problem", "--proof", "It works as it should.");
    fbA("add", "alpha", "--type", "idea", "--problem", "An idea.");
    const counts = s => (/STATE=SUMMARY (SKILLS=\d+ OPEN=\d+ DONE=\d+)/.exec(s.out) ?? [])[1] ?? `none: ${s.out}${s.err}`;
    const before = counts(fbA("summary"));
    const tree = d => { const out = {}; const w = (x, r) => { for (const n of readdirSync(x).sort()) { const p = join(x, n), q = r ? `${r}/${n}` : n; if (lstatSync(p).isDirectory()) w(p, q); else out[q] = read(p); } }; w(d, ""); return out; };
    const was = JSON.stringify(tree(old));
    const withVar = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({ MOLAGENT_FEEDBACK_DIR: old }) });
    const stayed = existsSync(old) && !existsSync(UP.feedbackDir(a));
    const yes = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    const now = existsSync(UP.feedbackDir(a)) ? JSON.stringify(tree(UP.feedbackDir(a))) : null;
    const arch = readdirSync(join(a, "molagent", "backups")).filter(n => /^skill-feedback\.\d{8}-\d{6}\.tar\.gz$/.test(n));
    const listed = arch.length ? sh("tar", ["-tzf", join(a, "molagent", "backups", arch[0])]).out.split("\n").filter(Boolean) : [];
    const again = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    const summ = fbA("summary");
    check("A129", "the problem log moves once, at the session start: not while $MOLAGENT_FEEDBACK_DIR is set; then a backup archive, <agent>/skill-feedback moved to <agent>/molagent/feedback, every file with the same name and bytes, the old folder gone; the next session has nothing to move; skill_feedback.py then reads the new place (the same SKILLS, OPEN and DONE counts)", () => {
      assert(stayed && withVar.moved === null, `moved while $MOLAGENT_FEEDBACK_DIR was set: ${JSON.stringify(withVar.moved)}`);
      assert(yes.moved?.ok && now === was && !existsSync(old) && (yes.text ?? "").includes(`Your problem log moved to ${UP.feedbackDir(a)}`), `yes: ${JSON.stringify(yes.moved)} ${yes.text}`);
      assert(arch.length === 1 && listed.includes(`skill-feedback/alpha/open/${lid[0]}.md`) && listed.includes(`skill-feedback/alpha/done/${lid[2]}.md`) && listed.includes("skill-feedback/INDEX.md"), `archive ${arch} ${listed}`);
      assert(again.moved === null, `again ${JSON.stringify(again.moved)}`);
      assert(before === "SKILLS=1 OPEN=2 DONE=1" && summ.code === 0 && counts(summ) === before, `summary before ${before}, after ${counts(summ)}`);
      return `${Object.keys(JSON.parse(was)).length} files moved and checked; backup ${arch[0]}; summary ${counts(summ)} before and after`;
    });
  }

  // ─── A130: the extension: its session start runs first; the shipped one is left out ─
  {
    const E = join(T, "ext");
    cpSync(P, E, { recursive: true });
    mkdirSync(join(E, "extension"));
    for (const f of readdirSync(join(PKG, "extension")).filter(f => f.endsWith(".ts"))) {
      writeFileSync(join(E, "extension", f.replace(/\.ts$/, ".mts")), read(join(PKG, "extension", f)).replace(/from "\.\/([a-z-]+)\.js"/g, 'from "./$1.mts"'));
    }
    symlinkSync(join(PKG, "node_modules"), join(E, "node_modules"));
    writeFileSync(join(E, "lib", "config_moves.json"), JSON.stringify({ moves: 1, keys: [{ old: "runner.old_mode", new: "runner.mode", since: "9.9.9" }] }));
    const a = ag("ext");
    writeFileSync(join(a, "molagent.json"), '{"runner": {"old_mode": "local"}}\n');
    write(join(a, "molagent", "state.json"), JSON.stringify({ state: 1, package: { version: "1.4.0", commit: "0".repeat(40) } }));
    sh("node", [join(E, "lib", "user_skills.mjs"), "mine", "alpha", "--agent", a]);
    writeFileSync(join(a, "skills", "alpha-local", "SKILL.md"), read(join(a, "skills", "alpha-local", "SKILL.md")) + "\nEdited by the user.\n");
    const saved = Object.fromEntries(["MOLAGENT_PKG_ROOT", "MOLAGENT_SKILLS", "MOLAGENT_EFFECTIVE_CONFIG", "PI_CODING_AGENT_DIR", "MOLAGENT_CONFIG", "MOLAGENT_FEEDBACK_DIR"].map(k => [k, process.env[k]]));
    process.env.PI_CODING_AGENT_DIR = a; delete process.env.MOLAGENT_CONFIG; delete process.env.MOLAGENT_FEEDBACK_DIR;
    const handlers = {}, commands = {}, messages = [], notes = [];
    const pi = new Proxy({ on(ev, fn) { (handlers[ev] ??= []).push(fn); }, registerCommand(n, d) { commands[n] = d; }, sendMessage(m) { messages.push(m); } },
                         { get: (t, k) => (k in t ? t[k] : () => {}) });
    const ctx = { cwd: E, hasUI: true, mode: "rpc", ui: new Proxy({ notify: (m, l) => notes.push(`${l}: ${m}`) }, { get: (t, k) => (k in t ? t[k] : () => {}) }) };
    let err = null, discovered = null, eff = null, view = null;
    try {
      const mod = await import(pathToFileURL(join(E, "extension", "index.mts")).href);
      mod.default(pi);
      for (const h of handlers.session_start ?? []) await h({ type: "session_start" }, ctx);
      // one request, pi's list holding the shipped alpha and beta and the user's alpha-local
      const opts = { sections: {}, skills: [...SV.scanSkills(E).skills.filter(x => ["alpha", "beta"].includes(x.name)).map(x => ({ name: x.name, description: "a test skill", filePath: join(x.dir, "SKILL.md") })),
                                            { name: "alpha-local", description: "the user's alpha", filePath: join(a, "skills", "alpha-local", "SKILL.md") }] };
      for (const h of handlers.before_agent_start ?? []) await h({ type: "before_agent_start", systemPromptOptions: opts }, ctx);
      discovered = String(opts.sections.molagent ?? "");
      eff = JSON.parse(read(process.env.MOLAGENT_EFFECTIVE_CONFIG));
      view = process.env.MOLAGENT_SKILLS;
    } catch (e) { err = e; }
    const status = (() => { try { return JSON.parse(read(join(a, "molagent", "status.json"))); } catch { return null; } })();
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    check("A130", "the extension: its update session start runs before the config is loaded (a moved key is read under its new name), says it in one molagent-update message (and, in rpc mode, one notification), registers no update command; the skill map names a skill the user has an own version of once, with the own version's line; $MOLAGENT_SKILLS/<name> is the own version", () => {
      assert(!err, `session: ${err?.stack}`);
      assert(eff?.runner?.mode === "local", `effective runner ${JSON.stringify(eff?.runner)}`);
      const m = messages.filter(x => x.customType === "molagent-update");
      assert(m.length === 1 && m[0].content.includes("runner.old_mode is now runner.mode") && m[0].display === true, JSON.stringify(messages));
      assert(notes.filter(n => n.startsWith("info: ") && n.includes("runner.old_mode is now runner.mode")).length === 1, `rpc notify ${JSON.stringify(notes)}`);
      assert(!("molagent:update" in commands), `commands ${Object.keys(commands)}`);
      const named = discovered.split("\n").filter(l => /^  \S+ — /.test(l)).map(l => l.trim());
      assert(named.filter(l => l.startsWith("alpha")).join("|") === "alpha — the user's alpha" && named.some(l => l.startsWith("beta — ")) && discovered.includes(`${view}/<name>/SKILL.md`),
             `the skill map: ${named.join(" | ")}`);
      assert(view && readlinkSync(join(view, "alpha")) === join(a, "skills", "alpha-local"), `view ${view}`);
      assert(status?.skills?.find(s => s.name === "alpha")?.own === "based", `status.json ${JSON.stringify(status?.skills?.find(s => s.name === "alpha"))}`);
      return `the map names alpha once, with its own version's line, at the view; alpha's own version in the view`;
    });
  }

  // ─── A131-A137: the fix round (test/updates/p6_fix.mjs), in this package at B ─
  try {
    await (await import("./p6_fix.mjs")).run({ check, assert, PKG, P, T, US, UP, SV, ST, sh, cleanEnv, read, write, edit, alphaDir, fbScript, piParser, renderDoctorReport });
  } catch (e) { check("A131-A137", "the fix round's tests ran", () => { throw e; }); }

  rmSync(T, { recursive: true, force: true });
}

function lstatOk(p) { try { lstatSync(p); return true; } catch { return false; } }
