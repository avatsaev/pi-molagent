// lammps-restart: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync, mkdirSync, existsSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const tmp = tempDir("lammps-restart");
const put = (name, text) => { const p = join(tmp, name); writeFileSync(p, text); return p; };
// a restart file's header: magic, endian, revision, VERSION, SMALLINT, IMAGEINT, TAGINT, BIGINT, UNITS, NTIMESTEP
function restartHeader(step) {
  const parts = [Buffer.from("LammpS RestartT\0")];
  const i32 = (...v) => { const b = Buffer.alloc(4 * v.length); v.forEach((x, k) => b.writeInt32LE(x, 4 * k)); return b; };
  const str = (flag, s) => Buffer.concat([i32(flag, s.length + 1), Buffer.from(s + "\0")]);
  const big = Buffer.alloc(8); big.writeBigInt64LE(BigInt(step));
  parts.push(i32(1, 3), str(0, "7 Feb 2024"), i32(1, 4, 48, 4, 2, 4, 3, 8), str(4, "real"), i32(5), big);
  return Buffer.concat(parts);
}
const thermo = (from, to, every) => {
  const rows = ["   Step          Temp"];
  for (let s = from; s <= to; s += every) rows.push(`${String(s).padStart(10)}   300`);
  return rows.join("\n");
};
const block = (from, to, every, done) => ["Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes",
  thermo(from, to, every), done ? `Loop time of 0.2 on 1 procs for ${to - from} steps with 3 atoms` : ""].join("\n");

try {
  check("lammps-restart-1", "b924: a run cut in its ramp goes on from the newest restart file before the stop, with the steps left and the ramp's start and stop", () => {
    put("in.md", ["units real", "atom_style full", "pair_style lj/cut 10.0", "kspace_style pppm 1e-4", "read_data sys.data",
      "velocity all create 300 1", "timestep 1.0", "restart 1000 rs.1 rs.2", "fix 1 all nvt temp 300 300 100", "run 2000",
      "unfix 1", "fix 1 all nvt temp 300 500 100", "run 4000", "write_data out.data"].join("\n") + "\n");
    put("sys.data", "x\n");
    put("rs.1", restartHeader(4000)); put("rs.2", restartHeader(3000)); put("late.rs", restartHeader(5000));
    put("log.cut", ["LAMMPS (7 Feb 2024)", block(0, 2000, 500, true), block(2000, 4500, 500, false)].join("\n") + "\n");
    const C = join(skillDir("lammps-restart"), "scripts", "continue_run.py");
    const r = run("python3", ["-B", C, join(tmp, "in.md"), "--log", join(tmp, "log.cut")]);
    assert(r.code === 0 && /START restart file .*rs\.1, step 4000/.test(r.out), `exit ${r.code} ${r.out.slice(-600)} ${r.err.slice(-400)}`);
    const t = readFileSync(join(tmp, "run2", "in.md"), "utf8");
    for (const want of ["# continue_run: read_data sys.data\nread_restart ../rs.1\nkspace_style pppm 1e-4",
      "# continue_run: velocity all create 300 1", "# continue_run: run 2000", "run 2000 start 2000 stop 6000",
      "# continue_run: units real", "\nwrite_data out.data"])
      assert(t.includes(want), `run2/in.md lacks ${JSON.stringify(want)}:\n${t}`);
    const d = run("python3", ["-B", C, join(tmp, "in.md"), "--log", join(tmp, "log.cut"), "--before", "1000"]);
    assert(d.code === 0 && /step 3000/.test(d.out) && readFileSync(join(tmp, "run3", "in.md"), "utf8").includes("run 3000 start 2000 stop 6000"),
      `--before 1000: exit ${d.code} ${d.out.slice(-400)}`);
  });

  check("lammps-restart-2", "b924: files the input writes by absolute path in its own folder (as lammps-run's decks name them) go to the same place in the new folder, never the old; lammps-run's job script is not copied", () => {
    const d = join(tmp, "abs"); mkdirSync(join(d, "results"), { recursive: true });
    writeFileSync(join(d, "sys.data"), "x\n");
    writeFileSync(join(d, "in.lammps"), ["units real", "read_data " + join(d, "sys.data"), "timestep 1.0",
      "fix 1 all nvt temp 300 300 100", "run 2000", "write_restart " + join(d, "results", "stage_a.restart"),
      "run 2000", "write_restart " + join(d, "results", "stage_b.restart"), "write_data " + join(d, "results", "out.data")].join("\n") + "\n");
    writeFileSync(join(d, "results", "stage_a.restart"), restartHeader(2000));
    writeFileSync(join(d, "results", "log.lammps"), ["LAMMPS (7 Feb 2024)", block(0, 2000, 500, true), block(2000, 3000, 500, false)].join("\n") + "\n");
    writeFileSync(join(d, "job.sh"), `#!/bin/bash\nbash /pkg/job_body.sh ${d}\n`);
    const C = join(skillDir("lammps-restart"), "scripts", "continue_run.py");
    const r = run("python3", ["-B", C, join(d, "in.lammps"), "--log", join(d, "results", "log.lammps"), "--job", join(d, "job.sh")]);
    assert(r.code === 0 && /NOTE: .*job\.sh is lammps-run's/.test(r.out) && !existsSync(join(d, "run2", "job.sh")), `exit ${r.code} ${r.out.slice(-600)} ${r.err.slice(-300)}`);
    const live = readFileSync(join(d, "run2", "in.lammps"), "utf8").split("\n").filter((l) => !l.startsWith("# continue_run"));
    assert(live.includes("read_restart ../results/stage_a.restart") && live.includes("write_restart results/stage_b.restart")
      && live.includes("write_data results/out.data") && existsSync(join(d, "run2", "results")), `run2/in.lammps:\n${live.join("\n")}`);
    assert(!live.some((l) => l.includes(d + "/results")), `a line still writes into the old folder:\n${live.join("\n")}`);
  });

  check("lammps-restart-3", "b924: a continuation is continued again; a timestep reset between runs that makes a step name two phases stops; a quoted text naming a file is left as it is; timestep ${dt} with --dt, and a --dt that would need a run start below 0 stops", () => {
    const d = join(tmp, "again"); mkdirSync(d, { recursive: true });
    writeFileSync(join(d, "sys.data"), "x\n");
    writeFileSync(join(d, "in.md"), ["units real", "read_data sys.data", "variable dt equal 2.0", "timestep ${dt}",
      'print "uses sys.data # and more"', "restart 1000 rs.*", "fix 1 all nvt temp 300 500 100", "run 4000"].join("\n") + "\n");
    writeFileSync(join(d, "rs.1000"), restartHeader(1000));
    writeFileSync(join(d, "log1"), ["LAMMPS (7 Feb 2024)", block(0, 1500, 500, false)].join("\n") + "\n");
    const C = join(skillDir("lammps-restart"), "scripts", "continue_run.py");
    const neg = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log1"), "--dt", "1", "-o", join(d, "neg")]);
    assert(neg.code === 1 && /LAMMPS takes none below 0/.test(neg.out), `--dt with a start below 0: exit ${neg.code} ${neg.out.slice(-300)}`);
    const r1 = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log1")]);
    const t1 = existsSync(join(d, "run2", "in.md")) ? readFileSync(join(d, "run2", "in.md"), "utf8") : "";
    assert(r1.code === 0 && t1.includes('print "uses sys.data # and more"') && t1.includes("run 3000 start 0 stop 4000"),
      `first: exit ${r1.code} ${r1.out.slice(-400)} ${r1.err.slice(-300)}\n${t1}`);
    writeFileSync(join(d, "run2", "rs.2000"), restartHeader(2000));
    writeFileSync(join(d, "run2", "log2"), ["LAMMPS (7 Feb 2024)", block(1000, 2500, 500, false)].join("\n") + "\n");
    const r2 = run("python3", ["-B", C, join(d, "run2", "in.md"), "--log", join(d, "run2", "log2")]);
    const t2 = existsSync(join(d, "run3", "in.md")) ? readFileSync(join(d, "run3", "in.md"), "utf8") : "";
    assert(r2.code === 0 && /^read_restart \.\.\/run2\/rs\.2000$/m.test(t2) && /^run 2000 start 0 stop 4000$/m.test(t2),
      `again: exit ${r2.code} ${r2.out.slice(-400)} ${r2.err.slice(-300)}\n${t2}`);
    const e = join(tmp, "reset"); mkdirSync(e, { recursive: true });
    writeFileSync(join(e, "sys.data"), "x\n");
    writeFileSync(join(e, "in.md"), ["units real", "read_data sys.data", "restart 1000 rs.1 rs.2", "run 5000", "reset_timestep 0", "run 5000"].join("\n") + "\n");
    writeFileSync(join(e, "rs.1"), restartHeader(2000));
    writeFileSync(join(e, "log"), ["LAMMPS (7 Feb 2024)", block(0, 5000, 500, true), block(0, 3000, 500, false)].join("\n") + "\n");
    const r3 = run("python3", ["-B", C, join(e, "in.md"), "--log", join(e, "log")]);
    assert(r3.code === 1 && /step 2000 lies in phases 1, 2/.test(r3.out), `reset: exit ${r3.code} ${r3.out.slice(-400)}`);
  });

  check("lammps-restart-4", "d278: a run lost before its first row (ERROR: Lost atoms right after the thermo header) goes on from the restart file at the last step the log holds, with no traceback", () => {
    const d = join(tmp, "lost"); mkdirSync(d, { recursive: true });
    writeFileSync(join(d, "sys.data"), "x\n");
    writeFileSync(join(d, "in.md"), ["units real", "read_data sys.data", "timestep 1.0", "restart 1000 rs.a",
      "fix 1 all nvt temp 300 300 100", "run 2000", "run 2000"].join("\n") + "\n");
    writeFileSync(join(d, "rs.a"), restartHeader(2000));
    writeFileSync(join(d, "log.lost"), ["LAMMPS (7 Feb 2024)", block(0, 2000, 500, true),
      "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes", "   Step          Temp",
      "ERROR: Lost atoms: original 3 current 2 (src/thermo.cpp:488)"].join("\n") + "\n");
    const C = join(skillDir("lammps-restart"), "scripts", "continue_run.py");
    const r = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log.lost")]);
    assert(r.code === 0 && !/Traceback/.test(r.err) && /START restart file .*rs\.a, step 2000/.test(r.out), `exit ${r.code} ${r.out.slice(-500)} ${r.err.slice(-400)}`);
    assert(readFileSync(join(d, "run2", "in.md"), "utf8").includes("\nrun 2000"), readFileSync(join(d, "run2", "in.md"), "utf8"));
  });

  check("lammps-restart-5", "7500: a minimisation cut short (no Minimization stats line) runs again from the restart file, then the run", () => {
    const d = join(tmp, "min"); mkdirSync(d, { recursive: true });
    writeFileSync(join(d, "sys.data"), "x\n");
    writeFileSync(join(d, "in.md"), ["units real", "read_data sys.data", "restart 10 rs.m", "minimize 1e-4 1e-6 1000 10000",
      "timestep 1.0", "run 2000"].join("\n") + "\n");
    writeFileSync(join(d, "rs.m"), restartHeader(10));
    writeFileSync(join(d, "log.min"), ["LAMMPS (7 Feb 2024)", block(0, 20, 10, false)].join("\n") + "\n");
    const C = join(skillDir("lammps-restart"), "scripts", "continue_run.py");
    const r = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log.min")]);
    assert(r.code === 0 && /PHASE 1 of 2: minimize .* the minimisation runs again from step 10/.test(r.out), `exit ${r.code} ${r.out.slice(-500)} ${r.err.slice(-300)}`);
    const t = readFileSync(join(d, "run2", "in.md"), "utf8");
    assert(/read_restart \.\.\/rs\.m[\s\S]*\nminimize 1e-4 1e-6 1000 10000[\s\S]*\nrun 2000/.test(t), t);
    // another run's cut log, longer than the minimisation's 1000 iterations, is not this minimisation
    writeFileSync(join(d, "log.other"), ["LAMMPS (7 Feb 2024)", block(0, 50000, 10000, false)].join("\n") + "\n");
    const o = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log.other"), "-o", join(d, "other")]);
    assert(o.code === 1 && /thermo block 1 runs 50000 steps, more than the input's minimize 1e-4 1e-6 1000 10000 allows/.test(o.out), `other: exit ${o.code} ${o.out.slice(-400)}`);
  });

  check("lammps-restart-6", "f74e: a log written with thermo_style multi or yaml stops with that reason, not 'the run never started'", () => {
    const d = join(tmp, "multi"); mkdirSync(d, { recursive: true });
    writeFileSync(join(d, "in.md"), ["units real", "read_data sys.data", "thermo_style multi", "restart 500 rs.x", "run 1000"].join("\n") + "\n");
    writeFileSync(join(d, "log.multi"), ["LAMMPS (7 Feb 2024)", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes",
      "------------ Step              0 ----- CPU =            0 (sec) -------------",
      "TotEng   =      -100.0 KinEng   =        10.0 Temp     =       300.0", "Loop time of 1.0 on 1 procs for 1000 steps with 3 atoms"].join("\n") + "\n");
    const C = join(skillDir("lammps-restart"), "scripts", "continue_run.py");
    const r = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log.multi")]);
    assert(r.code === 1 && /ERROR: thermo block 1 has no rows: thermo_style multi or yaml: not read/.test(r.out) && !/never started/.test(r.out),
      `exit ${r.code} ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    writeFileSync(join(d, "log.yaml"), ["LAMMPS (7 Feb 2024)", "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes", "---",
      "keywords: ['Step', 'Temp', ]", "data:", "  - [0, 300.0, ]", "...", "Loop time of 1.0 on 1 procs for 1000 steps with 3 atoms"].join("\n") + "\n");
    const y = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log.yaml"), "-o", join(d, "yaml")]);
    assert(y.code === 1 && /ERROR: thermo block 1 has no rows: thermo_style multi or yaml: not read/.test(y.out), `yaml: exit ${y.code} ${y.out.slice(-400)}`);
  });

  check("lammps-restart-7", "284c: a gzipped log gives what the same log gives not gzipped, its ERROR line included (after a reset_timestep its step is below the last row)", () => {
    const d = join(tmp, "gz"); mkdirSync(d, { recursive: true });
    writeFileSync(join(d, "sys.data"), "x\n");
    writeFileSync(join(d, "in.md"), ["units real", "read_data sys.data", "timestep 1.0", "restart 2000 rs.a", "run 2000", "reset_timestep 0", "run 2000"].join("\n") + "\n");
    writeFileSync(join(d, "rs.a"), restartHeader(2000));
    const text = ["LAMMPS (7 Feb 2024)", block(0, 2000, 500, true), "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes", "   Step          Temp",
      "ERROR: Bond atoms 3 4 missing on proc 0 at step 0 (src/ntopo_bond_all.cpp:59)"].join("\n") + "\n";
    writeFileSync(join(d, "log.lammps"), text);
    writeFileSync(join(d, "log.lammps.gz"), gzipSync(text));
    const C = join(skillDir("lammps-restart"), "scripts", "continue_run.py");
    const p = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log.lammps"), "-o", join(d, "p")]);
    const z = run("python3", ["-B", C, join(d, "in.md"), "--log", join(d, "log.lammps.gz"), "-o", join(d, "z")]);
    assert(p.code === 1 && /no restart file at or before step 0/.test(p.out), `plain: exit ${p.code} ${p.out.slice(-300)}`);
    assert(z.code === p.code && z.out === p.out, `gz differs: exit ${z.code} ${z.out.slice(-300)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
