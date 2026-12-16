// lammps-thermo: made-up logs with known times, and the blocks other skills read (the problem id, when one, is in the description).
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("lammps-thermo"), "scripts", "lammps_thermo.py");
const tmp = tempDir("lammps-thermo");
const MEM = "Per MPI rank memory allocation (min/avg/max) = 6.8 | 6.8 | 6.9 Mbytes";
// a thermo block: steps a..b every e, columns Step Temp (and Time from tf(step) when given)
function block(a, b, e, { done = true, tf = null } = {}) {
  const L = [MEM, "   Step          Temp" + (tf ? "          Time" : "")];
  for (let s = a; s <= b; s += e) L.push(`${s} 300.0` + (tf ? ` ${tf(s)}` : ""));
  if (done) L.push(`Loop time of 1.0 on 1 procs for ${b - a} steps with 3 atoms`);
  return L.join("\n");
}
const logOf = (name, lines) => { const log = join(tmp, name + ".log"); writeFileSync(log, ["LAMMPS (7 Feb 2024)", ...lines].join("\n") + "\n"); return log; };
function thermo(name, lines, ...opt) {
  const log = logOf(name, lines);
  const r = run("python3", ["-B", S, log, "-o", join(tmp, name), ...opt]);
  let rows = [];
  try {
    const [h, ...rs] = readFileSync(join(tmp, name, "thermo.csv"), "utf8").trim().split("\n");
    const names = h.split(",");
    rows = rs.map((l) => Object.fromEntries(l.split(",").map((v, k) => [names[k], v])));
  } catch { /* no table */ }
  return { code: r.code, out: r.out + r.err, rows };
}
const at = (rows, step, col = "time_ps") => Number(rows.filter((r) => Number(r.Step) === step).pop()?.[col]);
const near = (a, b) => Math.abs(a - b) < 1e-9 * Math.max(1, Math.abs(b));

try {
  check("lammps-thermo-1", "real units, timestep 2.0: a minimisation of 20 steps, then a run: the minimisation takes no time, as LAMMPS counts it, so step 1020 is 1000 x 2 fs = 2 ps; LAST_RUN is the run", () => {
    const r = thermo("real", ["units real", "read_data x.data", "timestep 2.0", block(0, 20, 10), "Minimization stats:", block(20, 1020, 100)]);
    assert(r.code === 0 && /BLOCK 1 minimize complete/.test(r.out) && /LAST_RUN=\S+block2\.csv/.test(r.out), r.out);
    assert(near(at(r.rows, 1020), 2.0), `time at 1020: ${at(r.rows, 1020)}`);
  });
  check("lammps-thermo-2", "a timestep change between runs is summed as LAMMPS does: 1000 steps of 1 fs, then 1000 of 2 fs = 3 ps", () => {
    const r = thermo("change", ["units real", "read_data x.data", "timestep 1.0", block(0, 1000, 500), "timestep 2.0", block(1000, 2000, 500)]);
    assert(r.code === 0 && near(at(r.rows, 2000), 3.0), `${r.out}\ntime at 2000: ${at(r.rows, 2000)}`);
  });
  check("lammps-thermo-3", "reset_timestep N sets the time to N x timestep, as LAMMPS 7Feb2024 prints it: after reset_timestep 0 the second run of 1000 steps of 1 fs ends at 1 ps; reset_timestep 0 time 10000.0 starts it at 10 ps", () => {
    let r = thermo("reset", ["units real", "read_data x.data", "timestep 1.0", block(0, 1000, 500), "reset_timestep 0", block(0, 1000, 500)]);
    const last = Number(r.rows[r.rows.length - 1].time_ps);
    assert(r.code === 0 && near(last, 1.0), `${r.out}
last time ${last}`);
    r = thermo("reset0", ["units real", "read_data x.data", "timestep 1.0", block(0, 1000, 500), "reset_timestep 0 time 10000.0", block(0, 1000, 500)]);
    assert(near(Number(r.rows[r.rows.length - 1].time_ps), 11.0), `with time 10000.0: ${r.rows[r.rows.length - 1].time_ps}`);
  });
  check("lammps-thermo-4", "metal units, timestep 0.001 ps: step 1000 is 1 ps; no units line in a log that shows its input: lj, time_tau, with a NOTE", () => {
    let r = thermo("metal", ["units metal", "read_data x.data", "timestep 0.001", block(0, 1000, 500)]);
    assert(r.code === 0 && near(at(r.rows, 1000), 1.0), `metal: ${at(r.rows, 1000)}`);
    r = thermo("lj", ["read_data x.data", block(0, 1000, 500)]);
    assert(r.code === 0 && near(at(r.rows, 1000, "time_tau"), 5.0) && /NOTE: no units line/.test(r.out), `lj: ${r.out}`);
  });
  check("lammps-thermo-5", "after read_restart the timestep and units are not in the log: NEED (exit 10); given, the time counts from the restart (0 at its first row, the time before is in the restart file), with a NOTE", () => {
    let r = thermo("restart", ["read_restart a.restart", "Reading restart file ...", block(5000, 6000, 500)]);
    assert(r.code === 10 && /NEED: .*restart/.test(r.out), r.out);
    r = thermo("restart2", ["read_restart a.restart", "Reading restart file ...", block(5000, 6000, 500)], "--units", "real", "--timestep", "1.0");
    assert(r.code === 0 && near(at(r.rows, 5000), 0.0) && near(at(r.rows, 6000), 1.0) && /NOTE: the log reads a restart file: the time counts from its first row/.test(r.out), r.out);
  });
  check("lammps-thermo-6", "a screen output that does not show its input asks for the units; a Time column is used as printed; a cut block is cut_off", () => {
    let r = thermo("noecho", ["Reading data file ...", "  read_data CPU = 0.1 seconds", block(0, 100, 50)]);
    assert(r.code === 10 && /NEED: the log does not show its input/.test(r.out), r.out);
    r = thermo("timecol", ["units real", "read_data x.data", "timestep 1.0", block(0, 1000, 500, { tf: (s) => s * 3 }), block(1000, 1500, 500, { done: false, tf: (s) => s * 3 })]);
    assert(r.code === 0 && near(at(r.rows, 1500), 4.5) && /BLOCK 2 run cut_off/.test(r.out), r.out);
  });
  check("lammps-thermo-7", "LAMMPS's default timestep counts until the timestep line: reset_timestep 3500000 under real's 1 fs, then timestep 0.5 and a minimisation to step 3500515: the run starts at 3500 ps (a real log printed 3500.0)", () => {
    const r = thermo("default", ["units real", "read_data x.data", "reset_timestep 3500000", "timestep 0.5", block(3500000, 3500515, 515), "Minimization stats:", block(3500515, 3501515, 500)]);
    const run = r.rows.filter((x) => x.kind === "run");
    assert(r.code === 0 && near(Number(run[0].time_ps), 3500.0) && near(Number(run[run.length - 1].time_ps), 3500.5), `${r.out}
${JSON.stringify(run)}`);
  });
  check("lammps-thermo-8", "38ba: blocks() gives every thermo block of a LAMMPS log with its kind, its ending and its columns, with no question, also after a restart file (times None); an empty cut block kept; column(name)", () => {
    const log = logOf("blocks", ["read_restart a.restart", "Reading restart file ...", block(5000, 5020, 10), "Minimization stats:", block(5020, 6020, 500), block(6020, 7020, 500, { done: false }), MEM, "   Step          Temp"]);
    const py = "import sys, json; sys.path.insert(0, sys.argv[1]); import lammps_thermo as L; bs = L.blocks(sys.argv[2]); " +
      "print(json.dumps([[b.index, b.kind, b.status, b.names, len(b.rows), b.times[-1] if b.times else None] for b in bs])); print(json.dumps(bs[1].column('Temp')))";
    const r = run("python3", ["-B", "-c", py, join(skillDir("lammps-thermo"), "scripts"), log]);
    const [b, t] = r.out.trim().split("\n").map((l) => JSON.parse(l));
    assert(r.code === 0 && JSON.stringify(b) === JSON.stringify([[1, "minimize", "complete", ["Step", "Temp"], 3, null], [2, "run", "complete", ["Step", "Temp"], 3, null],
      [3, "run", "cut_off", ["Step", "Temp"], 3, null], [4, "run", "cut_off", ["Step", "Temp"], 0, null]]) && JSON.stringify(t) === "[300,300,300]", `${r.out}${r.err}`);
  });

  check("lammps-thermo-9", "6ff1: a log written with thermo_style multi or yaml gives NO_THERMO with each block's reason", () => {
    const log = logOf("multi", ["units real", MEM, "------------ Step              0 ----- CPU =            0 (sec) -------------",
      "TotEng   =      -100.0 KinEng   =        10.0 Temp     =       300.0", "Loop time of 1.0 on 1 procs for 1000 steps with 3 atoms"]);
    const r = run("python3", ["-B", S, log, "-o", join(tmp, "multi"), "--timestep", "1"]);
    assert(r.code === 3 && /BLOCK 1 run error: thermo_style multi or yaml: not read/.test(r.out) && /STATE=NO_THERMO/.test(r.out),
      `exit ${r.code} ${r.out.slice(-400)} ${r.err.slice(-300)}`);
    const yaml = logOf("yaml", ["units real", MEM, "---", "keywords: ['Step', 'Temp', ]", "data:", "  - [0, 300.0, ]", "  - [1000, 301.0, ]", "...",
      "Loop time of 1.0 on 1 procs for 1000 steps with 3 atoms"]);
    const y = run("python3", ["-B", S, yaml, "-o", join(tmp, "yaml"), "--timestep", "1"]);
    assert(y.code === 3 && /BLOCK 1 run error: thermo_style multi or yaml: not read/.test(y.out), `yaml: exit ${y.code} ${y.out.slice(-400)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
