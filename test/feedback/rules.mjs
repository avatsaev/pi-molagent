// The log of problems with the rules (skill_feedback.py under the name rules; pack_standard.mjs name rules): A270 to A274
// (A272 retired with the export). Run from test/acceptance.mjs with its check and assert. The package under test, a
// view of its skills and agent folders of their own under a temporary folder; nothing outside them is written.
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { spawnSync } from "node:child_process";

export async function run({ check, assert, PKG }) {
  const SV = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const T = mkdtempSync(join(tmpdir(), "molagent-rules-"));
  const saved = {};
  for (const k of ["MOLAGENT_CONFIG", "MOLAGENT_SKILLS", "PI_CODING_AGENT_DIR"]) { saved[k] = process.env[k]; delete process.env[k]; }
  const sh = (cmd, args, opts = {}) => { const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 120000, ...opts }); return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" }; };
  const ag = name => { const d = join(T, name, "agent"); mkdirSync(d, { recursive: true }); return d; };
  const VIEW = join(T, "view");
  SV.buildView(VIEW, PKG);
  const envOf = agent => ({ ...process.env, PI_CODING_AGENT_DIR: agent, MOLAGENT_SKILLS: VIEW, MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: "" });
  // a command as the AI types it: one line of bash, $MOLAGENT_SKILLS filled in by the shell
  const bash = (agent, line) => sh("bash", ["-c", line], { cwd: agent, env: envOf(agent) });
  const FB = "python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py";
  const log = agent => join(agent, "molagent", "skill-logs");
  const fileOf = out => (/^FILE=(.*)$/m.exec(out) || [])[1];
  const summary = (agent, name) => readFileSync(join(log(agent), name, "summary.md"), "utf8").trimEnd().split("\n").map(l => l.split(" | ").slice(1).join(" | "));
  const LINE = "AGENTS.md: - Skills are building blocks: a step a skill already does is done by calling that skill's script (the Reuse table of skill-standard).";

  try {
    // ─── A270: the command of the rule, word for word, through the view ─────────
    check("A270", "a problem with a rule, typed as the AI types it through $MOLAGENT_SKILLS: one file under rules/<date>/ with the rule line word for word, one summary line", () => {
      const a = ag("a270");
      const r = bash(a, `${FB} problem rules --title "Monitoring joined to a pack" --what "The AI proposed to join a monitoring skill to a pack; the user said it should be separate." ` +
        `--where "${LINE}" --done "Kept the monitoring skill separate." --change "Put the line on building blocks after the line on one skill, one job."`);
      const f = fileOf(r.out);
      assert(r.code === 0 && r.out.startsWith("STATE=LOGGED") && f && f.startsWith(join(log(a), "rules") + "/") && existsSync(f), `${r.code} ${r.out}${r.err}`);
      const t = readFileSync(f, "utf8");
      assert(t.includes("- skill: rules\n") && t.includes(`## Where\n\n${LINE}\n`), t);
      assert(summary(a, "rules").join() === `problem | Monitoring joined to a pack | ${f.split("/").slice(-2).join("/")}`, summary(a, "rules").join());
      return f.split("/").slice(-3).join("/");
    });

    // ─── A271: the rules beside a skill ─────────────────────────────────────────
    check("A271", "logs of rules and of a skill go to their own folders; a skill named rules-local in the agent folder changes nothing for rules (version: the package's)", () => {
      const a = ag("a271");
      mkdirSync(join(a, "skills", "rules-local"), { recursive: true });
      writeFileSync(join(a, "skills", "rules-local", "SKILL.md"), "---\nname: rules-local\ndescription: A test. Use when testing.\n---\n");
      const r1 = bash(a, `${FB} problem rules --title "No line on small skills" --what "w" --where "no text covers it" --done "d"`);
      const r2 = bash(a, `${FB} problem skill-feedback --title "Names no rules" --what "w" --where "SKILL.md" --done "d"`);
      assert(r1.code === 0 && r2.code === 0, `${r1.err}${r2.err}`);
      assert(readdirSync(log(a)).sort().join() === "rules,skill-feedback" && /^- version: package /m.test(readFileSync(fileOf(r1.out), "utf8")), readdirSync(log(a)).join());
      return "rules and skill-feedback, each its own folder";
    });

    // ─── A273: no skill takes the name rules ─────────────────────────────────────
    check("A273", "pack_standard.mjs name rules: STATE=TAKEN NAME=rules, exit 5; the package ships no skill named rules", () => {
      const a = ag("a273");
      const r = bash(a, "node $MOLAGENT_SKILLS/pack-standard/scripts/pack_standard.mjs name rules");
      assert(r.code === 5 && r.out.split("\n")[0] === "STATE=TAKEN NAME=rules", `${r.code} ${r.out}${r.err}`);
      assert(!SV.scanSkills(PKG).skills.some(s => s.name === "rules"), "a skill named rules");
      return r.out.split("\n")[0];
    });

    // ─── A274: a problem that comes back after its fix ───────────────────────────
    check("A274", "a problem of rules, its fix, then the same problem again: three files, three summary lines in order; the fix names the first log, and nothing is changed afterwards", () => {
      const a = ag("a274");
      const p1 = bash(a, `${FB} problem rules --title "A table again" --what "The AI answered with a table; the user wanted plain text." --where "AGENTS.md: Answer in tables when numbers are compared." --done "Answered again in plain text."`);
      const rel = fileOf(p1.out).split("/").slice(-2).join("/");
      const before = readFileSync(fileOf(p1.out), "utf8");
      const fx = bash(a, `${FB} fix rules --title "Plain text by default" --what "Answer in tables when numbers are compared." --where "${join(a, "AGENTS.md")}" --done "Answer in plain text; a table only when the user asks." --fixes ${rel}`);
      const p2 = bash(a, `${FB} problem rules --title "A table again" --what "A table again although the rule says plain text." --where "AGENTS.md: Answer in plain text." --done "d"`);
      assert(p1.code === 0 && fx.code === 0 && p2.code === 0, `${p1.err}${fx.err}${p2.err}`);
      assert(readFileSync(fileOf(fx.out), "utf8").includes(`## Fixes\n\n- ${rel}\n`) && fileOf(p2.out).endsWith("a-table-again-2.md") &&
             readFileSync(fileOf(p1.out), "utf8") === before, "the fix or the second log");
      const s = summary(a, "rules").map(l => l.split(" | ")[0]);
      assert(s.join() === "problem,fix,problem", s.join());
      return `${rel}, its fix, then a-table-again-2.md`;
    });
  } finally {
    rmSync(T, { recursive: true, force: true });
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  }
}
