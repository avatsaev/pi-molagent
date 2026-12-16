// traj-msd: one check per fixed problem of its script (the problem id is in each description). They run in python3
// with numpy; where python3 lacks it, each check passes with the reason as its detail and one SKIPPED line says so.
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const HAVE = run("python3", ["-c", "import numpy"]).code === 0;
const SKIPPED = "skipped: python3 has no numpy";
const tmp = tempDir("traj-msd");

try {
  check("traj-msd-1", "1fcd: two atoms at constant velocity across the box walls: MSD(t) = v^2 t^2 at every lag, alpha 2, DOUBT", () => {
    if (!HAVE) return SKIPPED;
    const M = join(skillDir("traj-msd"), "scripts", "msd.py");
    const v = [[0.3, 0.1, 0.0], [0.3, 0.1, 0.0]];
    const rows = [];
    for (let k = 0; k < 40; k++) {
      rows.push("ITEM: TIMESTEP", String(k * 100), "ITEM: NUMBER OF ATOMS", "2", "ITEM: BOX BOUNDS pp pp pp", "0 10", "0 10", "0 10",
        "ITEM: ATOMS id type element x y z");
      for (let i = 0; i < 2; i++) rows.push(`${i + 1} 1 Ar ${((1 + 4 * i + v[i][0] * k) % 10).toFixed(6)} ${((5 + v[i][1] * k) % 10).toFixed(6)} 5`);
    }
    const inp = join(tmp, "line.lammpstrj");
    writeFileSync(inp, rows.join("\n") + "\n");
    const r = run("python3", ["-B", M, inp, "-o", join(tmp, "out"), "--dt", "1", "--atoms", "--keep-drift"]);
    assert(r.code === 3 && /alpha 2\.000/.test(r.out) && /VERDICT=DOUBT/.test(r.out), `exit ${r.code}: ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    const csv = readFileSync(join(tmp, "out", "msd.csv"), "utf8").trim().split("\n").slice(1).map((l) => l.split(",").map(Number));
    for (const c of csv) assert(Math.abs(c[2] - 0.1 * c[0] * c[0]) < 1e-6, `lag ${c[0]}: msd ${c[2]}, want ${0.1 * c[0] * c[0]}`);
    assert(Math.abs(csv[10][1] - 1.0) < 1e-9, `lag 10 is ${csv[10][1]} ps, want 1 (100 steps of 1 fs)`);
  });

  check("traj-msd-2", "e501: frames without a time (xyz) are timed by their place in the file: a frame left out (cut off while written) makes them uneven, which is said; from after the gap MSD(t) = v^2 t^2", () => {
    if (!HAVE) return SKIPPED;
    const M = join(skillDir("traj-msd"), "scripts", "msd.py");
    const rows = [];
    for (let k = 0; k < 40; k++) {
      const n = k === 4 ? 1 : 2;
      rows.push("2", 'Lattice="10 0 0 0 10 0 0 0 10" Properties=species:S:1:pos:R:3 pbc="T T T"');
      for (let i = 0; i < n; i++) rows.push(`Ar ${((1 + 4 * i + 0.3 * k) % 10).toFixed(6)} ${((5 + 0.1 * k) % 10).toFixed(6)} 5`);
    }
    const inp = join(tmp, "gap.extxyz");
    writeFileSync(inp, rows.join("\n") + "\n");
    let r = run("python3", ["-B", M, inp, "-o", join(tmp, "gap"), "--dt", "1", "--atoms", "--keep-drift"]);
    assert(r.code === 1 && /not evenly spaced in time/.test(r.out), `with the gap: exit ${r.code}: ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    r = run("python3", ["-B", M, inp, "-o", join(tmp, "after"), "--dt", "1", "--atoms", "--keep-drift", "--first", "6"]);
    assert(r.code === 3 && /alpha 2\.000/.test(r.out), `after the gap: exit ${r.code}: ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    const csv = readFileSync(join(tmp, "after", "msd.csv"), "utf8").trim().split("\n").slice(1).map((l) => l.split(",").map(Number));
    for (const c of csv) assert(Math.abs(c[2] - 0.1 * c[0] * c[0]) < 1e-6, `lag ${c[0]}: msd ${c[2]}, want ${0.1 * c[0] * c[0]}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
if (!HAVE) console.log("  SKIPPED  every check of traj-msd: python3 has no numpy");
report();
