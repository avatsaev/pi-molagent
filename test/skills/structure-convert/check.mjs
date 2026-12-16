// structure-convert: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, mkdirSync, rmSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, readMol2, skillDir } from "../lib.mjs";

const SCRIPTS = join(skillDir("structure-convert"), "scripts");
const CONVERT = join(SCRIPTS, "convert.py");
const PS = fixture("ps.mol2");
// No batch job may start from a check: without a config, any OpenBabel route stops with exit 4.
const NO_JOBS = { MOLAGENT_EFFECTIVE_CONFIG: "/nonexistent/molagent-checks-start-no-jobs.json" };
// -B: no __pycache__ is written into the package
const convert = (args) => run("python3", ["-B", CONVERT, ...args], NO_JOBS);
const tmp = tempDir("structure-convert");
const put = (name, text) => { const p = join(tmp, name); writeFileSync(p, text); return p; };
const lines = (path) => readFileSync(path, "utf8").split("\n");

try {
  check("structure-convert-1", "1c35: the mainstream formats are written built in, without OpenBabel, and checked", () => {
    for (const ext of ["pdb", "xyz", "sdf", "mol", "mmcif", "cif", "extxyz", "gro", "data", "vasp"]) {
      const r = convert([PS, join(tmp, `ps.${ext}`)]);
      assert(r.code === 0 && r.out.includes("ROUTE=builtin") && r.out.includes("VERDICT=PASS"),
        `${ext}: exit ${r.code} ${r.out.slice(-200)} ${r.err.slice(-200)}`);
    }
  });
  check("structure-convert-2", "8cf8: --template takes the positions from the input and everything else from the template", () => {
    const mono = readMol2(PS);
    const xyz = put("shifted.xyz", `${mono.atoms.length}\nshifted by 0.25 A in x\n` + mono.atoms.map(a =>
      `${a.type.split(".")[0]} ${(a.x + 0.25).toFixed(6)} ${a.y.toFixed(6)} ${a.z.toFixed(6)}`).join("\n") + "\n");
    const out = join(tmp, "templated.mol2");
    const r = convert([xyz, out, "--template", PS]);
    assert(r.code === 0 && r.out.includes("VERDICT=PASS"), `exit ${r.code} ${r.out.slice(-200)} ${r.err.slice(-200)}`);
    const got = readMol2(out);
    mono.atoms.forEach((a, k) => {
      const b = got.atoms[k];
      assert(b.name === a.name && b.type === a.type && b.q === a.q && b.resid === a.resid, `atom ${a.id}: fields differ`);
      assert(Math.abs(b.x - a.x - 0.25) < 1e-3 && Math.abs(b.y - a.y) < 1e-3 && Math.abs(b.z - a.z) < 1e-3,
        `atom ${a.id}: position not from the input`);
    });
    assert(got.bonds.length === mono.bonds.length && got.bonds.every((b, k) =>
      b.a === mono.bonds[k].a && b.b === mono.bonds[k].b && b.order === mono.bonds[k].order), "bonds differ");
  });
  check("structure-convert-3", "feaf: every partial charge reads back equal in mol2, data, dump and extxyz; a rounded charge fails the check", () => {
    const qs = ["0.1166667", "-0.6123456789", "0.00000015", "0.0544444", "0.0412343789", "0.39999999"];
    const els = ["C", "O", "H", "H", "H", "H"];
    const inp = put("q.mol2", ["@<TRIPOS>MOLECULE", "charges", " 6 5 0 0 0", "SMALL", "USER_CHARGES", "", "@<TRIPOS>ATOM",
      ...els.map((e, k) => `${k + 1} ${e}${k + 1} ${k}.0 0.5 0.0 ${e === "C" ? "C.3" : e === "O" ? "O.3" : "H"} 1 MOL ${qs[k]}`),
      "@<TRIPOS>BOND", "1 1 2 1", "2 1 3 1", "3 1 4 1", "4 1 5 1", "5 2 6 1", ""].join("\n"));
    const parsers = {
      mol2: (p) => readMol2(p).atoms.map(a => a.q),
      data: (p) => { const L = lines(p); const k = L.findIndex(l => l.startsWith("Atoms")); return L.slice(k + 2, k + 8).map(l => +l.trim().split(/\s+/)[3]); },
      lammpstrj: (p) => { const L = lines(p); const k = L.findIndex(l => l.startsWith("ITEM: ATOMS")); return L.slice(k + 1, k + 7).map(l => +l.split(/\s+/)[4]); },
      extxyz: (p) => lines(p).slice(2, 8).map(l => +l.trim().split(/\s+/)[4]),
    };
    for (const [ext, parse] of Object.entries(parsers)) {
      const out = join(tmp, `q_out.${ext}`);
      const r = convert([inp, out]);
      assert(r.code === 0 && r.out.includes("VERDICT=PASS"), `${ext}: exit ${r.code} ${r.err.slice(-200)}`);
      const got = parse(out);
      qs.forEach((q, k) => assert(got[k] === Number(q), `${ext}: atom ${k + 1} charge ${got[k]}, input ${q}`));
    }
    const code = [
      "import sys", `sys.path.insert(0, ${JSON.stringify(SCRIPTS)})`, "from molio.model import Atom, Structure, compare",
      "w, g = Structure(), Structure()", "w.atoms, g.atoms = [Atom('C', 0, 0, 0)], [Atom('C', 0, 0, 0)]",
      "w.atoms[0].q, g.atoms[0].q = 0.1166667, 0.1167", "print('BAD' if compare(w, g, {'charges'}, 1e-4) else 'PASSED')"].join("\n");
    const c = run("python3", ["-B", "-c", code]);
    assert(c.out.trim() === "BAD", `the read-back check passes a charge rounded to 4 decimals: ${c.out} ${c.err.slice(-200)}`);
  });
  const ETHANE = (masses, ids = [1, 2, 3, 4, 5, 6, 7, 8]) => [
    "ethane", "", "8 atoms", "7 bonds", "2 atom types", "1 bond types", "",
    "0 20 xlo xhi", "0 20 ylo yhi", "0 20 zlo zhi", "", "Masses", "", ...masses, "", "Atoms # full", "",
    ...[[1, 10.0, 10.0, 10.0], [1, 11.54, 10.0, 10.0], [2, 9.64, 11.03, 10.0], [2, 9.64, 9.49, 10.89], [2, 9.64, 9.49, 9.11],
        [2, 11.9, 10.51, 10.89], [2, 11.9, 10.51, 9.11], [2, 11.9, 8.97, 10.0]].map(([t, x, y, z], k) =>
      `${ids[k]} 1 ${t} 0.0 ${x} ${y} ${z}`),
    "", "Bonds", "", ...[[1, 2], [1, 3], [1, 4], [1, 5], [2, 6], [2, 7], [2, 8]].map(([i, j], k) =>
      `${k + 1} 1 ${ids[i - 1]} ${ids[j - 1]}`), ""].join("\n");
  check("structure-convert-4", "fc35: a LAMMPS data file written as .mol2 says that its bonds have no orders", () => {
    const r = convert([put("ethane.data", ETHANE(["1 12.011", "2 1.008"])), join(tmp, "ethane.mol2")]);
    const lost = (r.out.match(/^LOST=.*$/m) || [""])[0];
    assert(r.code === 0 && lost.includes("bond orders (none in the input; written as un)"), `exit ${r.code} ${lost} ${r.err.slice(-200)}`);
    assert(readMol2(join(tmp, "ethane.mol2")).atoms.map(a => a.type).join(" ") === "C C H H H H H H", "atom types are not the elements");
  });
  check("structure-convert-5", "91c3: a mol2 with an empty name line is read by line position", () => {
    const L = lines(PS);
    L[1] = "";
    L[4] = "NO_CHARGES";
    const r = convert([put("noname.mol2", L.join("\n")), join(tmp, "noname_out.mol2")]);
    const out = lines(join(tmp, "noname_out.mol2"));
    assert(r.code === 0 && !/^KEPT=.*partial charges/m.test(r.out), `exit ${r.code}: ${r.out.slice(0, 300)}`);
    assert(out[1] === "molecule" && out[4] === "NO_CHARGES", `header written: ${out.slice(1, 5).join(" | ")}`);
  });
  check("structure-convert-6", "22de: a united-atom CH2 or CH4 mass asks the user, unless a comment names the element; other loose masses do not", () => {
    const ua = (mass, cmt = "") => ["united atom", "", "2 atoms", "1 atom types", "", "0 20 xlo xhi", "0 20 ylo yhi", "0 20 zlo zhi", "",
      "Masses", "", `1 ${mass}${cmt}`, "", "Atoms # full", "", "1 1 1 0.0 5.0 5.0 5.0", "2 1 1 0.0 6.53 5.0 5.0", ""].join("\n");
    for (const m of ["14.027", "16.043"]) {
      const r = convert([put(`ua${m}.data`, ua(m)), join(tmp, `ua${m}.xyz`)]);
      assert(r.code === 10 && new RegExp(`^NEED: .*mass ${m.replace(".", "\\.")}, that of CH${m === "14.027" ? 2 : 4}\\)`, "m").test(r.out), `${m}: exit ${r.code} ${r.out.slice(-300)}`);
    }
    const n = convert([put("ua_c.data", ua("14.027", " # C")), join(tmp, "ua_c.xyz")]);
    assert(n.code === 0 && lines(join(tmp, "ua_c.xyz"))[2].startsWith("C "), `with # C: exit ${n.code} ${n.out.slice(-300)}`);
    for (const [m, el] of [["12.0", "C"], ["65.39", "Zn"]]) {
      const r = convert([put(`aa${m}.data`, ua(m)), join(tmp, `aa${m}.xyz`)]);
      assert(r.code === 0 && r.out.includes(`taken as ${el}, the nearest standard mass`) && lines(join(tmp, `aa${m}.xyz`))[2].startsWith(`${el} `),
        `${m}: exit ${r.code} ${r.out.slice(-300)}`);
    }
  });
  check("structure-convert-7", "5852: a united-atom CH2 mass in a dump asks the user; other dump masses do not", () => {
    const dump = (m) => put(`m${m}.lammpstrj`, ["ITEM: TIMESTEP", "0", "ITEM: NUMBER OF ATOMS", "2", "ITEM: BOX BOUNDS pp pp pp", "0 20", "0 20", "0 20",
      "ITEM: ATOMS id type mass x y z", `1 1 ${m} 5.0 5.0 5.0`, `2 1 ${m} 6.53 5.0 5.0`, ""].join("\n"));
    const r = convert([dump("14.027"), join(tmp, "m1.xyz")]);
    assert(r.code === 10 && /^NEED: .*mass 14\.027 \(that of CH2\) is written as N/m.test(r.out), `14.027: exit ${r.code} ${r.out.slice(-300)}`);
    for (const [m, el] of [["12.011", "C"], ["12.0", "C"], ["65.39", "Zn"]]) {
      const c = convert([dump(m), join(tmp, `m${m}.xyz`)]);
      assert(c.code === 0 && lines(join(tmp, `m${m}.xyz`))[2].startsWith(`${el} `), `${m}: exit ${c.code} ${c.out.slice(-300)}`);
    }
  });
  check("structure-convert-8", "b257: a mol2 that keeps atom ids other than 1..N says so", () => {
    const r = convert([put("ids.data", ETHANE(["1 12.011", "2 1.008"], [101, 102, 103, 104, 105, 106, 107, 108])), join(tmp, "ids.mol2")]);
    assert(r.code === 0 && /^NOTE=the mol2 keeps the input's atom ids \(101 to 108/m.test(r.out), `exit ${r.code} ${r.out.slice(-400)}`);
    assert(readMol2(join(tmp, "ids.mol2")).atoms.map(a => a.id).join(" ") === "101 102 103 104 105 106 107 108", "ids not kept");
  });
  const WATER = [["O", 0.0, 0.0, 0.1173], ["H", 0.0, 0.7572, -0.4692], ["H", 0.0, -0.7572, -0.4692]];
  const moved = (k) => WATER.map(([e, x, y, z], i) => [e, x, y + 0.01 * k * (i + 1), z]);
  check("structure-convert-9", "1687 (1c35): a Gaussian log and an ORCA output are read built in, frame by frame", () => {
    const block = (k) => ["                          Input orientation:", " " + "-".repeat(69),
      " Center     Atomic      Atomic             Coordinates (Angstroms)", " Number     Number       Type             X           Y           Z",
      " " + "-".repeat(69), ...moved(k).map(([e, x, y, z], i) =>
        `      ${i + 1}          ${e === "O" ? 8 : 1}           0     ${x.toFixed(6).padStart(10)}  ${y.toFixed(6).padStart(10)}  ${z.toFixed(6).padStart(10)}`),
      " " + "-".repeat(69)];
    const log = put("w.log", [" Entering Gaussian System, Link 0=g16", " Charge =  0 Multiplicity = 1", ...block(1), " SCF Done", ...block(2),
      " Normal termination of Gaussian 16", ""].join("\n"));
    const orca = put("w.out", ["                                 * O   R   C   A *", "",
      "---------------------------------", "CARTESIAN COORDINATES (ANGSTROEM)", "---------------------------------",
      ...moved(1).map(([e, x, y, z]) => `  ${e}  ${x.toFixed(6)}  ${y.toFixed(6)}  ${z.toFixed(6)}`), "",
      "---------------------------------", "CARTESIAN COORDINATES (ANGSTROEM)", "---------------------------------",
      ...moved(2).map(([e, x, y, z]) => `  ${e}  ${x.toFixed(6)}  ${y.toFixed(6)}  ${z.toFixed(6)}`), "",
      "                             ****ORCA TERMINATED NORMALLY****", ""].join("\n"));
    for (const [src, name] of [[log, "gaussian-output"], [orca, "orca-output"]]) {
      for (const k of [1, 2]) {
        const out = join(tmp, `${name}_${k}.xyz`);
        const r = convert([src, out, "--frame", String(k)]);
        assert(r.code === 0 && r.out.includes("ROUTE=builtin") && r.out.includes(`FROM=${name}`) && r.out.includes(`FRAME=${k} of 2`),
          `${name} frame ${k}: exit ${r.code} ${r.out.slice(0, 200)} ${r.err.slice(-200)}`);
        lines(out).slice(2, 5).forEach((l, i) => {
          const p = l.trim().split(/\s+/);
          const [e, x, y, z] = moved(k)[i];
          assert(p[0] === e && Math.abs(+p[1] - x) < 1e-6 && Math.abs(+p[2] - y) < 1e-6 && Math.abs(+p[3] - z) < 1e-6,
            `${name} frame ${k} atom ${i + 1}: ${l}`);
        });
      }
    }
  });
  check("structure-convert-10", "1687 (8cf8): positions from a dump into a .data template keep every other line of the template", () => {
    const tpl = put("ff.data", ["water with a force field", "", "3 atoms", "2 bonds", "1 angles", "2 atom types", "1 bond types", "1 angle types", "",
      "0 10 xlo xhi", "0 10 ylo yhi", "0 10 zlo zhi", "", "Masses", "", "1 15.999 # O", "2 1.008 # H", "", "Pair Coeffs # lj/cut/coul/long", "",
      "1 0.1554 3.1655", "2 0.0 0.0", "", "Bond Coeffs # harmonic", "", "1 450.0 0.9572", "", "Angle Coeffs # harmonic", "", "1 55.0 104.52", "",
      "Atoms # full", "", ...WATER.map(([e, x, y, z], i) => `${i + 1} 1 ${e === "O" ? 1 : 2} ${e === "O" ? -0.8476 : 0.4238} ${x + 5} ${y + 5} ${z + 5}`),
      "", "Bonds", "", "1 1 1 2", "2 1 1 3", "", "Angles", "", "1 1 2 1 3", ""].join("\n"));
    const dump = put("w.lammpstrj", ["ITEM: TIMESTEP", "100", "ITEM: NUMBER OF ATOMS", "3", "ITEM: BOX BOUNDS pp pp pp", "0 10", "0 10", "0 10",
      "ITEM: ATOMS id type x y z", ...moved(3).map(([e, x, y, z], i) => `${i + 1} ${e === "O" ? 1 : 2} ${x + 5} ${y + 5} ${z + 5}`), ""].join("\n"));
    const out = join(tmp, "ff_new.data");
    const r = convert([dump, out, "--template", tpl]);
    assert(r.code === 0 && r.out.includes("VERDICT=PASS"), `exit ${r.code} ${r.out.slice(-300)} ${r.err.slice(-200)}`);
    const a = lines(tpl), b = lines(out);
    assert(a.length === b.length, `${a.length} lines in the template, ${b.length} written`);
    const at = a.findIndex(l => l.startsWith("Atoms"));
    a.forEach((l, k) => {
      if (k > at + 1 && k <= at + 4) {
        const p = b[k].trim().split(/\s+/), q = l.trim().split(/\s+/);
        const [, x, y, z] = moved(3)[k - at - 2];
        assert(p.slice(0, 4).join(" ") === q.slice(0, 4).join(" ") && Math.abs(+p[4] - x - 5) < 1e-6 && Math.abs(+p[5] - y - 5) < 1e-6
          && Math.abs(+p[6] - z - 5) < 1e-6, `atom line ${b[k]}`);
      } else if (/(xlo xhi|ylo yhi|zlo zhi)$/.test(l)) {
        // the box comes from the dump, which has the template's box
        const p = b[k].trim().split(/\s+/), q = l.trim().split(/\s+/);
        assert(+p[0] === +q[0] && +p[1] === +q[1] && p.slice(2).join(" ") === q.slice(2).join(" "), `box line ${l} -> ${b[k]}`);
      } else {
        assert(b[k] === l, `line ${k + 1} changed: ${l} -> ${b[k]}`);
      }
    });
  });
  check("structure-convert-11", "8878: --bonds guess keeps the input's bonds when OpenBabel finds the same, and names the ones it does not", () => {
    const pdb = join(tmp, "ps_g.pdb");
    assert(convert([PS, pdb]).code === 0, "ps.mol2 -> pdb failed");
    const mono = readMol2(PS);
    // the job folder of a finished OpenBabel bond guess, with the guessed bonds given
    const finished = (name, bonds) => {
      const out = join(tmp, name);
      const jd = join(tmp, `.${name}.convert`);
      mkdirSync(jd);
      writeFileSync(join(jd, "job.json"), JSON.stringify({ mode: "guess", input: pdb, output: out, frame: -1, padding: 20,
        fill: false, template: null, bonds: "guess", from: "pdb", to: "mol2", ext: "mol2" }));
      writeFileSync(join(jd, "exit_code"), "0\n");
      writeFileSync(join(jd, "job.log"), "1 molecule converted\n");
      writeFileSync(join(jd, "guess.mol2"), ["@<TRIPOS>MOLECULE", "ps", ` ${mono.atoms.length} ${bonds.length} 0 0 0`, "SMALL", "NO_CHARGES", "",
        "@<TRIPOS>ATOM", ...mono.atoms.map(a => `${a.id} ${a.name} ${a.x} ${a.y} ${a.z} ${a.type} 1 UNL1`),
        "@<TRIPOS>BOND", ...bonds.map((b, k) => `${k + 1} ${b.a} ${b.b} ${b.order}`), ""].join("\n"));
      return [out, run("python3", ["-B", CONVERT, "status", out], NO_JOBS)];
    };
    const [same, r1] = finished("ps_same.mol2", [...mono.bonds].reverse());
    assert(r1.code === 10 && r1.out.includes("its bonds are the input's"), `same bonds: exit ${r1.code} ${r1.out.slice(-300)} ${r1.err.slice(-200)}`);
    // the pdb's own bonds, in its order, as a conversion without a guess writes them
    assert(convert([pdb, join(tmp, "ps_plain.mol2")]).code === 0, "pdb -> mol2 failed");
    const want = readMol2(join(tmp, "ps_plain.mol2")).bonds.map(b => `${b.a}-${b.b}`).join(" ");
    const got = readMol2(same).bonds.map(b => `${b.a}-${b.b}`).join(" ");
    assert(got === want, `bonds not in the input's order: ${got}`);
    const [, r2] = finished("ps_less.mol2", mono.bonds.filter(b => !["1-2", "3-4"].includes(`${b.a}-${b.b}`)));
    assert(r2.code === 10 && /2 of the input's 18 bonds are missing \(1-2 3-4\)/.test(r2.out), `fewer bonds: exit ${r2.code} ${r2.out.slice(-400)}`);
  });
  check("structure-convert-13", "--bonds guess on a pdb takes OpenBabel's orders from the pdb itself when they keep the pdb's bonds, else from the copy", () => {
    const pdb = join(tmp, "ps_own.pdb");
    assert(convert([PS, pdb]).code === 0, "ps.mol2 -> pdb failed");
    const mono = readMol2(PS);
    const mol2 = (bonds) => ["@<TRIPOS>MOLECULE", "ps", ` ${mono.atoms.length} ${bonds.length} 0 0 0`, "SMALL", "NO_CHARGES", "",
      "@<TRIPOS>ATOM", ...mono.atoms.map(a => `${a.id} ${a.name} ${a.x} ${a.y} ${a.z} ${a.type} 1 UNL1`),
      "@<TRIPOS>BOND", ...bonds.map((b, k) => `${k + 1} ${b.a} ${b.b} ${b.order}`), ""].join("\n");
    const finished = (name, copyBonds, ownBonds) => {
      const out = join(tmp, name);
      const jd = join(tmp, `.${name}.convert`);
      mkdirSync(jd);
      writeFileSync(join(jd, "job.json"), JSON.stringify({ mode: "guess", input: pdb, output: out, frame: -1, padding: 20,
        fill: false, template: null, bonds: "guess", from: "pdb", to: "mol2", ext: "mol2" }));
      writeFileSync(join(jd, "exit_code"), "0\n");
      writeFileSync(join(jd, "job.log"), "1 molecule converted\n");
      writeFileSync(join(jd, "guess.mol2"), mol2(copyBonds));
      if (ownBonds) writeFileSync(join(jd, "guess_own.mol2"), mol2(ownBonds));
      const r = run("python3", ["-B", CONVERT, "status", out], NO_JOBS);
      return [r, Object.fromEntries(readMol2(out).bonds.map(b => [`${Math.min(b.a, b.b)}-${Math.max(b.a, b.b)}`, b.order]))];
    };
    const key = (b) => `${Math.min(b.a, b.b)}-${Math.max(b.a, b.b)}`;
    const copy = mono.bonds.map(b => ({ ...b, order: "1" }));          // the copy without CONECT orders: all single
    const [r1, o1] = finished("ps_own.mol2", copy, mono.bonds);          // the pdb's own guess keeps the Kekule orders
    assert(r1.code === 10, `exit ${r1.code} ${r1.out.slice(-300)} ${r1.err.slice(-300)}`);
    assert(mono.bonds.every(b => o1[key(b)] === b.order), "the orders of the pdb's own guess were not used");
    const [r2, o2] = finished("ps_copy.mol2", copy, mono.bonds.slice(1)); // the own guess lacks a bond: the copy's orders stay
    assert(r2.code === 10 && Object.values(o2).every(o => o === "1"), `own guess without all bonds was used: ${JSON.stringify(o2)}`);
  });
  check("structure-convert-12", "molio.lammps_full: a data file with type labels, a tilted box, class2 terms and velocities reads back equal; a broken file is refused", () => {
    const data = `full file

4 atoms
3 bonds
2 angles
1 dihedrals
1 impropers

2 atom types
1 bond types
1 angle types
1 dihedral types
1 improper types

0.0 20.0 xlo xhi
0.0 20.0 ylo yhi
0.0 20.0 zlo zhi
2.5 -1.0 0.5 xy xz yz

Atom Type Labels

1 c3
2 h1

Masses

1 12.011 # C
2 1.008 # H

Pair Coeffs # lj/cut/coul/long

1 0.066 3.5
2 0.03 2.5

Bond Coeffs # harmonic

1 340.0 1.09

Angle Coeffs # harmonic

1 33.0 107.8

BondBond Coeffs

1 0.0 1.5 1.5

Dihedral Coeffs # opls

1 0.0 0.0 0.3 0.0

Improper Coeffs # harmonic

1 1.1 180.0

Atoms # full

1 1 c3 -0.180001234567 1.0 2.0 3.0 0 0 1 # C1
2 1 h1 0.06 1.5 2.9 3.1 0 0 1
3 1 h1 0.06 0.1 2.2 2.4 -1 0 1
4 1 h1 0.060001234567 1.1 1.0 3.4 0 0 1

Velocities

1 0.001 0.0 -0.002
2 0.0 0.0 0.0
3 0.0 0.0 0.0
4 0.0 0.0 0.0

Bonds

1 1 1 2
2 1 1 3
3 1 1 4

Angles

1 1 2 1 3
2 1 3 1 4

Dihedrals

1 1 2 1 3 4

Impropers

1 1 1 2 3 4
`;
    const f = put("full.data", data);
    const py = `import sys; sys.path.insert(0, ${JSON.stringify(SCRIPTS)})
from molio import lammps_full as L
d = L.read(sys.argv[1]); L.write(d, sys.argv[2]); e = L.read(sys.argv[2])
key = lambda d: ([(a.id, a.mol, a.type, a.q, a.x, a.y, a.z, a.img, a.comment) for a in d.atoms], d.box, d.header,
                 {k: [ln.split() for ln in v[1]] for k, v in d.sections.items()})
assert key(d) == key(e), "round trip differs"
assert d.atoms[0].q == -0.180001234567 and d.atoms[0].comment == "C1" and d.atoms[2].img == (-1, 0, 1)
assert d.rows("Impropers") == [(1, "1", [1, 2, 3, 4], "")] and d.is_triclinic()
assert set(d.sections) >= {"Atom Type Labels", "BondBond Coeffs", "Velocities", "Dihedrals"}
for bad in (sys.argv[1].replace("full", "bad_angle"), sys.argv[1].replace("full", "short_dih")):
    try:
        L.read(bad); raise SystemExit("not refused: " + bad)
    except L.DataError:
        pass
print("OK")`;
    put("bad_angle.data", data.replace("2 1 3 1 4", "2 1 3 1 99"));
    put("short_dih.data", data.replace("1 1 2 1 3 4\n\nImpropers", "1 1 2 1 3\n\nImpropers"));
    const r = run("python3", ["-B", "-c", py, f, join(tmp, "back.data")]);
    assert(r.code === 0 && r.out.includes("OK"), `exit ${r.code}\n${r.out}${r.err}`);
  });
  check("structure-convert-14", "f4b9: a Gaussian input's connectivity table without geom=connectivity is read when it is one without doubt, with a note; a ModRedundant line is no table", () => {
    const atoms = "C 0.0 0.0 0.0\nH 0.63 0.63 0.63\nH -0.63 -0.63 0.63\nH -0.63 0.63 -0.63\nH 0.63 -0.63 -0.63\n";
    const table = put("conn.gjf", "#p opt b3lyp/6-31g(d)\n\nmethane\n\n0 1\n" + atoms + "\n 1 2 1.0 3 1.0 4 1.0 5 1.0\n 2\n 3\n 4\n 5\n\n");
    const modred = put("modred.gjf", "#p opt=modredundant b3lyp/6-31g(d)\n\nmethane\n\n0 1\n" + atoms + "\n1 2 F\n\n");
    const code = "import sys; sys.path.insert(0, sys.argv[1]); import molio; from molio import fmt_qc; "
      + "s = fmt_qc.read_gaussian_input(molio.read_text(sys.argv[2]), 1, sys.argv[2]); print(len(s.bonds), '|', '; '.join(s.notes))";
    const a = run("python3", ["-B", "-c", code, SCRIPTS, table]), b = run("python3", ["-B", "-c", code, SCRIPTS, modred]);
    assert(a.code === 0 && /^4 \| a connectivity table after the coordinates was read/.test(a.out), `table: ${a.out}${a.err}`);
    assert(b.code === 0 && /^0 \| $/m.test(b.out), `ModRedundant line read as bonds: ${b.out}${b.err}`);
  });
  check("structure-convert-15", "e5d6: a Gaussian input without its charge and multiplicity line keeps its first atom (the charge stays unknown); with the line, charge and multiplicity are read", () => {
    const atoms = "O 0.0 0.0 0.1173\nH 0.0 0.7572 -0.4692\nH 0.0 -0.7572 -0.4692\n";
    const nocm = put("nocm.com", "#p sp b3lyp/6-31g(d)\n\nwater\n\n" + atoms + "\n");
    const withcm = put("withcm.com", "#p sp b3lyp/6-31g(d)\n\nwater\n\n0 1\n" + atoms + "\n");
    const code = "import sys; sys.path.insert(0, sys.argv[1]); import molio; from molio import fmt_qc; "
      + "s = fmt_qc.read_gaussian_input(molio.read_text(sys.argv[2]), 1, sys.argv[2]); print(' '.join(a.el for a in s.atoms), s.charge, s.mult)";
    const a = run("python3", ["-B", "-c", code, SCRIPTS, nocm]), b = run("python3", ["-B", "-c", code, SCRIPTS, withcm]);
    assert(a.code === 0 && a.out.trim() === "O H H None None", `no charge line: ${a.out}${a.err}`);
    assert(b.code === 0 && b.out.trim() === "O H H 0 1", `with the line: ${b.out}${b.err}`);
  });
  check("structure-convert-16", "67c5: a Gaussian input atom with two options, H(Iso=2,Fragment=1), is read with its label as written; commas between coordinates still separate them", () => {
    const com = put("isocp.com", "#p sp b3lyp/6-31g(d) counterpoise=2\n\nwater dimer\n\n0 1 0 1 0 1\nO(Fragment=1) 0.0 0.0 0.1173\nH(Iso=2,Fragment=1) 0.0, 0.7572, -0.4692\nH(Fragment=1) 0.0 -0.7572 -0.4692\n\n");
    const code = "import sys; sys.path.insert(0, sys.argv[1]); import molio; from molio import fmt_qc; "
      + "s = fmt_qc.read_gaussian_input(molio.read_text(sys.argv[2]), 1, sys.argv[2]); print(len(s.atoms), s.atoms[1].name, s.atoms[1].y, s.atoms[1].z)";
    const r = run("python3", ["-B", "-c", code, SCRIPTS, com]);
    assert(r.code === 0 && r.out.trim() === "3 H(Iso=2,Fragment=1) 0.7572 -0.4692", `read: ${r.out}${r.err}`);
  });
  check("structure-convert-17", "44ae: a mol2 with a word in the substructure id column (RES) is read, its substructure and charge columns left out, with a note; a number there is read as before", () => {
    const head = "@<TRIPOS>MOLECULE\nchloroform\n5 4 0 0 0\nSMALL\nUSER_CHARGES\n\n@<TRIPOS>ATOM\n";
    const rows = [["C", "1.0000", "1.0000", "0.0000", "0.2599"], ["Cl", "-0.1400", "1.0000", "0.0000", "-0.0594"],
      ["Cl", "1.3790", "1.0000", "-1.0753", "-0.0594"], ["H", "1.3790", "1.9316", "0.5368", "-0.0817"],
      ["Cl", "1.3790", "0.0684", "0.5368", "-0.0594"]];
    const bonds = "@<TRIPOS>BOND\n1 2 1 1\n2 3 1 1\n3 4 1 1\n4 5 1 1\n";
    const word = put("res.mol2", head + rows.map((r, i) => `${i + 1} ${r[0]} ${r[1]} ${r[2]} ${r[3]} CHL2_${r[0]}11 RES ${r[4]}`).join("\n") + "\n" + bonds);
    const num = put("num.mol2", head + rows.map((r, i) => `${i + 1} ${r[0]} ${r[1]} ${r[2]} ${r[3]} ${r[0]} 1 RES ${r[4]}`).join("\n") + "\n" + bonds);
    const code = "import sys; sys.path.insert(0, sys.argv[1]); import molio; from molio import fmt_mol2; "
      + "s = molio.read(sys.argv[2], fmt_mol2); a = s.atoms[0]; "
      + "print(' '.join(x.el for x in s.atoms), len(s.bonds), a.resid, a.resname, a.q, 'charges' in s.carries, '|', '; '.join(s.notes))";
    const a = run("python3", ["-B", "-c", code, SCRIPTS, word]), b = run("python3", ["-B", "-c", code, SCRIPTS, num]);
    assert(a.code === 0 && a.out.startsWith("C Cl Cl H Cl 4 None None None False |")
      && a.out.includes("5 atom lines have a substructure id that is not a number"), `RES: exit ${a.code} ${a.out}${a.err}`);
    assert(b.code === 0 && b.out.trim() === "C Cl Cl H Cl 4 1 RES 0.2599 True |", `number: ${b.out}${b.err}`);
  });
  check("structure-convert-18", "a8fb: a SMILES input converted by OpenBabel gives VERDICT=UNCHECKED and keeps no positions; an xyz input read back the same still gives PASS", () => {
    const flat = "7\ntoluene\n" + Array(7).fill("C 0.0 0.0 0.0").join("\n") + "\n";
    const finished = (input, name) => {
      const out = join(tmp, name);
      const jd = join(tmp, `.${name}.convert`);
      mkdirSync(jd);
      writeFileSync(join(jd, "job.json"), JSON.stringify({ mode: "convert", input, output: out, frame: -1, padding: 20,
        fill: false, template: null, bonds: null, from: null, to: null, ext: "cml" }));
      writeFileSync(join(jd, "exit_code"), "0\n");
      writeFileSync(join(jd, "job.log"), "1 molecule converted\n");
      writeFileSync(join(jd, "reference.xyz"), flat);
      writeFileSync(join(jd, "readback.xyz"), flat);
      writeFileSync(out, "<molecule/>\n");
      return run("python3", ["-B", CONVERT, "status", out], NO_JOBS);
    };
    const smi = finished(put("toluene.smi", "Cc1ccccc1\n"), "toluene_smi.cml");
    assert(smi.code === 0 && /^VERDICT=UNCHECKED$/m.test(smi.out) && !/^KEPT=.*positions/m.test(smi.out)
      && /^ORDER=not checked: the input has no 3D positions$/m.test(smi.out), `smi: exit ${smi.code} ${smi.out}${smi.err}`);
    const xyz = finished(put("flat.xyz", flat), "flat_xyz.cml");
    assert(xyz.code === 0 && /^VERDICT=PASS$/m.test(xyz.out) && /^KEPT=elements, positions$/m.test(xyz.out), `xyz: exit ${xyz.code} ${xyz.out}${xyz.err}`);
  });
  const qc = (fn, path, extra = "") => run("python3", ["-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import molio; from molio import fmt_qc\n"
    + `try:\n    s = fmt_qc.${fn}(molio.read_text(sys.argv[2]), ${extra || "-1"}, sys.argv[2])\n`
    + "    print(len(s.atoms), ' '.join('%s %g %g %g' % (a.el, a.x, a.y, a.z) for a in s.atoms), '|', s.cell.vectors if s.cell else None, '|', '; '.join(s.notes))\n"
    + "except ValueError as e:\n    print('ValueError', e)", SCRIPTS, path]);
  check("structure-convert-19", "5474: a Gaussian input atom with a freeze code other than 0..-3 (-5, a rigid fragment) is read with its x, y, z; a positive integer and three numbers after the label (a Z-matrix line) is refused", () => {
    const rigid = put("rigid.com", "#p oniom(hf:amber) opt\n\nrigid fragment\n\n0 1\nC-CT -5 -1.069837 0.000277 -1.733411 L\nO-O 0 1.2 0.0 0.0 L\nH 1.0 2.0 3.0\n\n");
    const zmat = put("zmat.com", "#p hf/sto-3g opt\n\nZ-matrix after Cartesian atoms\n\n0 1\nC 0.0 0.0 0.0\nH 1 1.09 2 109.5 3 120.0\n\n");
    const a = qc("read_gaussian_input", rigid, "1"), b = qc("read_gaussian_input", zmat, "1");
    assert(a.code === 0 && a.out.startsWith("3 C -1.06984 0.000277 -1.73341 O 1.2 0 0 H 1 2 3 |"), `freeze -5: ${a.out}${a.err}`);
    assert(b.code === 0 && /^ValueError a Z-matrix or a line that is no Cartesian atom: H 1 1\.09 2 109\.5 3 120\.0/.test(b.out), `Z-matrix line: ${b.out}${b.err}`);
  });
  const DASH = " " + "-".repeat(69);
  const block = (head, rows) => [`                          ${head}`, DASH, " Center     Atomic      Atomic             Coordinates (Angstroms)",
    " Number     Number       Type             X           Y           Z", DASH,
    ...rows.map(([z, x, y, w], k) => `  ${String(k + 1).padStart(5)}  ${String(z).padStart(10)}           0     ${x.toFixed(6).padStart(10)}  ${y.toFixed(6).padStart(10)}  ${w.toFixed(6).padStart(10)}`), DASH];
  const water = (d) => [[8, d, 0.0, 0.1173], [1, d, 0.7572, -0.4692], [1, d, -0.7572, -0.4692]];
  check("structure-convert-20", "88ea: a Gaussian log's translation-vector rows (atomic number -2) are no atoms: three are the cell, one is a note", () => {
    const log3 = put("pbc3.log", [" Entering Gaussian System", " Charge =  0 Multiplicity = 1", ...block("Input orientation:",
      [...water(0), [-2, 3.85, 0, 0], [-2, 0, 3.85, 0], [-2, 0, 0, 3.85]]), " Normal termination of Gaussian 16", ""].join("\n"));
    const log1 = put("pbc1.log", [" Entering Gaussian System", " Charge =  0 Multiplicity = 1", ...block("Input orientation:",
      [...water(0), [-2, 2.5, 0, 0]]), " Normal termination of Gaussian 16", ""].join("\n"));
    const a = qc("read_gaussian_output", log3), b = qc("read_gaussian_output", log1);
    assert(a.code === 0 && a.out.trim().startsWith("3 O 0 0 0.1173") && a.out.includes("| [[3.85, 0.0, 0.0], [0.0, 3.85, 0.0], [0.0, 0.0, 3.85]] |"), `3 vectors: ${a.out}${a.err}`);
    assert(b.code === 0 && b.out.trim().startsWith("3 O") && b.out.includes("| None | the 1 translation vectors (1D periodic) are not kept"), `1 vector: ${b.out}${b.err}`);
  });
  check("structure-convert-21", "e883: the last geometry of a Gaussian log of several jobs is the last job's, of the kind it prints (its Z-Matrix block, not job 1's Input block); --frame 1 still counts the log's first kind", () => {
    const log = put("twojobs.log", [" Entering Gaussian System", " Initial command:", " Charge =  0 Multiplicity = 1", ...block("Input orientation:", water(0)),
      " Normal termination of Gaussian 16", " Initial command:", ...block("Z-Matrix orientation:", water(0.5)), " Normal termination of Gaussian 16", ""].join("\n"));
    const last = qc("read_gaussian_output", log), first = qc("read_gaussian_output", log, "1");
    assert(last.code === 0 && last.out.startsWith("3 O 0.5 0 0.1173") && last.out.includes("positions from the z-matrix orientation blocks"), `last: ${last.out}${last.err}`);
    assert(first.code === 0 && first.out.startsWith("3 O 0 0 0.1173"), `frame 1: ${first.out}${first.err}`);
  });
  check("structure-convert-22", "b395: a connectivity bond order written with a D exponent (1.0D0) is read, with geom=connectivity and without it", () => {
    const atoms = "C 0.0 0.0 0.0\nH 0.63 0.63 0.63\nH -0.63 -0.63 0.63\nH -0.63 0.63 -0.63\nH 0.63 -0.63 -0.63\n";
    const table = "\n 1 2 1.0D0 3 1.0D0 4 1.0D0 5 1.0D0\n 2\n 3\n 4\n 5\n\n";
    const withKw = put("dconn_kw.com", "#p opt b3lyp/6-31g(d) geom=connectivity\n\nmethane\n\n0 1\n" + atoms + table);
    const noKw = put("dconn.com", "#p opt b3lyp/6-31g(d)\n\nmethane\n\n0 1\n" + atoms + table);
    const code = "import sys; sys.path.insert(0, sys.argv[1]); import molio; from molio import fmt_qc\n"
      + "for p in sys.argv[2:]:\n    s = fmt_qc.read_gaussian_input(molio.read_text(p), 1, p); print(len(s.bonds), s.bonds[0])";
    const r = run("python3", ["-B", "-c", code, SCRIPTS, withKw, noKw]);
    assert(r.code === 0 && r.out.trim() === "4 (0, 1, '1')\n4 (0, 1, '1')", `exit ${r.code} ${r.out}${r.err}`);
  });
  check("structure-convert-23", "66cb: a Masses comment that spells an element far from the mass (12.0 # CA) gives the element of the mass; one near it (40.0 # CA) or a united-atom mass (15.035 # C) keeps the comment's", () => {
    const data = put("ff_comments.data", ["Masses with type-name comments", "", "3 atoms", "0 bonds", "3 atom types", "",
      "0.0 20.0 xlo xhi", "0.0 20.0 ylo yhi", "0.0 20.0 zlo zhi", "", "Masses", "", "1 12.0 # CA", "2 40.0 # CA", "3 15.035 # C", "",
      "Atoms # full", "", "1 1 1 0.0 1.0 1.0 1.0", "2 1 2 0.0 4.0 1.0 1.0", "3 1 3 0.0 7.0 1.0 1.0", ""].join("\n"));
    const out = join(tmp, "ff_comments.xyz");
    const r = convert([data, out]);
    assert(r.code === 0 && r.out.includes("VERDICT=PASS"), `exit ${r.code} ${r.out.slice(-300)} ${r.err.slice(-200)}`);
    const els = lines(out).slice(2, 5).map((l) => l.trim().split(/\s+/)[0]);
    assert(els.join(" ") === "C Ca C", `elements ${els.join(" ")}, want C Ca C`);
  });
  check("structure-convert-24", "a637: molio.stream reads a trajectory frame by frame; each frame equals molio.read(frame=k), count gives the frames, first/last/every pick them", () => {
    const frame = (step, xs) => ["ITEM: TIMESTEP", String(step), "ITEM: NUMBER OF ATOMS", "2", "ITEM: BOX BOUNDS pp pp pp",
      "0 10", "0 10", "0 10", "ITEM: ATOMS id type x y z ix iy iz", `2 1 ${xs[1]} 5 5 0 0 0`, `1 1 ${xs[0]} 5 5 1 0 -1`];
    const traj = put("t.lammpstrj", [...frame(0, [1, 2]), ...frame(100, [3, 4]), ...frame(200, [5, 6])].join("\n") + "\n");
    const code = [
      "import sys, json; sys.path.insert(0, sys.argv[1]); import molio; from molio import stream",
      "p = sys.argv[2]; f = molio.for_read(p)",
      "key = lambda s: [s.title, [(a.id, a.x, a.y, a.z, tuple(a.img)) for a in s.atoms], s.cell.vectors]",
      "got = list(stream.frames(p))",
      "print(json.dumps({'n': stream.count(p), 'k': [s.frame[0] for s in got],",
      "  'same': [key(s) == key(molio.read(p, f, s.frame[0])) for s in got],",
      "  'pick': [s.frame[0] for s in stream.frames(p, first=1, every=2)], 'x1': [s.atoms[0].x for s in got]}))"].join("\n");
    const r = run("python3", ["-B", "-c", code, SCRIPTS, traj]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const o = JSON.parse(r.out);
    assert(o.n === 3 && o.k.join() === "1,2,3", `count ${o.n}, frames ${o.k}`);
    assert(o.same.every(Boolean), `frames equal to molio.read: ${o.same}`);
    assert(o.pick.join() === "1,3" && o.x1.join() === "1,3,5", `first=1 every=2 gives ${o.pick}; atom 1 x ${o.x1}`);
  });

  check("structure-convert-25", "1cb7: a trajectory frame that does not hold all its atoms (cut off while written: last in the file, in a gzip file cut off, or before a restarted run's frames, also when the cut row runs into them) is left out with a NOTE; count agrees; dump_modify time and units lines are part of the frame after them", () => {
    const dumpFrame = (k, n = 4, tail = "") => {
      const L = ["ITEM: TIMESTEP", String(k * 100), "ITEM: NUMBER OF ATOMS", "4", "ITEM: BOX BOUNDS pp pp pp", "0 10", "0 10", "0 10", "ITEM: ATOMS id type x y z"];
      for (let i = 1; i <= n; i++) L.push(`${i} 1 ${i}.0 1.0 1.0`);
      if (tail) L.push(tail);
      return L.join("\n");
    };
    const xyzFrame = (k, n = 4) => ["4", `frame ${k}`, ...[1, 2, 3, 4].slice(0, n).map((i) => `C ${i}.0 1.0 1.0`)].join("\n");
    const groFrame = (k, n = 4) => [`frame ${k}`, "    4", ...[1, 2, 3, 4].slice(0, n).map((i) =>
      `${"1".padStart(5)}${"MOL".padEnd(5)}${"C".padStart(5)}${String(i).padStart(5)}${(i / 10).toFixed(3).padStart(8)}${"0.100".padStart(8)}${"0.100".padStart(8)}`),
      ...(n === 4 ? ["   1.00000   1.00000   1.00000"] : [])].join("\n");
    const files = [
      put("cutlast.lammpstrj", [dumpFrame(0), dumpFrame(1), dumpFrame(2, 2, "3 1 3.0 1.")].join("\n")),
      put("cutmid.lammpstrj", [dumpFrame(0), dumpFrame(1, 2), dumpFrame(1), dumpFrame(2)].join("\n") + "\n"),
      put("glued.lammpstrj", [dumpFrame(0), dumpFrame(1, 2, "3 1 3.0 1.") + dumpFrame(1), dumpFrame(2)].join("\n") + "\n"),
      put("timed.lammpstrj", ["ITEM: UNITS", "real", ...[0, 1, 2].map((k) => `ITEM: TIME\n${k / 10}\n${dumpFrame(k)}`)].join("\n") + "\n"),
      put("cutlast.xyz", [xyzFrame(1), xyzFrame(2), xyzFrame(3, 2)].join("\n") + "\n"),
      put("cutlast.gro", [groFrame(1), groFrame(2), groFrame(3, 2)].join("\n") + "\n"),
    ];
    const py = ["import sys", "sys.path.insert(0, sys.argv[1])", "from molio import stream", "for p in sys.argv[2:]:", "    try:",
      "        print(p.rsplit('/', 1)[1], [(s.frame[0], len(s.atoms)) for s in stream.frames(p)], stream.count(p))",
      "    except ValueError as e:", "        print(p.rsplit('/', 1)[1], 'ERROR', e)"].join("\n");
    // a gzip file cut off while written, of varied numbers (compressed evenly): its whole frames, then one cut
    const big = [];
    for (let k = 0; k < 10; k++) {
      big.push("ITEM: TIMESTEP", String(k * 100), "ITEM: NUMBER OF ATOMS", "50", "ITEM: BOX BOUNDS pp pp pp", "0 10", "0 10", "0 10", "ITEM: ATOMS id type x y z");
      for (let i = 1; i <= 50; i++) big.push(`${i} 1 ${(((i * 7919 + k * 104729) % 10007) / 1000.7).toFixed(6)} ${(((i * 6271 + k * 7) % 9973) / 997.3).toFixed(6)} 1.0`);
    }
    const gz = join(tmp, "cut.lammpstrj.gz");
    const zipped = gzipSync(big.join("\n") + "\n");
    writeFileSync(gz, zipped.subarray(0, Math.floor(zipped.length * 0.85)));
    files.push(gz);
    const r = run("python3", ["-B", "-c", py, SCRIPTS, ...files]);
    const want = ["cutlast.lammpstrj [(1, 4), (2, 4)] 2", "cutmid.lammpstrj [(1, 4), (3, 4), (4, 4)] 3", "glued.lammpstrj [(1, 4), (3, 4), (4, 4)] 3",
      "timed.lammpstrj [(1, 4), (2, 4), (3, 4)] 3", "cutlast.xyz [(1, 4), (2, 4)] 2", "cutlast.gro [(1, 4), (2, 4)] 2"];
    const out = r.out.trim().split("\n");
    assert(r.code === 0 && out.slice(0, 6).join("\n") === want.join("\n"), `exit ${r.code}\n${r.out}\n${r.err.slice(-400)}`);
    const g = /^cut\.lammpstrj\.gz \[(.*)\] (\d+)$/.exec(out[6] || "");
    const n = g ? Number(g[2]) : 0;
    assert(g && n >= 3 && g[1] === Array.from({ length: n }, (_, k) => `(${k + 1}, 50)`).join(", "), `gz: ${out[6]}`);
    for (const [f, k] of [["cutlast.lammpstrj", 3], ["cutmid.lammpstrj", 2], ["glued.lammpstrj", 2], ["cutlast.xyz", 3], ["cutlast.gro", 3], ["cut.lammpstrj.gz", n + 1]])
      assert(r.err.includes(`NOTE: ${join(tmp, f)}: frame ${k} does not hold all its atoms`), `no NOTE for ${f} frame ${k}: ${r.err}`);
    assert(!/timed\.lammpstrj: frame/.test(r.err), `a NOTE for the timed dump: ${r.err}`);
  });

  check("structure-convert-26", "e501: an xyz or gro frame cut off inside the file (a restarted run's frames after it) is left out with one NOTE; the frames after it are read", () => {
    const xyzFrame = (k, n = 4) => ["4", `frame ${k}`, ...[1, 2, 3, 4].slice(0, n).map((i) => `C ${i}.0 1.0 1.0`)].join("\n");
    const groFrame = (k, n = 4) => [`frame ${k}`, "    4", ...[1, 2, 3, 4].slice(0, n).map((i) =>
      `${"1".padStart(5)}${"MOL".padEnd(5)}${"C".padStart(5)}${String(i).padStart(5)}${(i / 10).toFixed(3).padStart(8)}${"0.100".padStart(8)}${"0.100".padStart(8)}`),
      ...(n === 4 ? ["   1.00000   1.00000   1.00000"] : [])].join("\n");
    const files = [put("mid.xyz", [xyzFrame(1), xyzFrame(2, 2), xyzFrame(2), xyzFrame(3)].join("\n") + "\n"),
      put("mid.gro", [groFrame(1), groFrame(2, 2), groFrame(2), groFrame(3)].join("\n") + "\n")];
    const py = ["import sys", "sys.path.insert(0, sys.argv[1])", "from molio import stream", "for p in sys.argv[2:]:",
      "    print(p.rsplit('/', 1)[1], [(s.frame[0], len(s.atoms)) for s in stream.frames(p)], stream.count(p))"].join("\n");
    const r = run("python3", ["-B", "-c", py, SCRIPTS, ...files]);
    assert(r.code === 0 && r.out.trim() === "mid.xyz [(1, 4), (3, 4), (4, 4)] 3\nmid.gro [(1, 4), (3, 4), (4, 4)] 3", `exit ${r.code}\n${r.out}\n${r.err.slice(-400)}`);
    for (const f of ["mid.xyz", "mid.gro"]) {
      const notes = r.err.split("\n").filter((l) => l.startsWith(`NOTE: ${join(tmp, f)}:`));
      assert(notes.length === 1 && /frame 2 does not hold all its atoms/.test(notes[0]), `${f}: ${r.err}`);
    }
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
