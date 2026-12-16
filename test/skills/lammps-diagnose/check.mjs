// lammps-diagnose: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const tmp = tempDir("lammps-diagnose");
const head = ["LAMMPS (7 Feb 2024 - Update 1)", "run 1000", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes",
  "   Step          Temp          PotEng  ", "         0   300           -100.5", "       500   305           -101"];
const put = (name, lines) => { const p = join(tmp, name); writeFileSync(p, lines.join("\n") + "\n"); return p; };

try {
  check("lammps-diagnose-1", "8ef5: a crashed log is FAIL with its cause and step, a cut-off one DOUBT cut_off, a finished one PASS", () => {
    const C = join(skillDir("lammps-diagnose"), "scripts", "check_log.py");
    const ev = (p, ...extra) => run("python3", ["-B", C, p, ...extra]);
    let r = ev(put("crash.out", [...head, "ERROR on proc 3: Bond atoms 24027 24035 missing on proc 3 at step 731 (src/ntopo_bond_all.cpp:59)",
      "Last command: run 1000"]));
    assert(r.code === 1 && /CAUSE=blew_apart/.test(r.out) && /DETAIL the error is at step 731/.test(r.out) && /NEXT=.*lammps-restart/.test(r.out),
      `crash: exit ${r.code} ${r.out.slice(-500)} ${r.err.slice(-300)}`);
    r = ev(put("cut.log", head));
    assert(r.code === 3 && /CAUSE=cut_off/.test(r.out), `cut off: exit ${r.code} ${r.out.slice(-300)}`);
    const job = put("slurm.out", ["slurmstepd: error: *** JOB 42 ON n1 CANCELLED AT 2026-12-12T10:00:00 DUE TO TIME LIMIT ***"]);
    r = ev(join(tmp, "cut.log"), "--job-out", job);
    assert(r.code === 1 && /CAUSE=time_limit/.test(r.out), `time limit: exit ${r.code} ${r.out.slice(-300)}`);
    r = ev(put("done.log", [...head, "      1000   301           -100.8", "Loop time of 0.2 on 1 procs for 1000 steps with 3 atoms", "Total wall time: 0:00:01"]));
    assert(r.code === 0 && /CAUSE=none/.test(r.out) && /VERDICT=PASS/.test(r.out), `finished: exit ${r.code} ${r.out.slice(-300)}`);
  });

  check("lammps-diagnose-2", "8ef5: a slurmstepd notice that kills nothing leaves a cut-off log DOUBT cut_off; nan in an earlier run of a finished log is DOUBT, not FAIL; Illegal read_dump command is an input error", () => {
    const C = join(skillDir("lammps-diagnose"), "scripts", "check_log.py");
    const ev = (p, ...extra) => run("python3", ["-B", C, p, ...extra]);
    const noise = put("noise.out", ["slurmstepd: error: _get_joules_task: can't get info from slurmd"]);
    let r = ev(put("cut2.log", head), "--job-out", noise);
    assert(r.code === 3 && /CAUSE=cut_off/.test(r.out), `noise: exit ${r.code} ${r.out.slice(-300)}`);
    r = ev(put("nan.log", [...head.slice(0, 4), "         0   300           nan", "       500   305           -101",
      "Loop time of 0.1 on 1 procs for 500 steps with 3 atoms", "run 1000", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes",
      "   Step          Temp          PotEng  ", "       500   300           -100.5", "      1500   301           -100.8",
      "Loop time of 0.2 on 1 procs for 1000 steps with 3 atoms", "Total wall time: 0:00:01"]));
    assert(r.code === 3 && /CAUSE=nonfinite_earlier/.test(r.out), `early nan: exit ${r.code} ${r.out.slice(-300)}`);
    r = ev(put("illegal.out", [...head, "ERROR: Illegal read_dump command (src/read_dump.cpp:1040)", "Last command: read_dump d 5 x"]));
    assert(r.code === 1 && /CAUSE=input_error/.test(r.out), `illegal: exit ${r.code} ${r.out.slice(-300)}`);
  });

  check("lammps-diagnose-3", "284c: a gzipped log is judged as the same log not gzipped", () => {
    const C = join(skillDir("lammps-diagnose"), "scripts", "check_log.py");
    const plain = put("crash3.out", [...head, "ERROR on proc 3: Bond atoms 24027 24035 missing on proc 3 at step 731 (src/ntopo_bond_all.cpp:59)",
      "Last command: run 1000"]);
    const gz = join(tmp, "crash3.out.gz");
    writeFileSync(gz, gzipSync(readFileSync(plain)));
    const key = (r) => r.out.split("\n").filter((l) => /^(CAUSE|VERDICT|DETAIL)/.test(l)).join("\n");
    const a = run("python3", ["-B", C, plain]), b = run("python3", ["-B", C, gz]);
    assert(b.code === 1 && b.code === a.code && /CAUSE=blew_apart/.test(b.out) && key(a) === key(b), `gz: exit ${b.code} ${b.out.slice(-400)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
