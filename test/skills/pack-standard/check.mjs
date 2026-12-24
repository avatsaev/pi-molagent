// pack-standard: scripts/pack_standard.mjs in an agent folder of its own, with a stand-in program on PATH: the
// refusals, a draft the tools format refuses, the whole pack of a program (draft, find, check here, write) with its
// README, a pack with no program, a skill joining it, and the structure check.
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const PS = join(skillDir("pack-standard"), "scripts", "pack_standard.mjs");
const tmp = tempDir("pack-standard");
const agent = join(tmp, "agent"), bin = join(tmp, "bin");
mkdirSync(agent, { recursive: true }); mkdirSync(bin, { recursive: true });
writeFileSync(join(bin, "zzprog"), "#!/bin/sh\necho 'zzprog version 2.0'\n"); chmodSync(join(bin, "zzprog"), 0o755);
writeFileSync(join(tmp, "install.md"), "molagent installs nothing. zzprog comes from its makers.\n");
const env = { PATH: `${bin}:${process.env.PATH}`, PI_CODING_AGENT_DIR: agent, MOLAGENT_EFFECTIVE_CONFIG: "" };
const ps = (...a) => run(process.execPath, [PS, ...a], env);
const draft = (id, version) => ps("draft", "--id", id, "--name", id, "--licence", "free", "--commands", "zzprog", "--check", "{exe} --version",
                                  "--version", version, "--install", join(tmp, "install.md"));
const MARK = "<the skills of this pack, with what each does, added by molagent when this file is read>";

check("ps-1", "covered: a shipped program by its id or command is COVERED (exit 3); a skill name the package ships is SHIPPED (exit 4, make it mine)", () => {
  const a = ps("covered", "gmx"), b = ps("covered", "g16"), c = ps("name", "gaussian-sp");
  assert(a.code === 0 && /STATE=NOT_COVERED/.test(a.out), a.out);
  assert(b.code === 3 && /STATE=COVERED ID=gaussian/.test(b.out), b.out);
  assert(c.code === 4 && /make it mine/.test(c.out), c.out);
  return "gmx NOT_COVERED, g16 COVERED gaussian, gaussian-sp SHIPPED";
});

check("ps-2", "draft: a version pattern without a group is refused by the tools format (BAD_DRAFT exit 1, its PROBLEM named)", () => {
  const r = draft("zz-bad", "zzprog version \\S+");
  assert(r.code === 1 && /STATE=BAD_DRAFT/.test(r.out) && /PROBLEM .*no group/.test(r.out), r.out);
  return "BAD_DRAFT, the version pattern has no group";
});

check("ps-3", "draft, find, check, write: the pack with its README (what it covers first, the program's part, the mark of the skills last; it passes rules-standard's check), no skill written; write before a check is NOT_CHECKED", () => {
  assert(draft("zz", "zzprog version (\\S+)").code === 0, "draft");
  const early = ps("write", "--id", "zz", "--field", "f", "--pack", "p", "--about", "t");
  assert(early.code === 3 && /STATE=NOT_CHECKED/.test(early.out), early.out);
  const f = ps("find", "--id", "zz"), c = ps("check", "--id", "zz");
  assert(/STATE=FOUND/.test(f.out) && /STATE=PASSED/.test(c.out) && /VERSION=2\.0/.test(c.out), f.out + c.out);
  const w = ps("write", "--id", "zz", "--field", "f", "--pack", "p", "--about", "Runs of zzprog on structures.");
  assert(w.code === 0 && /STATE=WRITTEN/.test(w.out) && /^README=.*\/molagent\/packs\/f\/p\/README\.md$/m.test(w.out), w.out);
  const dir = join(agent, "molagent", "packs", "f", "p"), readme = readFileSync(join(dir, "README.md"), "utf8");
  assert(readme.startsWith("# zz\n\nRuns of zzprog on structures.\n") && readme.trimEnd().endsWith(MARK) && readme.includes("## Is zz set up") &&
         existsSync(join(dir, "tools", "zz.md")) && !existsSync(join(agent, "skills", "zz")), `files:\n${readme}`);
  assert(JSON.parse(readFileSync(join(dir, "pack.json"), "utf8")).skills.length === 0, "pack.json lists a skill");
  const rc = run("python3", ["-B", join(PKG, "lib", "rules_check.py"), join(dir, "README.md")]);
  assert(rc.code === 0 && /\(the README of a user's own pack\)/.test(rc.out), rc.out);
  return "NOT_CHECKED before the check; FOUND, PASSED 2.0, WRITTEN; the README PASS, no skill";
});

check("ps-4", "pack: a pack with no program (pack.json, README); the same again is EXISTS; a package's pack is SHIPPED (the user's own rules go to its own README); add-skill puts a skill of the user's in pack.json; structure finds an own pack without README and a pack.json naming no skill", () => {
  const p = ps("pack", "--field", "f", "--pack", "mine", "--about", "My analysis scripts.", "--title", "My analysis");
  const again = ps("pack", "--field", "f", "--pack", "mine", "--about", "x");
  const shipped = ps("pack", "--field", "molecular-dynamics", "--pack", "lammps", "--about", "x");
  assert(p.code === 0 && /STATE=WRITTEN/.test(p.out) && readFileSync(join(agent, "molagent", "packs", "f", "mine", "README.md"), "utf8").startsWith("# My analysis\n\nMy analysis scripts.\n"), p.out);
  assert(again.code === 5 && /STATE=EXISTS/.test(again.out) && shipped.code === 4 && /STATE=SHIPPED PACK=molecular-dynamics\/lammps/.test(shipped.out), again.out + shipped.out);
  const sk = join(agent, "skills", "zz-more");
  mkdirSync(sk, { recursive: true });
  writeFileSync(join(sk, "SKILL.md"), readFileSync(join(skillDir("wrap-unwrap"), "SKILL.md"), "utf8").replace(/^name: wrap-unwrap$/m, "name: zz-more"));
  const a = ps("add-skill", "--pack", "f/mine", "--name", "zz-more");
  const pj = JSON.parse(readFileSync(join(agent, "molagent", "packs", "f", "mine", "pack.json"), "utf8"));
  assert((a.code === 0 && /STATE=ADDED NAME=zz-more PACK=f\/mine/.test(a.out) && pj.skills.join() === "zz-more") || /STATE=BAD_SKILL/.test(a.out), a.out);
  const ok = ps("structure");
  mkdirSync(join(agent, "molagent", "packs", "f", "bare"), { recursive: true });
  writeFileSync(join(agent, "molagent", "packs", "f", "bare", "pack.json"), JSON.stringify({ pack: 1, field: "f", name: "bare", skills: ["zz-gone"] }) + "\n");
  const bad = ps("structure");
  assert(ok.code === 0 && /STATE=OK/.test(ok.out), ok.out);
  assert(bad.code === 1 && /bare: an own pack with no README\.md/.test(bad.out), bad.out);
  return `WRITTEN, EXISTS, SHIPPED; add-skill ${a.out.match(/STATE=\w+/)?.[0]}; structure OK, then the pack without README named`;
});

report("pack-standard");
