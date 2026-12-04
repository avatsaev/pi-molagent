// structure-analyze: one check per fixed problem of its scripts (the problem id is in each description).
import { writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, skillDir } from "../lib.mjs";

const DESCRIBE = join(skillDir("structure-analyze"), "scripts", "describe_molecule.py");
const Y6 = join(skillDir("forcefield-opls"), "examples", "inputs", "y6.mol2");
const tmp = tempDir("structure-analyze");

/** A mol2 from element symbols and bonds; coordinates are not read by the analysis. */
function mol2(name, elems, bonds) {
  const path = join(tmp, name + ".mol2");
  const atoms = elems.map((e, i) => `${i + 1} ${e}${i + 1} 0.0 0.0 0.0 ${e === "C" ? "C.3" : e} 1 UNL 0.0`);
  const lines = ["@<TRIPOS>MOLECULE", name, ` ${elems.length} ${bonds.length} 0 0 0`, "SMALL", "NO_CHARGES", "",
                 "@<TRIPOS>ATOM", ...atoms, "@<TRIPOS>BOND", ...bonds.map(([a, b], i) => `${i + 1} ${a} ${b} 1`)];
  writeFileSync(path, lines.join("\n") + "\n");
  return path;
}
const describe = (...args) => {
  const r = run("python3", [DESCRIBE, ...args]);
  assert(r.code === 0, `describe_molecule.py ${args.join(" ")}: exit ${r.code} ${r.err.slice(-300)}`);
  return r;
};

// 3-propylthiophene: ring C1 C2 S3 C4 C5, propyl C6 C7 C8; one ring, one chain bond (C6-C7)
const PROPYL = mol2("propylthiophene",
  ["C", "C", "S", "C", "C", "C", "C", "C", "H", "H", "H", "H", "H", "H", "H", "H", "H", "H"],
  [[1, 2], [2, 3], [3, 4], [4, 5], [5, 1], [1, 6], [6, 7], [7, 8], [2, 9], [4, 10], [5, 11],
   [6, 12], [6, 13], [7, 14], [7, 15], [8, 16], [8, 17], [8, 18]]);
// cyclo-S8: one ring of 8 atoms
const S8 = mol2("s8_ring", Array(8).fill("S"), [[1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 7], [7, 8], [8, 1]]);

try {
  check("structure-analyze-1", "fd84: --json writes only JSON on stdout, also when a warning fires", () => {
    const r = describe(fixture("ps.mol2"), "--json");
    let s;
    try { s = JSON.parse(r.out).structure; } catch (e) { throw new Error(`stdout is not JSON: ${r.out.slice(0, 120)}`); }
    assert(s.n_atoms === 18 && s.rings_total === 1, `ps.mol2: n_atoms ${s.n_atoms}, rings ${s.rings_total}`);
    assert(/WARNING: Only 1 ring found/.test(r.err), `the warning is not on stderr: ${r.err.slice(0, 200)}`);
  });

  check("structure-analyze-2", "4f17: one large ring is not counted as a fused multi-ring system", () => {
    const one = describe(S8, "--max-ring-size", "8").out;
    assert(/Total rings: 1 /.test(one), `S8 ring at cap 8: ${one}`);
    assert(!/fused multi-ring/.test(one), `S8 ring reported as fused:\n${one}`);
    const y6 = describe(Y6).out;
    assert(/  3 fused multi-ring system\(s\); 0 standalone ring\(s\)/.test(y6), `y6.mol2:\n${y6}`);
  });

  check("structure-analyze-3", "0abd: chain bonds are labelled as chain bonds; the one-ring warning only without backbone bonds", () => {
    const y6 = describe(Y6).out;
    assert(/^Backbone bonds \(chain; no bond joins two ring systems\): 32$/m.test(y6), `y6.mol2:\n${y6}`);
    const p = describe(PROPYL).out;
    assert(/^Backbone bonds \(chain; no bond joins two ring systems\): 1$/m.test(p), `propylthiophene:\n${p}`);
    assert(!/Only 1 ring found/.test(p), `one-ring warning printed next to a chain bond:\n${p}`);
    const ps = describe(fixture("ps.mol2")).out;
    assert(/Only 1 ring found/.test(ps) && /^Backbone bonds \(inter-ring-system\): 0$/m.test(ps), `ps.mol2:\n${ps}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
