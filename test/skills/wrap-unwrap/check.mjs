// wrap-unwrap: one check per fixed problem of its scripts (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = (f) => join(skillDir("wrap-unwrap"), "scripts", f);
// -B: no __pycache__ is written into the package (-I ignores PYTHONDONTWRITEBYTECODE)
const py = (args) => run("python3", ["-B", ...args]);
const tmp = tempDir("wrap-unwrap");
// Two bonded atoms on both sides of the x wall and a free atom; charges with 7 digits.
const DATA = [
  "wrap-unwrap check", "", "3 atoms", "1 bonds", "1 atom types", "1 bond types", "",
  "0.0 10.0 xlo xhi", "0.0 10.0 ylo yhi", "0.0 10.0 zlo zhi", "", "Masses", "", "1 12.011", "",
  "Atoms # full", "",
  "1 1 1 -0.1234567 9.5 5.0 5.0 0 0 0",
  "2 1 1 0.1234567 0.6 5.0 5.0 0 0 0",
  "3 2 1 0.0000001 5.0 5.0 5.0 0 0 0", "",
  "Bonds", "", "1 1 1 2", "",
].join("\n");
const atomLines = (path) => {
  const lines = readFileSync(path, "utf8").split("\n");
  const start = lines.findIndex((l) => l.startsWith("Atoms"));
  return lines.slice(start + 1).filter((l) => l.trim()).slice(0, 3).map((l) => l.trim().split(/\s+/));
};

try {
  check("wrap-unwrap-1", "8337: wrap.py and unwrap.py run in isolated mode (python3 -I)", () => {
    const inp = join(tmp, "iso.data");
    writeFileSync(inp, DATA);
    for (const s of ["wrap.py", "unwrap.py"]) {
      const r = run("python3", ["-I", "-B", S(s), inp, "-o", join(tmp, `iso_${s}.data`)]);
      assert(r.code === 0 && /WRAP done:/.test(r.out), `${s}: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    }
  });
  check("wrap-unwrap-2", "7e21: wrap and unwrap keep every charge exactly", () => {
    const inp = join(tmp, "q.data");
    writeFileSync(inp, DATA);
    const want = [-0.1234567, 0.1234567, 0.0000001];
    for (const s of ["wrap.py", "unwrap.py"]) {
      const out = join(tmp, `q_${s}.data`);
      const r = py([S(s), inp, "-o", out]);
      assert(r.code === 0, `${s}: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
      const got = atomLines(out).map((p) => Number(p[3]));
      assert(got.every((q, k) => q === want[k]), `${s}: charges ${got.join(" ")}, input ${want.join(" ")}`);
    }
  });
  check("wrap-unwrap-3", "ecda: the bond search finds the bond of an atom just below the box to a neighbour wrapped to the far side", () => {
    // a 4-atom chain at x = -3.4, -1.9, -0.3, 1.2 in a 30 A box; the first two are wrapped, as in a LAMMPS dump
    const inp = join(tmp, "dump.xyz");
    writeFileSync(inp, ['4', 'Lattice="30.0 0.0 0.0 0.0 30.0 0.0 0.0 0.0 30.0"',
      "C 26.6 15.0 15.0", "C 28.1 15.0 15.0", "C -0.3 15.0 15.0", "C 1.2 15.0 15.0", ""].join("\n"));
    const out = join(tmp, "dump_u.xyz");
    const r = py([S("unwrap.py"), inp, "-o", out]);
    assert(r.code === 0 && /\(xyz, 3 bonds\)/.test(r.out), `exit ${r.code}: ${r.out.trim()} ${r.err.trim().split("\n").pop()}`);
    const x = readFileSync(out, "utf8").split("\n").slice(2, 6).map((l) => Number(l.split(/\s+/)[1]));
    for (let k = 0; k < 3; k++) assert(Math.abs(x[k + 1] - x[k]) < 15, `bond ${k + 1}-${k + 2} spans ${Math.abs(x[k + 1] - x[k]).toFixed(2)} A`);
  });
  check("wrap-unwrap-4", "7fc2: a 4-character pdb atom name stays in columns 13-16", () => {
    const inp = join(tmp, "names.pdb");
    writeFileSync(inp, ["CRYST1   20.000   20.000   20.000  90.00  90.00  90.00 P 1           1",
      "HETATM    1 C101 RNG A   1       1.000   1.000  19.500  1.00  0.00           C",
      "HETATM    2  C2  RNG A   1       1.000   1.000   0.900  1.00  0.00           C",
      "CONECT    1    2", "CONECT    2    1", "END", ""].join("\n"));
    const out = join(tmp, "names_w.pdb");
    const r = py([S("wrap.py"), inp, "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const atomsOut = readFileSync(out, "utf8").split("\n").filter((l) => /^(ATOM  |HETATM)/.test(l));
    const names = atomsOut.map((l) => l.slice(12, 16));
    assert(names[0] === "C101" && names[1] === " C2 ", `columns 13-16: ${JSON.stringify(names)}`);
    assert(atomsOut.every((l) => l.slice(17, 20) === "RNG"), "residue name moved");
  });
  check("wrap-unwrap-5", "0214: wrap and unwrap keep PairIJ Coeffs and the class2 Coeffs sections", () => {
    const keep = ["PairIJ Coeffs", "1 1 0.066 3.5", "BondBond Coeffs", "1 3.5 1.53 1.53"];
    const inp = join(tmp, "ij.data");
    writeFileSync(inp, DATA.replace("Atoms # full", "PairIJ Coeffs\n\n1 1 0.066 3.5\n\nBondBond Coeffs\n\n1 3.5 1.53 1.53\n\nAtoms # full"));
    for (const s of ["wrap.py", "unwrap.py"]) {
      const out = join(tmp, `ij_${s}.data`);
      const r = py([S(s), inp, "-o", out]);
      assert(r.code === 0, `${s}: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
      const lines = readFileSync(out, "utf8").split("\n").map((l) => l.trim());
      const missing = keep.filter((k) => !lines.includes(k));
      assert(missing.length === 0, `${s}: missing ${JSON.stringify(missing)}`);
    }
  });
  check("wrap-unwrap-6", "4bbd: wrap and unwrap keep every mol2 charge exactly", () => {
    const inp = join(tmp, "q.mol2");
    writeFileSync(inp, ["@<TRIPOS>MOLECULE", "q7", "3 2 1 0 0", "SMALL", "USER_CHARGES", "", "@<TRIPOS>ATOM",
      "      1 C1        19.5000    5.0000    5.0000 C.3       1 MOL      -0.1234567",
      "      2 H1         0.4000    5.0000    5.0000 H         1 MOL       0.0617284",
      "      3 H2        18.5000    5.0000    5.0000 H         1 MOL       0.0617283",
      "@<TRIPOS>BOND", "     1     1     2 1", "     2     1     3 1", ""].join("\n"));
    const want = [-0.1234567, 0.0617284, 0.0617283];
    for (const s of ["wrap.py", "unwrap.py"]) {
      const out = join(tmp, `q_${s}.mol2`);
      const r = py([S(s), inp, "-o", out, "--box", "20,20,20"]);
      assert(r.code === 0, `${s}: exit ${r.code} ${r.err.trim().split("\n").pop()}`);
      const lines = readFileSync(out, "utf8").split("\n");
      const k = lines.indexOf("@<TRIPOS>ATOM");
      const got = lines.slice(k + 1, k + 4).map((l) => Number(l.trim().split(/\s+/)[8]));
      assert(got.every((q, i) => q === want[i]), `${s}: charges ${got.join(" ")}, input ${want.join(" ")}`);
    }
  });
  check("wrap-unwrap-7", "ebab: the bond search reads an upper-case pdb element (BR) as bromine", () => {
    const inp = join(tmp, "br.pdb");
    writeFileSync(inp, ["CRYST1   20.000   20.000   20.000  90.00  90.00  90.00 P 1           1",
      "HETATM    1  C1  LIG A   1      19.400  10.000  10.000  1.00  0.00           C",
      "HETATM    2 BR1  LIG A   1       1.340  10.000  10.000  1.00  0.00          BR", "END", ""].join("\n"));
    const out = join(tmp, "br_u.pdb");
    const r = py([S("unwrap.py"), inp, "-o", out]);
    assert(r.code === 0 && /\(pdb, 1 bonds\)/.test(r.out), `exit ${r.code}: ${r.out.trim()} ${r.err.trim().split("\n").pop()}`);
    const x = readFileSync(out, "utf8").split("\n").filter((l) => /^(ATOM  |HETATM)/.test(l)).map((l) => Number(l.slice(30, 38)));
    assert(Math.abs(x[1] - x[0]) < 10, `C-Br spans ${Math.abs(x[1] - x[0]).toFixed(2)} A`);
  });
  const pdbXyz = (path) => readFileSync(path, "utf8").split("\n").filter((l) => /^(ATOM  |HETATM)/.test(l))
    .map((l) => [30, 38, 46].map((c) => Number(l.slice(c, c + 8))));
  const dist = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
  const RING = [[1.39, 10, 10], [0.695, 11.204, 10], [19.305, 11.204, 10], [18.61, 10, 10], [19.305, 8.796, 10], [0.695, 8.796, 10]];
  const hetatm = (k, name, res, n, [x, y, z], el) =>
    `HETATM${String(k).padStart(5)} ${name.padEnd(4)} ${res} A${String(n).padStart(4)}    ${x.toFixed(3).padStart(8)}${y.toFixed(3).padStart(8)}${z.toFixed(3).padStart(8)}  1.00  0.00          ${el.padStart(2)}`;
  const ringConect = ["CONECT    1    2    6", "CONECT    2    1    3", "CONECT    3    2    4", "CONECT    4    3    5", "CONECT    5    4    6", "CONECT    6    1    5"];
  const CRYST = "CRYST1   20.000   20.000   20.000  90.00  90.00  90.00 P 1           1";
  check("wrap-unwrap-8", "5f41: unwrap makes whole the atoms of a pdb that are in none of its CONECT records", () => {
    // a ring across the x wall with CONECT for its C-C bonds only: its H and a 3-atom chain across the y wall have none
    const H = [[2.468, 10, 10], [1.234, 12.137, 10], [18.766, 12.137, 10], [17.532, 10, 10], [18.766, 7.863, 10], [1.234, 7.863, 10]];
    const inp = join(tmp, "partial.pdb");
    writeFileSync(inp, [CRYST, ...RING.map((p, k) => hetatm(k + 1, `C${k + 1}`, "BNZ", 1, p, "C")),
      ...H.map((p, k) => hetatm(k + 7, `H${k + 1}`, "BNZ", 1, p, "H")),
      hetatm(13, "C1", "PRO", 2, [10, 0.5, 5], "C"), hetatm(14, "C2", "PRO", 2, [10, 19.0, 5], "C"),
      hetatm(15, "C3", "PRO", 2, [10, 17.5, 5], "C"), ...ringConect, "END", ""].join("\n"));
    const out = join(tmp, "partial_u.pdb");
    const r = py([S("unwrap.py"), inp, "-o", out]);
    assert(r.code === 0 && /\(pdb, 14 bonds\)/.test(r.out), `exit ${r.code}: ${r.out.trim()} ${r.err.trim().split("\n").pop()}`);
    const x = pdbXyz(out);
    for (let k = 0; k < 6; k++) assert(dist(x[k], x[k + 6]) < 1.2, `C${k + 1}-H${k + 1} spans ${dist(x[k], x[k + 6]).toFixed(2)} A`);
    assert(dist(x[12], x[13]) < 2 && dist(x[13], x[14]) < 2, `chain bonds span ${dist(x[12], x[13]).toFixed(2)} and ${dist(x[13], x[14]).toFixed(2)} A`);
  });
  check("wrap-unwrap-9", "6460: an atom in no CONECT bond is bonded to its own residue or to atoms in no CONECT bond, not to a CONECT atom of another residue", () => {
    // water 2 touches ring C4 (O-C 1.5 A); water 3 lies across the z wall; only the ring has CONECT
    const inp = join(tmp, "water.pdb");
    writeFileSync(inp, [CRYST, ...RING.map((p, k) => hetatm(k + 1, `C${k + 1}`, "BNZ", 1, p, "C")),
      hetatm(7, "O", "HOH", 2, [17.11, 10, 10], "O"), hetatm(8, "H1", "HOH", 2, [16.524, 10.757, 10], "H"),
      hetatm(9, "H2", "HOH", 2, [16.524, 9.243, 10], "H"), hetatm(10, "O", "HOH", 3, [10, 10, 19.7], "O"),
      hetatm(11, "H1", "HOH", 3, [10.586, 10, 0.457], "H"), hetatm(12, "H2", "HOH", 3, [9.414, 10, 0.457], "H"),
      ...ringConect, "END", ""].join("\n"));
    const out = join(tmp, "water_u.pdb");
    const r = py([S("unwrap.py"), inp, "-o", out]);
    assert(r.code === 0 && /\(pdb, 10 bonds\)/.test(r.out), `exit ${r.code}: ${r.out.trim()} ${r.err.trim().split("\n").pop()}`);
    const x = pdbXyz(out);
    assert(Math.abs(x[6][0] - 17.11) < 1e-3, `water 2 moved from x 17.110 to ${x[6][0].toFixed(3)}`);
    for (const k of [10, 11]) assert(dist(x[9], x[k]) < 1.0, `water 3 O-H spans ${dist(x[9], x[k]).toFixed(2)} A`);
  });
  check("wrap-unwrap-10", "a459: a LAMMPS dump is wrapped and unwrapped frame by frame; unwrap follows a bond across the x wall without a jump, with the bonds of a data file", () => {
    const data = join(tmp, "traj.data");
    writeFileSync(data, DATA);
    // atom 1 at x 9.5, 9.9, 10.3 (written 0.3), atom 2 bonded 1.1 A ahead, written wrapped; atom 3 still
    const fr = (step, x1, x2) => ["ITEM: TIMESTEP", String(step), "ITEM: NUMBER OF ATOMS", "3", "ITEM: BOX BOUNDS pp pp pp",
      "0.0 10.0", "0.0 10.0", "0.0 10.0", "ITEM: ATOMS id type x y z", `1 1 ${x1} 5 5`, `2 1 ${x2} 5 5`, "3 1 5 5 5"];
    const inp = join(tmp, "t.lammpstrj");
    writeFileSync(inp, [...fr(10, 9.5, 0.6), ...fr(20, 9.9, 1.0), ...fr(30, 0.3, 1.4)].join("\n") + "\n");
    const xs = (path) => {
      const l = readFileSync(path, "utf8").split("\n");
      return [0, 1, 2].map((f) => [9, 10, 11].map((k) => Number(l[f * 12 + k].trim().split(/\s+/)[2])));
    };
    const u = join(tmp, "t_u.lammpstrj");
    let r = py([S("unwrap.py"), inp, "-o", u, "--topology", data]);
    assert(r.code === 0 && /\(trajectory, 3 frames, 3 atoms, 2 molecules/.test(r.out), `unwrap exit ${r.code}: ${r.out.trim()} ${r.err.trim().split("\n").pop()}`);
    const x = xs(u);
    assert(readFileSync(u, "utf8").split("\n")[1] === "10", "timestep 10 not kept");
    for (let f = 0; f < 3; f++) assert(Math.abs(Math.abs(x[f][1] - x[f][0]) - 1.1) < 1e-6, `frame ${f + 1}: bond spans ${Math.abs(x[f][1] - x[f][0]).toFixed(2)} A`);
    for (let f = 1; f < 3; f++) assert(Math.abs(x[f][0] - x[f - 1][0] - 0.4) < 1e-6, `atom 1 steps ${(x[f][0] - x[f - 1][0]).toFixed(2)} A into frame ${f + 1}`);
    const w = join(tmp, "t_w.lammpstrj");
    r = py([S("wrap.py"), u, "-o", w]);
    assert(r.code === 0 && /\(trajectory, 3 frames\)/.test(r.out), `wrap exit ${r.code}: ${r.out.trim()} ${r.err.trim().split("\n").pop()}`);
    const y = xs(w);
    assert(y.flat().every((v) => v >= 0 && v < 10), `wrapped x ${y.flat().join(" ")}`);
    assert(Math.abs(y[2][0] - 0.3) < 1e-6 && Math.abs(y[0][1] - 0.6) < 1e-6, `wrapped x ${y.flat().join(" ")}`);
  });
  check("wrap-unwrap-11", "a dump with unwrapped positions (xu, xsu) and image flags beside them is unwrapped as the same path with either alone", () => {
    const data = join(tmp, "flags.data");
    writeFileSync(data, DATA);
    // atoms 1 and 2, bonded, 1.1 A apart, move 1 A a frame through the x wall of a 10 A box; atom 3 still
    const run = (name, cols, row) => {
      const l = [];
      for (let f = 0; f < 4; f++) {
        l.push("ITEM: TIMESTEP", String(f), "ITEM: NUMBER OF ATOMS", "3", "ITEM: BOX BOUNDS pp pp pp", "0.0 10.0", "0.0 10.0", "0.0 10.0", `ITEM: ATOMS id type ${cols}`);
        [8.5 + f, 9.6 + f, 5].forEach((x, k) => l.push(`${k + 1} 1 ${row(x, Math.floor(x / 10))}`));
      }
      const inp = join(tmp, `${name}.lammpstrj`), out = join(tmp, `${name}_u.lammpstrj`);
      writeFileSync(inp, l.join("\n") + "\n");
      const r = py([S("unwrap.py"), inp, "-o", out, "--topology", data]);
      assert(r.code === 0, `${name}: exit ${r.code}: ${r.out.trim()} ${r.err.trim().split("\n").pop()}`);
      return readFileSync(out, "utf8");
    };
    const want = run("xu", "xu yu zu", (x) => `${x} 5 5`);
    assert(/^2 1 12\.60000000 /m.test(want), "atom 2 does not end at x 12.6");
    assert(run("x_ix", "x y z ix iy iz", (x, i) => `${x - 10 * i} 5 5 ${i} 0 0`) === want, "x with ix differs from xu alone");
    assert(run("xu_ix", "xu yu zu ix iy iz", (x, i) => `${x} 5 5 ${i} 0 0`) === want, "xu with ix differs from xu alone");
    assert(run("xsu_ix", "xsu ysu zsu ix iy iz", (x, i) => `${x / 10} 0.5 0.5 ${i} 0 0`) === want, "xsu with ix differs from xu alone");
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
