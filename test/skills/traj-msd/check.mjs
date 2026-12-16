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
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
if (!HAVE) console.log("  SKIPPED  every check of traj-msd: python3 has no numpy");
report();
