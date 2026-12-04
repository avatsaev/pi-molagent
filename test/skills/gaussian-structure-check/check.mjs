// gaussian-structure-check: one check per fixed problem of its script (the problem id is in each description).
// The structures are written here: a methane with a ghost atom, a Kekule thiophene mol file, an acetate sdf.
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("gaussian-structure-check"), "scripts", "check_structure.py");
const tmp = tempDir("gaussian-structure-check");
const put = (name, text) => { const p = join(tmp, name); writeFileSync(p, text); return p; };
// numpy, networkx and RDKit made unimportable: a structure file is checked with the standard library only
const BLOCK = "import runpy, sys; [sys.modules.__setitem__(m, None) for m in ('numpy', 'networkx', 'rdkit', 'openbabel')]; "
  + "sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')";
const chk = (args) => run("python3", ["-B", "-c", BLOCK, S, ...args]);
const ghost = put("ghost.com", "#p sp b3lyp/6-31g(d)\n\nghost\n\n0 1\nC 0 0 0\nBq 1.5 0 0\nH 0.63 0.63 0.63\n\n");
const atomLine = (x, y, el) => `${x.toFixed(4).padStart(10)}${y.toFixed(4).padStart(10)}${"0.0000".padStart(10)} ${el.padEnd(3)} 0  0  0  0  0  0  0  0  0  0  0  0`;
const th = [[0, 1.23, "S"], [1.235, 0, "C"], [0.71, -1.27, "C"], [-0.71, -1.27, "C"], [-1.235, 0, "C"],
  [2.29, 0.25, "H"], [1.33, -2.16, "H"], [-1.33, -2.16, "H"], [-2.29, 0.25, "H"]];
const thb = [[1, 2, 1], [2, 3, 2], [3, 4, 1], [4, 5, 2], [5, 1, 1], [2, 6, 1], [3, 7, 1], [4, 8, 1], [5, 9, 1]];
const thiophene = put("thiophene.mol", "thiophene\n  made\n\n" + `${String(th.length).padStart(3)}${String(thb.length).padStart(3)}  0  0  0  0  0  0  0  0999 V2000\n`
  + th.map(([x, y, el]) => atomLine(x, y, el)).join("\n") + "\n" + thb.map(([a, b, o]) => `${String(a).padStart(3)}${String(b).padStart(3)}${String(o).padStart(3)}  0`).join("\n") + "\nM  END\n");
const acetate = put("acetate.sdf", "acetate\n  made\n\n  4  3  0  0  0  0  0  0  0  0999 V2000\n"
  + [[0, 0, "C"], [1.5, 0, "C"], [2.15, 1.08, "O"], [2.15, -1.08, "O"]].map(([x, y, el]) => atomLine(x, y, el)).join("\n")
  + "\n  1  2  1  0\n  2  3  2  0\n  2  4  1  0\nM  CHG  1   4  -1\nM  END\n$$$$\n");

try {
  check("gaussian-structure-check-1", "b04e: a ghost atom (Bq) in a Gaussian input stops the check with Unknown element 'Bq'", () => {
    const r = chk(["--input", ghost]);
    assert(r.code === 1 && /Unknown element 'Bq'/.test(r.err), `exit ${r.code} ${(r.out + r.err).trim().split("\n").slice(-2).join(" | ")}`);
  });
  check("gaussian-structure-check-2", "fb43: without numpy, networkx or RDKit a Kekule thiophene mol file keeps its bond orders (no unusual valence) and an sdf's M CHG is its charge", () => {
    const r = chk(["--input", thiophene, "--details"]);
    assert(r.code === 0 && /Status\s*: (PASS|WARNING)/.test(r.out), `thiophene: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    assert(!/unusual_valence/.test(r.out), "thiophene: an unusual_valence warning");
    const a = chk(["--input", acetate, "--details"]);
    assert(a.code === 0 && /Explicit file charge\s*:\s*-1/.test(a.out), `acetate: exit ${a.code} ${a.out.split("\n").filter((l) => /charge/i.test(l)).join(" | ")}`);
  });
  check("gaussian-structure-check-3", "bb4c: with --state the summary says Confirm q/m? : False and no longer asks for confirmation; without --state an xyz still needs it", () => {
    const water = put("water.xyz", "3\nwater\nO 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n");
    for (const state of ["neutral", "0 3", "-2 1"]) {
      const r = chk(["--input", water, "--state", state]);
      assert(r.code === 0 && /Confirm q\/m\?\s*:\s*False/.test(r.out) && !/require user confirmation/.test(r.out),
        `--state ${state}: exit ${r.code} ${r.out.split("\n").filter((l) => /Confirm|confirmation|Status/.test(l)).join(" | ")}`);
    }
    const n = chk(["--input", water]);
    assert(n.code === 0 && /Confirm q\/m\?\s*:\s*True/.test(n.out) && /require user confirmation/.test(n.out), `no --state: exit ${n.code}`);
  });
} finally {
  report();
}
