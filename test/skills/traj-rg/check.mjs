// traj-rg: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const tmp = tempDir("traj-rg");
// MDAnalysis present? found without importing it
const MDA = run("python3", ["-c", "import importlib.util, sys; sys.exit(importlib.util.find_spec('MDAnalysis') is None)"]).code === 0;

try {
  check("traj-rg-1", "9c46: a straight chain of 11 carbons, 1.5 A apart, across the x wall: Rg = 1.5 sqrt(120/12) and Ree = 15 A in every frame", () => {
    const R = join(skillDir("traj-rg"), "scripts", "rg.py");
    const rows = [];
    for (let k = 0; k < 3; k++) {
      rows.push("ITEM: TIMESTEP", String(k * 10), "ITEM: NUMBER OF ATOMS", "11", "ITEM: BOX BOUNDS pp pp pp", "0 30", "0 40", "0 40",
        "ITEM: ATOMS id type element x y z");
      for (let n = 0; n < 11; n++) rows.push(`${n + 1} 1 C ${((22 + k * 0.5 + n * 1.5) % 30).toFixed(6)} 20 20`);
    }
    const inp = join(tmp, "rod.lammpstrj");
    writeFileSync(inp, rows.join("\n") + "\n");
    const r = run("python3", ["-B", R, inp, "-o", join(tmp, "out")]);
    assert(r.code === 0 && /SIZE 11 atoms: 1 molecules, Rg 4\.7434/.test(r.out), `exit ${r.code}: ${r.out.slice(-300)} ${r.err.slice(-300)}`);
    const csv = readFileSync(join(tmp, "out", "rg.csv"), "utf8").trim().split("\n").slice(1).map((l) => l.split(","));
    assert(csv.length === 3, `${csv.length} rows`);
    for (const c of csv) assert(Math.abs(Number(c[4]) - 1.5 * Math.sqrt(10)) < 1e-5 && Math.abs(Number(c[5]) - 15) < 1e-5, `frame ${c[0]}: rg ${c[4]} ree ${c[5]}`);
    assert(csv.map((c) => c[1]).join() === "0,10,20", `steps ${csv.map((c) => c[1])}`);
  });

  check("traj-rg-2", "e86a: a binary trajectory (dcd) is read through MDAnalysis, with the molecules and masses of a data file: the rod across the x wall gives Rg = 1.5 sqrt(10) and Ree = 15 A; without MDAnalysis the skill says so (NEED)", () => {
    const R = join(skillDir("traj-rg"), "scripts", "rg.py");
    const data = join(tmp, "rod.data");
    const lines = ["rod", "", "11 atoms", "10 bonds", "1 atom types", "1 bond types", "", "0 30 xlo xhi", "0 40 ylo yhi", "0 40 zlo zhi", "",
      "Masses", "", "1 12.011", "", "Atoms # full", ""];
    for (let n = 0; n < 11; n++) lines.push(`${n + 1} 1 1 0.0 ${((22 + n * 1.5) % 30).toFixed(6)} 20 20`);
    lines.push("", "Bonds", "");
    for (let n = 0; n < 10; n++) lines.push(`${n + 1} 1 ${n + 1} ${n + 2}`);
    writeFileSync(data, lines.join("\n") + "\n");
    const dcd = join(tmp, "rod.dcd");
    if (!MDA) {
      const r = run("python3", ["-B", R, dcd, "-o", join(tmp, "nomda"), "--topology", data]);
      writeFileSync(dcd, "");
      const q = run("python3", ["-B", R, dcd, "-o", join(tmp, "nomda"), "--topology", data]);
      assert(q.code === 10 && /MDAnalysis, which this Python lacks/.test(q.out), `no MDAnalysis: exit ${q.code} ${q.out.slice(-300)} ${r.code}`);
      return "python3 has no MDAnalysis: the NEED checked, the reading skipped";
    }
    const w = run("python3", ["-c", `import MDAnalysis as mda, numpy as np
u = mda.Universe.empty(11, trajectory=True)
with mda.Writer(${JSON.stringify(dcd)}, n_atoms=11) as f:
    for k in range(3):
        u.atoms.positions = np.array([[(22 + k * 0.5 + n * 1.5) % 30, 20, 20] for n in range(11)])
        u.dimensions = [30, 40, 40, 90, 90, 90]
        f.write(u.atoms)`]);
    assert(w.code === 0, `writing the dcd: ${w.err.slice(-400)}`);
    const r = run("python3", ["-B", R, dcd, "-o", join(tmp, "bin"), "--topology", data]);
    assert(r.code === 0 && /TRAJECTORY .*rod\.dcd: 3 frames, 11 atoms, 1 molecules/.test(r.out), `exit ${r.code}: ${r.out.slice(-300)} ${r.err.slice(-300)}`);
    const csv = readFileSync(join(tmp, "bin", "rg.csv"), "utf8").trim().split("\n").slice(1).map((l) => l.split(","));
    assert(csv.length === 3, `${csv.length} rows`);
    for (const c of csv) assert(Math.abs(Number(c[4]) - 1.5 * Math.sqrt(10)) < 1e-4 && Math.abs(Number(c[5]) - 15) < 1e-4, `frame ${c[0]}: rg ${c[4]} ree ${c[5]}`);
  });

  check("traj-rg-3", "1cb7: a dump whose last frame was cut off while written: the whole frames are judged, the cut one named and left out", () => {
    const R = join(skillDir("traj-rg"), "scripts", "rg.py");
    const rows = [];
    for (let k = 0; k < 4; k++) {
      rows.push("ITEM: TIMESTEP", String(k * 10), "ITEM: NUMBER OF ATOMS", "11", "ITEM: BOX BOUNDS pp pp pp", "0 30", "0 40", "0 40",
        "ITEM: ATOMS id type element x y z");
      for (let n = 0; n < (k < 3 ? 11 : 5); n++) rows.push(`${n + 1} 1 C ${((22 + k * 0.5 + n * 1.5) % 30).toFixed(6)} 20 20`);
    }
    const inp = join(tmp, "rodcut.lammpstrj");
    writeFileSync(inp, rows.join("\n") + "\n");
    const r = run("python3", ["-B", R, inp, "-o", join(tmp, "outcut")]);
    assert(r.code === 0 && /TRAJECTORY .*: 3 frames/.test(r.out) && /SIZE 11 atoms: 1 molecules, Rg 4\.7434/.test(r.out) && r.err.includes("frame 4 does not hold all its atoms"),
      `exit ${r.code}: ${r.out.slice(-300)} ${r.err.slice(-300)}`);
  });

  check("traj-rg-4", "9356: a dump whose first frame was cut off while written, whole frames after it: the molecules come from the first whole frame, the cut one is named once", () => {
    const R = join(skillDir("traj-rg"), "scripts", "rg.py");
    const rows = [];
    for (let k = 0; k < 4; k++) {
      rows.push("ITEM: TIMESTEP", String(k * 10), "ITEM: NUMBER OF ATOMS", "11", "ITEM: BOX BOUNDS pp pp pp", "0 30", "0 40", "0 40",
        "ITEM: ATOMS id type element x y z");
      for (let n = 0; n < (k ? 11 : 5); n++) rows.push(`${n + 1} 1 C ${((22 + k * 0.5 + n * 1.5) % 30).toFixed(6)} 20 20`);
    }
    const inp = join(tmp, "rodfirst.lammpstrj");
    writeFileSync(inp, rows.join("\n") + "\n");
    const r = run("python3", ["-B", R, inp, "-o", join(tmp, "outfirst")]);
    const notes = r.err.split("\n").filter((l) => l.includes("does not hold all its atoms"));
    assert(r.code === 0 && /TRAJECTORY .*: 3 frames/.test(r.out) && /SIZE 11 atoms: 1 molecules, Rg 4\.7434/.test(r.out) && notes.length === 1 && /frame 1 /.test(notes[0]),
      `exit ${r.code}: ${r.out.slice(-300)} ${r.err.slice(-300)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
