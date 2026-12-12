// lammps-equilibrate: one check per fixed problem of its script (the problem id is in each description).
import { join } from "node:path";
import { check, assert, run, report, skillDir } from "../lib.mjs";

const P = join(skillDir("lammps-equilibrate"), "scripts", "protocol.py");

check("lammps-equilibrate-1", "69eb: the stages are RadonPy's: 21step is 7 cycles of NVT hot, NVT cool and NPT at 0.02, 0.60, 1.00, 0.50, 0.10, 0.01 of Pmax then P, 1560000 steps; anneal cools from Tmax to T in 100000-step NPT segments, then holds", () => {
  const r = run("python3", ["-B", P, "21step"]);
  const st = [...r.out.matchAll(/^STAGE\s+\d+\s+(\S+)\s+(NVT|NPT)\s+(\S+) -> (\S+)\s+K\s+(\S+)(?: atm)?\s+(\d+) steps/gm)];
  assert(r.code === 0 && st.length === 21 && /TOTAL 21 stages, 1560000 steps, 1\.56 ns/.test(r.out), `exit ${r.code}\n${r.out.slice(-400)}`);
  const press = st.filter((m) => m[2] === "NPT").map((m) => +m[5]);
  assert(JSON.stringify(press) === JSON.stringify([1000, 30000, 50000, 25000, 5000, 500, 1]), `NPT pressures ${press}`);
  const steps = st.map((m) => +m[6]);
  assert(JSON.stringify(steps.slice(0, 6)) === JSON.stringify([50000, 50000, 50000, 50000, 100000, 50000]) && steps[20] === 800000, `steps ${steps}`);
  const a = run("python3", ["-B", P, "anneal", "--anneal-steps", "400000", "--hold", "1000"]);
  const an = [...a.out.matchAll(/^STAGE\s+\d+\s+(\S+)\s+(NVT|NPT)\s+(\S+) -> (\S+)\s+K.*dt (\S+) fs/gm)];
  assert(a.code === 0 && an.length === 8 && an[0][5] === "0.2" && an[3][3] === "700" && an[3][4] === "600" && an[6][4] === "300"
    && an[7][1] === "hold", `anneal:\n${a.out}`);
});

report();
