// The P6 fix round: A131 to A137 (and P9a's A193), run by test/updates/p6.mjs in its package P (at commit B) and temporary folder T.
// Each check computes inside its own function, so a missing function fails that check alone.
import { cpSync, existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, readlinkSync, rmSync, symlinkSync,
         writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

export async function run(c) {
  const { check, assert, PKG, P, T, US, UP, SV, ST, sh, cleanEnv, read, write, edit, alphaDir, piParser, renderDoctorReport } = c;
  const ag = name => { const d = join(T, "fix", name, "agent"); rmSync(join(T, "fix", name), { recursive: true, force: true }); mkdirSync(d, { recursive: true }); return d; };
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
      const f = join(a, "skills", "alpha-local", "SKILL.md");
      const d = /^description: .*$/m.exec(read(f))[0];
      // every case requires vmd, so readiness tells which requires line is read
      edit(f, d, k === "yaml" ? "description: Wrap atoms. Note: my own version.\nmetadata:\n  requires: vmd"
                 : k === "nodesc" ? "metadata:\n  requires: vmd" : `${d}\nmetadata:\n  requires: vmd`);
      cases[k] = a;
    }
    check("A131", "an own version pi would not load (a frontmatter that does not parse: an unquoted ': ' in the description; no description) does not count: the view, readiness and status.json (own null) use the shipped skill; each session start names the file and pi's reason, and so does the doctor; a valid own version (the control) counts. pi's parser comes from the package's peer dependency", () => {
      assert(piParser === true, "pi's parseFrontmatter could not be imported from @earendil-works/pi-coding-agent");
      const L = [];
      for (const [k, a] of Object.entries(cases)) {
        const own = join(a, "skills", "alpha-local");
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
    check("A135", "state.json missing, or unreadable, while status.json names this package: the session is 'same': state.json is written again, with no update message, no news and no config moves; the unreadable file is kept in molagent/backups byte for byte; a folder with neither file is a new folder ('first')", () => {
      assert(!err, `${err?.stack}`);
      assert(s0.kind === "first", `s0 ${s0.kind}`);
      for (const [n, s] of [["missing", missing], ["broken", broken]]) {
        assert(s.kind === "same" && s.text === null && s.moves === null, `${n}: ${s.kind} ${s.text}`);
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
      const ok = SC.checkStatusText(JSON.stringify(status));
      const bad = JSON.parse(JSON.stringify(status)); bad.skills[0].own = "other";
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
    check("A137", "make it mine of a shipped skill folder that is itself a link: the own version is a real folder with its content, the recorded hash is the hash of that content, nothing is written into the package (the link's target)", () => {
      const own = join(a, "skills", "linked-local");
      assert(r.code === 0 && r.out.includes("STATE=MINE"), `mine: ${r.code} ${r.out}${r.err}`);
      assert(!lstatSync(own).isSymbolicLink(), "a link was copied as a link");
      const h = US.hashFolder(src);
      assert(US.ownHash(own, "linked") === h && JSON.parse(read(join(own, ".molagent-base.json"))).hash === h, "hashes");
      assert(JSON.stringify(readdirSync(src).sort()) === before && !existsSync(join(src, ".molagent-base.json")), `the package's folder: ${readdirSync(src)}`);
      return `own version a real folder, hash ${h.slice(0, 19)}…`;
    });
  }

  // ─── A193 (P9a): molagent's own calls of skill_feedback.py use the shipped script, also with an own version ──
  {
    const a = ag("own-feedback");
    const s0 = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
    const mine = sh("node", [join(PKG, "lib", "user_skills.mjs"), "mine", "skill-feedback", "--agent", a, "--pkg", P]);
    // the own version's script logs each call and writes nothing else
    const calls = join(a, "own-script-calls.log");
    write(join(a, "skills", "skill-feedback-local", "scripts", "skill_feedback.py"),
          `import sys\nopen(${JSON.stringify(calls)}, "a").write(" ".join(sys.argv[1:]) + "\\n")\nprint("STATE=LOGGED")\n`);
    oldState(a);                                    // as if the last session saw another commit
    let up = null, own = null, err = null, yes = null, no = null;
    try {
      own = SV.scanSkills(P, a).skills.find(s => s.name === "skill-feedback");
      up = UP.atSessionStart({ pkgRoot: P, agentDir: a, env: cleanEnv({}) });
      const AS = await import(pathToFileURL(join(PKG, "lib", "after_skill.mjs")).href);
      const keep = (answer, comment) => AS.keepAnswer({ pkgRoot: P, agentDir: a, skill: "alpha", answer, comment, env: cleanEnv({}) });
      yes = keep("Yes", "It worked.");
      no = keep("No", "A193 it failed.");
    } catch (e) { err = e; }
    const sum = join(a, "molagent", "skill-logs", "alpha", "summary.md");
    const lines = existsSync(sum) ? read(sum).trimEnd().split("\n").map(l => l.split(" | ").slice(1).join(" | ")) : [];
    const called = existsSync(calls) ? read(calls).trim() : "";
    check("A193", "molagent's own call to skill_feedback.py (the answer line of the question after a skill's work) runs the shipped script, never the user's own version of skill-feedback; the session start after an update calls none", () => {
      assert(!err, `${err?.stack}`);
      assert(s0.kind === "first" && mine.code === 0, `setup: ${s0.kind} ${mine.out}${mine.err}`);
      assert(own?.own === "based" && own.dir === join(a, "skills", "skill-feedback-local"), `the own version does not count: ${JSON.stringify(own)}`);
      assert(up.kind === "update" && !called, `the own version's script was called: ${called}`);
      assert(yes?.state === "LOGGED" && no?.state === "LOGGED" && lines.join(" / ") === "worked | It worked. | - / did not work | A193 it failed. | -",
             `answers: ${yes?.state} ${yes?.err} ${no?.state}; ${lines.join(" / ")}`);
      return "own version in use (based); the update's session start and both answers with the shipped script";
    });
  }
}
