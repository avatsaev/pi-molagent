// The P6 fix round: A131 to A137 (and P9a's A193), run by test/updates/p6.mjs in its package P (at commit B) and temporary folder T.
// Each check computes inside its own function, so a missing function fails that check alone.
import { cpSync, existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, rmSync, symlinkSync,
         writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { spawn, spawnSync } from "node:child_process";

export async function run(c) {
  const { check, assert, PKG, P, T, US, UP, SV, ST, sh, cleanEnv, read, write, edit, alphaDir, fbScript, piParser, renderDoctorReport } = c;
  const ag = name => { const d = join(T, "fix", name, "agent"); rmSync(join(T, "fix", name), { recursive: true, force: true }); mkdirSync(d, { recursive: true }); return d; };
  const fbIn = (a, args, extra = {}) => sh("python3", [fbScript, ...args], { env: cleanEnv({ PI_CODING_AGENT_DIR: a, ...extra }) });
  const idOf = r => /ID=(\S+)/.exec(r.out)?.[1];
  const counts = r => (/STATE=SUMMARY (SKILLS=\d+ OPEN=\d+ DONE=\d+)/.exec(r.out) ?? [])[1] ?? `none: ${r.out}${r.err}`;
  const oldState = (a, commit = "0".repeat(40)) => write(UP.statePath(a), JSON.stringify({ state: 1, package: { version: "1.4.0", commit } }) + "\n");
  const vmdMissing = [{ id: "vmd", name: "VMD", licence: "free", state: "missing", path: null, module: null, version: null, source: null,
                        checked: null, fix: { config: "binaries.vmd", guide: "tools/vmd.md" }, kind: "binary", note: "" }];
  const probe0 = { tools: [], skills: [], skillsProblems: [], slurmAvailable: false, jobsElsewhere: false, agentsmdPath: null };

  // ─── A131: an own version pi would not load ───────────────────────────────
  {
    const cases = {};
    for (const k of ["yaml", "nodesc", "control"]) {
      const a = ag(`broken-${k}`);
      sh("node", [join(PKG, "lib", "user_skills.mjs"), "mine", "alpha", "--agent", a, "--pkg", P]);
      const f = join(a, "skills", "alpha", "SKILL.md");
      const d = /^description: .*$/m.exec(read(f))[0];
      // every case requires vmd, so readiness tells which requires line is read
      edit(f, d, k === "yaml" ? "description: Wrap atoms. Note: my own version.\nmetadata:\n  requires: vmd"
                 : k === "nodesc" ? "metadata:\n  requires: vmd" : `${d}\nmetadata:\n  requires: vmd`);
      cases[k] = a;
    }
    check("A131", "an own version pi would not load (a frontmatter that does not parse: an unquoted ': ' in the description; no description) does not count: the view, resources_discover's list, readiness and status.json (own null) use the shipped skill; each session start names the file and pi's reason, and so does the doctor; a valid own version (the control) counts. pi's parser comes from the package's peer dependency", () => {
      assert(piParser === true, "pi's parseFrontmatter could not be imported from @earendil-works/pi-coding-agent");
      const L = [];
      for (const [k, a] of Object.entries(cases)) {
        const own = join(a, "skills", "alpha");
        const { own: counted, broken } = SV.checkOwnVersions(a, ["alpha"]);
        const scan = SV.scanSkills(P, a).skills.find(s => s.name === "alpha");
        const view = join(T, "fix", `broken-${k}`, "view"); SV.buildView(view, P, a);
        const st = ST.buildStatus({ pkgRoot: P, tools: vmdMissing, skills: SV.scanSkills(P, a).skills }).skills.find(s => s.name === "alpha");
        const s1 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
        const s2 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
        const notes = UP.updateNotes(P, a);
        const doc = renderDoctorReport ? String(renderDoctorReport({}, probe0, null, P, {}, a)) : "";
        if (k === "control") {
          assert(counted.has("alpha") && !broken.length && scan.dir === own && readlinkSync(join(view, "alpha")) === own &&
                 st.own === "based" && st.state === "blocked" && !notes.length, `control: ${JSON.stringify({ scan, st, notes })}`);
          L.push("control counts (own based, blocked on vmd)");
          continue;
        }
        const why = k === "yaml" ? "pi cannot parse its frontmatter" : "no description";
        assert(!counted.has("alpha") && broken.length === 1 && broken[0].reason.includes(why), `${k}: ${JSON.stringify(broken)}`);
        assert(scan.dir === alphaDir && !scan.own && readlinkSync(join(view, "alpha")) === alphaDir, `${k}: scan ${JSON.stringify(scan)}`);
        assert(st.own === null && st.state === "ready", `${k}: status ${JSON.stringify(st)}`);
        for (const s of [s1, s2]) assert((s.text ?? "").includes(join(own, "SKILL.md")) && s.text.includes(why), `${k}: session start ${s.kind}: ${s.text}`);
        assert(notes.some(n => n.includes(join(own, "SKILL.md")) && n.includes(why)), `${k}: updateNotes ${notes}`);
        assert(!renderDoctorReport || (doc.includes("## Own versions and the last update") && doc.includes(join(own, "SKILL.md"))), `${k}: doctor ${doc.slice(0, 400)}`);
        L.push(`${k}: shipped used, named at 2 of 2 session starts and by the doctor`);
      }
      return L.join("; ");
    });
  }

  // ─── A132: the sweep with the log's lock held ────────────────────────────
  {
    const a = ag("lock");
    const s0 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    const id = idOf(fbIn(a, ["add", "alpha", "--type", "bug", "--problem", "A132 problem.", "--fix", "Fix it.", "--model", "t"]));
    const fixed = fbIn(a, ["fixed", "alpha", "--ids", id ?? "none", "--change", "A132 fix.", "--package", P]);
    oldState(a);                                    // as if the last session saw another commit
    const lock = join(a, "molagent", "feedback.lock");
    const holder = spawn("flock", [lock, "sleep", "120"], { stdio: "ignore", detached: true });   // its own process group
    for (let i = 0; i < 100 && spawnSync("flock", ["-n", lock, "true"]).status === 0; i++) spawnSync("sleep", ["0.1"]);
    const held = spawnSync("flock", ["-n", lock, "true"]).status !== 0;
    const recOpen = () => existsSync(join(a, "molagent", "feedback", "alpha", "open", `${id}.md`));
    let up = null, ms = null, st1 = null, notes = null, open1 = null, err = null;
    try {
      const t0 = Date.now();
      up = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
      ms = Date.now() - t0;
      st1 = UP.readState(a); notes = UP.updateNotes(P, a); open1 = recOpen();
    } catch (e) { err = e; }
    try { process.kill(-holder.pid, "SIGKILL"); } catch { holder.kill("SIGKILL"); }   // flock and its sleep, which holds the lock too
    for (let i = 0; i < 50 && spawnSync("flock", ["-n", lock, "true"]).status !== 0; i++) spawnSync("sleep", ["0.1"]);
    let next = null, st2 = null, open2 = null, next2 = null;
    try { next = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) }); st2 = UP.readState(a); open2 = recOpen();
          next2 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) }); } catch (e) { err = err ?? e; }
    check("A132", "the sweep at the session start with the log's lock held by another process: the start goes on within a few seconds, the problem stays open, state.json keeps the sweep due and the doctor names it; with the lock released the next session start (same package) sweeps and closes the problem, and the one after does not sweep again", () => {
      assert(!err, `session start: ${err?.stack}`);
      assert(s0.kind === "first" && id && fixed.code === 0 && held, `setup: ${s0.kind} ${id} ${fixed.out}${fixed.err} held=${held}`);
      assert(up.kind === "update" && ms < 15000 && st1.sweep?.due === true && st1.sweep.state === "LOCKED" && open1 === true, `held: ${up.kind} ${ms} ms ${JSON.stringify(st1?.sweep)} open=${open1}`);
      assert((up.text ?? "").includes("another process holds") && notes.some(n => n.includes("sweep of your problem log is due")), `held: ${up.text} / ${notes}`);
      assert(next.kind === "same" && st2.sweep?.due === false && st2.sweep.state === "SWEPT" && st2.sweep.closed === 1 && open2 === false &&
             (next.text ?? "").includes(id), `released: ${next.kind} ${JSON.stringify(st2?.sweep)} open=${open2} ${next.text}`);
      assert(next2.kind === "same" && next2.sweep === null && UP.updateNotes(P, a).length === 0, `after: ${JSON.stringify(next2.sweep)}`);
      return `held: on after ${ms} ms, sweep due (LOCKED); released: swept, ${id} closed`;
    });
  }

  // ─── A133: $MOLAGENT_FEEDBACK_DIR set: no move offered ───────────────────
  {
    const a = ag("envdir");
    const old = join(a, "skill-feedback");
    const E = { MOLAGENT_FEEDBACK_DIR: old };
    const ids = [1, 2].map(k => idOf(fbIn(a, ["add", "alpha", "--type", "bug", "--problem", `A133 problem ${k}.`, "--fix", "Fix it.", "--model", "t"], E)));
    oldState(a);
    let s1 = null, s2 = null, r = null, p = null, err = null; const said = [], asked = [];
    try {
      s1 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv(E) });
      s2 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv(E) });
      p = UP.pending(P, a, cleanEnv(E));
      r = await UP.runUpdate({ pkgRoot: P, agentDir: a, env: cleanEnv(E), say: t => said.push(t),
                               ui: { select: async () => undefined, confirm: async (_t, m) => { asked.push(m); return true; } } });
    } catch (e) { err = e; }
    const summ = fbIn(a, ["summary"], E);
    check("A133", "$MOLAGENT_FEEDBACK_DIR set (here to the old place, with 2 records): no move is offered or done; the session start names the old folder once (not at the next session); the records stay readable where the variable points", () => {
      assert(!err, `${err?.stack}`);
      assert(ids.every(Boolean) && p.log === null && asked.length === 0 && r.done.length === 0 && said.join(" ").includes("nothing waits"), `pending ${JSON.stringify(p?.log)} asked ${asked} said ${said}`);
      assert((s1.text ?? "").includes(old) && s1.text.includes("MOLAGENT_FEEDBACK_DIR") && !(s2.text ?? "").includes("MOLAGENT_FEEDBACK_DIR"), `s1 ${s1.text} / s2 ${s2.text}`);
      assert(existsSync(old) && !existsSync(UP.feedbackDir(a)) && counts(summ) === "SKILLS=1 OPEN=2 DONE=0", `summary ${counts(summ)}`);
      return `nothing offered; named once; summary ${counts(summ)}`;
    });
  }

  // ─── A134: a move cut short ───────────────────────────────────────────────
  {
    const mk = name => {
      const a = ag(name);
      const old = join(a, "skill-feedback");
      mkdirSync(old, { recursive: true });
      const ids = [1, 2].map(k => idOf(fbIn(a, ["add", "alpha", "--type", "bug", "--problem", `A134 ${name} ${k}.`, "--fix", "Fix it.", "--model", "t"])));
      cpSync(old, UP.feedbackDir(a), { recursive: true });
      rmSync(join(old, "alpha", "open", `${ids[0]}.md`));                        // the removal stopped part way
      return { a, old, ids };
    };
    const ok = mk("cut"), bad = mk("cut-differs");
    const id3 = idOf(fbIn(ok.a, ["add", "alpha", "--type", "bug", "--problem", "A134 added since.", "--fix", "Fix it.", "--model", "t"]));
    writeFileSync(join(bad.old, "alpha", "open", `${bad.ids[1]}.md`), read(join(bad.old, "alpha", "open", `${bad.ids[1]}.md`)) + "note: edited in the old place\n");
    const go = async a => { const said = []; const r = await UP.runUpdate({ pkgRoot: P, agentDir: a, env: cleanEnv({}), say: t => said.push(t),
                                                                     ui: { select: async () => undefined, confirm: async () => true } }); return { r, said }; };
    let r1 = null, r2 = null, err = null;
    try { r1 = await go(ok.a); r2 = await go(bad.a); } catch (e) { err = e; }
    check("A134", "a move cut short (the new folder in place, the old one partly removed, a record added since in the new place): asked again, a yes finishes it, the old folder goes after a complete backup archive; when a file of the old folder is not in the new one with the same bytes nothing is removed, the message names that file and advises deleting neither", () => {
      assert(!err, `${err?.stack}`);
      assert(r1.r.done.find(d => d.id === "log")?.action === "moved" && !existsSync(ok.old) && counts(fbIn(ok.a, ["summary"])) === "SKILLS=1 OPEN=3 DONE=0" &&
             existsSync(join(UP.feedbackDir(ok.a), "alpha", "open", `${id3}.md`)), `finish: ${r1.said.join(" | ")}`);
      const arch = readdirSync(join(ok.a, "molagent", "backups")).filter(n => n.startsWith("skill-feedback."));
      assert(arch.length === 1, `archive ${arch}`);
      const msg = r2.said.join(" | ");
      assert(r2.r.done.find(d => d.id === "log")?.action === "failed" && existsSync(bad.old) && existsSync(UP.feedbackDir(bad.a)) &&
             msg.includes(`alpha/open/${bad.ids[1]}.md`) && !/delete|keep one/i.test(msg), `differs: ${msg}`);
      return `finished (OPEN=3 with the record added since); the other case kept both: ${msg.slice(0, 160)}`;
    });
  }

  // ─── A135: state.json missing or unreadable ───────────────────────────────
  {
    const a = ag("nostate");
    const cfg = join(a, "molagent.json");
    const s0 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    write(ST.statusPath(a), JSON.stringify({ status: 1, package: ST.packageInfo(P) }) + "\n");
    writeFileSync(cfg, '{"cluster": {"old_key": 1}}\n');
    const table = [{ old: "cluster.old_key", new: "cluster.new_key", since: "9.9.9" }];
    rmSync(UP.statePath(a));
    let missing = null, broken = null, err = null, st = null, bk = [];
    const brokenText = '{"state": 1, "package": {"ver';
    try {
      missing = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}), table });
      writeFileSync(UP.statePath(a), brokenText);
      broken = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}), table });
      st = UP.readState(a);
      bk = existsSync(join(a, "molagent", "backups")) ? readdirSync(join(a, "molagent", "backups")).filter(n => n.startsWith("state.")) : [];
    } catch (e) { err = e; }
    const fresh = UP.atSessionStart({ pkgRoot: P, agentDir: ag("nostate-new"), env: cleanEnv({}) });
    check("A135", "state.json missing, or unreadable, while status.json names this package: the session is 'same': state.json is written again, with no update message, no news, no sweep and no config moves; the unreadable file is kept in molagent/backups byte for byte; a folder with neither file is a new folder ('first')", () => {
      assert(!err, `${err?.stack}`);
      assert(s0.kind === "first", `s0 ${s0.kind}`);
      for (const [n, s] of [["missing", missing], ["broken", broken]]) {
        assert(s.kind === "same" && s.text === null && s.sweep === null && s.moves === null, `${n}: ${s.kind} ${s.text}`);
      }
      assert(read(cfg) === '{"cluster": {"old_key": 1}}\n', `config moved: ${read(cfg)}`);
      assert(st && st.package.commit === ST.packageInfo(P).commit && st.changelog.length > 0 && !st.sweep, `state ${JSON.stringify(st)}`);
      assert(bk.length === 1 && read(join(a, "molagent", "backups", bk[0])) === brokenText && broken.backup === join(a, "molagent", "backups", bk[0]), `backups ${bk}`);
      assert(fresh.kind === "first" && fresh.text === null, `new folder: ${fresh.kind} ${fresh.text}`);
      return `missing: same; unreadable: same, kept as ${bk[0]}; a new folder: first`;
    });
  }

  // ─── A136: status.json skills[].own ───────────────────────────────────────
  {
    const a = ag("own-field");
    sh("node", [join(PKG, "lib", "user_skills.mjs"), "mine", "alpha", "--agent", a, "--pkg", P]);
    const hand = join(a, "skills", "beta");
    cpSync(SV.scanSkills(P).skills.find(s => s.name === "beta").dir, hand, { recursive: true });
    check("A136", "status.json skills[].own: \"based\" for an own version made by make it mine, \"unknown\" for a hand copy, null for the others; test/status.schema.json takes these three and refuses another value", () => {
      const status = ST.buildStatus({ pkgRoot: P, tools: [], skills: SV.scanSkills(P, a).skills });
      const by = Object.fromEntries(status.skills.map(s => [s.name, s.own]));
      assert(by.alpha === "based" && by.beta === "unknown" && Object.entries(by).filter(([n]) => !["alpha", "beta"].includes(n)).every(([, o]) => o === null), JSON.stringify(by));
      return `alpha based, beta unknown, ${status.skills.length - 2} others null`;
    });
  }
  {
    const a = join(T, "fix", "own-field", "agent");
    const SC = await import(pathToFileURL(join(PKG, "test", "status_check.mjs")).href);
    check("A136b", "status.json with skills[].own validates against test/status.schema.json; own \"other\" does not", () => {
      const status = ST.buildStatus({ pkgRoot: P, tools: [], skills: SV.scanSkills(P, a).skills });
      const ok = SC.checkStatusText(JSON.stringify({ ...status, profile: null }));
      const bad = JSON.parse(JSON.stringify({ ...status, profile: null })); bad.skills[0].own = "other";
      const no = SC.checkStatusText(JSON.stringify(bad));
      assert(ok.length === 0 && no.length === 1 && no[0].includes(".own"), `valid: ${ok}; other: ${no}`);
      return "own based/unknown/null valid, other refused";
    });
  }

  // ─── A137: a shipped skill folder that is a link ──────────────────────────
  {
    const src = join(T, "fix", "linked-src", "linked");
    write(join(src, "SKILL.md"), "---\nname: linked\ndescription: A linked test skill. Use when testing.\n---\n\n# linked\n");
    write(join(src, "scripts", "run.sh"), "#!/bin/bash\necho linked\n");
    const Q = join(T, "fix", "pkg-linked");
    rmSync(Q, { recursive: true, force: true });
    cpSync(P, Q, { recursive: true, verbatimSymlinks: true });
    symlinkSync(src, join(Q, "packs", "building-analysis", "structures", "linked"));
    const a = ag("linked");
    const before = JSON.stringify(readdirSync(src).sort());
    const r = sh("node", [join(PKG, "lib", "user_skills.mjs"), "mine", "linked", "--agent", a, "--pkg", Q]);
    check("A137", "make it mine of a shipped skill folder that is itself a link: the own version and the kept base are real folders with its content, the recorded hash is the hash of that content, nothing is written into the package (the link's target)", () => {
      const own = join(a, "skills", "linked"), base = join(a, "molagent", "bases", "linked");
      assert(r.code === 0 && r.out.includes("STATE=MINE"), `mine: ${r.code} ${r.out}${r.err}`);
      assert(!lstatSync(own).isSymbolicLink() && !lstatSync(base).isSymbolicLink(), "a link was copied as a link");
      const h = US.hashFolder(src);
      assert(US.hashFolder(own) === h && US.hashFolder(base) === h && JSON.parse(read(join(own, ".molagent-base.json"))).hash === h, "hashes");
      assert(JSON.stringify(readdirSync(src).sort()) === before && !existsSync(join(src, ".molagent-base.json")), `the package's folder: ${readdirSync(src)}`);
      return `own and base real folders, hash ${h.slice(0, 19)}…`;
    });
  }

  // ─── A193 (P9a): molagent's own calls of skill_feedback.py use the shipped script, also with an own version ──
  {
    const a = ag("own-feedback");
    const s0 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    const id = idOf(fbIn(a, ["add", "alpha", "--type", "bug", "--problem", "A193 problem.", "--fix", "Fix it.", "--model", "t"]));
    const fixed = fbIn(a, ["fixed", "alpha", "--ids", id ?? "none", "--change", "A193 fix.", "--package", P]);
    const mine = sh("node", [join(PKG, "lib", "user_skills.mjs"), "mine", "skill-feedback", "--agent", a, "--pkg", P]);
    // the own version's script knows no --package and no --lock-wait (argparse: exit 2), and logs each call
    const calls = join(a, "own-script-calls.log");
    write(join(a, "skills", "skill-feedback", "scripts", "skill_feedback.py"),
          `import argparse, sys\nopen(${JSON.stringify(calls)}, "a").write(" ".join(sys.argv[1:]) + "\\n")\n` +
          `p = argparse.ArgumentParser()\ns = p.add_subparsers(dest="cmd")\ns.add_parser("sweep")\np.parse_args()\nprint("STATE=SWEPT")\n`);
    oldState(a);                                    // as if the last session saw another commit
    let up = null, st = null, own = null, err = null, yes = null, no1 = null, no2 = null, regs = null, mv = null;
    try {
      own = SV.scanSkills(P, a).skills.find(s => s.name === "skill-feedback");
      up = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
      st = UP.readState(a);
      // the question after a skill's work: Yes (worked), No (add), the same No again (seen)
      const AS = await import(pathToFileURL(join(PKG, "lib", "after_skill.mjs")).href);
      const keep = (answer, comment) => AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer, comment, model: "t", env: cleanEnv({}) });
      yes = keep("Yes", "It worked.");
      no1 = keep("No", "A193 it failed.");
      no2 = keep("No", "A193 it failed.");
      // history (the regression check, run because the log now holds a worked.md) and move (/molagent:update)
      regs = UP.regressions(P, a, { env: cleanEnv({}) });
      mv = UP.runFeedback(P, a, ["move"], { env: cleanEnv({}) });
    } catch (e) { err = e; }
    const done = existsSync(join(a, "molagent", "feedback", "alpha", "done", `${id}.md`));
    const worked = existsSync(join(a, "molagent", "feedback", "alpha", "worked.md"));
    const called = existsSync(calls) ? read(calls).trim() : "";
    check("A193", "every call molagent itself makes to skill_feedback.py (the sweep at the session start, history, move, and worked, add and seen of the question after a skill's work) runs the shipped script, never the user's own version of skill-feedback (here one whose script lacks their options and logs each call): the problem the update fixed is closed, the answers are kept, the own version's script is never called", () => {
      assert(!err, `session start: ${err?.stack}`);
      assert(s0.kind === "first" && id && fixed.code === 0 && mine.code === 0, `setup: ${s0.kind} ${id} ${fixed.out}${fixed.err} ${mine.out}${mine.err}`);
      assert(own?.own === "based" && own.dir === join(a, "skills", "skill-feedback"), `the own version does not count: ${JSON.stringify(own)}`);
      assert(!called, `the own version's script was called: ${called}`);
      assert(up.kind === "update" && st.sweep?.state === "SWEPT" && st.sweep.due === false && st.sweep.closed === 1 && done,
             `update ${up?.kind}: ${JSON.stringify(st?.sweep)} done=${done} ${up?.text}`);
      assert((up.text ?? "").includes(id), `text: ${up.text}`);
      assert(yes?.state === "WORKED" && worked && no1?.state === "LOGGED" && no2?.state === "SEEN" && no2.id === no1.id,
             `answers: ${yes?.state} worked.md=${worked}, ${no1?.state} ${no1?.err}, ${no2?.state} ${no2?.err}`);
      assert(Array.isArray(regs) && mv?.code === 0 && /STATE=NOTHING_TO_MOVE/.test(mv.out), `history ${JSON.stringify(regs)}; move ${mv?.code} ${mv?.out}${mv?.err}`);
      return `own version in use (based); sweep SWEPT, ${id} closed; worked, add, seen, history and move all with the shipped script (move: nothing to move)`;
    });
  }
}
