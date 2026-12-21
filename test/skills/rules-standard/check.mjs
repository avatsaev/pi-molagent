// rules-standard: lib/rules_check.py on the package's AGENTS.md, one fixture per rule of references/standard.md, the
// site values of a config, the user's own folders and job sizes, the files pi loads (git worktrees too), the repeat
// threshold, the history and P8 rows of the rewrite's leftovers.md (fixtures/rules-standard/leftovers.json), and the
// commands of the steps that log a rule idea and fix the rules from the log.
import { chmodSync, mkdirSync, readFileSync, realpathSync, writeFileSync, rmSync, symlinkSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, fixture, report, skillDir } from "../lib.mjs";

const CHECKER = join(PKG, "lib", "rules_check.py");
const FX = fixture("rules-standard");
const CONFIG = join(FX, "config.json");
// its real path: a session's folder is the real path, as process.cwd() gives it to pi
const tmp = realpathSync(tempDir("rules-standard"));
// no site's config and no user's agent folder reach these runs unless a check gives one
delete process.env.MOLAGENT_EFFECTIVE_CONFIG;
process.env.PI_CODING_AGENT_DIR = join(tmp, "agent-unset");
mkdirSync(process.env.PI_CODING_AGENT_DIR);

const rc = (args, env = {}) => run("python3", ["-B", CHECKER, ...args], env);
const fails = out => out.split("\n").filter(l => l.startsWith("  FAIL  ")).map(l => {
  const m = l.match(/^  FAIL  line (\d+): rule (\d) /);
  return { line: m ? +m[1] : 0, rule: m ? +m[2] : 0, text: l };
});
const put = (path, text) => { mkdirSync(join(path, ".."), { recursive: true }); writeFileSync(path, text); return path; };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const SOURCE = readFileSync(CHECKER, "utf8");

// each fixture: the rule it breaks and the lines that break it (with the config for r5_config)
const FIXTURES = [
  ["r1_title.md", 1, [1]],
  ["r2_sections.md", 2, [3, 8, 11, 14, 16]],
  ["r3_form.md", 3, [5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18]],
  ["r4_history.md", 4, [4, 5, 6, 9, 10, 13]],
  ["r5_patterns.md", 5, [4, 5, 6, 7, 8, 9, 12]],
  ["r5_config.md", 5, [4, 5, 6, 7, 8, 9, 12, 13, 16]],
  ["r6_repeat.md", 6, [8, 9]],
  ["r7_shipped.md", 7, [4, 5]],
];

try {
  check("rules-standard-1", "the package's AGENTS.md passes as the package's file, with no config and with a site's config", () => {
    for (const args of [[], ["--config", CONFIG]]) {
      const r = rc([join(PKG, "AGENTS.md"), ...args]);
      assert(r.code === 0 && r.out.includes("(the package's file)") && /^VERDICT=PASS .*AGENTS\.md$/m.test(r.out) &&
             r.out.includes("SUMMARY pass=1 fail=0"), `${args.join(" ") || "no config"}: exit ${r.code}\n${r.out}${r.err}`);
    }
    const n = readFileSync(join(PKG, "AGENTS.md"), "utf8").split("\n").filter(l => l.startsWith("- ")).length;
    return `${n} rules, VERDICT=PASS twice`;
  });

  check("rules-standard-2", "each fixture fails for its own rule only, on the lines that break it, with and without a config; pass.md passes", () => {
    const out = [];
    for (const [name, rule, lines] of FIXTURES) {
      for (const cfg of name === "r5_config.md" ? [true] : [false, true]) {
        const r = rc([join(FX, name), ...(cfg ? ["--config", CONFIG] : [])]);
        const f = fails(r.out);
        assert(r.code === 1 && f.every(x => x.rule === rule) && same(f.map(x => x.line), lines),
               `${name}${cfg ? " with the config" : ""}: exit ${r.code}, want rule ${rule} on lines ${lines}:\n${r.out}${r.err}`);
      }
      out.push(`${name} rule ${rule} x${lines.length}`);
    }
    const plain = rc([join(FX, "r5_config.md")]);
    assert(plain.code === 0 && plain.out.includes("CONFIG none: site values by their patterns only"), `r5_config.md without a config:\n${plain.out}`);
    for (const args of [[], ["--config", CONFIG]]) {
      const p = rc([join(FX, "pass.md"), ...args]);
      assert(p.code === 0 && fails(p.out).length === 0, `pass.md ${args.join(" ")}:\n${p.out}${p.err}`);
    }
    return `${out.join(", ")}; r5_config.md passes without its config; pass.md passes`;
  });

  check("rules-standard-3", "a site value of the config is named by its key, from --config or $MOLAGENT_EFFECTIVE_CONFIG; a common word without its kind, or a number in another unit, passes", () => {
    const viaEnv = rc([join(FX, "r5_config.md")], { MOLAGENT_EFFECTIVE_CONFIG: CONFIG });
    const viaOpt = rc([join(FX, "r5_config.md"), "--config", CONFIG], { MOLAGENT_EFFECTIVE_CONFIG: join(tmp, "none.json") });
    for (const [tag, r] of [["environment", viaEnv], ["--config over the environment", viaOpt]]) {
      assert(r.code === 1 && r.out.includes(`CONFIG ${CONFIG} (`), `${tag}: exit ${r.code}\n${r.out}${r.err}`);
      const f = fails(r.out).map(x => x.text);
      for (const key of ["runner.slurm.account", "runner.slurm.default_partition", "runner.slurm.qos", "cluster.preflight.allocation_cmd",
                         "cluster.name", "runner.slurm.max_walltime_h", "cluster.extra_modules", "ligpargen.conda_env", "cluster.scratch_dir"]) {
        assert(f.some(l => l.includes(`the value of ${key}`)), `${tag}: ${key} is not named:\n${f.join("\n")}`);
      }
    }
    const pat = fails(rc([join(FX, "r5_patterns.md"), "--config", CONFIG]).out).map(x => x.text);
    assert(pat.some(l => l.includes("'lammps/2Aug2023', the value of binaries.lammps_module")), `the module of the config is not named:\n${pat.join("\n")}`);
    const calm = put(join(tmp, "calm", "rules.md"), "# Rules\n\n## Reporting\n- Write an express summary of each run.\n" +
      "- Follow the standard layout of skill-standard.\n- Plot each figure at 96 dpi.\n- Name the account of each result.\n" +
      "- Check the queue of open questions with the user.\n");
    const c = rc([calm, "--config", CONFIG]);
    assert(c.code === 0, `common words were taken for site values:\n${c.out}`);
    const loud = put(join(tmp, "calm", "loud.md"), "# Rules\n\n## Jobs\n- Keep the express partition for short tests.\n" +
      "- Run grouplimits before a submit.\n- Keep each login command under 600 s.\n");
    const l = fails(rc([loud, "--config", CONFIG]).out);
    assert(same(l.map(x => x.line), [4, 5, 6]) && l[1].text.includes("cluster.preflight.limits_cmd") &&
           l[2].text.includes("cluster.login_node_cpu_seconds"), `the same words with their kind:\n${l.map(x => x.text).join("\n")}`);
    const avoidCfg = put(join(tmp, "calm", "avoid.json"), JSON.stringify({ runner: { slurm: { avoid_partitions: ["gpu_old"] } } }));
    const av = fails(rc([put(join(tmp, "calm", "avoid.md"), "# Rules\n\n## Jobs\n- Never send a job to the gpu_old partition.\n"), "--config", avoidCfg]).out);
    assert(av.some(x => x.line === 4 && x.text.includes("the value of runner.slurm.avoid_partitions")),
           `a partition never to use is not named by its key:\n${av.map(x => x.text).join("\n")}`);
    return "9 keys named from the environment and from --config; a module found by pattern named by key; 5 common words pass, 3 with their kind fail; a partition never to use named by runner.slurm.avoid_partitions";
  });

  check("rules-standard-4", "rules of 6 words or more at a word-level ratio of 0.75 or more are a repeat, shorter rules only when equal; the examples of the threshold", () => {
    const NEAR = [
      ["Log a failing skill script, a wrong or unclear SKILL.md, or a workaround at once with skill-feedback.",
       "Log a failing skill script, a wrong SKILL.md or a workaround with skill-feedback at once."],
      ["Run here: files, conversions, input decks, inspecting data, short python (numpy/rdkit too), a seconds-long LAMMPS test.",
       "Light work runs here: files, conversions, input decks, inspecting data, short python including numpy/rdkit, a seconds-long LAMMPS test."],
      ["A tool is missing or a module fails to load -> report the exact error and ASK. Do not work around it.",
       "If a module fails to load, report the exact error and ASK; do not work around it."],
      ["Create or change a skill only through skill-standard.", "Change or create a skill only through skill-standard."],
      ["A continued run gets its own subfolder (run1/run2/...).", "Each continued run gets its own subfolder (run1, run2, ...)."],
      ["Always submit long jobs to the batch queue.", "Never submit long jobs to the batch queue."],
      ["Use short names.", "use short names!"],
    ];
    const FAR = [
      ["Create or change a skill only through skill-standard.", "Add or change a rule only through rules-standard."],
      ["Never edit the user's input data to suit a tool. If a tool cannot read a valid input, fix the tool.",
       "Never edit the user's job scripts to suit a skill."],
      ["Submit to SLURM, without asking: anything long, multi-core or memory-heavy.",
       "Submit to SLURM only after the user's yes: anything that runs longer than a day."],
      ["Log a failing skill script, a wrong or unclear SKILL.md, or a workaround at once with skill-feedback.",
       "Log a wrong rule or an unclear rule at once with rules-standard."],
      ["Use short names.", "Use long names."],
    ];
    const ratios = [];
    const pair = (k, [a, b]) => {
      const f = put(join(tmp, "pairs", `${k}.md`), `# Rules\n\n## Files\n- ${a}\n- ${b}\n`);
      return fails(rc([f, "--shipped", put(join(tmp, "pairs", "none.md"), "# None\n")]).out);
    };
    NEAR.forEach((p, k) => {
      const f = pair(`near${k}`, p);
      assert(f.length === 1 && f[0].rule === 6 && f[0].line === 5 && /line 4/.test(f[0].text), `not a repeat: ${p[1]}\n${f.map(x => x.text)}`);
      ratios.push((f[0].text.match(/ratio (\d\.\d\d)/) || [0, "1.00"])[1]);
    });
    FAR.forEach((p, k) => {
      const f = pair(`far${k}`, p);
      assert(f.length === 0, `distinct rules taken for a repeat: ${p.join(" || ")}\n${f.map(x => x.text)}`);
    });
    assert(/^NEAR = 0\.75\b/m.test(SOURCE) && /^NEAR_WORDS = 6\b/m.test(SOURCE), "NEAR or NEAR_WORDS of rules_check.py changed: change the examples too");
    return `${NEAR.length} repeats caught (ratios ${ratios.join(", ")}), ${FAR.length} look-alikes pass`;
  });

  check("rules-standard-5", "a user's or a project's file is checked against --shipped, by default the package's AGENTS.md; the package's file (AGENTS.md with lib/rules_check.py next to it) needs all five of its own sections", () => {
    const own = put(join(tmp, "shipped.md"), "# Shipped\n\n## Jobs\n- Name every job after the folder it runs in.\n");
    const r = rc([join(FX, "pass.md"), "--shipped", own]);
    const f = fails(r.out);
    assert(r.code === 1 && r.out.includes(`SHIPPED ${own} (1 rules)`) && f.length === 1 && f[0].rule === 7 && f[0].line === 7,
           `--shipped:\n${r.out}${r.err}`);
    const d = rc([join(FX, "r7_shipped.md")]);
    assert(d.out.includes(`SHIPPED ${join(PKG, "AGENTS.md")} (`), `the default shipped file:\n${d.out}`);
    const body = "# Rules\n\n## Machine\n- Keep the editor as the only program open on the login node.\n\n## Jobs\n- Name every job after its folder.\n";
    const pkg = join(tmp, "pkg");
    put(join(pkg, "lib", "rules_check.py"), "");
    const p = rc([put(join(pkg, "AGENTS.md"), body)]);
    const pf = fails(p.out);
    assert(p.code === 1 && p.out.includes("(the package's file)") && pf.every(x => x.rule === 2) &&
           ["How you work", "Fields and packs", "Going down", "The machine", "Files"].every(s => pf.some(x => x.text.includes(`lacks '## ${s}'`))) &&
           ["Machine", "Jobs"].every(s => pf.some(x => x.text.includes(`'## ${s}' is no section of the standard`))), `a package's file of 2 sections:\n${p.out}`);
    const u = rc([put(join(tmp, "user", "AGENTS.md"), body)]);
    assert(u.code === 0 && u.out.includes("(a user's or a project's file)"), `the same file as a user's:\n${u.out}`);
    const text = put(join(pkg, "AGENTS.md"), "# molagent\n\nYou assist.\n\n## How you work\n\n- Check before you state.\n\n## Fields and packs\n\nWork is grouped in fields.\n\n## Going down\n\n1. Name the pack.\n\n## The machine\n\n- Run one command at a time.\n\n## Files\n\n- Keep one version.\n");
    const t2 = rc([text]);
    assert(t2.code === 0, `the package's sections, with its paragraph and the text of Fields and packs and Going down:\n${t2.out}`);
    return "--shipped used, the default named; a package's file of the user's sections: its 5 lacking, the 2 others named; the same text as a user's file passes; the package's sections with molagent's text pass";
  });

  check("rules-standard-6", "--loaded lists the files pi 1.4.0 loads (agent folder, then / down to the folder): the first readable of AGENTS.override.md, AGENTS.md, AGENTS.MD, CLAUDE.md, CLAUDE.MD; none names the file to create", () => {
    const names = (SOURCE.match(/^CONTEXT_NAMES = \[(.*)\]/m) || [, ""])[1].replace(/"/g, "").split(", ");
    assert(same(names, ["AGENTS.override.md", "AGENTS.md", "AGENTS.MD", "CLAUDE.md", "CLAUDE.MD"]), `CONTEXT_NAMES: ${names}`);
    const R = "# Rules\n\n## Files\n- Keep each project's notes in its notes.md.\n";
    const loaded = (agent, start) => {
      const r = rc(["--loaded", start], { PI_CODING_AGENT_DIR: agent });
      return { r, lines: r.out.split("\n").filter(l => l.startsWith("LOADED") && l.includes(tmp)).map(l => l.split(tmp).join("<tmp>")) };
    };
    // the agent folder: override first; a CLAUDE.md alone; a folder named AGENTS.md and an unreadable file skipped; a link followed
    const a1 = join(tmp, "a1"); put(join(a1, "AGENTS.override.md"), R); put(join(a1, "AGENTS.md"), R);
    const a2 = join(tmp, "a2"); put(join(a2, "CLAUDE.md"), R);
    const a3 = join(tmp, "a3"); mkdirSync(join(a3, "AGENTS.md"), { recursive: true }); put(join(a3, "CLAUDE.md"), R);
    const root = process.getuid?.() === 0;   // root reads a file of mode 000
    if (!root) { put(join(a3, "AGENTS.MD"), R); chmodSync(join(a3, "AGENTS.MD"), 0o000); }
    const a4 = join(tmp, "a4"); put(join(tmp, "shared.md"), R); mkdirSync(a4); symlinkSync(join(tmp, "shared.md"), join(a4, "AGENTS.md"));
    const a5 = join(tmp, "a5"); mkdirSync(a5);
    const work = join(tmp, "w"); mkdirSync(work);
    const want = {
      a1: "LOADED <tmp>/a1/AGENTS.override.md (agent folder)", a2: "LOADED <tmp>/a2/CLAUDE.md (agent folder)",
      a3: "LOADED <tmp>/a3/CLAUDE.md (agent folder)", a4: "LOADED <tmp>/a4/AGENTS.md (agent folder)",
      a5: "LOADED none in the agent folder <tmp>/a5: a rule for all the user's work goes to <tmp>/a5/AGENTS.md",
    };
    for (const [tag, agent] of [["a1", a1], ["a2", a2], ["a3", a3], ["a4", a4], ["a5", a5]]) {
      const { r, lines } = loaded(agent, work);
      assert(lines[0] === want[tag] && lines[1] === "LOADED none in <tmp>/w: a rule for this project goes to <tmp>/w/AGENTS.md",
             `${tag}: ${lines.join(" | ")}\n${r.out}${r.err}`);
    }
    if (!root) chmodSync(join(a3, "AGENTS.MD"), 0o644);
    // the project chain, root first; a session in the agent folder lists its file once
    const p = join(tmp, "p"), deep = join(p, "sub", "deep");
    put(join(p, "AGENTS.md"), R); put(join(p, "sub", "CLAUDE.md"), R); mkdirSync(deep, { recursive: true });
    const c = loaded(a2, deep);
    assert(same(c.lines, ["LOADED <tmp>/a2/CLAUDE.md (agent folder)", "LOADED <tmp>/p/AGENTS.md (project)", "LOADED <tmp>/p/sub/CLAUDE.md (project)",
                          "LOADED none in <tmp>/p/sub/deep: a rule for this project goes to <tmp>/p/sub/deep/AGENTS.md"]) &&
           ["a2/CLAUDE.md", "p/AGENTS.md", "p/sub/CLAUDE.md"].every(f => c.r.out.includes(`VERDICT=PASS ${join(tmp, f)}`)),
           `the chain: ${c.lines.join(" | ")}\n${c.r.out}`);
    const once = loaded(a2, a2);
    assert(once.lines.length === 1 && once.lines[0] === "LOADED <tmp>/a2/CLAUDE.md (agent folder)", `in the agent folder: ${once.lines.join(" | ")}`);
    // a session started through a link walks the real path; the agent folder as pi's getAgentDir resolves it
    symlinkSync(join(p, "sub"), join(tmp, "link"));
    const viaLink = loaded(a2, join(tmp, "link")).lines.filter(l => l.endsWith("(project)"));
    assert(same(viaLink, ["LOADED <tmp>/p/AGENTS.md (project)", "LOADED <tmp>/p/sub/CLAUDE.md (project)"]), `through a link: ${viaLink.join(" | ")}`);
    for (const [form, env] of [["~/a2", { PI_CODING_AGENT_DIR: "~/a2", HOME: tmp }], ["file://", { PI_CODING_AGENT_DIR: `file://${a2}` }],
                               ["a relative a2", { PI_CODING_AGENT_DIR: "a2" }], ["unset", { PI_CODING_AGENT_DIR: "", HOME: a1 }]]) {
      const r = rc(["--loaded", form === "a relative a2" ? tmp : work], env);
      const first = r.out.split("\n").find(l => l.startsWith("LOADED")) ?? "";
      const want = form === "unset" ? `LOADED none in the agent folder ${join(a1, ".pi", "agent")}:` : `LOADED ${join(a2, "CLAUDE.md")} (agent folder)`;
      assert(first.startsWith(want), `PI_CODING_AGENT_DIR ${form}: ${first}\n${r.err}`);
    }
    // a git worktree nested in its main repository, as git writes it (<main>/.git/worktrees/wt with HEAD and commondir,
    // <main>/wt/.git naming it): the worktree's own file stands in for the main repository's file of the same name
    const nest = (tag, mainFile, ownFile) => {
      const m = join(tmp, tag), gd = join(m, ".git", "worktrees", "wt");
      put(join(m, ".git", "HEAD"), "ref: refs/heads/main\n"); put(join(gd, "HEAD"), "ref: refs/heads/wt\n"); put(join(gd, "commondir"), "../..\n");
      put(join(m, "wt", ".git"), `gitdir: ${gd}\n`); mkdirSync(join(m, "wt", "src"), { recursive: true });
      if (mainFile) put(join(m, mainFile), R);
      if (ownFile === "link") symlinkSync(join(m, mainFile), join(m, "wt", mainFile));
      else if (ownFile) put(join(m, "wt", ownFile), R);
      return join(m, "wt", "src");
    };
    const proj = start => loaded(a2, start).lines.filter(l => l.endsWith("(project)"));
    const trees = [
      ["the same name", nest("g1", "AGENTS.md", "AGENTS.md"), ["LOADED <tmp>/g1/wt/AGENTS.md (project)"]],
      ["another name", nest("g2", "CLAUDE.md", "AGENTS.md"), ["LOADED <tmp>/g2/CLAUDE.md (project)", "LOADED <tmp>/g2/wt/AGENTS.md (project)"]],
      ["no own file", nest("g3", "AGENTS.md", null), ["LOADED <tmp>/g3/AGENTS.md (project)"]],
      ["a link to the main file", nest("g4", "AGENTS.md", "link"), ["LOADED <tmp>/g4/wt/AGENTS.md (project)"]],
      ["the main repository itself", join(tmp, "g1"), ["LOADED <tmp>/g1/AGENTS.md (project)"]],
    ];
    for (const [tag, start, want] of trees) assert(same(proj(start), want), `worktree, ${tag}: ${proj(start).join(" | ")}`);
    return "override first, CLAUDE.md alone, a folder and an unreadable file skipped, a link followed, none named; the chain root first; " +
      "the agent file once; the real path of a linked folder; 4 forms of PI_CODING_AGENT_DIR; 5 worktree layouts";
  });

  check("rules-standard-7", "exit 0 when every file passes, 1 when one fails, 2 with ERROR: for a file or config it cannot read; usage errors exit 2", () => {
    const two = rc([join(FX, "pass.md"), join(FX, "r1_title.md")]);
    assert(two.code === 1 && two.out.trim().endsWith("SUMMARY pass=1 fail=1"), `two files:\n${two.out}`);
    const missing = rc([join(tmp, "no_such.md")]);
    assert(missing.code === 2 && /^ERROR: cannot read the file /m.test(missing.err), `a missing file: exit ${missing.code} ${missing.err}`);
    const badCfg = rc([join(FX, "pass.md"), "--config", put(join(tmp, "broken.json"), "{ not json")]);
    assert(badCfg.code === 2 && /^ERROR: cannot read the config /m.test(badCfg.err), `a broken config: exit ${badCfg.code} ${badCfg.err}`);
    const noCfg = rc([join(FX, "pass.md")], { MOLAGENT_EFFECTIVE_CONFIG: join(tmp, "absent.json") });
    assert(noCfg.code === 2 && /^ERROR: cannot read the config /m.test(noCfg.err), `an absent config: exit ${noCfg.code} ${noCfg.err}`);
    const empty = rc([put(join(tmp, "empty.md"), "\n")]);
    assert(empty.code === 1 && fails(empty.out).length === 1 && fails(empty.out)[0].rule === 1, `an empty file:\n${empty.out}`);
    for (const args of [[], ["--loaded", join(FX, "pass.md")], ["--short"]]) {
      const u = rc(args);
      assert(u.code === 2 && /usage: /.test(u.err), `${args.join(" ") || "no argument"}: exit ${u.code} ${u.err}`);
    }
    return "0 and 1 by the verdicts; ERROR: and 2 for a missing file, a broken or absent config; 2 and usage for no file, --loaded on a file, an unknown option";
  });

  check("rules-standard-8", "references/standard.md names each check as the checker prints it; SKILL.md names the five sections and the five file names in the checker's order", () => {
    const std = readFileSync(join(skillDir("rules-standard"), "references", "standard.md"), "utf8");
    const md = readFileSync(join(skillDir("rules-standard"), "SKILL.md"), "utf8");
    const rules = Object.fromEntries([...SOURCE.matchAll(/^    (\d): "([^"]+)",$/gm)].map(m => [m[1], m[2]]));
    const numbered = std.split("\n").filter(l => /^\d\. /.test(l));
    assert(numbered.length === Object.keys(rules).length && Object.keys(rules).length === 7, `${numbered.length} rules in standard.md, ${Object.keys(rules).length} in RULE`);
    numbered.forEach((l, k) => assert(l.includes(`check \`rule ${k + 1} ${rules[k + 1]}\``), `standard.md rule ${k + 1} does not name 'rule ${k + 1} ${rules[k + 1]}'`));
    assert(std.includes("0.75") && std.includes("6 words"), "standard.md does not give the threshold 0.75 and the 6 words");
    const sections = (SOURCE.match(/^SECTIONS = \[(.*)\]/m) || [, ""])[1].replace(/"/g, "").split(", ");
    assert(std.includes(sections.map(s => `\`## ${s}\``).join(", ")), "standard.md does not list the sections in order");
    const order = sections.map(s => md.indexOf(`${s} (`));
    assert(order.every((x, k) => x > 0 && (k === 0 || x > order[k - 1])), `SKILL.md step 5 does not name the sections in order: ${order}`);
    const names = ["AGENTS.override.md", "AGENTS.md", "AGENTS.MD", "CLAUDE.md", "CLAUDE.MD"].map(n => `\`${n}\``).join(", ");
    assert(md.includes(names), "SKILL.md step 4 does not list the five file names in the checker's order");
    return "7 rules each naming its check; 0.75 and 6 words; the sections and the file names in order";
  });

  check("rules-standard-9", "the history and P8 rows of leftovers.md, lines of the package's files, checked as the package's file: each caught as the fixture says, or listed with why not", () => {
    const fx = JSON.parse(readFileSync(join(FX, "leftovers.json"), "utf8"));
    const cfg = put(join(tmp, "leftovers_config.json"), JSON.stringify(fx.config));
    const out = [];
    for (const set of ["history", "p8"]) {
      const rows = fx.rows.filter(r => r.set === set), rule = set === "history" ? 4 : 5;
      put(join(tmp, `rows-${set}`, "lib", "rules_check.py"), "");
      const file = put(join(tmp, `rows-${set}`, "AGENTS.md"), ["# Rows", ...rows.map(r => r.text)].join("\n") + "\n");
      for (const withCfg of [false, true]) {
        const f = fails(rc([file, ...(withCfg ? ["--config", cfg] : [])]).out).filter(x => x.rule === rule);
        let caught = 0;
        rows.forEach((r, k) => {
          const hit = f.some(x => x.line === k + 2), want = withCfg ? (r.caught_with_config ?? r.caught) : r.caught;
          assert(hit === want, `row ${r.row} (${set}${withCfg ? ", config" : ""}): ${hit ? "caught" : "not caught"}, the fixture says ${want}`);
          assert(want || r.why, `row ${r.row} is not caught and has no why`);
          caught += hit;
        });
        out.push(`${set}${withCfg ? " with the config" : ""} ${caught} of ${rows.length}`);
      }
    }
    return out.join(", ");
  });

  check("rules-standard-10", "the user's and a project's file keep their own folders and job sizes: a path or a number fails there only as a value of the config, in a job script line or in a scheduler option; the same lines fail in the package's file", () => {
    const own = join(FX, "r5_own.md");
    for (const args of [[], ["--config", CONFIG]]) {
      const r = rc([own, ...args]);
      assert(r.code === 0 && r.out.includes("(a user's or a project's file)"), `r5_own.md as a user's file ${args.join(" ")}: exit ${r.code}\n${r.out}${r.err}`);
    }
    put(join(tmp, "pkg-own", "lib", "rules_check.py"), "");
    const asPkg = put(join(tmp, "pkg-own", "AGENTS.md"), readFileSync(own, "utf8"));
    for (const args of [[], ["--config", CONFIG]]) {
      const r = rc([asPkg, ...args]);
      const f = fails(r.out);
      const f5 = f.filter(x => x.rule === 5);
      // the user's sections are no sections of the package's file (rule 2, rules-standard-5)
      assert(r.code === 1 && r.out.includes("(the package's file)") && same(f5.map(x => [x.line, x.rule]), [[7, 5], [8, 5], [14, 5], [15, 5]]) && f.every(x => [2, 5].includes(x.rule)) &&
             f5.slice(0, 2).every(x => x.text.includes("a number of cores, memory or hours")) && f5.slice(2).every(x => x.text.includes(": a path '")),
             `the same lines as the package's file ${args.join(" ")}:\n${r.out}${r.err}`);
    }
    const cfg = fails(rc([join(FX, "r5_config.md"), "--config", CONFIG]).out);
    assert(cfg.some(x => x.line === 16 && x.text.includes("'/scratch/alphalab/tmp', the value of cluster.scratch_dir")) &&
           cfg.some(x => x.line === 9 && x.text.includes("'96 h', the value of runner.slurm.max_walltime_h")),
           `a path and a number of the config in a user's file:\n${cfg.map(x => x.text).join("\n")}`);
    const pat = fails(rc([join(FX, "r5_patterns.md")]).out);
    assert(pat.some(x => x.line === 8 && x.text.includes("a scheduler option '--mem=4G'")) && pat.some(x => x.line === 9 && x.text.includes("a job script line")),
           `a number in a scheduler option and a path in a job script line, in a user's file:\n${pat.map(x => x.text).join("\n")}`);
    return "r5_own.md passes as a user's file with and without the config and fails on lines 7, 8, 14, 15 as the package's file; " +
      "a path and hours of the config fail in a user's file; --mem=4G and a #SBATCH path fail there without a config";
  });

  check("rules-standard-11", "the commands of SKILL.md run as written under `rules`: step 3 logs a rule (STATE=LOGGED, a file under rules/), step 11 reads its summary.md, step 13 logs the fix with the log it fixes; the Results rows name them", () => {
    const md = readFileSync(join(skillDir("rules-standard"), "SKILL.md"), "utf8");
    const cmd = re => (md.split("\n").map(l => l.trim()).filter(l => re.test(l)));
    const FB = "python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py";
    const log = cmd(/skill_feedback\.py problem /), list = cmd(/^cat .*skill-logs\/rules\/summary\.md$/), fix = cmd(/skill_feedback\.py fix /);
    assert(log.length === 1 && log[0] === `${FB} problem rules --title '<rule_title>' --what 'the user asked for this rule' --where '<rules_file>' --done 'logged, not written' --change '<rule_text>'`, `step 3: ${log.join(" | ")}`);
    assert(list.length === 1 && list[0] === "cat <agent_folder>/molagent/skill-logs/rules/summary.md", `step 11: ${list.join(" | ")}`);
    assert(fix.length === 1 && fix[0] === `${FB} fix rules --title '<rule_title>' --what '<old_line>' --where '<rules_file>' --done '<new_line>' --fixes <fixed_logs>`, `step 13: ${fix.join(" | ")}`);
    const agent = join(tmp, "agent-fix");
    mkdirSync(agent);
    const sh = line => run("bash", ["-c", line], { PI_CODING_AGENT_DIR: agent, MOLAGENT_EFFECTIVE_CONFIG: "" });
    const rf = join(agent, "AGENTS.md");
    const r1 = sh(log[0].replace("<rule_title>", "Jobs named after their folder").replace("<rules_file>", rf).replace("<rule_text>", "- Name every job after the folder it runs in."));
    const file = (/^FILE=(.*)$/m.exec(r1.out) ?? [])[1];
    assert(r1.code === 0 && /^STATE=LOGGED$/m.test(r1.out) && file?.startsWith(join(agent, "molagent", "skill-logs", "rules") + "/"), `step 3: ${r1.code} ${r1.out}${r1.err}`);
    const rel = file.split("/").slice(-2).join("/");
    const r2 = sh(list[0].replace("<agent_folder>", agent));
    assert(r2.code === 0 && r2.out.trim().endsWith(`| problem | Jobs named after their folder | ${rel}`), `step 11: ${r2.out}${r2.err}`);
    const r3 = sh(fix[0].replace("<rule_title>", "Jobs named after their folder").replace("<old_line>", "- Name every job after its folder.").replace("<rules_file>", rf)
      .replace("<new_line>", "- Name every job after the folder it runs in.").replace("<fixed_logs>", rel));
    assert(r3.code === 0 && readFileSync((/^FILE=(.*)$/m.exec(r3.out) ?? [])[1], "utf8").includes(`## Fixes\n\n- ${rel}\n`), `step 13: ${r3.code} ${r3.out}${r3.err}`);
    for (const row of ["| `STATE=LOGGED FILE=…` (step 3) |", "| the lines of `summary.md` (step 11) |", "| `STATE=LOGGED FILE=…` (step 13) |"]) {
      assert(md.includes(row), `Results lacks ${row}`);
    }
    return `logged ${rel}, listed by step 11, fixed by step 13; 3 Results rows`;
  });

  check("rules-standard-12", "step 12 leaves a problem a fix names alone, and for one that came back after a fix shows that fix and proposes another change", () => {
    const md = readFileSync(join(skillDir("rules-standard"), "SKILL.md"), "utf8");
    const step12 = (md.match(/^12\. .*$/m) ?? [""])[0];
    assert(step12.includes("one a `fix` line of `summary.md` names is done: leave it"), `step 12 does not leave the fixed problems alone: ${step12}`);
    assert(step12.includes("A problem that came back after a fix: show that fix, and propose another change."), `step 12: ${step12}`);
    return "both in step 12";
  });
  check("rules-standard-13", "a pack's README.md: every README of the package passes as a package's README; the user's own README of a package's pack fails for a title, history, a site value, a repeat in itself, of the package's AGENTS.md and of the package's README of that pack, each on its line; a README of an own pack passes with prose and sections of its own", () => {
    const readmes = readFileSync(join(PKG, "catalog.json"), "utf8") && run("find", [join(PKG, "packs"), "-mindepth", "3", "-maxdepth", "3", "-name", "README.md"]).out.trim().split("\n").sort();
    const all = rc([...readmes, "--config", CONFIG]);
    assert(all.code === 0 && (all.out.match(/\(a pack's README of the package\)/g) ?? []).length === readmes.length, `the package's READMEs:\n${all.out}${all.err}`);
    const lam = readFileSync(join(PKG, "packs", "molecular-dynamics", "lammps", "README.md"), "utf8").split("\n").find(l => l.startsWith("For an input deck written or changed by hand"));
    const ag = readFileSync(join(PKG, "AGENTS.md"), "utf8").split("\n").find(l => l.startsWith("- One current version of each file"));
    const own = put(join(tmp, "own", "molagent", "packs", "molecular-dynamics", "lammps", "README.md"), [
      "My LAMMPS rules", "", "- Use a timestep of 0.5 fs above 600 K.", "- Since the 2026-03-02 crash, check the log twice.",
      "- Submit with --account=acct-x.", "- Use a timestep of 0.5 fs above 600 K.", ag, lam, ""].join("\n"));
    const r = rc([own, "--config", CONFIG]);
    const f = fails(r.out).map(x => `${x.line}:${x.rule}`).join(" ");
    assert(r.code === 1 && r.out.includes("(the user's own README of the package's pack)") && f === "1:1 4:4 5:5 6:6 7:7 8:7" &&
           r.out.includes("the package's README.md of this pack, line"), `the own README: ${f}\n${r.out}`);
    const mine = put(join(tmp, "own", "molagent", "packs", "my-field", "cp2k", "README.md"),
      "# CP2K\n\nDFT and AIMD runs with CP2K.\n\n## Is CP2K set up\n\nRead the doctor's line for cp2k.\n\n<the skills of this pack, with what each does, added by molagent when this file is read>\n");
    const m = rc([mine]);
    assert(m.code === 0 && m.out.includes("(the README of a user's own pack)"), `an own pack's README:\n${m.out}`);
    return `${readmes.length} READMEs of the package pass; the own README fails on ${f}; an own pack's README passes`;
  });
} finally {
  try { chmodSync(join(tmp, "a3", "AGENTS.MD"), 0o644); } catch { /* not made */ }
  rmSync(tmp, { recursive: true, force: true });
}
report();
