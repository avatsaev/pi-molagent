// wrap-unwrap: one check per fixed problem of its scripts (the problem id is in each description).
import { writeFileSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const S = (f) => join(PKG, "skills", "wrap-unwrap", "scripts", f);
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
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
