// tool-pack: scripts/tool_pack.mjs in an agent folder of its own, with a stand-in program on PATH: the refusals,
// a draft the tools format refuses, and the whole pack (draft, find, check here, write) with its entry skill.
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const TP = join(skillDir("tool-pack"), "scripts", "tool_pack.mjs");
const tmp = tempDir("tool-pack");
const agent = join(tmp, "agent"), bin = join(tmp, "bin");
mkdirSync(agent, { recursive: true }); mkdirSync(bin, { recursive: true });
writeFileSync(join(bin, "zzprog"), "#!/bin/sh\necho 'zzprog version 2.0'\n"); chmodSync(join(bin, "zzprog"), 0o755);
writeFileSync(join(tmp, "install.md"), "molagent installs nothing. zzprog comes from its makers.\n");
const env = { PATH: `${bin}:${process.env.PATH}`, PI_CODING_AGENT_DIR: agent, MOLAGENT_EFFECTIVE_CONFIG: "" };
const tp = (...a) => run(process.execPath, [TP, ...a], env);
const draft = (id, version) => tp("draft", "--id", id, "--name", id, "--licence", "free", "--commands", "zzprog", "--check", "{exe} --version",
                                  "--version", version, "--install", join(tmp, "install.md"));

check("tp-1", "covered: a shipped program by its id or command is COVERED (exit 3); a skill name the package ships is SHIPPED (exit 4, make it mine)", () => {
  const a = tp("covered", "gmx"), b = tp("covered", "g16"), c = tp("name", "gaussian-sp");
  assert(a.code === 0 && /STATE=NOT_COVERED/.test(a.out), a.out);
  assert(b.code === 3 && /STATE=COVERED ID=gaussian/.test(b.out), b.out);
  assert(c.code === 4 && /make it mine/.test(c.out), c.out);
  return "gmx NOT_COVERED, g16 COVERED gaussian, gaussian-sp SHIPPED";
});

check("tp-2", "draft: a version pattern without a group is refused by the tools format (BAD_DRAFT exit 1, its PROBLEM named)", () => {
  const r = draft("zz-bad", "zzprog version \\S+");
  assert(r.code === 1 && /STATE=BAD_DRAFT/.test(r.out) && /PROBLEM .*no group/.test(r.out), r.out);
  return "BAD_DRAFT, the version pattern has no group";
});

check("tp-3", "draft, find, check, write: the pack and its entry skill, which passes skill-standard's checker; write before a check is NOT_CHECKED", () => {
  assert(draft("zz", "zzprog version (\\S+)").code === 0, "draft");
  const early = tp("write", "--id", "zz", "--field", "f", "--pack", "p", "--task", "t");
  assert(early.code === 3 && /STATE=NOT_CHECKED/.test(early.out), early.out);
  const f = tp("find", "--id", "zz"), c = tp("check", "--id", "zz");
  assert(/STATE=FOUND/.test(f.out) && /STATE=PASSED/.test(c.out) && /VERSION=2\.0/.test(c.out), f.out + c.out);
  const w = tp("write", "--id", "zz", "--field", "f", "--pack", "p", "--task", "run zzprog");
  assert(w.code === 0 && /STATE=WRITTEN/.test(w.out), w.out);
  const sk = join(agent, "skills", "zz", "SKILL.md");
  assert(existsSync(sk) && /optional: zz/.test(readFileSync(sk, "utf8")) && existsSync(join(agent, "molagent", "packs", "f", "p", "tools", "zz.md")), "files");
  const chk = run("python3", ["-B", join(skillDir("skill-standard"), "scripts", "skill_check.py"), join(agent, "skills", "zz")]);
  assert(chk.code === 0 && /VERDICT=PASS/.test(chk.out), chk.out);
  return "NOT_CHECKED before the check; FOUND, PASSED 2.0, WRITTEN; the entry skill PASS";
});

report("tool-pack");
