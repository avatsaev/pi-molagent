// A rule of the package switched off by the user (rules.off; extension/context.ts rulesOff, the session start, the
// doctor, molagent_config_write) and the threshold of a regression from run counts: A230 to A237. Run from
// test/acceptance.mjs with its check and assert, and its extPackage and extSession. Every case works in folders of its
// own under a temporary folder; nothing outside them is written.
import { chmodSync, cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";

export async function run({ check, assert, PKG, MIRROR, renderDoctorReport, extPackage, extSession }) {
  const SV = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const INIT = await import(pathToFileURL(join(PKG, "lib", "init.mjs")).href);
  const CTX = await import(join(MIRROR, "context.mts"));
  const CFGM = await import(join(MIRROR, "config.mts"));
  const INITX = await import(join(MIRROR, "init.mts"));
  const T = mkdtempSync(join(tmpdir(), "molagent-rulesoff-"));
  const saved = {};
  for (const k of ["MOLAGENT_FEEDBACK_DIR", "MOLAGENT_CONFIG", "MOLAGENT_SKILLS", "PI_CODING_AGENT_DIR"]) { saved[k] = process.env[k]; delete process.env[k]; }
  const sh = (cmd, args, opts = {}) => { const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 120000, ...opts }); return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" }; };
  const read = p => readFileSync(p, "utf8");
  const write = (p, t, mode) => { mkdirSync(join(p, ".."), { recursive: true }); writeFileSync(p, t); if (mode) chmodSync(p, mode); return p; };
  const ag = name => { const d = join(T, name, "agent"); mkdirSync(d, { recursive: true }); return d; };
  const RULES = CTX.extractRules(PKG);
  const L = RULES.split("\n");
  const ruleLines = L.filter(l => l.startsWith("- "));

  // ─── A230: a regression from run counts alone needs 2 failed runs, and no ok run and no Yes on the new version ──
  {
    const P = join(T, "pkg");
    const git = (...a) => sh("git", ["-C", P, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", ...a]);
    cpSync(join(PKG, "lib"), join(P, "lib"), { recursive: true });
    cpSync(SV.scanSkills(PKG).skills.find(s => s.name === "skill-feedback").dir, join(P, "packs", "core", "meta", "skill-feedback"), { recursive: true });
    for (const n of ["alpha", "beta", "gamma"]) write(join(P, "packs", "a", "b", n, "SKILL.md"), `---\nname: ${n}\ndescription: A test skill. Use when testing.\n---\n`);
    write(join(P, "package.json"), '{"name": "molagent", "version": "1.4.0", "type": "module"}\n');
    write(join(P, ".gitignore"), "__pycache__\n");
    git("init", "-q"); git("add", "-A"); git("commit", "-qm", "A");
    const A = git("rev-parse", "--short", "HEAD").out.trim();
    const a = ag("a230");
    const fb = (...args) => sh("python3", [join(P, "packs", "core", "meta", "skill-feedback", "scripts", "skill_feedback.py"), ...args],
                               { cwd: a, env: { ...process.env, PI_CODING_AGENT_DIR: a, MOLAGENT_PKG_ROOT: P } });
    const ok = s => fb("run", s, "--script", "run.sh", "--exit", "0"), bad = s => fb("run", s, "--script", "run.sh", "--exit", "1");
    for (const s of ["alpha", "beta", "gamma"]) ok(s);
    write(join(P, "packs", "a", "b", "alpha", "scripts", "run.sh"), "#!/bin/bash\n", 0o755);
    git("add", "-A"); git("commit", "-qm", "B");
    const B = git("rev-parse", "--short", "HEAD").out.trim();
    const regs = () => [...fb("history").out.matchAll(/^REGRESSION (\S+) WORKED=(\S+) FAILED=(\S+)$/gm)].map(m => `${m[1]} ${m[2]} ${m[3]}`);
    bad("alpha"); bad("beta"); bad("gamma");
    const one = regs();
    bad("alpha"); bad("beta"); bad("gamma");
    const two = regs();
    ok("beta"); fb("worked", "gamma");
    const after = regs();
    check("A230", "REGRESSION from runs alone: one failed run on the new version is none, two are one; an ok run or a Yes on the new version takes it away", () => {
      assert(!one.length, `one failed run: ${one}`);
      assert(two.join() === `alpha 1.4.0+${A} 1.4.0+${B},beta 1.4.0+${A} 1.4.0+${B},gamma 1.4.0+${A} 1.4.0+${B}`, `two failed runs: ${two}`);
      assert(after.join() === `alpha 1.4.0+${A} 1.4.0+${B}`, `after an ok run (beta) and a Yes (gamma): ${after}`);
      return `1 failed: none; 2 failed: 3; then an ok run and a Yes: only alpha`;
    });
  }

  // ─── A231 to A233: rulesOff on the package's AGENTS.md ─────────────────────────
  const target = ruleLines.find(l => l.startsWith("- Ask the user which filesystem"));
  check("A231", "one entry (its opening words, case and spaces aside, with or without '- ') takes out exactly that rule line and nothing else; the injected block lacks it and holds every other line", () => {
    assert(target, "the rule of the test is not in AGENTS.md");
    const want = L.filter(l => l !== target).join("\n");
    for (const e of ["Ask the user which filesystem", "  ASK the   user which FILESYSTEM ", "- ask the user which filesystem results go to"]) {
      const r = CTX.rulesOff(RULES, [e]);
      assert(r.text === want && r.off.length === 1 && r.off[0].line === target && !r.problems.length, `entry "${e}": ${JSON.stringify(r.off)} ${r.problems}`);
    }
    const none = CTX.rulesOff(RULES, []), unset = CTX.rulesOff(RULES, undefined);
    assert(none.text === RULES && unset.text === RULES, "no entry changed the rules");
    const cfg = { rules: { off: ["Ask the user which filesystem"] } };
    const blk = CTX.buildContextBlock(cfg, null, PKG, null, cfg, T);
    const base = CTX.buildContextBlock({}, null, PKG, null, {}, T);
    assert(!blk.includes(target) && base.includes(target) && blk.split("\n").length === base.split("\n").length - 1 &&
           base.split("\n").filter(l => l !== target).join("\n") === blk, "the injected block");
    return `"${target.slice(2, 50)}..." out, ${L.length - 1} of ${L.length} lines in, the block one line shorter`;
  });

  check("A232", "an entry that matches no rule, or more than one, takes nothing out and is named; another entry still applies", () => {
    const no = CTX.rulesOff(RULES, ["Always reply in verse"]);
    const two = CTX.rulesOff(RULES, ["A README.md"]);
    assert(ruleLines.filter(l => l.toLowerCase().startsWith("- a readme.md")).length >= 2, "the test needs two rules opening 'A README.md'");
    assert(no.text === RULES && !no.off.length && no.problems.length === 1 && /"Always reply in verse" matches no rule/.test(no.problems[0]), `no match: ${no.problems}`);
    assert(two.text === RULES && !two.off.length && two.problems.length === 1 && /"A README.md" matches \d+ rules/.test(two.problems[0]), `two matches: ${two.problems}`);
    const mix = CTX.rulesOff(RULES, ["Always reply in verse", "Ask the user which filesystem"]);
    assert(mix.off.length === 1 && mix.problems.length === 1 && !mix.text.includes(target), `mixed: ${JSON.stringify(mix.off)} ${mix.problems}`);
    return `no match: "${no.problems[0].slice(0, 60)}..."; two: "${two.problems[0].slice(0, 60)}..."`;
  });

  check("A233", "a section whose every rule is off loses its heading (and the blank line before it, one blank line stays between the sections around it); the other sections stay whole", () => {
    const i = L.indexOf("## Jobs"), j = L.findIndex((l, k) => k > i && l.startsWith("## "));
    const jobs = L.slice(i + 1, j).filter(l => l.startsWith("- "));
    const r = CTX.rulesOff(RULES, jobs.map(l => l.slice(2, 40)));
    assert(jobs.length >= 2 && r.off.length === jobs.length && !r.problems.length, `${jobs.length} rules: ${r.problems}`);
    assert(!r.text.includes("## Jobs") && L[j - 1] === "" && r.text === L.filter((l, k) => !(k >= i - 1 && k < j - 1)).join("\n") && r.text.includes("## Machine") && r.text.includes("## Programs"), r.text.slice(0, 400));
    const part = CTX.rulesOff(RULES, [jobs[0].slice(2, 40)]);
    assert(part.text.includes("## Jobs"), "a section with rules left lost its heading");
    return `## Jobs: ${jobs.length} rules off, heading out; one off: heading in`;
  });

  // ─── A234: the user's file only ───────────────────────────────────────────────
  const a234 = ag("a234"); write(join(a234, "molagent.json"), '{"rules": {"off": ["Ask the user which filesystem"]}}\n');
  const lu = await CFGM.loadConfig(join(T, "a234"), a234);
  const b234 = ag("a234b"), prj = join(T, "a234b", "prj"); write(join(prj, "molagent.json"), '{"rules": {"off": ["Ask the user which filesystem"]}}\n');
  const lp = await CFGM.loadConfig(prj, b234);
  check("A234", "rules.off is read from the user's file only: there it is in the config, with no warning; a project file's rules.off is ignored with the user-only warning", () => {
    assert(lu.config.rules?.off?.join() === "Ask the user which filesystem" && !lu.warnings.length, `user: ${JSON.stringify(lu.config.rules)} ${lu.warnings}`);
    const w = lp.warnings.filter(x => x.includes(join(prj, "molagent.json")) && /rules is read from the user's file only/.test(x));
    assert(lp.config.rules === undefined && w.length === 1, `project: ${JSON.stringify(lp.config.rules)} ${lp.warnings}`);
    return "user's file: in effect; a project file's: ignored, one warning";
  });

  // ─── A235: the doctor ─────────────────────────────────────────────────────────
  check("A235", "doctor: none without rules.off; with it, the rules switched off, each entry that matches no rule or several, and that the code guards stay on (G5: cluster.login_node_compute_policy)", () => {
    const probe = { tools: [], skills: [], skillsProblems: [], slurmAvailable: false, jobsElsewhere: false, agentsmdPath: null };
    const none = renderDoctorReport({}, probe, null, PKG, {}, T);
    const on = renderDoctorReport({ rules: { off: ["Ask the user which filesystem", "Always reply in verse", "A README.md"] } }, probe, null, PKG, {}, T);
    assert(none.includes("**Rules switched off (rules.off):** none"), "none");
    assert(on.includes(`**Rules switched off (rules.off):** \`${target.slice(2)}\``) && /"Always reply in verse" matches no rule/.test(on) &&
           /"A README.md" matches \d+ rules/.test(on) && on.includes("does not switch off molagent's code guards: G1 to G5 have their own keys (G5, the login-node budget: cluster.login_node_compute_policy)"), "with entries");
    return "none; 1 rule off, 2 entries named, the guard line";
  });

  // ─── A236: the session start, the extension as pi loads it ────────────────────
  const pkg236 = extPackage([["a/b/alpha", "alpha"]]);
  cpSync(join(PKG, "AGENTS.md"), join(pkg236, "AGENTS.md"));
  const a236 = ag("a236"); write(join(a236, "molagent.json"), '{"rules": {"off": ["Ask the user which filesystem", "Always reply in verse"]}}\n');
  let s236 = null, msg236 = null, err236 = null;
  try { const s = await extSession(pkg236, a236); try { msg236 = await s.emit("before_agent_start", { type: "before_agent_start" }); s236 = s.notes; } finally { s.restore(); } }
  catch (e) { err236 = e; }
  check("A236", "at the session start an entry that matches no rule is named, once; the injected rules lack the line switched off and hold the others", () => {
    assert(!err236, `the extension failed: ${err236?.message}`);
    const named = s236.filter(n => /"Always reply in verse" matches no rule/.test(n));
    const content = String(msg236?.message?.content ?? "");
    assert(named.length === 1 && !s236.some(n => /Ask the user which filesystem/.test(n)), `notes: ${s236.join(" | ")}`);
    assert(content && !content.includes(target) && ruleLines.filter(l => l !== target).every(l => content.includes(l)), "the injected rules");
    return `named: ${named[0].slice(0, 70)}...; the block lacks 1 rule, holds ${ruleLines.length - 1}`;
  });

  // ─── A237: molagent_config_write's writer and the rules check ─────────────────
  const a237 = ag("a237"); const f237 = write(join(a237, "molagent.json"), '{\n  "cluster": {"name": "x"}\n}\n');
  let shown = "";
  const w237 = await INIT.writeConfigValue({ agentDir: a237, file: f237, key: "rules.off", value: INIT.parseValue('["Ask the user which filesystem"]'),
                                             question: "Switch off the rule?", answer: "yes", meaning: INITX.schemaNode("rules.off", a237)?.description ?? null,
                                             confirm: async (_t, m) => { shown = m; return true; },
                                             check: async () => (await CFGM.loadConfig(join(T, "a237"), a237)).warnings });
  const l237 = await CFGM.loadConfig(join(T, "a237"), a237);
  check("A237", "molagent_config_write's key: rules.off is in the schema, written as a list after the yes (backup, no warning, in effect); the package's AGENTS.md passes lib/rules_check.py", () => {
    assert(INITX.schemaNode("rules.off", a237) && w237.status === "written" && w237.backup && shown.includes("Key: rules.off: Rules of the package's AGENTS.md left out"), `write: ${JSON.stringify(w237)} ${shown}`);
    assert(JSON.parse(read(f237)).rules.off.join() === "Ask the user which filesystem" && l237.config.rules.off.length === 1 && !l237.warnings.length, `file: ${read(f237)} ${l237.warnings}`);
    const rc = sh("python3", [join(PKG, "lib", "rules_check.py"), join(PKG, "AGENTS.md")], { env: { ...process.env, MOLAGENT_PKG_ROOT: PKG } });
    assert(rc.code === 0 && rc.out.includes("VERDICT=PASS"), `rules_check: ${rc.out}${rc.err}`);
    return `written with backup ${w237.backup.split("/").pop()}; rules_check.py: ${rc.out.trim().split("\n").filter(l => /VERDICT/.test(l)).join(" ")}`;
  });

  rmSync(T, { recursive: true, force: true });
  rmSync(pkg236, { recursive: true, force: true });
  for (const [k, v] of Object.entries(saved)) if (v === undefined) delete process.env[k]; else process.env[k] = v;
}
