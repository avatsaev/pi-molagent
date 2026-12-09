// The log of misses about rules (skill_feedback.py add rules, the type ignored, the field text; tool_pack.mjs name
// rules): A270 to A273. Run from test/acceptance.mjs with its check and assert. The package under test, a view of its
// skills and agent folders of their own under a temporary folder; nothing outside them is written.
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";

export async function run({ check, assert, PKG }) {
  const SV = await import(pathToFileURL(join(PKG, "lib", "skills_view.mjs")).href);
  const T = mkdtempSync(join(tmpdir(), "molagent-rules-"));
  const saved = {};
  for (const k of ["MOLAGENT_FEEDBACK_DIR", "MOLAGENT_CONFIG", "MOLAGENT_SKILLS", "PI_CODING_AGENT_DIR"]) { saved[k] = process.env[k]; delete process.env[k]; }
  const sh = (cmd, args, opts = {}) => { const r = spawnSync(cmd, args, { encoding: "utf8", timeout: 120000, ...opts }); return { code: r.status, out: r.stdout ?? "", err: r.stderr ?? "" }; };
  const ag = name => { const d = join(T, name, "agent"); mkdirSync(d, { recursive: true }); return d; };
  const VIEW = join(T, "view");
  SV.buildView(VIEW, PKG);
  const envOf = agent => ({ ...process.env, PI_CODING_AGENT_DIR: agent, MOLAGENT_SKILLS: VIEW, MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: "" });
  // a command as the AI types it: one line of bash, $MOLAGENT_SKILLS filled in by the shell
  const bash = (agent, line) => sh("bash", ["-c", line], { cwd: agent, env: envOf(agent) });
  const FB = "python3 $MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py";
  const log = agent => join(agent, "molagent", "feedback");
  const idOf = out => (out.match(/ID=(\S+)/) || [])[1];
  const fields = p => Object.fromEntries(readFileSync(p, "utf8").split("\n").filter(Boolean)
    .map(l => { const i = l.indexOf(": "); return i < 0 ? [l.replace(/:$/, ""), ""] : [l.slice(0, i), l.slice(i + 2)]; }));
  const TEXT = "AGENTS.md: - Skills are building blocks: a step a skill already does is done by calling that skill's script (the Reuse table of skill-standard).";

  try {
    // ─── A270: the command of the rule, word for word, through the view ─────────
    check("A270", "the log command of the rules (add rules --type --problem --fix --text) run as typed through $MOLAGENT_SKILLS: one record of rules/open/ in the agent folder's log, its text word for word; check against the package is clean", () => {
      const a = ag("a270");
      const line = `${FB} add rules --type ignored --problem "The AI proposed to join a monitoring skill to a pack; the user said it should be separate." ` +
        `--fix "AGENTS.md: put the line on building blocks after a line on one skill, one job." --text "${TEXT}"`;
      const r = bash(a, line);
      const id = idOf(r.out), p = join(log(a), "rules", "open", `${id}.md`);
      assert(r.code === 0 && r.out.startsWith("STATE=LOGGED") && existsSync(p), `add: ${r.code} ${r.out}${r.err}`);
      const x = fields(p);
      assert(x.skill === "rules" && x.type === "ignored" && x.text === TEXT && x.status === "open", JSON.stringify(x));
      const c = bash(a, `${FB} check`);
      assert(c.code === 0 && c.out.trim() === "STATE=CLEAN", `check: ${c.code} ${c.out}${c.err}`);
      return `${id} in rules/open/; check clean`;
    });

    // ─── A271: the misses of the rules beside the problems of a skill ──────────
    check("A271", "a log with rules and a skill: summary lists both, rules with its text; worked and run refuse rules; a local version of a skill named rules-local changes nothing", () => {
      const a = ag("a271");
      const r1 = bash(a, `${FB} add rules --type missing --problem "No line says a job of its own is its own skill." --fix "AGENTS.md: add the line on one skill, one job."`);
      const r2 = bash(a, `${FB} add rules --type unclear --problem "The AI read reuse as join." --fix "Reword the line." --text "${TEXT}"`);
      const r3 = bash(a, `${FB} add skill-feedback --type wrong --problem "The SKILL.md names no rules." --fix "Name rules." --text "SKILL.md: the problems of skills."`);
      mkdirSync(join(a, "skills", "rules-local"), { recursive: true });
      writeFileSync(join(a, "skills", "rules-local", "SKILL.md"), "---\nname: rules-local\ndescription: A test. Use when testing.\n---\n");
      const r4 = bash(a, `${FB} add rules --type wrong --problem "The AI asked twice." --fix "One question." --text "AGENTS.md: - WHEN A VALUE IS MISSING"`);
      assert([r1, r2, r3, r4].every(r => r.code === 0 && r.out.startsWith("STATE=LOGGED")), [r1, r2, r3, r4].map(r => r.out + r.err).join(" / "));
      assert(!existsSync(join(log(a), "rules-local")) && readdirSync(join(log(a), "rules", "open")).length === 3, readdirSync(log(a)).join());
      const s = bash(a, `${FB} summary`);
      assert(s.code === 0 && s.out.includes("SKILL rules: open=3 done=0") && s.out.includes("SKILL skill-feedback: open=1 done=0") &&
        s.out.includes(`    text: ${TEXT}`) && s.out.includes("STATE=SUMMARY SKILLS=2 OPEN=4 DONE=0"), `summary: ${s.out}${s.err}`);
      const w = bash(a, `${FB} worked rules`), n = bash(a, `${FB} run rules --script x.py --exit 0`);
      assert(w.code === 2 && n.code === 2 && /no skill named 'rules'/.test(w.err + n.err), `worked: ${w.code} ${w.err} run: ${n.code} ${n.err}`);
      return "rules 3 open (rules-local not used), skill-feedback 1; worked and run refuse rules";
    });

    // ─── A272: one user's export, another's import ──────────────────────────────
    check("A272", "export of one agent folder's log, import into another's empty log: the entries of rules with their type and text; check clean in both", () => {
      const a = ag("a272a"), b = ag("a272b"), e = join(T, "a272.txt");
      const r = bash(a, `${FB} add rules --type wrong --problem "The AI proposed a pack." --fix "Rewrite the line." --text "${TEXT}"`);
      const x = bash(a, `${FB} export --out ${e}`), i = bash(b, `${FB} import ${e}`);
      // the id as the export writes it: the user name as the first 6 hex of its sha256
      const id = idOf(r.out).replace(/^(\d{8})-([a-z0-9]+)-/, (m, d, u) => `${d}-${createHash("sha256").update(u).digest("hex").slice(0, 6)}-`);
      const p = join(log(b), "rules", "open", `${id}.md`);
      assert(x.code === 0 && i.code === 0 && i.out.includes("STATE=IMPORTED NEW=1") && existsSync(p), `export: ${x.out}${x.err} import: ${i.out}${i.err}`);
      assert(fields(p).text === TEXT && fields(p).type === "wrong", JSON.stringify(fields(p)));
      const ca = bash(a, `${FB} check`), cb = bash(b, `${FB} check`);
      assert(ca.out.trim() === "STATE=CLEAN" && cb.out.trim() === "STATE=CLEAN", `check: ${ca.out}${ca.err} / ${cb.out}${cb.err}`);
      return `${id}: text equal after the import`;
    });

    // ─── A273: no skill takes the name rules ─────────────────────────────────────
    check("A273", "tool_pack.mjs name rules: STATE=TAKEN NAME=rules, exit 5; the package ships no skill named rules", () => {
      const a = ag("a273");
      const r = bash(a, "node $MOLAGENT_SKILLS/tool-pack/scripts/tool_pack.mjs name rules");
      assert(r.code === 5 && r.out.split("\n")[0] === "STATE=TAKEN NAME=rules", `${r.code} ${r.out}${r.err}`);
      assert(!SV.scanSkills(PKG).skills.some(s => s.name === "rules"), "a skill named rules");
      return r.out.split("\n")[0];
    });
  } finally {
    rmSync(T, { recursive: true, force: true });
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  }
}
