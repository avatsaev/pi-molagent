// gaussian-scan: one check per fixed problem of its script (the problem id is in each description).
// Fixture: test/skills/fixtures/dihedral-fit-pipeline/dme.mol2, written as an xyz here.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2 } from "../lib.mjs";

const S = join(PKG, "skills", "gaussian-scan", "scripts", "scan_workflow.py");
const tmp = tempDir("gaussian-scan");
const m = readMol2(join(fixture("dihedral-fit-pipeline"), "dme.mol2"));
const xyz = join(tmp, "dme.xyz");
writeFileSync(xyz, `${m.atoms.length}\nDME\n` + m.atoms.map((a) => `${a.type} ${a.x} ${a.y} ${a.z}`).join("\n") + "\n");
const scan = (args) => run("bash", ["-c", `cd "${tmp}" && python3 -B "${S}" "$@"`, "x", "--input", xyz, "--scan-mode", "relaxed",
  "--coord", "D:1,2,5,6:36:10.0", "--method", "B3LYP", "--basis", "6-31G(d)", ...args]);
const last = (r) => (r.err.trim().split("\n").pop() || r.out.trim().split("\n").pop() || "");

try {
  check("gaussian-scan-1", "b6f9: --write without --mem and --nprocshared stops and asks for them; with them each input carries the user's values", () => {
    const r = scan(["--write"]);
    assert(r.code === 1 && /--write needs --mem and --nprocshared/.test(r.err), `no resources: exit ${r.code} ${last(r)}`);
    const r2 = scan(["--mem", "12GB", "--nprocshared", "6", "--write"]);
    assert(r2.code === 0, `exit ${r2.code} ${last(r2)}`);
    const com = readFileSync(join(tmp, "dme_relaxed_relaxed_scan.com"), "utf8");
    assert(/^%mem=12GB$/m.test(com) && /^%nprocshared=6$/m.test(com), com.split("\n").slice(0, 3).join(" | "));
    const dry = scan([]);
    assert(dry.code === 0 && /Dry run: no files written/.test(dry.out), `a dry run needs no resources: exit ${dry.code}`);
  });
} finally {
  report();
}
