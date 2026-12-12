// traj-rdf: one check per fixed problem of its script (the problem id is in each description). They run in python3
// with numpy; where python3 lacks it, each check passes with the reason as its detail and one SKIPPED line says so.
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const HAVE = run("python3", ["-c", "import numpy"]).code === 0;
const SKIPPED = "skipped: python3 has no numpy";
const tmp = tempDir("traj-rdf");

try {
  check("traj-rdf-1", "3179: a simple cubic lattice of spacing 3 A: n(r) is 6, 18 and 26 after the first three shells; the first minimum holds 6", () => {
    if (!HAVE) return SKIPPED;
    const R = join(skillDir("traj-rdf"), "scripts", "rdf.py");
    const rows = ["ITEM: TIMESTEP", "0", "ITEM: NUMBER OF ATOMS", "1000", "ITEM: BOX BOUNDS pp pp pp", "0 30", "0 30", "0 30",
      "ITEM: ATOMS id type element x y z"];
    let id = 0;
    for (let i = 0; i < 10; i++) for (let j = 0; j < 10; j++) for (let k = 0; k < 10; k++) rows.push(`${++id} 1 Ar ${0.1 + 3 * i} ${0.1 + 3 * j} ${0.1 + 3 * k}`);
    const inp = join(tmp, "lattice.lammpstrj");
    writeFileSync(inp, rows.join("\n") + "\n");
    const r = run("python3", ["-B", R, inp, "-o", join(tmp, "out"), "--bin", "0.1"]);
    assert(r.code === 0 && /coordination number n\(r\) there 6\b/.test(r.out), `exit ${r.code}: ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    const tab = readFileSync(join(tmp, "out", "rdf.csv"), "utf8").trim().split("\n").slice(1).map((l) => l.split(",").map(Number));
    const at = (x) => tab.find((t) => t[0] > x)[2];
    assert(at(2.5) === 0 && at(3.5) === 6 && at(5.0) === 18 && at(5.8) === 26, `n(r) ${[2.5, 3.5, 5.0, 5.8].map(at)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
if (!HAVE) console.log("  SKIPPED  every check of traj-rdf: python3 has no numpy");
report();
