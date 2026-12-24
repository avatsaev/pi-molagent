// The checks of releases 2.0.0 to 3.1.1: A240 onward. Run from test/acceptance.mjs with its check and assert.
// An agent folder with an earlier package's traces and no state.json is an update; links in agents/; the doctor's
// text on setting values; no time a job asks for by default; the version and the CHANGELOG heading; one rule on
// loose files; no site names outside the
// recorded fixtures; the context's line for a program behind another; /molagent:test of a user's pack skill; init on
// a site without SLURM; the context block as a system prompt section; the declared skills, the skill map and
// molagent_skills; AGENTS.md's lines on the login node and the allocation; a skill of the user's in no pack, the note
// after a typed answer, AGENTS.md's log rule and its line on one skill, one job; the lines of the user's skills and packs, and status.json of a
// skill in no pack. Every case works in folders of its own under a temporary folder.
import { cpSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, readlinkSync, realpathSync, rmSync,
         statSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, relative, sep } from "node:path";
import { pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";

export async function run({ check, assert, PKG, MIRROR, loadConfig }) {
  const lib = n => import(pathToFileURL(join(PKG, "lib", n)).href);
  const mir = n => import(join(MIRROR, n));
  const UP = await lib("updates.mjs");
  const T = mkdtempSync(join(tmpdir(), "molagent-release-"));
  const read = p => readFileSync(p, "utf8");
  const put = (p, t) => { mkdirSync(join(p, ".."), { recursive: true }); writeFileSync(p, t); return p; };
  const ag = name => { const a = join(T, name); mkdirSync(a, { recursive: true }); return a; };
  const cleanEnv = (extra = {}) => {
    const e = { ...process.env, ...extra };
    for (const k of ["MOLAGENT_CONFIG", "MOLAGENT_SKILLS"]) if (!(k in extra)) delete e[k];
    return e;
  };
  const record = (dir, skill, id) => put(join(dir, skill, "open", `${id}.md`), `id: ${id}\nskill: ${skill}\nstatus: open\n`);
  const changelog = read(join(PKG, "CHANGELOG.md"));
  const entries = UP.changelogEntries(changelog);

  // ─── A240: an agent folder used by an earlier package, with no state.json: an update, with the news ───
  {
    const a1 = ag("earlier-config"); put(join(a1, "molagent.json"), '{"cluster": {"name": "x"}}\n');
    const a2 = ag("earlier-log"); record(join(a2, "skill-feedback"), "alpha", "20260101-user1-0a0a");
    const a3 = ag("earlier-link"); mkdirSync(join(a3, "skills"), { recursive: true });
    symlinkSync(join(PKG, "packs", "molagent", "skills", "skill-feedback"), join(a3, "skills", "skill-feedback"));
    const a0 = ag("new-folder");
    const s = Object.fromEntries([["config", a1], ["log", a2], ["link", a3], ["new", a0]].map(([k, a]) => [k, UP.atSessionStart({ pkgRoot: PKG, agentDir: a, env: cleanEnv() })]));
    const again = UP.atSessionStart({ pkgRoot: PKG, agentDir: a1, env: cleanEnv() });
    const top = entries[0].release, nTop = entries.filter(e => e.release === top).length;
    check("A240", "an agent folder with a molagent.json, an old problem log (<agent>/skill-feedback) or a link into the package, and no state.json or status.json, is an update: the message says so and shows the CHANGELOG news of the newest release; a folder with none of them is a first session, with no news; the next session is quiet", () => {
      for (const k of ["config", "log", "link"]) {
        const x = s[k];
        assert(x.kind === "update" && x.from === null, `${k}: kind ${x.kind}`);
        assert(/the first session after the update to .*left no record of itself/.test(x.text ?? ""), `${k}: ${x.text}`);
        assert(x.text.includes(`What is new in molagent (${nTop} ${nTop === 1 ? "entry" : "entries"}`) && x.text.includes(top) && !x.text.includes("[1.0.0]"), `${k}: news ${x.text.slice(0, 400)}`);
      }
      assert(s.config.text.includes(join(a1, "molagent.json")) && s.log.text.includes(join(a2, "skill-feedback")) && s.link.text.includes(join(a3, "skills", "skill-feedback")),
             "the message does not name what shows the earlier use");
      assert(s.new.kind === "first" && !/What is new/.test(s.new.text ?? ""), `new folder: ${s.new.kind} ${s.new.text}`);
      assert(again.kind === "same" && again.text === null, `next session: ${again.kind} ${again.text}`);
      return `molagent.json, old log, link: update with ${nTop} entries of ${top}; empty folder: first; then same`;
    });
  }

  // ─── A241: links in <agent>/agents/ into the package ───
  {
    const a = ag("agents-links");
    mkdirSync(join(a, "agents"), { recursive: true });
    const gone = join(PKG, "agents", "critic.md");
    symlinkSync(gone, join(a, "agents", "critic.md"));
    symlinkSync(join(PKG, "AGENTS.md"), join(a, "agents", "here.md"));          // into the package, there
    put(join(a, "agents", "mine.md"), "# mine\n");                              // a file of the user's
    const links = UP.brokenLinks(PKG, a);
    const start = UP.atSessionStart({ pkgRoot: PKG, agentDir: a, env: cleanEnv() });
    const kept = existsSync(join(a, "molagent", "backups", "links")) ? readdirSync(join(a, "molagent", "backups", "links")) : [];
    const there = p => { try { lstatSync(p); return true; } catch { return false; } };
    check("A241", "a link in <agent>/agents/ into the package at a path that no longer exists goes to molagent/backups/links at the session start, named, like the AGENTS.md and skills/* links; a link that resolves and a file of the user's stay", () => {
      assert(links.length === 1 && links[0].link === join(a, "agents", "critic.md") && links[0].rel === "agents/critic.md" && links[0].replaced === null, `brokenLinks: ${JSON.stringify(links)}`);
      assert(start.settled?.links.length === 1 && kept.length === 1 && kept[0].startsWith("critic.md.") && lstatSync(join(a, "molagent", "backups", "links", kept[0])).isSymbolicLink(), `settled: ${JSON.stringify(start.settled)} ${kept}`);
      assert((start.text ?? "").includes(`Links into the package at a path that no longer exists went to the backups:\n- ${join(a, "agents", "critic.md")}; `), `session start: ${start.text}`);
      assert(!there(join(a, "agents", "critic.md")) && lstatSync(join(a, "agents", "here.md")).isSymbolicLink() && existsSync(join(a, "agents", "mine.md")), "the other entries of agents/ changed");
      return `agents/critic.md named and kept as molagent/backups/links/${kept[0]}; agents/here.md and agents/mine.md stay`;
    });
  }

  // ─── A242: the doctor's text on setting the values ───
  {
    const { renderDoctorReport } = await mir("commands.mts");
    const { probeEnvironment } = await mir("env-check.mts");
    const cfgDir = ag("doctor-cfg");
    const home = process.env.HOME;
    process.env.HOME = ag("doctor-home");
    let rep = "";
    try {
      const r = await loadConfig(cfgDir, join(process.env.HOME, ".pi", "agent"));
      rep = renderDoctorReport(r.config, await probeEnvironment(r.config, PKG), r.sourceFile, PKG, r.userConfig, ag("doctor-agent"));
    } finally { process.env.HOME = home; }
    check("A242", "/molagent:doctor tells the model to write each value with molagent_config_write after the user's yes, or the user edits the file; never that the model edits molagent.json or site.json", () => {
      const next = rep.slice(rep.indexOf("## Next actions"));
      assert(rep.includes("## Next actions"), "no Next actions part");
      assert(/after the user's yes, write it with the tool `molagent_config_write`, which puts it in its own file, or the user edits the file\. Never edit a molagent\.json or site\.json yourself\./.test(next), `text: ${next.slice(0, 500)}`);
      assert(!/^Edit `/m.test(rep) && !/^3\. edit the config/m.test(rep.replace(/^\s+/gm, "")), "the report still tells the model to edit the file");
      return "molagent_config_write after the user's yes, or the user edits the file; no 'Edit <file>' line";
    });
  }

  // ─── A243: no time a job asks for by default ───
  {
    const CFG = await mir("config.mts");
    const DR = await lib("dryrun.mjs");
    const W = ag("walltime");
    const py = (args, env = {}) => spawnSync("python3", ["-B", ...args], { encoding: "utf8", timeout: 120000, env: { ...process.env, MOLAGENT_PKG_ROOT: PKG, ...env } });
    const timeLine = t => (t.match(/^#SBATCH --time=.*$/m) ?? ["no --time line"])[0];
    const LIBW = JSON.stringify(join(PKG, "lib"));
    const cfgOf = (tag, slurm) => put(join(W, tag, "config.json"), JSON.stringify({ runner: { mode: "slurm", slurm: { default_partition: "p1", ...slurm } },
      cluster: { module_load_cmd: "module load", scratch_dir: "/tmp/$SLURM_JOB_ID" }, binaries: { gaussian: "g16", gaussian_module: "gaussian/g16" } }));
    const tmpl = put(join(W, "job.tmpl"), "#!/bin/bash\n#SBATCH --partition={{ partition }}\n#SBATCH --time={{ walltime }}\nhostname\n");
    const runner = (tag, slurm) => {
      const out = join(W, tag, "job.sh");
      const r = py(["-c", `import sys, json; sys.path.insert(0, ${LIBW}); import molagent_runner as r, molagent_config as m; r.render_slurm(${JSON.stringify(tmpl)}, ${JSON.stringify(out)}); print(json.dumps(m.slurm_defaults()["request_walltime_h"]))`],
                   { MOLAGENT_EFFECTIVE_CONFIG: cfgOf(tag, slurm) });
      return r.status === 0 ? { line: timeLine(read(out)), value: JSON.parse(r.stdout.trim()) } : { line: `exit ${r.status}: ${r.stderr.trim().split("\n").pop()}` };
    };
    const dft = (tag, slurm) => {
      const d = join(W, tag);
      put(join(d, "methanol.com"), read(join(PKG, "test", "skills", "fixtures", "dft-charges-v2", "methanol.com")));
      const sub = put(join(d, "bin", "submit"), '#!/bin/bash\necho "Submitted batch job 4242"\n');
      spawnSync("chmod", ["755", sub]);
      const cfg = cfgOf(tag, { ...slurm, submitter: sub });
      const r = py([join(PKG, "packs", "molecular-dynamics", "force-fields", "dft-charges-v2", "scripts", "dft_charges.py"), "job", join(d, "methanol.com")], { MOLAGENT_EFFECTIVE_CONFIG: cfg });
      return r.status === 0 ? timeLine(read(join(d, "run_g16.slurm"))) : `exit ${r.status}: ${(r.stdout + r.stderr).trim().split("\n").pop()}`;
    };
    const scan = (tag, slurm) => {
      const d = join(W, tag);
      put(join(d, "molecule.mol2"), read(join(PKG, "test", "skills", "fixtures", "dihedral-fit-pipeline", "dme.mol2")));
      put(join(d, "gaussian_template.gjf"), "%chk=x.chk\n%nprocshared=4\n%mem=4GB\n#p opt=modredundant b3lyp/6-31g(d)\n\ndme\n\n0 1\n");
      put(join(d, "results_pipeline", "00_topology", "dihedrals_proposed.json"), JSON.stringify({ proposed_dihedrals: [[1, 2, 5, 6]], approved_dihedrals_for_scan: [[1, 2, 5, 6]] }));
      const cfg = put(join(d, "config.json"), JSON.stringify({ runner: { mode: "dry-run", slurm: { default_partition: "p", ...slurm } }, cluster: {}, binaries: {} }));
      const r = py([join(PKG, "packs", "molecular-dynamics", "force-fields", "dihedral-fit-pipeline", "scripts", "00b_gaussian_setup.py"), "--mol-dir", d, "--mem", "4GB", "--nprocshared", "2", "--no-interactive"],
                   { MOLAGENT_EFFECTIVE_CONFIG: cfg, DIHFIT_ALLOW_AUTOPILOT: "yes-i-explicitly-authorized" });
      const f = join(d, "results_pipeline", "00_gaussian", "1-2-5-6", "submit.slurm");
      return r.status === 0 && existsSync(f) ? timeLine(read(f)) : `exit ${r.status}: ${(r.stdout + r.stderr).trim().split("\n").pop()}`;
    };
    const got = { runner: [runner("r-unset", {}), runner("r-set", { request_walltime_h: 12 })], dft: [dft("d-unset", {}), dft("d-set", { request_walltime_h: 12 })],
                  scan: [scan("s-unset", {}), scan("s-cap", { max_walltime_h: 48 }), scan("s-set", { request_walltime_h: 12, max_walltime_h: 48 })] };
    const base = DR.baseScript({ runner: { slurm: { account: "a1", default_partition: "p1" } } });
    const Q = JSON.parse(read(join(PKG, "lib", "init_questions.json"))).questions.find(x => x.id === "time");
    check("A243", "runner.slurm.request_walltime_h has no default: unset, the runner, dft-charges-v2's job and dihedral-fit-pipeline's 00b write no --time line (a cap alone writes none either), and the dry run's script names no time; set, each writes it", () => {
      assert(CFG.DEFAULTS.runner?.slurm && !("request_walltime_h" in CFG.DEFAULTS.runner.slurm), `DEFAULTS: ${JSON.stringify(CFG.DEFAULTS.runner?.slurm)}`);
      assert(got.runner[0].line === "no --time line" && got.runner[0].value === null && got.runner[1].line === "#SBATCH --time=12:00:00", `runner: ${JSON.stringify(got.runner)}`);
      assert(got.dft[0] === "no --time line" && got.dft[1] === "#SBATCH --time=12:00:00", `dft-charges-v2: ${JSON.stringify(got.dft)}`);
      assert(got.scan[0] === "no --time line" && got.scan[1] === "no --time line" && got.scan[2] === "#SBATCH --time=12:00:00", `00b: ${JSON.stringify(got.scan)}`);
      assert(!/--time/.test(base.text) && !/time /.test(base.what), `dry run: ${base.text}`);
      assert(Q.dont_know.unset_none && /names no time/.test(Q.dont_know.unset_none) && /scheduler's default/.test(Q.asked_when) && !/DEFAULTS/.test(Q.asked_when), `init_questions.json: ${JSON.stringify(Q.dont_know)} ${Q.asked_when}`);
      return `unset: no --time line in 3 of 3 writers and the dry run; set to 12 h: 12:00:00 in each`;
    });
  }

  // ─── A244: the version and the CHANGELOG heading ───
  {
    const pj = JSON.parse(read(join(PKG, "package.json")));
    const lock = JSON.parse(read(join(PKG, "package-lock.json")));
    const heads = changelog.split("\n").filter(l => /^## /.test(l));
    const asUnreleased = UP.changelogEntries(changelog.replace(heads[0], "## [Unreleased]"));
    // a user who saw every entry but the first: the update shows that one only
    const a = ag("news");
    UP.atSessionStart({ pkgRoot: PKG, agentDir: a, env: cleanEnv() });
    const st = JSON.parse(read(UP.statePath(a)));
    st.package.commit = "0".repeat(40); st.package.version = "1.4.0"; st.changelog = entries.slice(1).map(e => e.id);
    writeFileSync(UP.statePath(a), JSON.stringify(st));
    const up = UP.atSessionStart({ pkgRoot: PKG, agentDir: a, env: cleanEnv() });
    const shown = ["index.html", "docs.html"].map(f => (read(join(PKG, "site", f)).match(/>v(\d+\.\d+\.\d+)</g) ?? []));
    check("A244", "the version is 5.0.1 in package.json, package-lock.json and the site's pages; the CHANGELOG's newest heading is [5.0.1] with its date, above [5.0.0] of 2026-12-21; its entries keep their ids under the heading [Unreleased], and an update shows the entries not seen yet", () => {
      assert(pj.version === "5.0.1" && lock.version === "5.0.1" && lock.packages[""].version === "5.0.1", `package.json ${pj.version}, lock ${lock.version}`);
      assert(/^## \[5\.0\.1\] - \d{4}-\d{2}-\d{2}$/.test(heads[0]) && heads[1] === "## [5.0.0] - 2026-12-21" && !changelog.includes("[Unreleased]"), `headings: ${heads.slice(0, 2).join(" | ")}`);
      assert(shown.every(s => s.length && s.every(x => x === ">v5.0.1<")), `site: ${JSON.stringify(shown)}`);
      assert(JSON.stringify(asUnreleased.map(e => e.id)) === JSON.stringify(entries.map(e => e.id)), "an id changed with the heading");
      assert(up.kind === "update" && up.text.includes("What is new in molagent (1 entry") && up.text.includes(entries[0].text.split("\n")[0]), `news: ${up.text}`);
      return `5.0.1 in 4 places, ${heads[0]}; ${entries.length} entries keep their ids; 1 unseen entry shown`;
    });
  }

  // ─── A248: one rule on loose files ───
  {
    const text = read(join(PKG, "AGENTS.md"));
    const files = text.slice(text.indexOf("## Files"), text.indexOf("\n## ", text.indexOf("## Files") + 3));
    const rc = spawnSync("python3", ["-B", join(PKG, "lib", "rules_check.py"), join(PKG, "AGENTS.md")], { encoding: "utf8", timeout: 60000 });
    check("A248", "AGENTS.md, Files: one rule on loose files (a run's logs in its step folder; checks and side analyses only in test_folder/, deleted once answered and the user agrees); the nesting rules; rules_check PASS", () => {
      const line = "- No loose files: a run's logs stay in its step folder; checks and side analyses go in the task's test_folder/ and are deleted once answered and the user agrees, the answer kept as one README.md line if it still matters.";
      assert(files.split("\n").filter(l => l === line).length === 1, "the rule is not there once");
      assert(!/Checks and tests go only in one test_folder/.test(text) && files.split("\n").filter(l => /^- No loose files/.test(l)).length === 1, "an old rule is still there");
      assert(files.includes("- Layout project, task, item, step, with one layout and naming for siblings") && files.includes("- An output folder goes inside the folder its input came from"), "a nesting rule changed");
      assert(rc.status === 0 && /VERDICT=PASS/.test(rc.stdout), `rules_check: ${rc.status} ${rc.stdout.slice(-300)}${rc.stderr}`);
      return "one rule, the nesting rules kept, rules_check PASS";
    });
  }

  // ─── A264: AGENTS.md, the login-node line and the allocation line; no guard ───
  {
    const text = read(join(PKG, "AGENTS.md"));
    const part = h => text.slice(text.indexOf(`## ${h}`), text.indexOf("\n## ", text.indexOf(`## ${h}`) + 3)).split("\n");
    check("A264", "AGENTS.md: The machine holds the one login-node rule (one command at a time, in the foreground, within SITE's time; everything else to a job); the check of the allocation before a submission is no rule of the package's; no line names a guard", () => {
      const rule = part("The machine").filter(l => l.startsWith("- On the login node, run one command at a time, in the foreground, that finishes within the time SITE gives for the login node"));
      assert(rule.length === 1 && rule[0].includes("Everything else goes to a job, also many small runs"), "The machine: the login-node rule is not there once");
      assert(!/allocation and limits commands|uptime|free -m/.test(text), "a rule of the allocation check or the node's load is still in the package's file");
      const named = text.split("\n").filter(l => /\bguards?\b|\bG[1-9][a-z]?\b|budget/i.test(l));
      assert(!named.length, `a line names a guard: ${named.join(" | ")}`);
      return "the login-node rule once; no allocation check; no line names a guard, G1 to G9 or a budget";
    });
  }

  // ─── A249: no site names outside the recorded fixtures ───
  {
    const FX = join(PKG, "test", "probe", "fixtures");
    const exp = JSON.parse(read(join(FX, "puma-login", "expected.json")));
    const sl = exp.scheduler.slurm;
    const accounts = new Set(sl.associations.map(a => a.account));
    // the banned partition: the record's site-wide account that is also a partition name (SOURCE.txt)
    const banned = sl.partitions.map(p => p.name).filter(n => accounts.has(n));
    const host = String(exp.host?.short ?? exp.host?.full ?? "").split(".")[0];
    const names = JSON.parse(read(join(FX, "puma-login", "names.json")));
    const want = [...banned.map(v => ["the banned partition", v]), ...(host ? [["the login node's host name", host]] : []),
                  ...Object.values(names.qos).map(v => ["a qos of the site", v]),
                  ...Object.values(names.partition).map(v => ["a partition of the site", v])];
    const initCases = new Set(readdirSync(join(PKG, "test", "init"), { withFileTypes: true }).filter(e => e.isDirectory() && existsSync(join(PKG, "test", "init", e.name, "case.json"))).map(e => join(PKG, "test", "init", e.name)));
    const hits = [];
    let n = 0;
    const walk = d => {
      for (const e of readdirSync(d, { withFileTypes: true })) {
        const p = join(d, e.name);
        if ([".git", "node_modules"].includes(e.name) || p === FX || initCases.has(p)) continue;
        if (e.isDirectory()) { walk(p); continue; }
        if (!e.isFile() || /\.(png|jpg|gz|tar)$/.test(e.name) || statSync(p).size > 4e6) continue;
        n++;
        const t = read(p);
        for (const [what, v] of want) if (new RegExp(`(?<![\\w-])${v.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![\\w-])`).test(t)) hits.push(`${relative(PKG, p)}: ${what}`);
      }
    };
    walk(PKG);
    check("A249", "outside the recorded fixtures (test/probe/fixtures, test/init/<case>/): no file names the banned partition, the recorded login node's host name, or the site's qos and partition names of names.json", () => {
      assert(banned.length >= 1 && host, `the record gives ${banned.length} banned partitions, host ${host ? "found" : "missing"}`);
      assert(!hits.length, `site names: ${hits.join("; ")}`);
      return `${n} files, ${want.length} names, none found`;
    });
  }

  // ─── A250: the NOT ready line of a pack's list, for a program behind another ───
  {
    const { missingOf } = await mir("context.mts");
    const { probeEnvironment } = await mir("env-check.mts");
    const { DEFAULTS } = await mir("config.mts");
    const pr = await probeEnvironment(DEFAULTS, PKG);
    const probe = { ...pr,
      tools: [...pr.tools.filter(t => !["xtune", "gaussian"].includes(t.id)),
              { id: "xtune", name: "xtune", state: "broken", note: "its route needs gaussian (missing)", via: ["gaussian"], fix: { config: "binaries.xtune", guide: "tools/xtune.md" } },
              { id: "gaussian", name: "Gaussian", state: "missing", note: "nothing set", fix: { config: "binaries.gaussian", guide: "tools/gaussian.md" } }],
      skills: [{ skill: "xtune", status: "blocked", missing: ["xtune", "gaussian"], resolved: [], field: "quantum-chemistry", pack: "tuned-omega", requires: ["xtune"], optional: [] }, ...pr.skills] };
    const line = missingOf(probe)(probe.skills[0]);
    check("A250", "the NOT ready line of a pack's list names the real missing cause: a program that is set but goes through a missing one is named as set, with what its route needs", () => {
      assert(line === "missing gaussian (binaries.gaussian); xtune (binaries.xtune) is set, but its route needs gaussian (binaries.gaussian)", `line: ${line}`);
      return line;
    });
  }

  // ─── A251: /molagent:test of a skill of the user's own pack ───
  {
    const { registerCommands } = await mir("commands.mts");
    const { probeEnvironment } = await mir("env-check.mts");
    await (await lib("skills_view.mjs")).loadPiParser();
    const a = ag("pack-test");
    const pk = join(a, "molagent", "packs", "my-field", "zz-pack");
    put(join(pk, "pack.json"), JSON.stringify({ pack: 1, field: "my-field", name: "zz-pack", skills: ["zz-run"] }) + "\n");
    put(join(a, "skills", "zz-run", "SKILL.md"), "---\nname: zz-run\ndescription: A skill of the user's pack. Use when testing.\n---\n\n# zz-run\n");
    put(join(a, "skills", "zz-run", "scripts", "run.sh"), "#!/bin/bash\necho STATE=DONE\n");
    const cmds = {}, notes = [];
    const pi = { registerCommand: (name, def) => { cmds[name] = def; }, sendMessage: () => {}, on: () => {} };
    const probe = await probeEnvironment({}, PKG, process.env, a);
    registerCommands(pi, PKG, () => ({ cfg: {}, probe, sourceFile: null, userConfig: {} }), a);
    const ctx = { ui: { notify: (t, l) => notes.push({ t, l }), select: async () => undefined }, hasUI: true };
    let err = null;
    const known = probe.skills.some(s => s.skill === "zz-run");
    try { await cmds["molagent:test"].handler("zz-run", ctx); } catch (e) { err = e; }
    check("A251", "/molagent:test knows the skills of a user's pack: it tests the pack's skill on its SKILL.md and its own scripts, never 'Unknown skill'", () => {
      assert(!err, `handler: ${err?.stack}`);
      assert(known, `the probe does not list the pack's skill: ${probe.skills.map(s => s.skill).join(", ")}`);
      assert(notes.length === 1 && !/Unknown skill/.test(notes[0].t) && notes[0].t.includes("zz-run (your pack my-field/zz-pack") && notes[0].t.includes("+ scripts/"), `notify: ${JSON.stringify(notes)}`);
      return notes[0].t.split("\n")[0];
    });
  }

  // ─── A252: init on a site whose scheduler is not SLURM ───
  {
    const FIX = await import(pathToFileURL(join(PKG, "test", "init", "check.mjs")).href);
    const c = JSON.parse(read(join(PKG, "test", "init", "pbs-login", "case.json")));
    const ui = (answers, asked) => ({
      async select(title, options) { const p = options.find(o => /^Later/.test(o)) ?? options.find(o => /^Only the site folder/.test(o)) ?? options.find(o => /^I don't know/.test(o)) ?? options.find(o => /^Leave/.test(o)) ?? options[0]; asked.push({ method: "select", title, options }); return p; },
      async input(title) { asked.push({ method: "input", title }); return ""; },
      async confirm(title, message) { asked.push({ method: "confirm", title, message }); return true; },
    });
    let r = null, err = null;
    try { r = await FIX.runCase({ ...c, answers: [] }, { loadConfig, pkg: PKG, ui }); } catch (e) { err = e; }
    const text = (r?.messages ?? []).map(m => m.text).join("\n");
    const ready = /Skills ready \(\d+ of \d+\): ([^\n]*)\./.exec(text)?.[1] ?? "";
    const waiting = /Skills waiting \(\d+\): ([^\n]*)/.exec(text)?.[1] ?? "";
    check("A252", "init on a PBS login node (molagent sends jobs through SLURM only): a skill that requires a program that runs only in a job (lammps-run: lammps) is not shown as ready but as waiting for SLURM; the skills without such a program stay ready", () => {
      assert(!err, `init: ${err?.stack}`);
      assert(text.includes("molagent sends jobs through SLURM only"), "the PBS note is missing");
      assert(!/\blammps-run\b/.test(ready) && /lammps-run \(needs [^)]*SLURM: lammps runs only in a job/.test(waiting), `ready: ${ready} / waiting: ${waiting}`);
      assert(/\bmerge-data\b/.test(ready), `ready: ${ready}`);
      return `waiting: ${waiting.slice(0, 160)}`;
    });
  }

  // ─── A253: /reload outside the terminal ───
  {
    const { registerReload } = await mir("reload.mts");
    const start = async (mode, { others = [], idle = true } = {}) => {
      const cmds = {}, on = {}, calls = [], notes = [];
      registerReload({ on: (ev, fn) => { (on[ev] ??= []).push(fn); }, registerCommand: (n, d) => { cmds[n] = d; },
                       getCommands: () => others.map(name => ({ name, source: "extension" })) });
      for (const fn of on.session_start ?? []) await fn({ type: "session_start", reason: "startup" }, { mode });
      if (cmds.reload) await cmds.reload.handler("", { isIdle: () => idle, reload: async () => calls.push("reload"),
                                                       ui: { notify: (t) => notes.push(t) } });
      return { names: Object.keys(cmds), calls, notes };
    };
    const tui = await start("tui"), rpc = await start("rpc"), busy = await start("rpc", { idle: false });
    const other = await start("rpc", { others: ["reload"] }), split = await start("rpc", { others: ["reload:1", "reload:2"] });
    check("A253", "/reload outside the terminal: in RPC mode the session start registers /reload, which reloads (ctx.reload) when no run is on and says to wait during one; in the terminal (tui), or when another extension has a reload command, it registers nothing", () => {
      assert(tui.names.length === 0, `tui registered: ${tui.names}`);
      assert(rpc.names.join() === "reload" && rpc.calls.join() === "reload", `rpc: ${JSON.stringify(rpc)}`);
      assert(busy.calls.length === 0 && /Wait for the current response/.test(busy.notes.join()), `busy: ${JSON.stringify(busy)}`);
      assert(other.names.length === 0 && split.names.length === 0, `taken: ${JSON.stringify([other, split])}`);
      return `rpc: reload -> ${rpc.calls}; during a run: ${busy.notes[0]}; tui and taken: none`;
    });
  }

  // ─── A256: G6 blocks a write inside the package folder: the edit and write tools, and a shell command ───
  {
    const { packageWrite, shellVerdict } = await mir("guards.mts");
    const agent = join(T, "agent");
    const pkg = join(agent, "git", "github.com", "x", "pi-molagent");   // where pi installs a git package
    mkdirSync(join(pkg, "packs", "molagent", "skills", "skill-feedback"), { recursive: true });
    mkdirSync(join(agent, "skills"), { recursive: true });
    put(join(pkg, "packs", "molagent", "skills", "skill-feedback", "SKILL.md"), "---\nname: skill-feedback\n---\n");
    const viewDir = join(agent, "molagent", "active-skills");
    mkdirSync(viewDir, { recursive: true });
    symlinkSync(join(pkg, "packs", "molagent", "skills", "skill-feedback"), join(viewDir, "skill-feedback"));

    const cases = [
      ["G6", { toolName: "edit", input: { path: join(pkg, "packs/molagent/skills/skill-feedback/SKILL.md") } }],
      ["G6", { toolName: "write", input: { path: join(pkg, "packs/molagent/skills/skill-feedback/scripts/new.py") } }],
      ["-", { toolName: "edit", input: { path: join(agent, "skills/skill-feedback/SKILL.md") } }],
      ["-", { toolName: "edit", input: { path: "/tmp/test.txt" } }],
      ["G6", { toolName: "edit", input: { path: join(viewDir, "skill-feedback/SKILL.md") } }],
      ["G6", { toolName: "write", input: { path: join(viewDir, "skill-feedback/references/new.md") } }],
      ["G6", { toolName: "write", input: { path: "@" + join(pkg, "lib/new.mjs") } }],
    ];

    // Package outside agent folder - G6 off
    const devPkg = join(T, "dev-pkg");
    const devAgent = join(T, "dev-agent");
    mkdirSync(join(devPkg, "packs", "molagent", "skills", "skill-feedback"), { recursive: true });
    mkdirSync(devAgent, { recursive: true });
    const offCases = [
      ["-", { toolName: "edit", input: { path: join(devPkg, "packs/molagent/skills/skill-feedback/SKILL.md") } }],
      ["-", { toolName: "write", input: { path: join(devPkg, "packs/molagent/skills/skill-feedback/notes.txt") } }],
    ];

    // shell commands: what each writes, judged in the folder a cd before it left
    const Q = join(pkg, "packs/molagent/skills/skill-feedback"), V = join(viewDir, "skill-feedback");
    const shellCases = [
      ["G6", `echo hi > ${Q}/SKILL.md`], ["G6", `cat <<'EOF' > ${Q}/new.md\nline > /tmp/x\nEOF`], ["G6", `sed -i 's/a/b/' ${Q}/SKILL.md`],
      ["G6", `cd ${pkg} && rm -rf packs/*`], ["G6", `cp /tmp/a ${V}/scripts/`], ["G6", `mv ${Q}/SKILL.md /tmp/`], ["G6", `echo x | tee -a ${Q}/a.md`],
      ["G6", `cd ${pkg}\ngit pull`], ["G6", `perl -pi -e 's/a/b/' ${Q}/SKILL.md`], ["G6", `echo a>${pkg}/f`],
      ["-", `sed 's/a/b/' ${Q}/SKILL.md > /tmp/out`], ["-", `cp ${Q}/SKILL.md ${agent}/skills/x-local/SKILL.md`], ["-", `git -C ${pkg} log --oneline | head`],
      ["-", `python3 ${Q}/scripts/log.py 2>&1 | tail`], ["-", `cat ${Q}/SKILL.md 2>/dev/null`], ["-", `echo '> ${pkg}/x'`], ["-", `echo a2>/tmp/f`],
      ["-", `cd /tmp && rm -rf scratch`], ["-", `rm -f $UNKNOWN/x`],
      ["-", `rm ${join(agent, "skills", "fb-link")}`], ["-", `ln -sfn /tmp/x ${join(agent, "skills", "fb-link")}`], ["G6", `echo x > ${join(agent, "skills", "fb-link")}/SKILL.md`],
      ["-", `(cd ${pkg} && git log) > notes.txt`], ["-", `pushd ${pkg}; ls; popd; touch x`], ["-", `git -C ${pkg} stash list`],
      ["G6", `sudo -u someone rm ${Q}/SKILL.md`], ["G6", `timeout -s KILL 10 rm ${Q}/SKILL.md`], ["G6", `echo x >& ${Q}/out.txt`], ["G6", `chmod -x ${Q}/SKILL.md`],
    ];
    symlinkSync(Q, join(agent, "skills", "fb-link"));
    check("A256", "G6 blocks the edit and write tools inside the package folder, by its path and through the skills view's links, also for a file not there yet, and a shell command that writes there (redirections, the common file commands, a git command that changes a work tree, after a cd); it passes the tools and commands outside and the ones that only read; its message names the skill and make it mine; it is off when the package is not inside the agent folder", () => {
      const ctx = { pkgRoot: pkg, agentDir: agent, cwd: agent };
      const offCtx = { pkgRoot: devPkg, agentDir: devAgent, cwd: devAgent };
      const wrong = [
        ...cases.map(([want, c]) => [want, packageWrite(c, ctx)?.guard ?? "-", `${c.toolName} ${c.input.path.slice(-40)}`]),
        ...offCases.map(([want, c]) => [want, packageWrite(c, offCtx)?.guard ?? "-", `${c.toolName} off`]),
        ...shellCases.map(([want, c]) => [want, shellVerdict(c, ctx)?.guard ?? "-", `bash ${c.slice(0, 60)}`]),
        ["-", shellVerdict(`rm -rf ${devPkg}/packs`, offCtx)?.guard ?? "-", "bash off"],
      ].filter(([want, got]) => want !== got).map(([want, got, desc]) => `want ${want} got ${got}: ${desc}`);
      const msg = packageWrite(cases[0][1], ctx)?.reason ?? "", lib = packageWrite({ toolName: "write", input: { path: join(pkg, "lib/x.mjs") } }, ctx)?.reason ?? "";
      assert(wrong.length === 0, wrong.join(" | "));
      assert(msg.includes("user_skills.mjs mine skill-feedback") && msg.includes("/reload") && lib.includes("package release") && !lib.includes("mine"), `messages: ${msg} / ${lib}`);
      const sh = shellVerdict(`sed -i 's/a/b/' ${Q}/SKILL.md`, ctx)?.reason ?? "";
      assert(sh.startsWith("The command `sed -i") && sh.includes("user_skills.mjs mine skill-feedback"), `the shell message: ${sh}`);
      return `${cases.length + offCases.length} tool cases and ${shellCases.length + 1} shell commands, each blocked or passed as intended`;
    });
  }

  // ─── A257: the context block is a section of the system prompt, not a message of each run ───
  {
    const { CONTEXT_SECTION } = await mir("context.mts");
    const pkg = join(T, "ctx-pkg"), a = ag("ctx-agent");
    cpSync(join(PKG, "lib"), join(pkg, "lib"), { recursive: true });
    mkdirSync(join(pkg, "extension"));
    for (const f of readdirSync(join(PKG, "extension")).filter(f => f.endsWith(".ts"))) {
      writeFileSync(join(pkg, "extension", f.replace(/\.ts$/, ".mts")),
                    read(join(PKG, "extension", f)).replace(/from "\.\/([a-z-]+)\.js"/g, 'from "./$1.mts"'));
    }
    symlinkSync(join(PKG, "node_modules"), join(pkg, "node_modules"));
    cpSync(join(PKG, "AGENTS.md"), join(pkg, "AGENTS.md"));
    put(join(pkg, "packs", "a", "b", "alpha", "SKILL.md"), "---\nname: alpha\ndescription: a test skill\n---\n\nBody.\n");
    put(join(pkg, "catalog.json"), JSON.stringify({ catalog: 3, fields: [{ id: "a", title: "Field A", folder: "packs/a", always: true }] }) + "\n");
    put(join(pkg, "packs", "a", "b", "README.md"), "# B\n\nThe first program.\n\n<the skills of this pack, with what each does, added by molagent when this file is read>\n");
    put(join(a, "molagent", "packs", "a", "b", "README.md"), "# B: my rules\n\n- My own rule.\n");
    const KEYS = ["MOLAGENT_PKG_ROOT", "MOLAGENT_SKILLS", "MOLAGENT_EFFECTIVE_CONFIG", "PI_CODING_AGENT_DIR"];
    const saved = Object.fromEntries(KEYS.map(k => [k, process.env[k]]));
    process.env.PI_CODING_AGENT_DIR = a;
    const handlers = {}, tools = {};
    const pi = new Proxy({ on(ev, fn) { (handlers[ev] ??= []).push(fn); }, registerTool(t) { tools[t.name] = t; } }, { get: (t, k) => (k in t ? t[k] : () => {}) });
    const ctx = { cwd: pkg, hasUI: true, ui: new Proxy({}, { get: () => () => {} }) };
    // pi's list of the skills it has on: the package's, one of the user's own, one hidden from the model
    const piSkills = () => [
      { name: "alpha", description: "A test skill for the first program - with more words. Use when testing.", filePath: join(pkg, "packs", "a", "b", "alpha", "SKILL.md") },
      { name: "mine", description: "The user's own skill for notes.", filePath: join(a, "skills", "mine", "SKILL.md") },
      { name: "hidden", description: "Not for the model.", filePath: join(a, "skills", "hidden", "SKILL.md"), disableModelInvocation: true }];
    const withSkills = async extra => {
      const opts = { sections: {}, skills: piSkills(), ...extra };
      const returned = await emit("before_agent_start", { type: "before_agent_start", messageType: "user", prompt: "hello", systemPromptOptions: opts });
      return { returned, opts };
    };
    const emit = async (ev, event) => { const out = []; for (const h of handlers[ev] ?? []) out.push(await h(event, ctx)); return out.filter(r => r !== undefined); };
    // one run of pi: the event with the prompt options pi gives (null: a pi that gives none), what the handlers returned
    const run = async opts => {
      const event = { type: "before_agent_start", messageType: "user", prompt: "hello", ...(opts ? { systemPromptOptions: opts } : {}) };
      return { returned: await emit("before_agent_start", event), sections: opts?.sections };
    };
    let r = null, err = null;
    const m = {};
    try {
      (await import(pathToFileURL(join(pkg, "extension", "index.mts")).href)).default(pi);
      await emit("session_start", { type: "session_start" });
      r = { first: await run({ sections: {} }), second: await run({ sections: { other: "kept" } }),
            forced: await run({ sections: {}, forceSystemPrompt: "a whole prompt" }), old: await run(null) };
      m.before = (await tools.molagent_skills.execute("id", { query: "test" })).content[0].text;
      m.on = await withSkills({});
      m.again = await withSkills({});
      m.forced = await withSkills({ forceSystemPrompt: "a whole prompt" });
      m.found = (await tools.molagent_skills.execute("id", { query: "testing the first program" })).content[0].text;
      m.program = (await tools.molagent_skills.execute("id", { program: "b" })).content[0].text;
      m.none = (await tools.molagent_skills.execute("id", { query: "zebra" })).content[0].text;
      // the pack's README read with the read tool, then a file that is no pack's README
      const readOf = async (path, text) => (await emit("tool_result", { type: "tool_result", toolName: "read", input: { path }, isError: false,
                                                                         content: [{ type: "text", text }] }))[0];
      m.readme = await readOf(join(pkg, "packs", "a", "b", "README.md"), read(join(pkg, "packs", "a", "b", "README.md")));
      m.readmeAt = await readOf("@" + join(pkg, "packs", "a", "b", "README.md"), read(join(pkg, "packs", "a", "b", "README.md")));
      m.other = await readOf(join(pkg, "packs", "a", "b", "alpha", "SKILL.md"), "Body.");
    } catch (e) { err = e; }
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    check("A257", "the rules and site facts go into one section of the system prompt, the same text at each run, with no message; a pi with no sections, or a prompt forced whole, gets the message", () => {
      assert(!err, `the extension failed: ${err?.stack ?? err}`);
      const builtin = ["preamble", "tools", "rules", "docs", "addendum", "project_context", "skills", "cwd"];
      assert(/^[a-z][a-z0-9_-]*$/.test(CONTEXT_SECTION) && !builtin.includes(CONTEXT_SECTION), `section name ${CONTEXT_SECTION}`);
      const s1 = r.first.sections[CONTEXT_SECTION], s2 = r.second.sections[CONTEXT_SECTION];
      assert(typeof s1 === "string" && s1.startsWith("# molagent") && s1.includes("SITE") && s1.includes("## Fields and packs") && /^- a: Field A\n  - b: The first program\.$/m.test(s1),
             `section: ${String(s1).slice(0, 300)}`);
      assert(s1 === s2 && r.second.sections.other === "kept" && Object.keys(r.first.sections).length === 1, "the second run's section differs, or another section was touched");
      assert(r.first.returned.length === 0 && r.second.returned.length === 0, `a run returned ${JSON.stringify(r.first.returned).slice(0, 200)}`);
      for (const [name, x] of [["forced prompt", r.forced], ["no sections", r.old]]) {
        const m = x.returned[0]?.message;
        assert(x.returned.length === 1 && m?.customType === "molagent-context" && m.display === false && m.content === s1, `${name}: ${JSON.stringify(x.returned).slice(0, 200)}`);
        assert(!x.sections || !(CONTEXT_SECTION in x.sections), `${name}: the section was set too`);
      }
      return `section <${CONTEXT_SECTION}>, ${s1.split("\n").length} lines, equal at 2 runs, no message; the message with a forced prompt and with no sections`;
    });
    check("A262", "with pi's list of skills, the section holds the fields and packs and the skills in no pack, and pi's list is emptied; a forced prompt leaves pi's list; reading a pack's README brings its skills that are on and the user's own README of the pack; molagent_skills answers from the chat's skills", () => {
      assert(!err, `the extension failed: ${err?.stack ?? err}`);
      const s = m.on.opts.sections[CONTEXT_SECTION];
      assert(m.on.returned.length === 0 && m.on.opts.skills.length === 0, `on: returned ${m.on.returned.length}, pi's list ${m.on.opts.skills.length}`);
      assert(/^- a: Field A\n  - b: The first program\.$/m.test(s) && s.includes(join(pkg, "packs")) && !s.includes("<packs>") && !s.includes("filled in by molagent"),
             `fields: ${s.slice(s.indexOf("## Fields"), s.indexOf("## Fields") + 600)}`);
      assert(/^Skills in no pack, the user's own and other add-ons' \(.*each is .*\/skills\/<name>\/SKILL\.md unless another place is given\):\n- mine: The user's own skill for notes$/m.test(s) &&
             !/^- alpha\b/m.test(s.slice(s.indexOf("Skills in no pack"))) && !/^\s*-? ?hidden\b/m.test(s), `in no pack: ${s.slice(s.indexOf("Skills in no pack"), s.indexOf("Skills in no pack") + 300)}`);
      assert(m.again.opts.sections[CONTEXT_SECTION] === s, "the second run's section differs");
      assert(m.forced.opts.skills.length === 3 && m.forced.returned[0]?.message?.content.includes("## Fields and packs") && !(CONTEXT_SECTION in m.forced.opts.sections), "a forced prompt: pi's list was touched");
      const rd = m.readme?.content ?? [];
      assert(rd.length === 2 && /^# B\n\nThe first program\.\n\nSkills of this pack that are on \(.*\):\n- alpha: A test skill for the first program\n$/.test(rd[0].text) &&
             rd[1].text === `The user's own rules for this pack (${join(a, "molagent", "packs", "a", "b", "README.md")}):\n\n# B: my rules\n\n- My own rule.`,
             `the README read: ${JSON.stringify(rd).slice(0, 600)}`);
      assert(JSON.stringify(m.readmeAt?.content) === JSON.stringify(rd), `the README read as @path: ${JSON.stringify(m.readmeAt).slice(0, 300)}`);
      assert(m.other === undefined, `a SKILL.md read was changed: ${typeof m.other} ${String(JSON.stringify(m.other) ?? m.other).slice(0, 300)}`);
      assert(/not known to molagent here/.test(m.before), `the tool before the first request: ${m.before}`);
      assert(/^1 skill fits "testing the first program":\n- alpha — /.test(m.found) && m.found.includes("ready · a / b · ") && m.found.includes("/alpha/SKILL.md") && !m.found.includes("hidden"), `found: ${m.found}`);
      assert(/^1 skill fits program b:/.test(m.program) && /^No skill fits "zebra"\.\nPrograms \(field \/ program, skills\):\n  a \/ b \(1\)$/.test(m.none), `program: ${m.program} / none: ${m.none}`);
      return `fields a/b and mine in no pack (hidden left out), pi's list 3 -> 0; forced: 3 kept; the README read: alpha and the user's own rules; the tool: by query, by program, none`;
    });
  }

  // ─── A258: the package declares its skills, so pi's package manager lists each one and its settings switch it ───
  {
    const PI = await import("@earendil-works/pi-coding-agent");
    const SV = await lib("skills_view.mjs");
    const shipped = SV.scanSkills(PKG).skills.map(s => join(s.dir, "SKILL.md")).sort();
    const off = relative(PKG, SV.scanSkills(PKG).skills.find(s => s.name === "plot-standards").dir).split(sep).join("/");
    const resolveWith = async (tag, packages) => {
      const a = ag(`pm-${tag}`), cwd = ag(`pm-${tag}-cwd`);
      put(join(a, "settings.json"), JSON.stringify({ packages }, null, 2) + "\n");
      const pm = new PI.DefaultPackageManager({ cwd, agentDir: a, settingsManager: PI.SettingsManager.create(cwd, a) });
      return (await pm.resolve()).skills.filter(x => x.metadata.origin === "package");
    };
    let all = null, one = null, err = null;
    try {
      all = await resolveWith("all", [PKG]);
      one = await resolveWith("one", [{ source: PKG, skills: [`-${off}`] }]);
    } catch (e) { err = e; }
    check("A258", "package.json declares packs/ as the package's skills: pi's package manager lists every skill of the package as a package skill, on; a -path entry of the user's settings switches that one off", () => {
      assert(!err, `pi's package manager failed: ${err?.stack ?? err}`);
      assert(JSON.stringify(JSON.parse(read(join(PKG, "package.json"))).pi.skills) === '["./packs"]', "package.json pi.skills");
      const real = l => l.map(x => realpathSync(x.path)).sort();
      assert(JSON.stringify(real(all)) === JSON.stringify(shipped.map(x => realpathSync(x))) && all.every(x => x.enabled),
             `listed ${all.length} of ${shipped.length}, on ${all.filter(x => x.enabled).length}`);
      const offNow = one.filter(x => !x.enabled).map(x => relative(realpathSync(PKG), realpathSync(x.path)).split(sep).join("/"));
      assert(one.length === shipped.length && JSON.stringify(offNow) === JSON.stringify([`${off}/SKILL.md`]), `off: ${offNow}`);
      return `${all.length} package skills, all on; with -${off}: that one off`;
    });
  }

  // ─── A259 to A261: the lists of the layered rules (lib/layers.mjs) and the search (lib/skill_map.mjs) ───
  {
    const PI = await import("@earendil-works/pi-coding-agent");
    const SV = await lib("skills_view.mjs");
    const SM = await lib("skill_map.mjs");
    const LY = await lib("layers.mjs");
    const scan = SV.scanSkills(PKG).skills;
    const piSkills = PI.loadSkillsFromDir({ dir: join(PKG, "packs"), source: "path" }).skills;
    const records = scan.map(s => ({ skill: s.name, status: "ready", missing: [], field: s.field, pack: s.pack }));
    const view = "/agent/molagent/active-skills";
    const gaussian = scan.filter(s => s.pack === "gaussian").map(s => s.name);
    const own = ag("layers-own");
    put(join(own, "molagent", "packs", "quantum-chemistry", "tuned-omega", "README.md"), "# Tuned omega\n\nTuned range-separated functionals.\n");
    put(join(own, "molagent", "packs", "quantum-chemistry", "tuned-omega", "pack.json"), JSON.stringify({ pack: 1, field: "quantum-chemistry", name: "tuned-omega", skills: ["xtune"] }) + "\n");
    put(join(own, "molagent", "packs", "molecular-dynamics", "lammps", "README.md"), "# LAMMPS: my rules\n\n- One rule of mine.\n");
    put(join(own, "molagent", "packs", "my-field", "my-pack", "README.md"), "# Mine\n\nMy own work.\n");
    put(join(own, "molagent", "packs", "molecular-dynamics", "no-readme", "pack.json"), JSON.stringify({ pack: 1, field: "molecular-dynamics", name: "no-readme", skills: ["vasp"] }) + "\n");

    check("A259", "the fields and packs: a field is on when catalog.json marks it always, when pi loaded a skill of it, or when the user has an own pack with a README in it; a pack whose skills are all off is left out, a pack of rules only is named; each pack with the first line of its README; the user's own packs and fields with their README's place; the user's own README of a package's pack is no pack", () => {
      const all = SM.buildEntries({ piSkills, skills: records, view });
      const f1 = LY.fieldLines({ pkgRoot: PKG, agentDir: null, entries: all });
      const heads = f1.filter(l => l.startsWith("- ")).map(l => l.slice(2).split(":")[0]);
      assert(heads.join() === "core,molagent,molecular-dynamics,quantum-chemistry", `fields: ${heads}`);
      const packsOf = (lines, field) => { const i = lines.findIndex(l => l.startsWith(`- ${field}:`)); const out = [];
        for (const l of lines.slice(i + 1)) { if (!l.startsWith("  - ")) break; out.push(l.slice(4).split(/[: ]/)[0]); } return out.join(); };
      assert(packsOf(f1, "core") === "analysis,building,figures,jobs" && packsOf(f1, "molagent") === "rules,skills,structure" &&
             packsOf(f1, "molecular-dynamics") === "force-fields,lammps" && packsOf(f1, "quantum-chemistry") === "gaussian", `packs: ${f1.join(" | ")}`);
      assert(f1.includes("  - jobs: Running work as batch jobs where SITE names a scheduler.") && f1.includes("- core: Core"), "a pack's line, or a field's");
      const noGauss = SM.buildEntries({ piSkills: piSkills.filter(s => !gaussian.includes(s.name)), skills: records, view });
      const noFigures = SM.buildEntries({ piSkills: piSkills.filter(s => s.name !== "plot-standards"), skills: records, view });
      const f2 = LY.fieldLines({ pkgRoot: PKG, agentDir: null, entries: noGauss }), f3 = LY.fieldLines({ pkgRoot: PKG, agentDir: null, entries: noFigures });
      assert(!f2.some(l => l.startsWith("- quantum-chemistry")) && packsOf(f3, "core") === "analysis,building,jobs", `gaussian off: ${f2.filter(l => l.startsWith("- "))}; plot-standards off: ${packsOf(f3, "core")}`);
      const f4 = LY.fieldLines({ pkgRoot: PKG, agentDir: own, entries: noGauss });
      const tuned = join(own, "molagent", "packs", "quantum-chemistry", "tuned-omega", "README.md"), mine = join(own, "molagent", "packs", "my-field", "my-pack", "README.md");
      assert(f4.includes("- quantum-chemistry: Quantum chemistry and DFT") && f4.includes(`  - tuned-omega (the user's own, ${tuned}): Tuned range-separated functionals.`) &&
             packsOf(f4, "quantum-chemistry") === "tuned-omega" && f4.includes("- my-field: the user's own field") && f4.includes(`  - my-pack (the user's own, ${mine}): My own work.`),
             `own packs: ${f4.join(" | ")}`);
      assert(f4.filter(l => /^  - lammps\b/.test(l)).length === 1 && !f4.some(l => /no-readme/.test(l)), "the user's README of lammps, or a pack with no README, listed as a pack");
      return `${heads.length} fields on, packs from the folders; gaussian off: its field gone; plot-standards off: figures gone; own packs tuned-omega and my-field/my-pack named with their README`;
    });

    check("A260", "a pack's list of skills, added when its README is read: the skills of the pack pi loaded, one line each, a NOT ready part with what each misses, a local version under the skill's own name, a path only outside the view; an own pack lists its pack.json's skills; the skills in no pack, one line each, those of an own pack with a README left out, at most NO_PACK_MAX named and the rest counted, the same text for the same skills", () => {
      const lammpsRm = join(PKG, "packs", "molecular-dynamics", "lammps", "README.md");
      const w = LY.packReadmeOf(lammpsRm, { pkgRoot: PKG, agentDir: own });
      assert(JSON.stringify(w) === '{"kind":"package","field":"molecular-dynamics","pack":"lammps"}', `the lammps README: ${JSON.stringify(w)}`);
      assert(LY.packReadmeOf(join(PKG, "packs", "molecular-dynamics", "lammps", "lammps-run", "SKILL.md"), { pkgRoot: PKG, agentDir: own }) === null &&
             LY.packReadmeOf(join(own, "molagent", "packs", "molecular-dynamics", "lammps", "README.md"), { pkgRoot: PKG, agentDir: own }) === null &&
             JSON.stringify(LY.packReadmeOf(join(own, "molagent", "packs", "quantum-chemistry", "tuned-omega", "README.md"), { pkgRoot: PKG, agentDir: own })) === '{"kind":"own","field":"quantum-chemistry","pack":"tuned-omega"}',
             "a SKILL.md, the user's own README of a package's pack, or an own pack's README");
      // merge-data hidden; lammps-run not ready; a local wrap-unwrap; two skills of the user's own, one of an own pack
      const pi2 = [...piSkills.map(s => (s.name === "merge-data" ? { ...s, disableModelInvocation: true } : s)),
                   { name: "wrap-unwrap-local", description: "My own unwrap.", filePath: "/agent/skills/wrap-unwrap-local/SKILL.md" },
                   { name: "vasp", description: "Run VASP relaxations.", filePath: "/agent/skills/vasp/SKILL.md" },
                   { name: "xtune", description: "Tune omega.", filePath: "/agent/skills/xtune/SKILL.md" },
                   { name: "loose", description: "A skill that is one file.", filePath: "/else/loose.md" }];
      const rec2 = records.map(s => (s.skill === "lammps-run" ? { ...s, status: "blocked", missing: ["lammps"] } : s));
      const e2 = SM.buildEntries({ piSkills: pi2, skills: rec2, locals: new Map([["wrap-unwrap", "wrap-unwrap-local"]]), view });
      const missing = e => `missing ${e.missing.map(id => `${id} (binaries.${id})`).join(", ")}`;
      const lm = LY.packSkillsText(w, { pkgRoot: PKG, agentDir: own, entries: e2, view, missing }).split("\n");
      const named = lm.filter(l => l.startsWith("- ")).map(l => l.slice(2).split(":")[0]);
      const pack = scan.filter(s => s.pack === "lammps" && s.name !== "merge-data").map(s => s.name).sort();
      assert(lm[0].startsWith("Skills of this pack that are on") && lm[0].includes(`each is ${view}/<name>/SKILL.md`) && named.join() === pack.join() &&
             lm.some(l => /^- lammps-run: .* \[NOT ready\]$/.test(l)) && lm.includes("  lammps-run: missing lammps (binaries.lammps)") && !lm.some(l => l.includes(" — /")),
             `the lammps list: ${lm.join(" | ")}`);
      const bd = LY.packSkillsText({ kind: "package", field: "core", pack: "building" }, { pkgRoot: PKG, entries: e2, view }).split("\n");
      assert(bd.includes("- wrap-unwrap: My own unwrap") && !bd.some(l => l.includes("wrap-unwrap-local")), `the local version: ${bd.join(" | ")}`);
      const to = LY.packSkillsText({ kind: "own", field: "quantum-chemistry", pack: "tuned-omega" }, { pkgRoot: PKG, agentDir: own, entries: e2, view }).split("\n");
      assert(to.slice(1).join("|") === "- xtune: Tune omega — /agent/skills/xtune/SKILL.md", `the own pack: ${to.join(" | ")}`);
      const np = LY.noPackLines({ pkgRoot: PKG, agentDir: own, entries: e2, view });
      assert(np[0].includes("each is /agent/skills/<name>/SKILL.md unless another place is given") &&
             np.slice(1).join("|") === "- loose: A skill that is one file — /else/loose.md|- vasp: Run VASP relaxations", `in no pack: ${np.join(" | ")}`);
      // 1,000 skills in no pack
      const loose = Array.from({ length: 1000 }, (_, i) => ({ name: `own-${String(i).padStart(4, "0")}`, description: piSkills[i % piSkills.length].description,
                                                              path: `/agent/skills/own-${String(i).padStart(4, "0")}/SKILL.md`, field: null, pack: null, ready: true, missing: [] }));
      const big = LY.noPackLines({ pkgRoot: PKG, agentDir: null, entries: loose });
      assert(big.length === LY.NO_PACK_MAX + 2 && big[big.length - 1] === `- …and ${1000 - LY.NO_PACK_MAX} more: the tool molagent_skills finds them` &&
             big.join("\n") === LY.noPackLines({ pkgRoot: PKG, agentDir: null, entries: [...loose].reverse() }).join("\n") && big.every(l => l.length <= 200),
             `1,000 in no pack: ${big.length} lines, last ${big[big.length - 1]}`);
      return `lammps: ${named.length} skills, merge-data hidden, lammps-run NOT ready with its key; wrap-unwrap from the local version; tuned-omega: xtune; in no pack: loose, vasp; 1,000: ${LY.NO_PACK_MAX} named`;
    });

    // 1,000 skills of 60 programs in 6 fields, with descriptions as long as the package's: the search's timing (A261)
    const many = [];
    const long = piSkills.map(s => s.description);
    for (let i = 0; i < 1000; i++) {
      const f = i % 6, p = i % 60;
      many.push({ name: `prog${p}-task-${i}`, description: long[i % long.length], path: `${view}/prog${p}-task-${i}/SKILL.md`,
                  field: `field-${f}`, pack: `prog${p}`, ready: i % 7 !== 0, missing: [] });
    }

    check("A261", "the search of molagent_skills: for each of 12 requests in plain words the skill for it is among the first 3; a program or a field alone lists its skills; at most 10 are returned; 1,000 skills are searched in under 50 ms", () => {
      const idx = SM.buildIndex(SM.buildEntries({ piSkills, skills: records, view }));
      const want = [["single point energy in a solvent", ["gaussian-sp"]], ["torsion scan of a dimer", ["gaussian-scan"]],
                    ["fit dihedral parameters to DFT scans", ["dihedral-fit-pipeline"]], ["pack a polymer into a solvent box", ["solvent-pack"]],
                    ["merge two LAMMPS data files", ["merge-data"]], ["UV-Vis absorption spectrum from excited states", ["gaussian-tddft", "gaussian-tddft-analysis"]],
                    ["the optimization has an imaginary frequency", ["gaussian-fix-imag"]], ["unwrap molecules across the periodic box", ["wrap-unwrap"]],
                    ["convert an xyz file to mol2", ["structure-convert"]], ["atomic charges for the force field", ["dft-charges-v2"]],
                    ["ionization potential and electron affinity", ["gaussian-adiabatic-ip-ea"]], ["build a polymer chain from a monomer", ["polymer-builder"]]];
      const ranks = [], miss = [];
      for (const [query, names] of want) {
        const got = SM.search(idx, { query }).results.map(e => e.name);
        const at = got.findIndex(n => names.includes(n));
        ranks.push(at + 1);
        if (at < 0 || at > 2) miss.push(`${query}: ${got.slice(0, 4).join(", ")}`);
      }
      assert(!miss.length, `not among the first 3: ${miss.join(" | ")}`);
      const g = SM.search(idx, { program: "gaussian" }), md = SM.search(idx, { field: "molecular-dynamics" }), none = SM.search(idx, {}), tdd = SM.search(idx, { query: "td-dft", program: "Gaussian" });
      const nMd = scan.filter(s => s.field === "molecular-dynamics").length, nPacks = new Set(scan.map(s => `${s.field}/${s.pack}`)).size;
      assert(g.total === gaussian.length && g.results.length === 10 && g.results.every(e => e.pack === "gaussian") && md.total === nMd && none.total === 0 && none.programs.length === nPacks,
             `program ${g.total}/${g.results.length}, field ${md.total} of ${nMd}, nothing asked ${none.total}, programs ${none.programs.length} of ${nPacks}`);
      assert(tdd.results[0]?.name.startsWith("gaussian-tddft"), `td-dft: ${tdd.results.map(e => e.name)}`);
      const printed = SM.search(idx, { program: `quantum-chemistry / gaussian (${gaussian.length})` });
      assert(printed.total === gaussian.length && printed.results.every(e => e.pack === "gaussian") && SM.search(idx, { program: "molecular-dynamics / gaussian" }).total === 0,
             `a program as the map prints it: ${printed.total}`);
      const out = SM.renderSearch(g, { program: "gaussian" }, 32);
      assert(out.startsWith(`${gaussian.length} skills fit program gaussian; the first 10:\n- ${g.results[0].name} — `) && out.includes(`ready · quantum-chemistry / gaussian · ${view}/${g.results[0].name}/SKILL.md`), out.slice(0, 300));
      const big = SM.buildIndex(many);
      const t0 = process.hrtime.bigint();
      for (const [query] of want) SM.search(big, { query });
      const ms = Number(process.hrtime.bigint() - t0) / 1e6 / want.length;
      assert(ms < 50, `a search of 1,000 skills took ${ms.toFixed(1)} ms`);
      return `ranks ${ranks.join(",")}; gaussian ${g.total} (10 returned), molecular-dynamics ${md.total}; 1,000 skills: ${ms.toFixed(2)} ms a search`;
    });
  }

  // ─── A263: the skill map's keys are retired ───
  {
    const a = ag("sm-retired"), cwd = ag("sm-retired-cwd");
    put(join(a, "molagent.json"), JSON.stringify({ skill_map: { on: false, budget: 10, onn: true }, binaries: { lammps: "lmp" } }) + "\n");
    const r = await loadConfig(cwd, a);
    check("A263", "skill_map (the map's settings of earlier versions: the fields and packs took the map's place) loads with no warning and is not in the config, whatever it holds", () => {
      assert(!r.warnings.length && !("skill_map" in r.config) && r.config.binaries.lammps === "lmp", `warnings ${r.warnings}; config keys ${Object.keys(r.config)}`);
      return "skill_map dropped, no warning; the other keys read";
    });
  }


  // ─── A265-A269 (3.1.0): AGENTS.md's two lines, a skill of the user's in no pack, the note after a typed answer ───
  {
    const SV = await lib("skills_view.mjs");
    const AG = ag("np-agent"), S = join(AG, "skills");
    const skill = (dir, fm) => put(join(dir, "SKILL.md"), `---\n${fm}\n---\n\n# body\n`);
    // the user's skills: one of a pack, one in no pack, a folder named rules; a skill of another package; a saved work
    // profile (ignored)
    put(join(AG, "molagent", "packs", "my-field", "my-pack", "pack.json"), JSON.stringify({ pack: 1, field: "my-field", name: "my-pack", skills: ["zz-packed"] }) + "\n");
    skill(join(S, "zz-packed"), "name: zz-packed\ndescription: A skill of a pack. Use when testing.");
    skill(join(S, "zz-loose"), "name: zz-loose\ndescription: A skill in no pack. Use when watching jobs.");
    skill(join(S, "rules"), "name: rules\ndescription: A folder named rules. Use when testing.");
    const OTHER = join(T, "np-other-package", "skills", "zz-other");
    skill(OTHER, "name: zz-other\ndescription: A skill of another package. Use when testing.");
    put(join(AG, "molagent.json"), JSON.stringify({ profile: { work: ["other"] } }) + "\n");
    const RULES_MD = join(S, "rules", "SKILL.md");
    const RULES_LINE = `${RULES_MD}: rules is the log's name for the problems with the rules, which no skill takes; left out`;
    // the extension as pi loads it: extension/*.mts beside links to the package's other entries
    const pkg = join(T, "np-pkg");
    mkdirSync(join(pkg, "extension"), { recursive: true });
    for (const e of readdirSync(PKG)) if (e !== "extension" && e !== ".git") symlinkSync(join(PKG, e), join(pkg, e));
    for (const f of readdirSync(join(PKG, "extension")).filter(f => f.endsWith(".ts"))) {
      writeFileSync(join(pkg, "extension", f.replace(/\.ts$/, ".mts")), read(join(PKG, "extension", f)).replace(/from "\.\/([a-z-]+)\.js"/g, 'from "./$1.mts"'));
    }
    const KEYS = ["MOLAGENT_PKG_ROOT", "MOLAGENT_SKILLS", "MOLAGENT_EFFECTIVE_CONFIG", "MOLAGENT_CONFIG", "PI_CODING_AGENT_DIR"];
    const saved = Object.fromEntries(KEYS.map(k => [k, process.env[k]]));
    for (const k of KEYS) delete process.env[k];
    process.env.PI_CODING_AGENT_DIR = AG;
    const handlers = {}, tools = [], notes = [];
    const pi = new Proxy({ on(ev, fn) { (handlers[ev] ??= []).push(fn); }, registerTool(t) { tools.push(t); }, getAllTools: () => tools },
                         { get: (t, k) => (k in t ? t[k] : () => {}) });
    const ctx = { cwd: AG, hasUI: true, ui: new Proxy({ notify: (m, l) => notes.push(`${l}: ${m}`) }, { get: (t, k) => (k in t ? t[k] : () => {}) }) };
    // every handler's answer to an event, the undefined ones left out
    const emit = async (ev, event) => { const out = []; for (const h of handlers[ev] ?? []) { const r = await h(event, ctx); if (r !== undefined) out.push(r); } return out; };
    const scan = SV.scanSkills(PKG, AG);
    const got = {};
    let err = null;
    try {
      (await import(pathToFileURL(join(pkg, "extension", "index.mts")).href)).default(pi);
      await emit("session_start", { type: "session_start", reason: "startup" });
      got.view = process.env.MOLAGENT_SKILLS;
      const piSkills = [...scan.skills.map(s => ({ name: s.name, description: `The skill ${s.name}. Use when testing.`, filePath: join(s.dir, "SKILL.md") })),
                        { name: "zz-other", description: "A skill of another package. Use when testing.", filePath: join(OTHER, "SKILL.md") }];
      const opts = { sections: {}, skills: piSkills };
      await emit("before_agent_start", { type: "before_agent_start", messageType: "user", prompt: "hello", systemPromptOptions: opts });
      got.section = String(opts.sections.molagent ?? "");
      // molagent's own ask_user_question, registered at the session start when no other tool of that name is loaded
      const ask = tools.find(t => t.name === "ask_user_question");
      const own = (sel, inp) => ask.execute("id", { question: "Which folder?", options: ["A", "B"] }, null, null,
                                            { hasUI: true, ui: { select: async () => sel, input: async () => inp } });
      got.own = { option: await own("B"), typed: await own("Type another answer", "  the run folder  ") };
      // another extension's ask_user_question: details.answers with questionIndex, kind option or custom, and cancelled
      const studio = (kind, answer) => ({ content: [{ type: "text", text: "User has answered." }],
        details: { answers: [{ questionIndex: 0, question: "Put the new step into an existing skill?", kind, answer }], cancelled: false } });
      const result = r => ({ type: "tool_result", toolName: "ask_user_question", toolCallId: "call-1", input: {}, isError: false, ...r });
      got.hook = {};
      for (const [k, r] of [["ownOption", got.own.option], ["ownTyped", got.own.typed], ["option", studio("option", "Yes")],
                            ["typed", studio("custom", "No, a skill of its own.")]]) got.hook[k] = await emit("tool_result", result(r));
    } catch (e) { err = e; }
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    const lines = got.section?.split("\n") ?? [];

    check("A265", "AGENTS.md holds the log rule word for word, once, right after the line on using a skill; the skill-writing rules (building blocks, one skill one job) are skill-standard's (references/standard.md, Reuse), not the main AGENTS.md's; a chat's context holds the log rule once", () => {
      const L1 = "- A skill's SKILL.md and scripts hold the whole plan. Whenever the work did not go as written, log it at once and go on: a script failed or gave a wrong result; the SKILL.md was wrong, unclear or missing something; you had to change the plan, add a step or work around something, even if you solved it yourself; the user corrected what you did or proposed. A problem tied to no skill goes under rules.";
      const text = read(join(PKG, "AGENTS.md")).split("\n");
      const at = text.indexOf(L1);
      assert(text.filter(x => x === L1).length === 1, `not there once: ${L1.slice(0, 60)}`);
      assert(text[at - 1]?.startsWith("- Use a skill by running its scripts"), `the line before is ${text[at - 1]}`);
      assert(!text.some(l => /building blocks|One skill, one job/.test(l)), "a skill-writing rule is still in the main AGENTS.md");
      const std = read(join(PKG, "packs", "molagent", "skills", "skill-standard", "references", "standard.md"));
      assert(/^A skill is a building block\./m.test(std) && /^3\. A step that is a job of its own becomes its own skill/m.test(std), "skill-standard's Reuse lacks building blocks or one job");
      assert(!err, `the extension failed: ${err?.stack ?? err}`);
      assert(lines.filter(l => l === L1).length === 1, "a chat's context does not hold the log rule once");
      return `the log rule once, in its place; building blocks and one job in skill-standard; the context holds the log rule (${got.section.length} characters)`;
    });

    check("A266", "a skill of the user's in no pack (<agent>/skills/<name>, no pack.json names it) is in the skill list with field and pack null and linked at $MOLAGENT_SKILLS/<name>; a skill of another package is not linked; a folder named rules is left out with its line, shown once at the session start", () => {
      assert(!err, `the extension failed: ${err?.stack ?? err}`);
      const by = n => scan.skills.find(s => s.name === n);
      const lo = by("zz-loose");
      assert(lo && lo.field === null && lo.pack === null && !("user_pack" in lo) && lo.dir === join(S, "zz-loose"), `zz-loose: ${JSON.stringify(lo)}`);
      assert(by("zz-packed")?.user_pack === "my-field/my-pack", `zz-packed: ${JSON.stringify(by("zz-packed"))}`);
      assert(got.view && readlinkSync(join(got.view, "zz-loose")) === join(S, "zz-loose"), `the view ${got.view}: no link zz-loose`);
      assert(!by("zz-other") && !existsSync(join(got.view, "zz-other")), "zz-other is listed or linked");
      assert(!by("rules") && !existsSync(join(got.view, "rules")), "rules is listed or linked");
      assert(scan.problems.filter(p => p.startsWith(RULES_MD)).join() === RULES_LINE, `problems: ${scan.problems.join(" | ")}`);
      assert(notes.filter(n => n.includes(RULES_MD)).length === 1 && notes.some(n => n.endsWith(RULES_LINE)), `notes: ${notes.filter(n => n.includes("rules")).join(" | ")}`);
      return `$MOLAGENT_SKILLS/zz-loose -> ${join("<agent>", "skills", "zz-loose")}; zz-other and rules not linked; ${RULES_LINE.slice(RULES_MD.length + 2)}`;
    });

    check("A267", "the start of a chat names a skill in no pack once, in the list of skills in no pack, at the view's place, also when the user's file holds a saved profile; a skill of another package there with its own place", () => {
      assert(!err, `the extension failed: ${err?.stack ?? err}`);
      const at = lines.findIndex(l => l.startsWith("Skills in no pack, the user's own and other add-ons' ("));
      assert(at >= 0, `no list of skills in no pack: ${got.section.slice(got.section.indexOf("## Fields"), got.section.indexOf("## Going down"))}`);
      const grp = [];
      for (let i = at + 1; i < lines.length && lines[i].startsWith("- "); i++) grp.push(lines[i]);
      assert(lines.filter(l => /^- zz-loose\b/.test(l)).length === 1 && grp.includes("- zz-loose: The skill zz-loose. Use when testing"), `zz-loose: ${grp.join(" | ")}`);
      assert(grp.includes(`- zz-other: A skill of another package. Use when testing — ${join(OTHER, "SKILL.md")}`), `zz-other: ${grp.join(" | ")}`);
      assert(lines[at].includes(`each is ${got.view}/<name>/SKILL.md unless another place is given`), `the view's place is not named: ${lines[at]}`);
      assert(!/work\s+profile/.test(got.section) && /^  - lammps: /m.test(got.section), "the saved profile left a pack out");
      return `${grp.length} skills in no pack: ${grp.map(l => l.slice(2).split(":")[0]).join(", ")}`;
    });

    // the log of a skill in no pack, as the AI types the command, through a view of the package and the agent folder
    const VIEW = join(T, "np-view");
    SV.buildView(VIEW, PKG, AG);
    const logEnv = cleanEnv({ PI_CODING_AGENT_DIR: AG, MOLAGENT_SKILLS: VIEW, MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: "" });
    const addLine = n => spawnSync("bash", ["-c", `python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py problem ${n} --title "Step 2 names no folder" --what "w" --where "step 2" --done "d"`],
                                   { encoding: "utf8", timeout: 60000, cwd: AG, env: logEnv });
    const loose = addLine("zz-loose"), other = addLine("zz-other");
    check("A268", "the log takes a skill in no pack by its name (problem <name> through $MOLAGENT_SKILLS: one file in <log>/<name>/<date>/); a skill of another package is refused (exit 2), nothing written", () => {
      const file = (/^FILE=(.*)$/m.exec(loose.stdout) ?? [])[1];
      assert(loose.status === 0 && file && file.startsWith(join(AG, "molagent", "skill-logs", "zz-loose") + "/") && existsSync(file), `zz-loose: ${loose.status} ${loose.stdout}${loose.stderr}`);
      assert(other.status === 2 && /zz-other: no skill of that name in \$MOLAGENT_SKILLS/.test(other.stderr) && !existsSync(join(AG, "molagent", "skill-logs", "zz-other")), `zz-other: ${other.status} ${other.stdout}${other.stderr}`);
      return `zz-loose: ${file.split("/").slice(-3).join("/")}; zz-other: ${other.stderr.trim().split("\n").pop()}`;
    });

    check("A269", "a typed answer to ask_user_question gets the note of the plan, word for word, with the question, from the tool_result hook: for another extension's tool (kind custom) and for molagent's own (its details.answers); an option answer gets none", () => {
      assert(!err, `the extension failed: ${err?.stack ?? err}`);
      const NOTE = q => `[molagent] The user typed an answer of their own to "${q}". When it only gives another value (a path, a name, a number), go on. When it shows that what you proposed, or how you asked, did not fit: log it now with skill-feedback (under the skill whose text led there, else under rules), then go on.`;
      const o = got.own;
      assert(o.option.content[0].text === "The user answered: B" && JSON.stringify(o.option.details) === '{"answers":[{"question":"Which folder?","kind":"option","answer":"B"}]}', `own, option: ${JSON.stringify(o.option)}`);
      assert(o.typed.content[0].text === "The user answered (typed): the run folder" && JSON.stringify(o.typed.details) === '{"answers":[{"question":"Which folder?","kind":"custom","answer":"the run folder"}]}', `own, typed: ${JSON.stringify(o.typed)}`);
      const h = got.hook;
      assert(h.ownOption.length === 0 && h.option.length === 0, `an option answer got ${JSON.stringify([h.ownOption, h.option])}`);
      for (const [k, q, first] of [["ownTyped", "Which folder?", "The user answered (typed): the run folder"], ["typed", "Put the new step into an existing skill?", "User has answered."]]) {
        const c = h[k][0]?.content ?? [];
        assert(h[k].length === 1 && c.length === 2 && c[0].text === first && c[1].type === "text" && c[1].text === NOTE(q), `${k}: ${JSON.stringify(h[k])}`);
      }
      return h.typed[0].content[1].text;
    });
  }

  // ─── A270: the session block names only the skills pi loaded, with the map on or off ───
  {
    const PI = await import("@earendil-works/pi-coding-agent");
    const SV = await lib("skills_view.mjs");
    const pkg = join(T, "rd-pkg");
    mkdirSync(join(pkg, "extension"), { recursive: true });
    for (const e of readdirSync(PKG)) if (e !== "extension" && e !== ".git") symlinkSync(join(PKG, e), join(pkg, e));
    for (const f of readdirSync(join(PKG, "extension")).filter(f => f.endsWith(".ts"))) {
      writeFileSync(join(pkg, "extension", f.replace(/\.ts$/, ".mts")), read(join(PKG, "extension", f)).replace(/from "\.\/([a-z-]+)\.js"/g, 'from "./$1.mts"'));
    }
    const gaussian = SV.scanSkills(PKG).skills.filter(s => s.pack === "gaussian").map(s => s.name);
    const KEYS = ["MOLAGENT_PKG_ROOT", "MOLAGENT_SKILLS", "MOLAGENT_EFFECTIVE_CONFIG", "MOLAGENT_CONFIG", "PI_CODING_AGENT_DIR"];
    const saved = Object.fromEntries(KEYS.map(k => [k, process.env[k]]));
    // pi's list of the package's skills for a user's settings entry (`skills` of the package), through pi's package manager
    const piList = async (tag, rules) => {
      const a = ag(`rd-${tag}-pm`), cwd = ag(`rd-${tag}-cwd`);
      put(join(a, "settings.json"), JSON.stringify({ packages: [rules ? { source: PKG, skills: rules } : PKG] }) + "\n");
      const pm = new PI.DefaultPackageManager({ cwd, agentDir: a, settingsManager: PI.SettingsManager.create(cwd, a) });
      const on = new Set((await pm.resolve()).skills.filter(x => x.metadata.origin === "package" && x.enabled).map(x => realpathSync(x.path)));
      return PI.loadSkillsFromDir({ dir: join(PKG, "packs"), source: "path" }).skills.filter(s => on.has(realpathSync(s.filePath)));
    };
    // one chat of the extension: the section of the system prompt it builds for pi's list, with a saved molagent.json
    const chat = async (tag, config, piSkills) => {
      const AG = ag(`rd-${tag}`);
      put(join(AG, "molagent.json"), JSON.stringify(config) + "\n");
      for (const k of KEYS) delete process.env[k];
      process.env.PI_CODING_AGENT_DIR = AG;
      const handlers = {};
      const pi = new Proxy({ on(ev, fn) { (handlers[ev] ??= []).push(fn); } }, { get: (t, k) => (k in t ? t[k] : () => {}) });
      const ctx = { cwd: AG, hasUI: true, ui: new Proxy({}, { get: () => () => {} }) };
      const emit = async (ev, event) => { for (const h of handlers[ev] ?? []) await h(event, ctx); };
      (await import(pathToFileURL(join(pkg, "extension", "index.mts")).href)).default(pi);
      await emit("session_start", { type: "session_start", reason: "startup" });
      const opts = { sections: {}, skills: piSkills };
      await emit("before_agent_start", { type: "before_agent_start", messageType: "user", prompt: "hello", systemPromptOptions: opts });
      return String(opts.sections.molagent ?? "");
    };
    const got = {};
    let err = null;
    try {
      const all = await piList("all", null), noQc = await piList("noqc", ["!packs/quantum-chemistry/**"]);
      got.counts = [all.length, noQc.length];
      got.all = await chat("all", {}, all);
      got.noQc = await chat("noqc", {}, noQc);
      got.oldKey = await chat("oldkey", { skill_map: { on: false } }, noQc);
    } catch (e) { err = e; }
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    const names = (text, list) => list.filter(n => new RegExp(`(^|[^\\w-])${n}([^\\w-]|$)`).test(text));
    check("A270", "the session block names only what pi loaded: with the Gaussian pack switched off in pi's settings (!packs/quantum-chemistry/**) neither the field quantum-chemistry nor its pack gaussian nor any Gaussian skill is named, also with the retired skill_map.on false; with every skill on, the field and the pack are named", () => {
      assert(!err, `the extension failed: ${err?.stack ?? err}`);
      assert(got.counts[1] < got.counts[0] && got.counts[0] - got.counts[1] >= gaussian.length, `pi's list: ${got.counts}`);
      const fields = s => s.slice(s.indexOf("## Fields and packs"), s.indexOf("## Going down"));
      assert(/^- quantum-chemistry: /m.test(got.all) && /^  - gaussian: /m.test(got.all) && /^  - lammps: /m.test(got.all), `every skill on: ${fields(got.all)}`);
      for (const k of ["noQc", "oldKey"]) {
        assert(!/^- quantum-chemistry/m.test(got[k]) && !/^  - gaussian\b/m.test(got[k]) && names(got[k], gaussian).length === 0 && /^  - lammps: /m.test(got[k]),
               `${k}: ${fields(got[k])}`);
      }
      assert(got.oldKey.split("rd-oldkey").join("rd-X") === got.noQc.split("rd-noqc").join("rd-X"), "the retired skill_map.on false changed the block");
      return `pi's list ${got.counts[0]} -> ${got.counts[1]} skills; every skill on: quantum-chemistry and gaussian named; the pack off: neither, no Gaussian skill`;
    });
  }

  // ─── A266b-A266e (3.1.1): the lines of the user's skills and packs; status.json of a skill in no pack ───
  {
    const SV = await lib("skills_view.mjs"), ST = await lib("status.mjs");
    const { checkStatusText } = await import(pathToFileURL(join(PKG, "test", "status_check.mjs")).href);
    const skill = (dir, fm) => put(join(dir, "SKILL.md"), `---\n${fm}\n---\n\n# body\n`);
    const pack = (a, text) => put(join(a, "molagent", "packs", "my-field", "my-pack", "pack.json"), text);

    // a folder whose frontmatter name is another; one more that pi does not load (no description)
    const A1 = ag("nm-declared"), MD1 = join(A1, "skills", "zz-folder", "SKILL.md"), MD0 = join(A1, "skills", "zz-nodesc", "SKILL.md");
    skill(join(A1, "skills", "zz-folder"), "name: zz-declared\ndescription: Named otherwise. Use when testing.");
    skill(join(A1, "skills", "zz-nodesc"), "name: zz-other-name");
    const s1 = SV.scanSkills(PKG, A1);
    check("A266b", "a folder of <agent>/skills whose frontmatter name is another: its line says that pi loads it under that name, that molagent links a skill under its folder name only (no $MOLAGENT_SKILLS path, no log), and to make the two names the same; it is not listed; one that pi does not load keeps its line", () => {
      const LINE = `${MD1}: pi loads it as the skill "zz-declared", its frontmatter name; molagent links a skill under its folder name "zz-folder" only, so it has no $MOLAGENT_SKILLS path and no log; make the two names the same`;
      const got = s1.problems.filter(p => p.startsWith(MD1));
      assert(got.length === 1 && got[0] === LINE, `the line: ${got.join(" | ")}`);
      assert(!s1.skills.some(s => ["zz-folder", "zz-declared", "zz-nodesc", "zz-other-name"].includes(s.name)), `listed: ${s1.skills.filter(s => s.name.startsWith("zz-")).map(s => s.name)}`);
      const got0 = s1.problems.filter(p => p.startsWith(MD0));
      assert(got0.join(" | ") === `${MD0}: its frontmatter name is not the folder name "zz-nodesc"; left out`, `no description: ${got0.join(" | ")}`);
      return got[0].slice(MD1.length + 2);
    });

    // a folder whose frontmatter name is a shipped skill's, one whose frontmatter name is another folder's, one of a name no other skill has
    const A9 = ag("nm-taken"), SH = SV.scanSkills(PKG).skills[0];
    const MD9a = join(A9, "skills", "zz-copy", "SKILL.md"), MD9b = join(A9, "skills", "zz-two", "SKILL.md"), MD9c = join(A9, "skills", "zz-lone", "SKILL.md");
    skill(join(A9, "skills", "zz-copy"), `name: ${SH.name}\ndescription: A copy of a shipped skill, renamed by its folder only. Use when testing.`);
    skill(join(A9, "skills", "zz-one"), "name: zz-one\ndescription: A skill of the user's. Use when testing.");
    skill(join(A9, "skills", "zz-two"), "name: zz-one\ndescription: A copy of zz-one, renamed by its folder only. Use when testing.");
    skill(join(A9, "skills", "zz-lone"), "name: zz-nobody\ndescription: Named otherwise. Use when testing.");
    // a folder whose frontmatter name is a folder that is itself named otherwise, one with no description whose frontmatter name is a shipped skill's
    const MD9d = join(A9, "skills", "zz-x", "SKILL.md"), MD9e = join(A9, "skills", "zz-nodesc", "SKILL.md");
    skill(join(A9, "skills", "zz-x"), "name: zz-y\ndescription: Declares the name of the folder zz-y. Use when testing.");
    skill(join(A9, "skills", "zz-y"), "name: zz-z\ndescription: The folder zz-y, named zz-z inside. Use when testing.");
    skill(join(A9, "skills", "zz-nodesc"), `name: ${SH.name}`);
    const s9 = SV.scanSkills(PKG, A9);
    check("A266f", "a folder of <agent>/skills whose frontmatter name is a shipped skill's or another folder's that pi loads under it, and the folder itself one pi loads: its line names that skill's folder, says pi keeps the first it finds of two skills of one name, and to make the frontmatter name the folder name; not \"pi loads it as\"; not listed; a frontmatter name no other skill has keeps the line of A266b", () => {
      const keeps = ": pi keeps the first it finds of two skills of one name; make its frontmatter name the folder name";
      const a = s9.problems.filter(p => p.startsWith(MD9a)), b = s9.problems.filter(p => p.startsWith(MD9b)), c = s9.problems.filter(p => p.startsWith(MD9c));
      assert(a.join(" | ") === `${MD9a}: its frontmatter name "${SH.name}" is also the name of ${SH.dir}${keeps} "zz-copy"`, `shipped name: ${a.join(" | ")}`);
      assert(b.join(" | ") === `${MD9b}: its frontmatter name "zz-one" is also the name of ${join(A9, "skills", "zz-one")}${keeps} "zz-two"`, `another folder's name: ${b.join(" | ")}`);
      assert(![...a, ...b].some(p => p.includes("pi loads it as")), "the line says pi loads it as");
      assert(c.join(" | ") === `${MD9c}: pi loads it as the skill "zz-nobody", its frontmatter name; molagent links a skill under its folder name "zz-lone" only, so it has no $MOLAGENT_SKILLS path and no log; make the two names the same`, `a name no other skill has: ${c.join(" | ")}`);
      const d = s9.problems.filter(p => p.startsWith(MD9d)), e = s9.problems.filter(p => p.startsWith(MD9e));
      assert(d.join(" | ") === `${MD9d}: pi loads it as the skill "zz-y", its frontmatter name; molagent links a skill under its folder name "zz-x" only, so it has no $MOLAGENT_SKILLS path and no log; make the two names the same`, `the name of a folder named otherwise: ${d.join(" | ")}`);
      assert(e.join(" | ") === `${MD9e}: its frontmatter name is not the folder name "zz-nodesc"; left out`, `no description: ${e.join(" | ")}`);
      assert(!s9.skills.some(s => ["zz-copy", "zz-two", "zz-lone", "zz-nobody"].includes(s.name)) && s9.skills.filter(s => s.name === SH.name).length === 1 && s9.skills.some(s => s.name === "zz-one"),
             `listed: ${s9.skills.filter(s => s.name.startsWith("zz-") || s.name === SH.name).map(s => `${s.name} ${s.dir}`)}`);
      return `${a[0].slice(MD9a.length + 2, MD9a.length + 60)}…; ${b[0].slice(MD9b.length + 2, MD9b.length + 60)}…`;
    });

    // a pack.json that does not parse, with a skill folder it would name
    const A2 = ag("nm-broken-pack"), PJ2 = pack(A2, "{ not json\n");
    skill(join(A2, "skills", "zz-alpha"), "name: zz-alpha\ndescription: A skill of the broken pack. Use when testing.");
    const s2 = SV.scanSkills(PKG, A2);
    check("A266c", "a pack.json that does not parse: one line names the file and the parse error and says that the skill folders it names count as in no pack; its skill is listed in no pack", () => {
      const got = s2.problems.filter(p => p.includes(PJ2));
      assert(got.length === 1 && got[0].startsWith(`${PJ2}: does not parse (`) && got[0].endsWith("); the skill folders it names count as in no pack"), `the line: ${got.join(" | ")}`);
      const al = s2.skills.find(s => s.name === "zz-alpha");
      assert(al && al.field === null && al.pack === null && !("user_pack" in al), `zz-alpha: ${JSON.stringify(al)}`);
      return got[0].slice(PJ2.length + 2);
    });

    // a pack.json that names rules, and a skill of that pack
    const A3 = ag("nm-pack-r"), PJ3 = pack(A3, JSON.stringify({ pack: 1, field: "my-field", name: "my-pack", skills: ["rules", "zz-packed"] }) + "\n");
    skill(join(A3, "skills", "rules"), "name: rules\ndescription: A skill named rules. Use when testing.");
    skill(join(A3, "skills", "zz-packed"), "name: zz-packed\ndescription: A skill of a pack. Use when testing.");
    const s3 = SV.scanSkills(PKG, A3);
    check("A266d", "a pack.json that names rules: one line, with the words for a folder named rules, and rules is left out; the pack's other skill stays in the pack", () => {
      const got = s3.problems.filter(p => p.includes(PJ3) || p.includes(join(A3, "skills", "rules")));
      assert(got.join(" | ") === `${PJ3} names rules: rules is the log's name for the problems with the rules, which no skill takes; left out`, `the lines: ${got.join(" | ")}`);
      assert(!s3.skills.some(s => s.name === "rules"), "rules is listed");
      assert(s3.skills.find(s => s.name === "zz-packed")?.user_pack === "my-field/my-pack", `zz-packed: ${JSON.stringify(s3.skills.find(s => s.name === "zz-packed"))}`);
      return got[0].slice(PJ3.length + 1);
    });

    // status.json of an agent folder with a skill in no pack
    const A8 = ag("nm-status");
    skill(join(A8, "skills", "zz-loose"), "name: zz-loose\ndescription: A skill in no pack. Use when testing.");
    const sk8 = SV.scanSkills(PKG, A8).skills;
    const st8 = ST.buildStatus({ pkgRoot: PKG, tools: [], skills: sk8 });
    check("A266e", "status.json of an agent folder with a skill in no pack: that skill has field and pack \"\", and the file is valid against test/status.schema.json; scanSkills keeps null; the package's skills keep their field and pack", () => {
      const e = st8.skills.find(s => s.name === "zz-loose"), lo = sk8.find(s => s.name === "zz-loose");
      assert(e && e.field === "" && e.pack === "", `status: ${JSON.stringify(e)}`);
      const probs = checkStatusText(JSON.stringify(st8));
      assert(!probs.length, `invalid: ${probs.slice(0, 3).join(" | ")}`);
      assert(lo && lo.field === null && lo.pack === null, `scanSkills: ${JSON.stringify(lo)}`);
      assert(st8.skills.length === sk8.length && st8.skills.filter(s => s.name !== "zz-loose").every(s => s.field && s.pack), "a skill of the package has no field or pack");
      return `zz-loose: field "", pack ""; ${st8.skills.length} skills, valid`;
    });
  }

  rmSync(T, { recursive: true, force: true });
}
