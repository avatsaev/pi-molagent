// thermo-read: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const tmp = tempDir("thermo-read");
const put = (name, text) => { const p = join(tmp, name); writeFileSync(p, text); return p; };

try {
  check("thermo-read-1", "38ba: every thermo block of a LAMMPS log is read with its kind, its ending and its warnings, and written as run<k>.csv", () => {
    const T = join(skillDir("thermo-read"), "scripts", "thermo.py");
    const log = put("log.lammps", [
      "LAMMPS (7 Feb 2024 - Update 1)", "WARNING: System is not charge neutral, net charge = -0.0001 (src/kspace.cpp:327)",
      "minimize 1e-4 1e-6 100 1000", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes",
      "   Step          Temp          PotEng  ", "         0   0             -100.5", "        52   0             -120.25",
      "Loop time of 0.1 on 1 procs for 52 steps with 3 atoms", "", "Minimization stats:", "  Stopping criterion = energy tolerance",
      "run 200", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes",
      "   Step          Temp          PotEng  ", "        52   300           -120.25",
      "WARNING: Bond/angle/dihedral extent > half of periodic box length (src/domain.cpp:935)",
      "       152   310.5         -118", "       252   305           -119.5", "Loop time of 0.2 on 1 procs for 200 steps with 3 atoms",
      "run 1000", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes",
      "   Step          Temp          PotEng  ", "       252   305           -119.5", "       352   299", ""].join("\n"));
    const out = join(tmp, "csv");
    const r = run("python3", ["-B", T, log, "-o", out]);
    assert(r.code === 0 && r.out.includes("STATE=DONE"), `exit ${r.code}: ${r.out.slice(-300)} ${r.err.slice(-300)}`);
    const runs = r.out.split("\n").filter((l) => l.startsWith("RUN "));
    assert(runs.length === 3, `${runs.length} RUN lines`);
    assert(/^RUN 1 minimize complete rows=2 Step 0\.\.52 /.test(runs[0]), runs[0]);
    assert(/^RUN 2 run complete rows=3 Step 52\.\.252 /.test(runs[1]), runs[1]);
    assert(/^RUN 3 run cut_off rows=1 Step 252\.\.252 /.test(runs[2]), runs[2]);
    assert(r.out.includes("WARNING before x1: System is not charge neutral") && r.out.includes("WARNING during x1: Bond/angle"),
      `warnings: ${r.out.split("\n").filter((l) => l.includes("WARNING")).join(" | ")}`);
    assert(r.out.includes("STOP: energy tolerance") && r.out.includes("SKIPPED 1 lines"), "no STOP or SKIPPED line");
    assert(readFileSync(join(out, "run2.csv"), "utf8") === "Step,Temp,PotEng\n52,300,-120.25\n152,310.5,-118\n252,305,-119.5\n",
      `run2.csv: ${JSON.stringify(readFileSync(join(out, "run2.csv"), "utf8"))}`);
    const data = put("x.data", ["x", "", "3 atoms", "", "Masses", "", "1 12.0", "", "Atoms # full", "",
      "1 1 1 0.0 1 2 3", "2 1 1 0.0 1 2 4", "3 1 1 0.0 1 2 5", ""].join("\n"));
    const e = run("python3", ["-B", T, data]);
    assert(e.code === 3 && e.out.includes("STATE=EMPTY"), `a data file: exit ${e.code} ${e.out.slice(-200)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
