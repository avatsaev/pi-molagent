// equilibration-check: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const tmp = tempDir("equilibration-check");
// noise without a trend or a period near the window: a fixed scramble of -1..1
const noise = (i) => (((i * 7919) % 1009) / 504 - 1);
const series = (name, dens) => {
  const p = join(tmp, name);
  const rows = ["Step,Temp,Density"];
  for (let i = 0; i < 2000; i++) rows.push(`${i * 100},${(300 + 3 * noise(i + 5)).toFixed(4)},${(dens(i) + 0.002 * noise(i)).toFixed(6)}`);
  writeFileSync(p, rows.join("\n") + "\n");
  return p;
};

try {
  check("equilibration-check-1", "700b: a density that still rises fails, one that settles at row 600 is averaged from row 601, a steady one passes", () => {
    const E = join(skillDir("equilibration-check"), "scripts", "eqcheck.py");
    const ev = (p) => run("python3", ["-B", E, p]);
    let r = ev(series("steady.csv", () => 1.0));
    assert(r.code === 0 && /VERDICT=PASS/.test(r.out) && /COLUMN Density PASS mean 0\.99999/.test(r.out), `steady: exit ${r.code} ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    r = ev(series("ramp.csv", (i) => 0.9 + 0.1 * i / 2000));
    assert(r.code === 1 && /COLUMN Density FAIL/.test(r.out) && /WINDOW none/.test(r.out), `ramp: exit ${r.code} ${r.out.slice(-400)}`);
    r = ev(series("late.csv", (i) => (i < 600 ? 0.9 + 0.1 * i / 600 : 1.0)));
    assert(/WINDOW rows 601\.\.2000 /.test(r.out), `settling: ${r.out.split("\n").filter((l) => l.startsWith("WINDOW")).join(" ")}`);
  });

  check("equilibration-check-2", "18c8: a LAMMPS log that ends with a minimisation and a run 0 (one row) is judged on its last real run, with no traceback; --run of the one-row block gives DOUBT, not a crash", () => {
    const E = join(skillDir("equilibration-check"), "scripts", "eqcheck.py");
    const head = "   Step          Temp          Density";
    const L = ["LAMMPS (7 Feb 2024)", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes", head];
    for (let i = 0; i <= 400; i++) L.push(`${i * 100} ${(300 + 3 * noise(i + 5)).toFixed(4)} ${(1 + 0.002 * noise(i)).toFixed(6)}`);
    L.push("Loop time of 1.0 on 1 procs for 40000 steps with 3 atoms", "minimize 1e-6 1e-8 100 1000",
      "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes", head, "40000 300 1.0", "40002 0 1.0",
      "Loop time of 0.1 on 1 procs for 2 steps with 3 atoms", "Minimization stats:", "run 0",
      "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes", head, "40002 0 1.0",
      "Loop time of 0 on 1 procs for 0 steps with 3 atoms", "Total wall time: 0:00:01");
    const p = join(tmp, "endmin.lammps"); writeFileSync(p, L.join("\n") + "\n");
    let r = run("python3", ["-B", E, p]);
    assert(r.code === 0 && /^BLOCK 1 run /m.test(r.out) && /VERDICT=PASS/.test(r.out) && !/Traceback/.test(r.err), `default: exit ${r.code} ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    r = run("python3", ["-B", E, p, "--run", "3"]);
    assert(r.code === 3 && /VERDICT=DOUBT/.test(r.out) && !/Traceback/.test(r.err), `--run 3: exit ${r.code} ${r.out.slice(-300)} ${r.err.slice(-300)}`);
  });

  check("equilibration-check-3", "0c05: a column with nan rows (a run that blew up) is FAIL with the count of such rows, never settled, with no traceback", () => {
    const E = join(skillDir("equilibration-check"), "scripts", "eqcheck.py");
    const p = join(tmp, "nan.csv"), rows = ["Step,Temp,PotEng"];
    for (let i = 0; i < 300; i++) rows.push(`${i * 100},${i < 250 ? (300 + 3 * noise(i)).toFixed(4) : "nan"},${(-100 + noise(i + 3)).toFixed(4)}`);
    writeFileSync(p, rows.join("\n") + "\n");
    const r = run("python3", ["-B", E, p]);
    assert(r.code === 1 && !/Traceback/.test(r.err) && /COLUMN Temp FAIL: 50 of 150 rows/.test(r.out) && /WINDOW none/.test(r.out) && /VERDICT=FAIL/.test(r.out),
      `exit ${r.code} ${r.out.slice(-500)} ${r.err.slice(-300)}`);
  });

  check("equilibration-check-4", "b356: lammps-thermo's block<k>.csv (time_ps first) of a block with none of the default columns: the time column is not judged, the verdict is the log's", () => {
    const E = join(skillDir("equilibration-check"), "scripts", "eqcheck.py");
    const p = join(tmp, "block1.csv"), rows = ["time_ps,Step,c_rg"];
    for (let i = 0; i < 300; i++) rows.push(`${i * 0.1},${i * 100},${(10 + 0.2 * noise(i)).toFixed(4)}`);
    writeFileSync(p, rows.join("\n") + "\n");
    const r = run("python3", ["-B", E, p]);
    assert(r.code === 0 && !/COLUMN time_ps/.test(r.out) && /COLUMN c_rg PASS/.test(r.out) && /VERDICT=PASS/.test(r.out), `exit ${r.code} ${r.out.slice(-500)} ${r.err.slice(-300)}`);
  });

  check("equilibration-check-5", "cb96: a CSV with an empty cell in every row (traj-rg's rg_frames.csv of an xyz trajectory: no step) is read, and its rg column judged", () => {
    const E = join(skillDir("equilibration-check"), "scripts", "eqcheck.py");
    const p = join(tmp, "rg_frames.csv"), rows = ["frame,step,rg_20,ree_20"];
    for (let i = 0; i < 300; i++) rows.push(`${i},,${(10 + 0.2 * noise(i)).toFixed(6)},${(25 + noise(i + 1)).toFixed(6)}`);
    writeFileSync(p, rows.join("\n") + "\n");
    const r = run("python3", ["-B", E, p, "--columns", "rg_20"]);
    assert(r.code === 0 && /COLUMN rg_20 PASS/.test(r.out) && /VERDICT=PASS/.test(r.out), `exit ${r.code} ${r.out.slice(-500)} ${r.err.slice(-300)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
