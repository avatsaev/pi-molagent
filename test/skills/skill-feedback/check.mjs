// skill-feedback: the log of how each skill worked (problem, fix, answer).
import { mkdirSync, writeFileSync, readFileSync, existsSync, readdirSync, rmSync, symlinkSync } from "node:fs";
import { join } from "node:path";
import { spawn } from "node:child_process";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const DIR = skillDir("skill-feedback");
const SCRIPT = join(DIR, "scripts", "skill_feedback.py");
const root = tempDir("skill-log");
const pkg = join(root, "pkg");
mkdirSync(pkg, { recursive: true });
writeFileSync(join(pkg, "package.json"), '{"version": "9.9.9"}');
const SESSION = { PI_SESSION_FILE: join(root, "chat-7f3a.jsonl"), PI_SESSION_ID: "7f3a-session" };
const env = (agent) => ({ PI_CODING_AGENT_DIR: agent, MOLAGENT_PKG_ROOT: pkg, MOLAGENT_SKILLS: "", PI_MODEL: "model-x", ...SESSION });
const fb = (agent, ...args) => run("python3", [SCRIPT, ...args], env(agent));
const logOf = (agent, skill) => join(agent, "molagent", "skill-logs", skill);
const day = () => new Date().toLocaleDateString("sv-SE");   // YYYY-MM-DD, local time as the script writes it
const lines = (p) => readFileSync(p, "utf8").trimEnd().split("\n");
const parts = ["--what", "it stopped", "--where", "step 3; check_charges.py; ERROR: total charge 0.025", "--done", "spread the charge"];
const problem = (agent, skill, title, ...extra) => fb(agent, "problem", skill, "--title", title, ...parts, ...extra);
const fileOf = (out) => (/^FILE=(.*)$/m.exec(out) || [])[1];

check("skill-feedback-1", "a problem is one file in <skill>/<date>/, named from its title, with the header and the parts in order; a second log of the same title gets -2; summary.md gets one line each", () => {
  const a = join(root, "a1");
  const r1 = problem(a, "lammps-run", "Charge check stopped the plan", "--change", "step 3 calls spread_charge.py");
  const r2 = problem(a, "lammps-run", "Charge check stopped the plan");
  assert(r1.code === 0 && r2.code === 0 && /^STATE=LOGGED$/m.test(r1.out), `exit ${r1.code} ${r2.code}: ${r1.out}${r1.err}${r2.err}`);
  const f1 = fileOf(r1.out), f2 = fileOf(r2.out), d = join(logOf(a, "lammps-run"), day());
  assert(f1 === join(d, "charge-check-stopped-the-plan.md") && f2 === join(d, "charge-check-stopped-the-plan-2.md"), `files ${f1} ${f2}`);
  const t = lines(f1);
  assert(t[0] === "# Charge check stopped the plan" && t[3] === "- skill: lammps-run" && t[4] === "- kind: problem" &&
         t[5] === "- version: package 9.9.9" && t[6] === "- model: model-x" && /^- date: \d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(t[2]), t.slice(0, 7).join(" / "));
  const heads = t.filter(l => l.startsWith("## "));
  assert(heads.join("|") === "## What happened|## Where|## What was done|## What should change", heads.join("|"));
  assert(!lines(f2).includes("## What should change"), "a log with no --change has no such part");
  const s = lines(join(logOf(a, "lammps-run"), "summary.md"));
  assert(s.length === 2 && / \| problem \| Charge check stopped the plan \| \d{4}-\d{2}-\d{2}\/charge-check-stopped-the-plan-2\.md$/.test(s[1]), s.join(" / "));
  return `${f1.split("/").slice(-2).join("/")}, -2, 2 summary lines`;
});

check("skill-feedback-2", "a log with a part missing or empty, or a skill name that is not one, is refused with exit 2 and writes nothing", () => {
  const a = join(root, "a2");
  const empty = fb(a, "problem", "alpha", "--title", "x", "--what", " ", "--where", "w", "--done", "d");
  const absent = fb(a, "problem", "alpha", "--title", "x", "--where", "w", "--done", "d");
  const noTitle = fb(a, "problem", "alpha", "--title", "", "--what", "w", "--where", "w", "--done", "d");
  const badName = problem(a, "../alpha", "x");
  assert(empty.code === 2 && /ERROR: a log needs --what/.test(empty.err), `empty: ${empty.code} ${empty.err}`);
  assert(absent.code === 2 && /--what/.test(absent.err) && noTitle.code === 2 && /--title/.test(noTitle.err), `absent ${absent.code}, no title ${noTitle.code}`);
  assert(badName.code === 2 && /skill name/.test(badName.err), `bad name: ${badName.code} ${badName.err}`);
  assert(!existsSync(join(a, "molagent")), "something was written");
  return "4 refusals, no file";
});

check("skill-feedback-3", "a fix names the logs it fixes, as summary.md does, by full path or as another skill's (<skill>/<date>/<file>.md), in a Fixes part and in its summary line; a log that does not exist, or one outside the logs, is refused and nothing is written", () => {
  const a = join(root, "a3");
  const f1 = fileOf(problem(a, "alpha", "Wrong box").out);
  const rel1 = `${day()}/wrong-box.md`;
  const bad = fb(a, "fix", "alpha", "--title", "t", ...parts, "--fixes", `${day()}/nope.md`);
  const outside = fb(a, "fix", "alpha", "--title", "t", ...parts, "--fixes", "/etc/hostname");
  problem(a, "rules", "No rule on boxes");
  const relR = `rules/${day()}/no-rule-on-boxes.md`;
  const up = fb(a, "fix", "alpha", "--title", "t", ...parts, "--fixes", `../${relR}`);
  assert(bad.code === 2 && /no log file/.test(bad.err) && outside.code === 2 && up.code === 2, `bad ${bad.code} ${bad.err}; outside ${outside.code}; ../ ${up.code}`);
  assert(lines(join(logOf(a, "alpha"), "summary.md")).length === 1, "a refused fix wrote a line");
  const ok = fb(a, "fix", "alpha", "--title", "Box from the data file", ...parts, "--fixes", rel1, f1, relR);
  assert(ok.code === 0, `${ok.code} ${ok.err}`);
  const t = readFileSync(fileOf(ok.out), "utf8");
  assert(t.includes("- kind: fix") && t.includes(`## Fixes\n\n- ${rel1}\n- ${rel1}\n- ${relR}\n`) && !t.includes("What should change"), t);
  const s = lines(join(logOf(a, "alpha"), "summary.md"));
  assert(s[1].includes(` | fix | Box from the data file - fixes ${rel1}, ${rel1}, ${relR} | ${day()}/box-from-the-data-file.md`), s.join(" / "));
  return `fix of ${rel1} and ${relR}`;
});

check("skill-feedback-4", "answer yes and no each add one summary line with the comment (a | in it kept out, a comment starting with - accepted), and write no log file", () => {
  const a = join(root, "a4");
  const y = fb(a, "answer", "alpha", "yes");
  const n = fb(a, "answer", "alpha", "no", "--comment=-the box | was wrong");
  assert(y.code === 0 && n.code === 0 && /^SUMMARY=/m.test(y.out), `${y.code} ${n.code} ${n.err}`);
  const s = lines(join(logOf(a, "alpha"), "summary.md"));
  assert(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2} \| worked \| - \| -$/.test(s[0]) && / \| did not work \| -the box \/ was wrong \| -$/.test(s[1]), s.join(" / "));
  assert(readdirSync(logOf(a, "alpha")).join() === "summary.md", "a file other than summary.md");
  return s.join(" / ");
});

check("skill-feedback-5", "the version is own for a skill in <agent folder>/skills, else the package's; rules is the package's; <name>-local logs under <name> as own; with a view, own when its link goes into the agent folder", () => {
  const a = join(root, "a5"), view = join(root, "view5"), shipped = join(root, "shipped5", "beta");
  for (const d of [join(a, "skills", "mine"), join(a, "skills", "beta-local"), shipped, view]) {
    mkdirSync(d, { recursive: true }); writeFileSync(join(d, "SKILL.md"), "---\nname: x\n---\n");
  }
  const v = (skill, e = {}) => {
    const r = run("python3", [SCRIPT, "problem", skill, "--title", "v", ...parts], { ...env(a), ...e });
    return `${fileOf(r.out)?.split("/").slice(-3, -2)[0]}:${(/^- version: (.*)$/m.exec(readFileSync(fileOf(r.out), "utf8")) || [])[1]}`;
  };
  const got = [v("mine"), v("alpha"), v("rules"), v("beta-local")];
  symlinkSync(join(a, "skills", "beta-local"), join(view, "beta"));
  const viaMine = v("beta", { MOLAGENT_SKILLS: view });
  rmSync(join(view, "beta")); symlinkSync(shipped, join(view, "beta"));
  const viaShipped = v("beta", { MOLAGENT_SKILLS: view });
  assert(got.join() === "mine:own,alpha:package 9.9.9,rules:package 9.9.9,beta:own" && viaMine === "beta:own" && viaShipped === "beta:package 9.9.9",
         `${got.join()} ${viaMine} ${viaShipped}`);
  return `${got.join(", ")}; through the view ${viaMine}, ${viaShipped}`;
});

check("skill-feedback-6", "a log holds no chat: not the session file, not the session id, and only the five header lines", () => {
  const a = join(root, "a6");
  const f = fileOf(problem(a, "alpha", "No chat").out);
  const all = readFileSync(f, "utf8") + readFileSync(join(logOf(a, "alpha"), "summary.md"), "utf8");
  assert(!all.includes("chat-7f3a") && !all.includes("7f3a-session") && !all.includes(root + "/chat"), all);
  const head = lines(f).filter(l => l.startsWith("- ")).slice(0, 5).map(l => l.split(":")[0]);
  assert(head.join() === "- date,- skill,- kind,- version,- model", head.join());
  return "no session file or id";
});

check("skill-feedback-7", "the commands of SKILL.md steps 1 and 2 run in bash as written, each part in single quotes: backticks, $( ) and a ' written '\\'' reach the log as text, nothing runs", () => {
  const a = join(root, "a7"), ran = join(root, "a7-ran");
  const md = readFileSync(join(DIR, "SKILL.md"), "utf8");
  const cmds = [...md.matchAll(/```bash\n\s*(python3 \$MOLAGENT_SKILLS\/skill-feedback\/scripts\/skill_feedback\.py [^\n]+)\n/g)].map(m => m[1]);
  assert(cmds.length === 2 && cmds.every(c => !c.includes('"')), `${cmds.length} commands: ${cmds.join(" | ")}`);
  const TEXT = `ran \`touch ${ran}\` and $(touch ${ran}); it didn't`;
  const fill = (c, fixed) => c.replace("$MOLAGENT_SKILLS/skill-feedback/scripts/skill_feedback.py", SCRIPT)
    .replace("<skill>", "alpha").replace("<fixed_logs>", fixed).replace(/'<([a-z_]+)>'/g, (_, k) => `'${k}: ${TEXT.replace(/'/g, "'\\''")}'`);
  const r1 = run("bash", ["-c", fill(cmds[0], "")], env(a));
  assert(r1.code === 0, `step 1: ${r1.err}`);
  const r2 = run("bash", ["-c", fill(cmds[1], fileOf(r1.out))], env(a));
  assert(r2.code === 0, `step 2: ${r2.err}`);
  const t = readFileSync(fileOf(r1.out), "utf8");
  assert(!existsSync(ran) && t.includes(`## Where\n\nwhere: ${TEXT}\n`), `ran: ${existsSync(ran)}\n${t}`);
  return "steps 1 and 2 logged; the text kept as written, nothing ran";
});

check("skill-feedback-9", "with $MOLAGENT_SKILLS set, a name that is no skill there nor in <agent folder>/skills is refused (exit 2, nothing written); a skill there, a new skill of the user's and rules are taken", () => {
  const a = join(root, "a9"), view = join(root, "view9");
  mkdirSync(join(view, "alpha"), { recursive: true });
  writeFileSync(join(view, "alpha", "SKILL.md"), "---\nname: alpha\n---\n");
  const withView = (...args) => run("python3", [SCRIPT, ...args], { ...env(a), MOLAGENT_SKILLS: view });
  const typo = withView("problem", "alhpa", "--title", "t", ...parts), ok = withView("problem", "alpha", "--title", "t", ...parts);
  const rules = withView("problem", "rules", "--title", "t", ...parts), ans = withView("answer", "alhpa", "yes");
  assert(typo.code === 2 && /no skill of that name in \$MOLAGENT_SKILLS/.test(typo.err) && ans.code === 2, `typo: ${typo.code} ${typo.err}; answer ${ans.code}`);
  mkdirSync(join(a, "skills", "fresh"), { recursive: true });
  writeFileSync(join(a, "skills", "fresh", "SKILL.md"), "---\nname: fresh\n---\n");
  const fresh = withView("problem", "fresh", "--title", "t", ...parts);
  assert(ok.code === 0 && rules.code === 0 && fresh.code === 0 && !existsSync(logOf(a, "alhpa")), `${ok.err}${rules.err}${fresh.err}`);
  return "alhpa refused; alpha, rules and a new skill of the user's logged";
});

// several writers of the same title at the same moment
const a8 = join(root, "a8");
const together = await Promise.all(Array.from({ length: 6 }, () => new Promise(res => {
  const p = spawn("python3", [SCRIPT, "problem", "alpha", "--title", "Same", ...parts], { env: { ...process.env, ...env(a8) } });
  let out = "";
  p.stdout.on("data", d => { out += d; });
  p.on("close", code => res({ code, out }));
})));
check("skill-feedback-8", "6 logs of the same title written at once get 6 files and 6 summary lines, no lock needed", () => {
  const files = together.map(r => fileOf(r.out));
  assert(together.every(r => r.code === 0) && new Set(files).size === 6, `codes ${together.map(r => r.code)}; files ${files.length}`);
  assert(lines(join(logOf(a8, "alpha"), "summary.md")).length === 6, "summary lines");
  return `${new Set(files).size} files`;
});

report();
