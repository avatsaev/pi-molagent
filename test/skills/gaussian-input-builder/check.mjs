// gaussian-input-builder: one check per fixed problem of its script (the problem id is in each description).
// Fixture: test/skills/fixtures/dihedral-fit-pipeline/dme.mol2 (DME).
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-input-builder", "scripts", "prepare_input.py");
const DME = join(fixture("dihedral-fit-pipeline"), "dme.mol2");
const tmp = tempDir("gaussian-input-builder");
let k = 0;
const build = (args) => {
  const out = join(tmp, `c${++k}`);
  const r = run("python3", ["-B", S, "--input", DME, "--method", "B3LYP", "--basis", "6-31G(d)", "--out-dir", out, ...args]);
  return { ...r, out, all: r.out + r.err, coms: existsSync(out) ? readdirSync(out).filter((f) => f.endsWith(".com")) : [] };
};
const RES = ["--nprocshared", "8", "--mem-gb", "16"];

try {
  check("gaussian-input-builder-1", "c70f: an unknown --job word stops with the list of jobs, --job scan is sent to gaussian-scan; neither writes a file", () => {
    const u = build(["--job", "optimise please", ...RES, "--write"]);
    assert(u.code === 1 && /Unknown --job 'optimise please'/.test(u.all) && u.coms.length === 0, `unknown: exit ${u.code}, files ${u.coms}`);
    const s = build(["--job", "scan", ...RES, "--write"]);
    assert(s.code === 2 && /Use gaussian-scan/.test(s.all) && s.coms.length === 0, `scan: exit ${s.code}, files ${s.coms}`);
  });
  check("gaussian-input-builder-2", "384d: --solvent without a solvent name stops and asks for it; a named solvent writes its SCRF keyword", () => {
    const g = build(["--job", "sp", "--solvent", "solvent", ...RES, "--write"]);
    assert(g.code === 2 && /names no solvent/.test(g.all) && g.coms.length === 0, `generic: exit ${g.code}, files ${g.coms}`);
    const w = build(["--job", "sp", "--solvent", "water", "--scrf-model", "IEFPCM", ...RES, "--write"]);
    assert(w.code === 0 && w.coms.length === 1, `water: exit ${w.code}`);
    assert(/SCRF=\(IEFPCM,Solvent=water\)/.test(readFileSync(join(w.out, w.coms[0]), "utf8")), "no SCRF=(IEFPCM,Solvent=water)");
  });
  check("gaussian-input-builder-3", "98de: --write without --nprocshared and --mem-gb stops; with them the input carries exactly the user's values and ends in an empty line", () => {
    const n = build(["--job", "opt", "--write"]);
    assert(n.code === 2 && /--write needs --nprocshared and --mem-gb/.test(n.all) && n.coms.length === 0, `no resources: exit ${n.code}, files ${n.coms}`);
    const y = build(["--job", "opt", ...RES, "--write"]);
    const text = readFileSync(join(y.out, y.coms[0]), "utf8");
    assert(/^%mem=16GB$/m.test(text) && /^%nprocshared=8$/m.test(text), text.split("\n").slice(0, 3).join(" | "));
    assert(text.endsWith("\n\n") && !text.endsWith("\n\n\n"), "the input does not end in exactly one empty line");
  });
} finally {
  report();
}
