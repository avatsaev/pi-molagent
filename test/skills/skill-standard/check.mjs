// skill-standard: one check per fixed problem of its script (the problem id is in each description).
import { cpSync, mkdirSync, readFileSync, writeFileSync, rmSync, symlinkSync, statSync, existsSync } from "node:fs";
import { join, dirname } from "node:path";
import { spawnSync } from "node:child_process";
import { PKG, check, assert, run, tempDir, report, skillDir, fixture } from "../lib.mjs";

const CHECKER = join(skillDir("skill-standard"), "scripts", "skill_check.py");
const FACTS = join(skillDir("skill-standard"), "scripts", "chat_facts.py");
// a chat written by hand in pi's session format: user messages, bash calls that pass and fail, an option answer, a typed
// answer of each question tool, a compaction, a user's own shell command, a branch left behind
const SESSION = fixture(join("skill-standard", "chat_session.jsonl"));
const PKGTESTS = join(skillDir("skill-standard"), "scripts", "pkgtests.sh");
const tmp = tempDir("skill-standard");

// A small skill that passes every check: one script that counts the lines of a file.
const SKILL = (name, { step = "", result = "", nDefault = "3" } = {}) => `---
name: ${name}
description: Count the lines of a file. Use when the user says count the lines. Not for converting files (use structure-convert).
---

# ${name}

Prints the line count of one file.

## Inputs

| input | from | default |
|---|---|---|
| \`<file>\`: the file | user | — |

## Steps

1. Ask the user for \`<file>\` and wait for the answer.
2. Count the lines:

   \`\`\`bash
   python3 $MOLAGENT_SKILLS/${name}/scripts/count.py <file> --n 3
   \`\`\`
${step}
## Results

| printed | next action |
|---|---|
| \`STATE=DONE\` | report the count |
| \`STATE=EMPTY\` (exit 3) | the file is empty: ask for another file |
${result}
## Options

| option | default | meaning |
|---|---|---|
| \`--n\` | ${nDefault} | digits shown |

## Outputs

None.

## Limits

| cannot do | use instead |
|---|---|
| convert a file | structure-convert |
`;

const SCRIPT = (extra = "") => `#!/usr/bin/env python3
import argparse
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--n", type=int, default=3)
    a = ap.parse_args()
    if sum(1 for _ in open(a.file)) == 0:
        print("STATE=EMPTY")
        return 3
    print("STATE=DONE")
    return 0
${extra}

if __name__ == "__main__":
    sys.exit(main())
`;

/** Write packs/f/p/<name>/ of a package of its own (lib/molagent_paths.py marks its root); returns the skill folder. */
function makeSkill(pkg, name, md, script = SCRIPT()) {
  const dir = join(tmp, pkg, "packs", "f", "p", name);
  mkdirSync(join(tmp, pkg, "lib"), { recursive: true });
  writeFileSync(join(tmp, pkg, "lib", "molagent_paths.py"), "");
  mkdirSync(join(dir, "scripts"), { recursive: true });
  writeFileSync(join(dir, "SKILL.md"), md);
  writeFileSync(join(dir, "scripts", "count.py"), script);
  return dir;
}

const fails = (out) => out.split("\n").filter(l => l.startsWith("  FAIL  "));

try {
  check("skill-standard-1", "5bb3: --against does not report shell variables or emphasis words of the old text", () => {
    const dir = join(tmp, "skill-feedback");
    cpSync(skillDir("skill-feedback"), dir, { recursive: true });
    const old = join(tmp, "old_SKILL.md");
    writeFileSync(old, readFileSync(join(dir, "SKILL.md"), "utf8").replace("## Results",
      "IMPORTANT: keep this.\n\n```bash\nDIH=35; OUT=run1; python3 x.py --dih $DIH --out $OUT\n```\n\n## Results"));
    const r = run("python3", [CHECKER, dir, "--against", old]);
    const compared = r.out.split("\n").filter(l => /^\s+(lost|stale|accepted)\s/.test(l));
    assert(compared.some(l => l.includes("--dih")), `the comparison did not run:\n${r.out}`);
    const noise = compared.filter(l => /\b(DIH|OUT|IMPORTANT)\b/.test(l));
    assert(noise.length === 0, noise.join("\n"));
  });

  check("skill-standard-2", "3dce, 34f9: a reason (because, a comma and since), a prohibition inside a line or a table cell, history wording (superseded, motivated the) and a sentence written twice are reported; a 'never' that describes is not", () => {
    const quiet = makeSkill("p1", "quiet", SKILL("quiet", {
      step: "3. Report the count; the script never writes a file.\n" }));
    const r0 = run("python3", [CHECKER, quiet]);
    assert(r0.code === 0, `a descriptive 'never' was reported:\n${r0.out}`);
    const dir = makeSkill("p2", "loud", SKILL("loud", {
      step: "3. Report the count in the chat, because the file may be large.\n" +
            "4. Report the count; never edit the input file. This skill is superseded by structure-convert.\n" +
            "5. Ask the user for `<file>` and wait for the answer.\n" +
            "6. Wait for the job to end, since the tests read the file.\n" +
            "7. The blank lines motivated the change.\n",
      result: "| `STATE=BUSY` | do not run it again |\n" }),
      SCRIPT('\n\ndef busy():\n    print("STATE=BUSY")\n'));
    const f = fails(run("python3", [CHECKER, dir]).out);
    for (const want of ["gives a reason ('because')", "says what not to do ('; never edit')",
                        "says what not to do ('do not run')", "history or narrative ('superseded')",
                        "gives a reason ('since')", "history or narrative ('motivated the')",
                        "line 26: the same sentence as SKILL.md line 18"]) {
      assert(f.some(l => l.includes(want)), `not reported: ${want}\n${f.join("\n")}`);
    }
  });

  check("skill-standard-3", "8d1e: an exit code (also through a module constant), NEED lines and a formatted STATE (also set by a conditional expression) of the skill's script that Results lacks are reported; a Results value no script prints is not judged", () => {
    const dir = makeSkill("p3", "res", SKILL("res", { result: "| `STATE=BOGUS` | step 1 |\n| exit 9 | ask the user |\n" }),
      SCRIPT('\n\nEXIT_FULL = 6\n\n\ndef bad():\n    sys.exit(5)\n\n\ndef full():\n    sys.exit(EXIT_FULL)\n\n\n' +
             'def need():\n    print("NEED: a template")\n\n\n' +
             'def broken(n):\n    s = "BROKEN"\n    print(f"STATE={s}")\n    t = "PARTIAL" if n else "WHOLE"\n    print(f"STATE={t}")\n'));
    const f = fails(run("python3", [CHECKER, dir]).out);
    for (const want of ["Results: exit 5, returned by scripts/count.py", "Results: exit 6, returned by scripts/count.py",
                        "Results: NEED lines, printed by scripts/count.py",
                        "Results: BROKEN, printed by the scripts, is not covered",
                        "Results: PARTIAL, printed by the scripts, is not covered"]) {
      assert(f.some(l => l.includes(want)), `not reported: ${want}\n${f.join("\n")}`);
    }
    const reverse = f.filter(l => /BOGUS|exit 9\b|by no script/.test(l));
    assert(reverse.length === 0, `a Results value no script gives was judged:\n${reverse.join("\n")}`);
  });

  check("skill-standard-4", "911e: a default other than the script's, an option of another skill's script and a lib path that does not exist are reported", () => {
    const other = join(tmp, "p4", "packs", "f", "p", "other", "scripts");
    mkdirSync(other, { recursive: true });
    writeFileSync(join(other, "other.py"), "import argparse\nargparse.ArgumentParser().add_argument('--only-in-other')\n");
    const dir = makeSkill("p4", "opts", SKILL("opts", { nDefault: "5", step:
      "3. Check:\n\n   ```bash\n   python3 $MOLAGENT_SKILLS/opts/scripts/count.py <file> --only-in-other\n" +
      "   python3 $MOLAGENT_PKG_ROOT/lib/no_such_script.py <file>\n   ```\n" }));
    const f = fails(run("python3", [CHECKER, dir]).out);
    for (const want of ["Options: the default of --n is 5; scripts/count.py has 3",
                        "option --only-in-other is in no script of opts", "path not found: lib/no_such_script.py"]) {
      assert(f.some(l => l.includes(want)), `not reported: ${want}\n${f.join("\n")}`);
    }
  });

  check("skill-standard-5", "site values: an account, partition or qos given as -A, -p or -q, and one inside a script, are reported; a -p inside --wrap and an option of the program srun runs are not", () => {
    const dir = makeSkill("p5", "site", SKILL("site", { step:
      "3. Submit:\n\n   ```bash\n   sbatch -A someaccount -p somepartition $MOLAGENT_SKILLS/site/scripts/count.py\n   ```\n" +
      "4. Pack the results:\n\n   ```bash\n   sbatch --wait --wrap=\"mkdir -p out && echo done\"\n   ```\n" +
      "5. Run LAMMPS:\n\n   ```bash\n   srun lmp -sf omp -pk omp 4 -in in.lmp\n   ```\n" }),
      SCRIPT('\n\nACCOUNT = "--account=someaccount"\n'));
    const f = fails(run("python3", [CHECKER, dir]).out);
    assert(f.filter(l => l.includes("site value written in the skill")).length === 1,
           `not 1 site value in SKILL.md:\n${f.join("\n")}`);
    assert(f.some(l => l.includes("scripts/count.py line") && l.includes("site value written in the script")),
           `the site value in the script is not reported:\n${f.join("\n")}`);
  });

  check("skill-standard-6", "a783: --against reports a lost Results row and a lost condition of a step, and not a renumbered step number", () => {
    const dir = makeSkill("p6", "rows", SKILL("rows", { step: "3. Report the count to the user.\n" }));
    const old = join(tmp, "p6", "old_SKILL.md");
    writeFileSync(old, SKILL("rows", {
      step: "3. For a file with a header, report the count without it.\n",
      result: "| `STATE=DONE` (exit 3) | report the partial count |\n" }));
    const r = run("python3", [CHECKER, dir, "--against", old]);
    const lost = r.out.split("\n").filter(l => /^\s+lost\s/.test(l));
    assert(lost.some(l => /lost\s+row\s+STATE=DONE\+exit3/.test(l)), `the lost row is not reported:\n${r.out}`);
    assert(lost.some(l => /lost\s+condition\s+for a file with a header/.test(l)), `the lost condition is not reported:\n${r.out}`);
    const moved = makeSkill("p7", "steps", SKILL("steps", { step: "3. Report the count that step 2 prints.\n" }));
    const before = join(tmp, "p7", "old_SKILL.md");
    writeFileSync(before, SKILL("steps", { step: "3. Report the count that step 7 prints.\n" }));
    const r2 = run("python3", [CHECKER, moved, "--against", before]);
    assert(r2.code === 0 && r2.out.includes("nothing lost"), `a renumbered step is reported:\n${r2.out}`);
  });

  check("skill-standard-7", "8ab8, 13ca, 362c, 2a8e: correct text passes: before the fix in an instruction, an exit code echoed as EXIT=4, since as a time word, after the fix, supersedes, a passive used to, quoted messages, a printed line in a Results cell, never-ending, -pk of LAMMPS, exit 124 of timeout, an exit inside a here-document, a helper's own __main__ exit, an option of grep after a pipe, defaults written \"fast\" and 1,000", () => {
    const name = "calm";
    const md = `---
name: ${name}
description: Count the lines of a file. Use when the user says count the lines. Not for converting files (use structure-convert).
---

# ${name}

Prints the line count of one file.

## Inputs

| input | from | default |
|---|---|---|
| \`<file>\`: the file | user | — |

## Steps

1. Ask the user for \`<file>\` and wait for the answer. Tell the user: "The job is queued; do not open the output until it ends."
2. List the problems logged for the skill, since the last release of the package. The count is used to size the box.
3. Count the lines, then run the count again after the fix; the value of \`--mode\` supersedes the one in the file:

   \`\`\`bash
   timeout 60 python3 $MOLAGENT_SKILLS/${name}/scripts/count.py <file> --mode fast --steps 1000
   \`\`\`

4. Write the job file:

   \`\`\`bash
   bash $MOLAGENT_SKILLS/${name}/scripts/mkjob.sh <file>
   \`\`\`

5. If it printed "skipped because the file is empty", ask for another file. Count the states with \`count.py <file> | grep --count STATE\`.
6. Run LAMMPS with OpenMP:

   \`\`\`bash
   srun lmp -sf omp -pk omp 4 -in in.lmp
   \`\`\`

7. Run the new check before the fix to see it fail, then after it. Before the fix, run the check once. The check fails before the fix and passes after it. Before the fix, the check named in the proof fails; after it, it passes.

## Results

| printed | next action |
|---|---|
| \`STATE=DONE\` | report the count |
| \`STATE=EMPTY\` (exit 3) | the file is empty: ask for another file |
| exit 124 | the count took longer than a minute: ask for a smaller file |
| \`EXIT=4\` | the file cannot be read: ask for another file |
| WARNING: do not trust counts above 1000 | report the warning to the user |

## Options

| option | default | meaning |
|---|---|---|
| \`--mode\` | "fast" | how to count |
| \`--steps\` | 1,000 | lines read per pass |

## Outputs

None.

## Limits

| cannot do | use instead |
|---|---|
| never-ending runs | lammps-run |
`;
    const script = `#!/usr/bin/env python3
import argparse
import os
import sys

import helper


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--mode", default="fast")
    ap.add_argument("--steps", type=int, default=1000)
    a = ap.parse_args()
    if not os.access(a.file, os.R_OK):
        return 4
    if helper.lines(a.file) == 0:
        print("STATE=EMPTY")
        return 3
    print("STATE=DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
`;
    const dir = makeSkill("p8", name, md, script);
    writeFileSync(join(dir, "scripts", "helper.py"),
      "import sys\n\n\ndef lines(path):\n    return sum(1 for _ in open(path))\n\n\nif __name__ == \"__main__\":\n    sys.exit(5)\n");
    writeFileSync(join(dir, "scripts", "mkjob.sh"),
      "#!/bin/bash\ncat > \"$1.job\" <<EOF\n#!/bin/bash\necho running\nexit 7\nEOF\necho \"STATE=DONE\"\n");
    const r = run("python3", [CHECKER, dir]);
    assert(r.code === 0, `correct text was reported:\n${r.out}`);
  });

  check("skill-standard-8", "94b5: a file the check cannot read gives ERROR: and exit 2; an unreadable file outside the skill is left out", () => {
    const dir = makeSkill("p9", "readme", SKILL("readme"));
    const r1 = run("python3", [CHECKER, dir, "--against", join(tmp, "p9", "missing.md")]);
    assert(r1.code === 2 && r1.err.includes("ERROR: cannot read"), `--against a missing file:\n${r1.code}\n${r1.out}${r1.err}`);
    const r2 = run("python3", [CHECKER, dir, "--against", join(tmp, "p9")]);
    assert(r2.code === 2 && r2.err.includes("ERROR: cannot read"), `--against a folder:\n${r2.code}\n${r2.out}${r2.err}`);
    mkdirSync(join(tmp, "p9", "lib"), { recursive: true });
    symlinkSync(join(tmp, "p9", "nowhere"), join(tmp, "p9", "lib", "dangling.py"));
    const r3 = run("python3", [CHECKER, dir]);
    assert(r3.code === 0 && r3.out.includes("VERDICT=PASS"), `a dangling link in lib/:\n${r3.code}\n${r3.out}${r3.err}`);
    mkdirSync(join(dir, "references", "x.md"), { recursive: true });
    const r4 = run("python3", [CHECKER, dir]);
    assert(r4.code === 2 && r4.err.includes("ERROR: cannot read"), `a folder references/x.md:\n${r4.code}\n${r4.out}${r4.err}`);
  });

  check("skill-standard-9", "8d9f, d04b: pkgtests.sh takes one word per argument, writes the tests' output and ends with STATE=DONE, or STATE=INCOMPLETE and exit 3 when a suite stops before its totals", () => {
    const env = { PATH: dirname(process.execPath) + ":" + process.env.PATH };
    const fake = (dir, skills) => {
      mkdirSync(join(dir, "test", "skills"), { recursive: true });
      writeFileSync(join(dir, "test", "acceptance.mjs"), 'console.log("  FAIL  A1   a test");\nconsole.log("  1 passed, 1 failed");\n');
      writeFileSync(join(dir, "test", "skills", "run.mjs"), skills);
    };
    const good = join(tmp, "p10", "good"), bad = join(tmp, "p10", "bad");
    fake(good, 'console.log("skill-x " + (process.argv[2] || "all"));\nconsole.log("1 of 1 skills passed");\n');
    fake(bad, 'throw new Error("stopped");\n');
    const out = join(tmp, "p10", "runs", "baseline.txt");
    const r1 = run("bash", [PKGTESTS, good, out], env);
    const text = readFileSync(out, "utf8");
    assert(r1.code === 0 && r1.out.trim().endsWith("STATE=DONE") && text.includes("FAIL  A1") && text.trim().endsWith("STATE=DONE"),
           `a full run:\n${r1.code}\n${r1.out}${r1.err}\n${text}`);
    const r2 = run("bash", [PKGTESTS, good, out, "skill-x"], env);
    const one = readFileSync(out, "utf8");
    assert(r2.code === 0 && !one.includes("== acceptance") && one.includes("skill-x skill-x"), `one skill:\n${r2.out}\n${one}`);
    const r3 = run("bash", [PKGTESTS, bad, out], env);
    assert(r3.code === 3 && r3.out.trim().endsWith("STATE=INCOMPLETE"), `a suite that stops:\n${r3.code}\n${r3.out}${r3.err}`);
    const r4 = run("bash", [PKGTESTS, good], env);
    assert(r4.code === 2 && r4.err.includes("ERROR: usage"), `no output file:\n${r4.code}\n${r4.err}`);
  });

  check("skill-standard-10", "9237: --against reads an exit code written as NAME_EXIT=<n>, in a Results row and in the text", () => {
    const md = SKILL("echoed", { result: "| `RUN_EXIT=4` | the file cannot be read: ask for another file |\n" +
                                         "| `RUN_EXIT=5` | the file is too large: ask for another file |\n" })
      .replace("| `STATE=EMPTY` (exit 3) |", "| `STATE=EMPTY`, `RUN_EXIT=3` |");
    const dir = makeSkill("p11", "echoed", md);
    const old = join(tmp, "p11", "old_SKILL.md");
    writeFileSync(old, SKILL("echoed", { result: "| exit 4 or exit 5 | ask for another file |\n" }));
    const r = run("python3", [CHECKER, dir, "--against", old]);
    assert(r.out.includes("nothing lost"), `an exit code written as RUN_EXIT=<n> was reported lost:\n${r.out}`);
  });
  check("skill-standard-11", "reuse: a structure-file reader, an obabel call and a script named like another skill's are reported; a message that names obabel is not", () => {
    const dir = makeSkill("p12", "copies", SKILL("copies"), SCRIPT('\n\ndef read_mol2(path):\n    return open(path).read()\n'));
    writeFileSync(join(dir, "scripts", "prep.sh"), '#!/bin/bash\necho "obabel is missing"\nobabel -ipdb in.pdb -omol2 -O out.mol2\n');
    const other = makeSkill("p12", "other", SKILL("other"));
    const f = fails(run("python3", [CHECKER, dir]).out);
    for (const want of ["reuse: scripts/count.py defines read_mol2", "reuse: scripts/prep.sh runs OpenBabel",
                        "reuse: scripts/count.py has the same name as other's"]) {
      assert(f.some(l => l.includes(want)), `not reported: ${want}\n${f.join("\n")}`);
    }
    assert(f.filter(l => l.includes("runs OpenBabel")).length === 1, `obabel reported more than once:\n${f.join("\n")}`);
    writeFileSync(join(other, "scripts", "count.py"), SCRIPT());
    rmSync(join(tmp, "p12", "packs", "f", "p", "other"), { recursive: true, force: true });
    writeFileSync(join(dir, "scripts", "count.py"), SCRIPT());
    writeFileSync(join(dir, "scripts", "prep.sh"), '#!/bin/bash\necho "obabel is missing"\n');
    const clean = run("python3", [CHECKER, dir]).out;
    assert(!clean.includes("reuse:"), `clean scripts reported:\n${clean}`);
  });
  check("skill-standard-12", "c350: every argparse parser of the skills' scripts and lib/ refuses abbreviated options (allow_abbrev=False): sp_workflow.py --input stops instead of reading --input-com", () => {
    const code = ["import pathlib, re, sys", "root = pathlib.Path(sys.argv[1])", "bad = []",
      "for p in sorted(list(root.glob('packs/*/*/*/scripts/**/*.py')) + list(root.glob('lib/*.py'))):",
      "    if 'polymer-csp' in p.parts or p.name.endswith('_template.py'):", "        continue",
      "    for m in re.finditer(r'(ArgumentParser|\\.add_parser)\\(([^)]*)', p.read_text()):",
      "        if 'allow_abbrev=False' not in m.group(2):", "            bad.append(f'{p.relative_to(root)}: {m.group(1)}')",
      "print(len(bad)); print('\\n'.join(bad[:5]))"].join("\n");
    const s = run("python3", ["-B", "-c", code, PKG]);
    assert(s.code === 0 && s.out.split("\n")[0].trim() === "0", `parsers without allow_abbrev=False: ${s.out}${s.err}`);
    const sp = join(skillDir("gaussian-sp"), "scripts", "sp_workflow.py");
    const r = run("python3", ["-B", sp, "--input", join(tmp, "none.com")]);
    assert(r.code === 2 && /unrecognized arguments: --input/.test(r.err), `sp_workflow.py --input: exit ${r.code} ${r.err.slice(-200)}`);
  });
  check("skill-standard-13", "142a: skill_check.py run on '.' from inside the skill folder takes the folder's name: a skill that passes by its path passes there too", () => {
    const dir = makeSkill("p13", "dotted", SKILL("dotted"));
    const full = run("python3", [CHECKER, dir]);
    assert(full.code === 0, `the skill does not pass by its path:\n${full.out}`);
    const r = spawnSync("python3", [CHECKER, "."], { cwd: dir, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 120000 });
    assert(r.status === 0 && r.stdout.includes("VERDICT=PASS dotted"), `skill_check.py . gives exit ${r.status}:\n${r.stdout}${r.stderr}`);
  });
  check("skill-standard-14", "a line naming a skill's folder in the old form $MOLAGENT_PKG_ROOT/skills/<name>/ is reported with the new form", () => {
    const dir = makeSkill("p14", "oldform", SKILL("oldform", { step:
      "3. Count again with `python3 $MOLAGENT_PKG_ROOT/skills/oldform/scripts/count.py <file>`.\n" }));
    const r = run("python3", [CHECKER, dir]);
    assert(r.code !== 0 && r.out.includes("SKILL.md line ") &&
           r.out.includes("$MOLAGENT_PKG_ROOT/skills/oldform/ is the old form: write $MOLAGENT_SKILLS/oldform/"),
           `exit ${r.code}:\n${r.out}`);
  });
  check("skill-standard-15", "chat_facts.py writes a chat as text: on a session file, the user's messages, the bash commands with ok or failed, the typed answers of both question tools (an option answer none), in the chat's order, across a compaction, the branch left behind out, and one STATE line with LINES and OUT; a chat of 150 messages, 150 commands and a typed answer whole in the text file; --max-chars and an --out that exists refused; STATE=NO_SESSION and exit 3 with no session file", () => {
    const env = { PI_SESSION_FILE: "", TMPDIR: tmp };
    const want = ["USER 1: Show me the jobs of the queue, please.", "RAN ok: squeue -u demo", "RAN failed: sacct -j 101 --format=State",
                  "USER 2: Now watch it until it ends.", 'TYPED: "Add the watch to an existing skill?" -> No, a skill of its own.',
                  'TYPED: "Where do the logs go?" -> the run folder', "RAN failed: scancel 101", "USER 3: Thanks, that is all."];
    const state = out => `STATE=FACTS USER=3 RAN=3 FAILED=2 TYPED=2 LINES=8 OUT=${out} FILE=${SESSION}`;
    const text = join(tmp, "c15.txt");
    const r = run("python3", ["-B", FACTS, "--file", SESSION, "--out", text], env);
    assert(r.code === 0 && r.out === state(text) + "\n", `--file --out: exit ${r.code}\n${r.out}${r.err}`);
    assert((statSync(text).mode & 0o777) === 0o600, `--out: mode ${(statSync(text).mode & 0o777).toString(8)}, not 600`);
    assert(readFileSync(text, "utf8") === want.join("\n") + "\n", `the text file:\n${readFileSync(text, "utf8")}`);
    // no --out: a new chat_<random>.txt in the temporary folder
    const d = run("python3", ["-B", FACTS], { PI_SESSION_FILE: SESSION, TMPDIR: tmp });
    const dOut = (d.out.match(/ OUT=(\S+) /) ?? [])[1] ?? "";
    assert(d.code === 0 && d.out === state(dOut) + "\n" && dOut.startsWith(join(tmp, "chat_")) && dOut.endsWith(".txt") &&
           readFileSync(dOut, "utf8") === want.join("\n") + "\n", `$PI_SESSION_FILE: exit ${d.code}\n${d.out}${d.err}`);
    // a long chat: every line in the text file, one line printed
    const lines = [JSON.stringify({ type: "session", version: 3, id: "00000000-0000-4000-8000-000000000003", timestamp: "2026-01-05T09:00:00.000Z", cwd: "/work/demo" })];
    const wantLong = [];
    let prev = null, n = 0;
    const push = message => { const id = `l${String(++n).padStart(7, "0")}`; lines.push(JSON.stringify({ type: "message", id, parentId: prev, timestamp: "2026-01-05T09:00:00.000Z", message })); prev = id; };
    for (let i = 0; i < 150; i++) {
      const msg = `message ${i}: ` + "please check the jobs of this run and tell me what is going on with them ".repeat(4);
      push({ role: "user", content: msg });
      wantLong.push(`USER ${i + 1}: ${msg.trim()}`);
      const failed = i % 30 === 29;
      push({ role: "assistant", content: [{ type: "toolCall", id: `c${i}`, name: "bash", arguments: { command: `squeue -j ${4000 + i}` } }] });
      push({ role: "toolResult", toolCallId: `c${i}`, toolName: "bash", content: [{ type: "text", text: failed ? "error" : "ok" }], isError: failed });
      wantLong.push(`RAN ${failed ? "failed" : "ok"}: squeue -j ${4000 + i}`);
      if (i === 75) {
        push({ role: "assistant", content: [{ type: "toolCall", id: "q1", name: "ask_user_question", arguments: { question: "Which partition?", options: ["a", "b"] } }] });
        push({ role: "toolResult", toolCallId: "q1", toolName: "ask_user_question", content: [{ type: "text", text: "User has answered." }],
               details: { answers: [{ question: "Which partition?", answer: "the one of the config", kind: "custom" }] }, isError: false });
        wantLong.push('TYPED: "Which partition?" -> the one of the config');
      }
    }
    const long = join(tmp, "long.jsonl"), longText = join(tmp, "long.txt");
    writeFileSync(long, lines.join("\n") + "\n");
    const l = run("python3", ["-B", FACTS, "--file", long, "--out", longText], env);
    assert(l.code === 0 && l.out === `STATE=FACTS USER=150 RAN=150 FAILED=5 TYPED=1 LINES=301 OUT=${longText} FILE=${long}\n`, `long chat: exit ${l.code}\n${l.out}${l.err}`);
    assert(readFileSync(longText, "utf8") === wantLong.join("\n") + "\n", "long chat: the text file does not hold every line in the chat's order");
    // refused: the cut's option, and an --out that exists (left as it was)
    const mc = run("python3", ["-B", FACTS, "--file", SESSION, "--max-chars", "100"], env);
    assert(mc.code === 2 && mc.out === "", `--max-chars: exit ${mc.code}\n${mc.out}${mc.err}`);
    writeFileSync(join(tmp, "kept.txt"), "kept\n");
    const ex = run("python3", ["-B", FACTS, "--file", SESSION, "--out", join(tmp, "kept.txt")], env);
    assert(ex.code === 2 && ex.out.startsWith("ERROR: ") && ex.out.split("\n").length === 2 && readFileSync(join(tmp, "kept.txt"), "utf8") === "kept\n",
           `an --out that exists: exit ${ex.code}\n${ex.out}${ex.err}`);
    const missing = join(tmp, "no_such_session.jsonl");
    const m1 = run("python3", ["-B", FACTS, "--file", missing], env), m2 = run("python3", ["-B", FACTS], env);
    assert(m1.code === 3 && m1.out === `STATE=NO_SESSION FILE=${missing}\n` && m2.code === 3 && m2.out === "STATE=NO_SESSION FILE=-\n",
           `no session: ${m1.code} ${m1.out}${m1.err} / ${m2.code} ${m2.out}${m2.err}`);
    return `${want.length} lines and LINES=8; long chat LINES=301 in the text file, one line printed; --max-chars and an existing --out exit 2; NO_SESSION exit 3`;
  });

  check("skill-standard-16", "the texts of a skill from a chat and of small skills: the Reuse rules 2 and 3 of standard.md word for word; SKILL.md step 2 points to references/from_chat.md and the own-skill route, and its Results names both STATE lines of chat_facts.py; from_chat.md names the four things to take from the chat and the files of the chat, runs chat_facts.py only where the chat in context is not enough, and its commands run as written (chat_facts.py, then grep and sed on the text it wrote); the rows of its two tables; no --max-chars and no CUT left; the TAKEN row names rules", () => {
    const dir = skillDir("skill-standard");
    const std = readFileSync(join(dir, "references", "standard.md"), "utf8").split("\n");
    for (const l of ["2. A step the owner cannot do yet, and that is part of the owner's job: add it to the owner, through skill-standard, then call it.",
                     "3. A step that is a job of its own becomes its own skill and a row of this table, even when one skill calls it so far."]) {
      assert(std.filter(x => x === l).length === 1, `standard.md, Reuse: not there once: ${l}`);
    }
    const md = readFileSync(join(dir, "SKILL.md"), "utf8");
    const step2 = (md.match(/^2\. .*$/m) ?? [""])[0];
    assert(step2.includes("`references/from_chat.md`") && step2.includes("own-skill route (`references/variants.md`)"), `step 2: ${step2}`);
    assert(/make a skill from this chat/.test(md.split("\n---")[0]), "the description does not name a skill from a chat");
    const row = md.split("\n").find(l => l.includes("`STATE=FACTS … OUT=<chat_text> …`")) ?? "";
    assert(row.includes("`STATE=NO_SESSION` (exit 3") && row.includes("`references/from_chat.md`"), `the Results row of chat_facts.py: ${row}`);
    const fc = readFileSync(join(dir, "references", "from_chat.md"), "utf8");
    for (const l of ["From the conversation in context, and from the files the chat read and wrote (plans, scripts, job files, outputs; read again the ones a detail depends on):",
                     "1. the tools and programs used;", "2. the sequence of the steps that worked, with their exact commands;",
                     "3. every correction the user made: what was done or proposed, and what the user wanted;",
                     "4. the inputs and the outputs, in the formats seen."]) {
      assert(fc.split("\n").includes(l), `from_chat.md lacks the line: ${l}`);
    }
    const cmds = [...fc.matchAll(/^python3 \$MOLAGENT_SKILLS\/skill-standard\/scripts\/chat_facts\.py.*$/gm)];
    assert(cmds.length === 2, `from_chat.md: ${cmds.length} commands of chat_facts.py`);
    const late = fc.indexOf("## When the chat in context is not enough");
    assert(late > 0 && cmds.every(m => m.index > late) && fc.indexOf("chat_facts.py") > late,
           "from_chat.md names chat_facts.py before the section for a chat that is not in context");
    const grep = (fc.match(/^grep .*<chat_text>$/m) ?? [""])[0], sed = (fc.match(/^sed .*<chat_text>$/m) ?? [""])[0];
    const rm = (fc.match(/^rm <chat_text>$/m) ?? [""])[0];
    assert(grep && sed && rm, `from_chat.md: grep "${grep}", sed "${sed}", rm "${rm}"`);
    for (const m of cmds) {
      const c = m[0];
      const r = run("bash", ["-c", c.replace("<session_file>", SESSION)], { PI_SESSION_FILE: SESSION, TMPDIR: tmp });
      const out = (r.out.match(/ OUT=(\S+) /) ?? [])[1] ?? "";
      assert(r.code === 0 && r.out === `STATE=FACTS USER=3 RAN=3 FAILED=2 TYPED=2 LINES=8 OUT=${out} FILE=${SESSION}\n`, `${c}: exit ${r.code}\n${r.out}${r.err}`);
      const g = run("bash", ["-c", grep.replace("<word>", "SCANCEL").replace("<chat_text>", out)]);
      assert(g.code === 0 && g.out === "7:RAN failed: scancel 101\n", `${grep}: exit ${g.code}\n${g.out}${g.err}`);
      const s = run("bash", ["-c", sed.replace("<first>", "4").replace("<last>", "5").replace("<chat_text>", out)]);
      assert(s.code === 0 && s.out === "USER 2: Now watch it until it ends.\nTYPED: \"Add the watch to an existing skill?\" -> No, a skill of its own.\n",
             `${sed}: exit ${s.code}\n${s.out}${s.err}`);
      assert((statSync(out).mode & 0o777) === 0o600, `${c}: the text file is not readable by the user only`);
      const d = run("bash", ["-c", rm.replace("<chat_text>", out)]);
      assert(d.code === 0 && !existsSync(out), `${rm}: exit ${d.code}, the file is ${existsSync(out) ? "still there" : "gone"}`);
    }
    for (const w of ["`STATE=FACTS … OUT=<chat_text> …`", "`STATE=NO_SESSION` (exit 3)",
                     "`USER <n>: …`", "`RAN ok: …`, `RAN failed: …`", '`TYPED: "<question>" -> <answer>`']) {
      assert(fc.includes(`| ${w} |`), `from_chat.md has no row ${w}`);
    }
    const script = readFileSync(FACTS, "utf8");
    for (const [f, t] of [["from_chat.md", fc], ["SKILL.md", md], ["chat_facts.py", script]]) {
      assert(!t.includes("--max-chars") && !/\bCUT\b/.test(t), `${f} still names --max-chars or CUT`);
    }
    const taken = readFileSync(join(dir, "references", "variants.md"), "utf8").split("\n").find(l => l.startsWith("| `STATE=TAKEN NAME=…` (exit 5) |")) ?? "";
    assert(taken.includes("the name is `rules`"), `the TAKEN row: ${taken}`);
    return `Reuse 2 and 3; step 2; the four things; ${cmds.length} commands run, each with grep, sed and rm (its text file readable by the user only); 5 rows of from_chat.md; TAKEN names rules`;
  });

  check("skill-standard-17", "97b9: a user's own skill that runs another own skill's script is checked against that skill (the skills view, then the agent folder's skills/), and options after a lone -- belong to the wrapped command; a package skill never resolves to an own skill", () => {
    const agent = join(tmp, "own-agent"), view = join(tmp, "own-view");
    const b = join(agent, "skills", "own-runner");
    mkdirSync(join(b, "scripts"), { recursive: true }); mkdirSync(view, { recursive: true });
    writeFileSync(join(b, "SKILL.md"), "---\nname: own-runner\ndescription: x\n---\n");
    writeFileSync(join(b, "scripts", "runner.py"), "import argparse\nap = argparse.ArgumentParser()\nap.add_argument('--name')\n");
    const step = "3. Or through the runner:\n\n   ```bash\n   python3 $MOLAGENT_SKILLS/own-runner/scripts/runner.py --name t -- python3 $MOLAGENT_SKILLS/own-count/scripts/count.py <file> --n 3\n   ```\n";
    const a = join(agent, "skills", "own-count");
    mkdirSync(join(a, "scripts"), { recursive: true });
    writeFileSync(join(a, "SKILL.md"), SKILL("own-count", { step }));
    writeFileSync(join(a, "scripts", "count.py"), SCRIPT());
    const env = { ...process.env, PI_CODING_AGENT_DIR: agent, MOLAGENT_SKILLS: view };
    const own = spawnSync("python3", ["-B", CHECKER, a], { encoding: "utf8", env });
    assert(own.status === 0 && /VERDICT=PASS/.test(own.stdout), `own skill: exit ${own.status}\n${own.stdout.slice(-600)}`);
    const pk = makeSkill("pkg-own", "pkg-count", SKILL("pkg-count", { step: step.replace(/own-count/g, "pkg-count") }));
    const r = spawnSync("python3", ["-B", CHECKER, pk], { encoding: "utf8", env });
    assert(r.status !== 0 && fails(r.stdout).some(l => l.includes("path not found: $MOLAGENT_SKILLS/own-runner/scripts/runner.py")),
      `package skill: exit ${r.status}\n${r.stdout.slice(-600)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
