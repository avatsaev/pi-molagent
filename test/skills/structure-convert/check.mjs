// structure-convert: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2 } from "../lib.mjs";

const CONVERT = join(PKG, "skills", "structure-convert", "scripts", "convert.py");
const PS = fixture("ps.mol2");
// No batch job may start from a check: without a config, any OpenBabel route stops with exit 4.
const NO_JOBS = { MOLAGENT_EFFECTIVE_CONFIG: "/nonexistent/molagent-checks-start-no-jobs.json" };
const tmp = tempDir("structure-convert");

try {
  check("structure-convert-1", "1c35: the mainstream formats are written built in, without OpenBabel, and checked", () => {
    for (const ext of ["pdb", "xyz", "sdf", "mol", "mmcif", "cif", "extxyz", "gro", "data", "vasp"]) {
      const r = run("python3", [CONVERT, PS, join(tmp, `ps.${ext}`)], NO_JOBS);
      assert(r.code === 0 && r.out.includes("ROUTE=builtin") && r.out.includes("VERDICT=PASS"),
        `${ext}: exit ${r.code} ${r.out.slice(-200)} ${r.err.slice(-200)}`);
    }
  });
  check("structure-convert-2", "8cf8: --template takes the positions from the input and everything else from the template", () => {
    const mono = readMol2(PS);
    const xyz = join(tmp, "shifted.xyz");
    writeFileSync(xyz, `${mono.atoms.length}\nshifted by 0.25 A in x\n` + mono.atoms.map(a =>
      `${a.type.split(".")[0]} ${(a.x + 0.25).toFixed(6)} ${a.y.toFixed(6)} ${a.z.toFixed(6)}`).join("\n") + "\n");
    const out = join(tmp, "templated.mol2");
    const r = run("python3", [CONVERT, xyz, out, "--template", PS], NO_JOBS);
    assert(r.code === 0 && r.out.includes("VERDICT=PASS"), `exit ${r.code} ${r.out.slice(-200)} ${r.err.slice(-200)}`);
    const got = readMol2(out);
    mono.atoms.forEach((a, k) => {
      const b = got.atoms[k];
      assert(b.name === a.name && b.type === a.type && b.q === a.q && b.resid === a.resid, `atom ${a.id}: fields differ`);
      assert(Math.abs(b.x - a.x - 0.25) < 1e-3 && Math.abs(b.y - a.y) < 1e-3 && Math.abs(b.z - a.z) < 1e-3,
        `atom ${a.id}: position not from the input`);
    });
    assert(got.bonds.length === mono.bonds.length && got.bonds.every((b, k) =>
      b.a === mono.bonds[k].a && b.b === mono.bonds[k].b && b.order === mono.bonds[k].order), "bonds differ");
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
