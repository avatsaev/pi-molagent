// merge-data: one check per fixed problem of its scripts (the problem id is in each description).
import { writeFileSync, readFileSync, existsSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report } from "../lib.mjs";

const MERGE = join(PKG, "skills", "merge-data", "scripts", "merge.py");
// -B: no __pycache__ is written into the package
const merge = (args) => run("python3", ["-B", MERGE, ...args]);
const tmp = tempDir("merge-data");
const last = (r) => (r.err.trim().split("\n").pop() || r.out.trim().split("\n").pop() || "");

// A: two 3-atom molecules (C, H, H) in a 10 A box, charges with 7 digits; molecule 2 crosses the x wall.
const aData = ({ lo = 0, flags = true, pairij = false } = {}) => {
  const atoms = [
    [1, 1, 1, -0.1234567, 4.0, 5.0, 5.0, 0],
    [2, 1, 2, 0.0617284, 5.0, 5.0, 5.0, 0],
    [3, 1, 2, 0.0617283, 3.0, 5.0, 5.0, 0],
    [4, 2, 1, -0.1234567, 9.6, 2.0, 2.0, 0],
    [5, 2, 2, 0.0617284, 0.6, 2.0, 2.0, 1],
    [6, 2, 2, 0.0617283, 8.6, 2.0, 2.0, 0],
  ].map(([id, m, t, q, x, y, z, ix]) => `${id} ${m} ${t} ${q} ${x + lo} ${y + lo} ${z + lo}` + (flags ? ` ${ix} 0 0` : ""));
  const pair = pairij ? ["PairIJ Coeffs", "", "1 1 0.066 3.5", "1 2 0.0445 2.958", "2 2 0.03 2.5"]
                      : ["Pair Coeffs", "", "1 0.066 3.5", "2 0.03 2.5"];
  return ["A", "", "6 atoms", "4 bonds", "", "2 atom types", "1 bond types", "",
    `${lo} ${10 + lo} xlo xhi`, `${lo} ${10 + lo} ylo yhi`, `${lo} ${10 + lo} zlo zhi`, "",
    "Masses", "", "1 12.011", "2 1.008", "", ...pair, "", "Bond Coeffs", "", "1 340.0 1.0", "",
    "Atoms # full", "", ...atoms, "", "Bonds", "", "1 1 1 2", "2 1 1 3", "3 1 4 5", "4 1 4 6", ""].join("\n");
};
// B: five 2-atom molecules (O, H) in a 20 A box; the last one sits 1 A from atom 1 of A.
const B = ["B", "", "10 atoms", "5 bonds", "", "2 atom types", "1 bond types", "",
  "0 20 xlo xhi", "0 20 ylo yhi", "0 20 zlo zhi", "", "Masses", "", "1 15.999", "2 1.008", "",
  "Pair Coeffs", "", "1 0.1553 3.166", "2 0.0 0.0", "", "Bond Coeffs", "", "1 450.0 1.0", "", "Atoms # full", "",
  ...[[15, 15, 15], [15, 5, 15], [5, 15, 15], [15, 15, 5], [4, 6, 5]].flatMap(([x, y, z], k) => [
    `${2 * k + 1} ${k + 1} 1 -0.4 ${x} ${y} ${z} 0 0 0`, `${2 * k + 2} ${k + 1} 2 0.4 ${x} ${y} ${z + 1} 0 0 0`]),
  "", "Bonds", "", "1 1 1 2", "2 1 3 4", "3 1 5 6", "4 1 7 8", "5 1 9 10", ""].join("\n");
const put = (name, text) => { const p = join(tmp, name); writeFileSync(p, text); return p; };
const atomLines = (path) => {
  const lines = readFileSync(path, "utf8").split("\n");
  const k = lines.findIndex((l) => l.startsWith("Atoms"));
  const out = [];
  for (const l of lines.slice(k + 2)) { if (!l.trim()) break; out.push(l.split("#")[0].trim().split(/\s+/).map(Number)); }
  return out;
};
const bFile = put("b.data", B);
const aFile = put("a.data", aData());

try {
  check("merge-data-1", "f40c: every charge is written exactly", () => {
    const out = join(tmp, "q.data");
    const r = merge([aFile, bFile, "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const q = atomLines(out).slice(0, 3).map((a) => a[3]);
    assert(q[0] === -0.1234567 && q[1] === 0.0617284 && q[2] === 0.0617283, `charges ${q.join(" ")}`);
  });
  check("merge-data-2", "132d: a molecule without image flags across its box wall stays whole in a larger merged box", () => {
    const out = join(tmp, "whole.data");
    const r = merge([put("a_noflags.data", aData({ flags: false })), bFile, "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const a = atomLines(out);
    // atoms 4-5 and 4-6 are bonded; minimum image in the 20 A merged box, and with the image flags
    for (const [i, j] of [[3, 4], [3, 5]]) {
      const dmin = Math.hypot(...[4, 5, 6].map((k) => { const d = a[j][k] - a[i][k]; return d - 20 * Math.round(d / 20); }));
      const dflag = Math.hypot(...[4, 5, 6].map((k) => (a[j][k] + 20 * a[j][k + 3]) - (a[i][k] + 20 * a[i][k + 3])));
      assert(Math.abs(dmin - 1.0) < 1e-6 && Math.abs(dflag - 1.0) < 1e-6, `bond ${i + 1}-${j + 1}: ${dmin.toFixed(3)} A, with flags ${dflag.toFixed(3)} A`);
    }
  });
  check("merge-data-3", "301c: A's box not inside B's box stops the merge, naming --box", () => {
    const out = join(tmp, "outside.data");
    const r = merge([put("a_shift.data", aData({ lo: -5 })), bFile, "-o", out]);
    assert(r.code === 1 && /not inside solvent \(B\) box/.test(r.err) && /--box 20/.test(r.err), `exit ${r.code} ${last(r)}`);
    assert(!existsSync(out), "a merged file was written");
  });
  check("merge-data-4", "0d05: a --box shorter than an input box stops the merge", () => {
    const out = join(tmp, "short.data");
    const r = merge([aFile, bFile, "-o", out, "--box", "15,15,15"]);
    assert(r.code === 1 && /--box shorter than an input box/.test(r.err), `exit ${r.code} ${last(r)}`);
    assert(!existsSync(out), "a merged file was written");
  });
  check("merge-data-5", "ad9e: an input with PairIJ or class2 Coeffs stops the merge", () => {
    const r = merge([put("a_ij.data", aData({ pairij: true })), bFile, "-o", join(tmp, "ij.data")]);
    assert(r.code === 1 && /PairIJ Coeffs section/.test(r.err), `PairIJ: exit ${r.code} ${last(r)}`);
    const c2 = aData().replace("Atoms # full", "BondBond Coeffs\n\n1 3.5 1.0 1.0\n\nAtoms # full");
    const r2 = merge([put("a_c2.data", c2), bFile, "-o", join(tmp, "c2.data")]);
    assert(r2.code === 1 && /BondBond Coeffs section/.test(r2.err), `class2: exit ${r2.code} ${last(r2)}`);
  });
  check("merge-data-6", "3677: the CHARGE SUMMARY 'B input' line gives B's atom count before the deletion", () => {
    const r = merge([aFile, bFile, "-o", join(tmp, "count.data")]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const m = r.out.match(/B input:.*\((\d+) → kept (\d+)\)/);
    assert(m && m[1] === "10" && m[2] === "8", `line: ${m ? m[0] : "none"}`);
  });
  check("merge-data-7", "d84d: a cutoff of 0 and a --box of two lengths stop at the option parser (exit 2)", () => {
    const r1 = merge([aFile, bFile, "-o", join(tmp, "c0.data"), "--overlap-cutoff", "0"]);
    assert(r1.code === 2 && /--overlap-cutoff must be greater than 0/.test(r1.err), `cutoff 0: exit ${r1.code} ${last(r1)}`);
    const r2 = merge([aFile, bFile, "-o", join(tmp, "b2.data"), "--box", "20,20"]);
    assert(r2.code === 2 && /--box takes three positive lengths/.test(r2.err), `--box 20,20: exit ${r2.code} ${last(r2)}`);
  });
  check("merge-data-8", "7889: with --no-wrap, a B molecule near an atom below the box is found across the wall", () => {
    // A: one atom at x = -2.0 (below its 0..10 box); B: 30 A box, cells 3 A wide; a 2-atom molecule at x = 26.0
    // and 26.5, 2.1 A from that atom across the x wall (x = 28.0), in a cell two away from the one int() gives
    const a = ["A", "", "1 atoms", "", "1 atom types", "", "0 10 xlo xhi", "0 10 ylo yhi", "0 10 zlo zhi", "",
      "Masses", "", "1 12.011", "", "Pair Coeffs", "", "1 0.066 3.5", "", "Atoms # full", "",
      "1 1 1 0.0 -2.0 12.0 12.0", ""].join("\n");
    const b = ["B", "", "2 atoms", "1 bonds", "", "2 atom types", "1 bond types", "", "0 30 xlo xhi", "0 30 ylo yhi",
      "0 30 zlo zhi", "", "Masses", "", "1 15.999", "2 1.008", "", "Pair Coeffs", "", "1 0.1553 3.166", "2 0.0 0.0", "",
      "Bond Coeffs", "", "1 450.0 1.0", "", "Atoms # full", "", "1 1 1 -0.4 26.0 12.0 12.6", "2 1 2 0.4 26.5 12.0 12.6", "",
      "Bonds", "", "1 1 1 2", ""].join("\n");
    const r = merge([put("a_low.data", a), put("b_far.data", b), "-o", join(tmp, "nowrap.data"), "--no-wrap",
                     "--box", "30,30,30", "--no-autoswap"]);
    assert(/B mols deleted: 1\b/.test(r.out), `exit ${r.code}: ${(r.out.match(/B mols deleted: \d+/) || [last(r)])[0]}`);
  });
  check("merge-data-9", "6c92: molecules with different image flags keep their distances when the merged box is longer", () => {
    // A: 10 A box, two 2-atom molecules 3 A apart in x; the second has image flags 3 from a run
    const a = ["A", "", "4 atoms", "2 bonds", "", "2 atom types", "1 bond types", "", "0 10 xlo xhi", "0 10 ylo yhi",
      "0 10 zlo zhi", "", "Masses", "", "1 12.011", "2 1.008", "", "Pair Coeffs", "", "1 0.066 3.5", "2 0.03 2.5", "",
      "Bond Coeffs", "", "1 340.0 1.0", "", "Atoms # full", "",
      "1 1 1 -0.1 2.0 5.0 5.0 0 0 0", "2 1 2 0.1 2.0 6.0 5.0 0 0 0",
      "3 2 1 -0.1 5.0 5.0 5.0 3 0 0", "4 2 2 0.1 5.0 6.0 5.0 3 0 0", "", "Bonds", "", "1 1 1 2", "2 1 3 4", ""].join("\n");
    const out = join(tmp, "flags.data");
    const r = merge([put("a_flags3.data", a), bFile, "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const at = atomLines(out);
    const dx = at[2][4] - at[0][4];
    const dmin = Math.abs(dx - 20 * Math.round(dx / 20));
    assert(Math.abs(dmin - 3.0) < 1e-6, `molecules ${dmin.toFixed(3)} A apart in x, input 3.000 A`);
  });
  check("merge-data-10", "169b: two atoms closer than 0.5 A in the merged structure stop the run before writing", () => {
    // B: one 2-atom molecule whose O sits 0.4 A from atom 1 of A; --overlap-cutoff 0.3 keeps it
    const b = ["B", "", "2 atoms", "1 bonds", "", "2 atom types", "1 bond types", "", "0 20 xlo xhi", "0 20 ylo yhi",
      "0 20 zlo zhi", "", "Masses", "", "1 15.999", "2 1.008", "", "Pair Coeffs", "", "1 0.1553 3.166", "2 0.0 0.0", "",
      "Bond Coeffs", "", "1 450.0 1.0", "", "Atoms # full", "", "1 1 1 -0.4 4.4 5.0 5.0 0 0 0", "2 1 2 0.4 4.4 5.0 6.0 0 0 0", "",
      "Bonds", "", "1 1 1 2", ""].join("\n");
    const out = join(tmp, "close.data");
    const r = merge([aFile, put("b_close.data", b), "-o", out, "--overlap-cutoff", "0.3", "--no-autoswap"]);
    assert(r.code === 1 && /closer than 0\.5 A in the merged structure, nothing written/.test(r.err) &&
           /an atom of A and one of B: 1 \(atoms 1 and 7 at 0\.400 A\)/.test(r.err), `exit ${r.code} ${last(r)}`);
    assert(!existsSync(out), "a merged file was written");
  });
  check("merge-data-11", "169b: two atoms 0.3 A apart in the input already give a WARN line and the merged file", () => {
    const a = ["A", "", "2 atoms", "", "1 atom types", "", "0 10 xlo xhi", "0 10 ylo yhi", "0 10 zlo zhi", "",
      "Masses", "", "1 12.011", "", "Pair Coeffs", "", "1 0.066 3.5", "", "Atoms # full", "",
      "1 1 1 0.0 5.0 5.0 5.0 0 0 0", "2 2 1 0.0 5.3 5.0 5.0 0 0 0", ""].join("\n");
    const out = join(tmp, "as_read.data");
    const r = merge([put("a_close.data", a), bFile, "-o", out, "--no-autoswap"]);
    assert(r.code === 0 && existsSync(out), `exit ${r.code} ${last(r)}`);
    assert(/WARN: 1 atom pair\(s\) closer than 0\.5 A, as in the input already/.test(r.out), "no WARN line");
  });
  check("merge-data-12", "301c: the stop prints B's lengths and the union lengths; the union --box merges side by side", () => {
    // B: four 2-atom molecules in a box 0..10 x 0..10 x 10..20, above A's 0..10 box and at least 7 A from it
    const b = put("b_above.data", ["B", "", "8 atoms", "4 bonds", "", "2 atom types", "1 bond types", "",
      "0 10 xlo xhi", "0 10 ylo yhi", "10 20 zlo zhi", "", "Masses", "", "1 15.999", "2 1.008", "",
      "Pair Coeffs", "", "1 0.1553 3.166", "2 0.0 0.0", "", "Bond Coeffs", "", "1 450.0 1.0", "", "Atoms # full", "",
      ...[[5, 5, 15], [5, 2, 15], [2, 5, 15], [8, 8, 12]].flatMap(([x, y, z], k) => [
        `${2 * k + 1} ${k + 1} 1 -0.4 ${x} ${y} ${z} 0 0 0`, `${2 * k + 2} ${k + 1} 2 0.4 ${x} ${y} ${z + 1} 0 0 0`]),
      "", "Bonds", "", "1 1 1 2", "2 1 3 4", "3 1 5 6", "4 1 7 8", ""].join("\n"));
    const r = merge([aFile, b, "-o", join(tmp, "stop.data")]);
    assert(r.code === 1 && /--box 10\.0,10\.0,10\.0 \(A inside the solvent/.test(r.err) &&
           /--box 10\.0,10\.0,20\.0 \(A and B side by side/.test(r.err), `exit ${r.code} ${last(r)}`);
    const out = join(tmp, "beside.data");
    const r2 = merge([aFile, b, "-o", out, "--box", "10.0,10.0,20.0"]);
    assert(r2.code === 0 && /merged: N=14 \(6 A \+ 8 B kept\)/.test(r2.out), `beside: exit ${r2.code} ${last(r2)}`);
    assert(/0\.0000000000 20\.0000000000 zlo zhi/.test(readFileSync(out, "utf8")), "box not 0..20 in z");
  });
  check("merge-data-13", "6c92 Limits way: flags that join two molecules across the wall are kept by unwrapping with wrap-unwrap first", () => {
    // A: 10 A box; molecule 2 crosses x = 0 with right flags and sits 1.5 A from molecule 1 through the wall
    const a = ["A", "", "4 atoms", "2 bonds", "", "2 atom types", "1 bond types", "", "0 10 xlo xhi", "0 10 ylo yhi",
      "0 10 zlo zhi", "", "Masses", "", "1 12.011", "2 1.008", "", "Pair Coeffs", "", "1 0.066 3.5", "2 0.03 2.5", "",
      "Bond Coeffs", "", "1 340.0 1.0", "", "Atoms # full", "",
      "1 1 1 -0.1 2.0 5.0 2.0 0 0 0", "2 1 2 0.1 3.0 5.0 2.0 0 0 0",
      "3 2 1 -0.1 9.5 5.0 2.0 -1 0 0", "4 2 2 0.1 0.5 5.0 2.0 0 0 0", "", "Bonds", "", "1 1 1 2", "2 1 3 4", ""].join("\n");
    const unw = join(tmp, "a_join_unwrapped.data");
    const u = run("python3", ["-B", join(PKG, "skills", "wrap-unwrap", "scripts", "unwrap.py"), put("a_join.data", a), "-o", unw]);
    assert(u.code === 0, `unwrap: exit ${u.code} ${(u.err || u.out).trim().split("\n").pop()}`);
    const out = join(tmp, "joined.data");
    const r = merge([unw, bFile, "-o", out, "--no-autoswap"]);
    assert(r.code === 0, `exit ${r.code} ${last(r)}`);
    const at = atomLines(out);
    const d = Math.min(...[2, 3].map((k) => Math.hypot(...[4, 5, 6].map((c) => {
      const v = at[k][c] - at[0][c]; return v - 20 * Math.round(v / 20); }))));
    assert(Math.abs(d - 1.5) < 1e-6, `molecules ${d.toFixed(3)} A apart, input 1.500 A`);
  });
  check("merge-data-14", "4ad3: --box inf,inf,inf and --overlap-cutoff inf stop at the option parser (exit 2)", () => {
    const r1 = merge([aFile, bFile, "-o", join(tmp, "inf1.data"), "--box", "inf,inf,inf"]);
    assert(r1.code === 2 && /--box takes three positive lengths/.test(r1.err), `--box inf: exit ${r1.code} ${last(r1)}`);
    const r2 = merge([aFile, bFile, "-o", join(tmp, "inf2.data"), "--overlap-cutoff", "inf"]);
    assert(r2.code === 2 && /--overlap-cutoff must be greater than 0/.test(r2.err), `cutoff inf: exit ${r2.code} ${last(r2)}`);
  });
  check("merge-data-15", "856c: the --box shorter message names the longest input length of the axis", () => {
    const r = merge([aFile, bFile, "-o", join(tmp, "short2.data"), "--box", "15,15,15"]);
    assert(r.code === 1 && /x: box=15\.0000 < B=20\.0000/.test(r.err), `exit ${r.code} ${last(r)}`);
  });
  check("merge-data-16", "2712, 05fc: contacts lost in a longer box: first line with flags, second line (through the walls) once unwrapped, none in a box of A's lengths", () => {
    // A, 10 A box: molecule 2 crosses x = 0 with flags -1 on its first atom (4 contacts with molecule 1 as written);
    // molecule 3, one atom at x = 7.0, touches molecule 2 through the x walls (2 contacts) and molecule 1 at 4.0 A
    const a = ["A", "", "5 atoms", "2 bonds", "", "2 atom types", "1 bond types", "", "0 10 xlo xhi", "0 10 ylo yhi",
      "0 10 zlo zhi", "", "Masses", "", "1 12.011", "2 1.008", "", "Pair Coeffs", "", "1 0.066 3.5", "2 0.03 2.5", "",
      "Bond Coeffs", "", "1 340.0 1.0", "", "Atoms # full", "",
      "1 1 1 -0.1 2.0 5.0 2.0 0 0 0", "2 1 2 0.1 3.0 5.0 2.0 0 0 0",
      "3 2 1 -0.1 9.5 5.0 2.0 -1 0 0", "4 2 2 0.1 0.5 5.0 2.0 0 0 0", "5 3 1 0.0 7.0 5.0 2.0 0 0 0", "",
      "Bonds", "", "1 1 1 2", "2 1 3 4", ""].join("\n");
    const pa = put("a_join16.data", a);
    const first = /WARN: 4 of 7 contacts under 5\.0 A between molecules of A across its box walls are not kept in the longer merged box/;
    const r = merge([pa, bFile, "-o", join(tmp, "lost.data"), "--no-autoswap"]);
    assert(r.code === 0 && first.test(r.out), `flags: exit ${r.code}: ${(r.out.match(/WARN: \d+ of \d+ contacts[^\n]*/) || ["no contacts line"])[0]}`);
    const unw = join(tmp, "a_join16_unwrapped.data");
    const u = run("python3", ["-B", join(PKG, "skills", "wrap-unwrap", "scripts", "unwrap.py"), pa, "-o", unw]);
    assert(u.code === 0, `unwrap: exit ${u.code}`);
    const second = /WARN: 2 of 7 contacts under 5\.0 A between molecules of A pass through the walls of its own periodic box; 2 of them are not kept in the longer merged box/;
    const r2 = merge([unw, bFile, "-o", join(tmp, "kept.data"), "--no-autoswap"]);
    assert(r2.code === 0 && second.test(r2.out), `unwrapped: exit ${r2.code}: ${(r2.out.match(/WARN: \d+ of \d+ contacts[^\n]*/) || ["no contacts line"])[0]}`);
    // a solvent at A's lengths (one 2-atom molecule, 10 A box) and --box of those lengths: no line, distances as read
    const b10 = put("b10.data", ["B", "", "2 atoms", "1 bonds", "", "2 atom types", "1 bond types", "", "0 10 xlo xhi",
      "0 10 ylo yhi", "0 10 zlo zhi", "", "Masses", "", "1 15.999", "2 1.008", "", "Pair Coeffs", "", "1 0.1553 3.166",
      "2 0.0 0.0", "", "Bond Coeffs", "", "1 450.0 1.0", "", "Atoms # full", "", "1 1 1 -0.4 5.0 8.0 8.0 0 0 0",
      "2 1 2 0.4 5.0 8.0 9.0 0 0 0", "", "Bonds", "", "1 1 1 2", ""].join("\n"));
    const out3 = join(tmp, "own.data");
    const r3 = merge([pa, b10, "-o", out3, "--no-autoswap", "--box", "10,10,10"]);
    assert(r3.code === 0 && !/contacts under/.test(r3.out), `own box: exit ${r3.code}, line printed`);
    const at = atomLines(out3);
    const dmin = (i, j) => Math.hypot(...[4, 5, 6].map((c) => { const v = at[j][c] - at[i][c]; return v - 10 * Math.round(v / 10); }));
    for (const [i, j, want] of [[0, 3, 1.5], [0, 2, 2.5], [4, 2, 2.5], [4, 3, 3.5], [1, 4, 4.0]]) {
      assert(Math.abs(dmin(i, j) - want) < 1e-6, `atoms ${i + 1}-${j + 1}: ${dmin(i, j).toFixed(3)} A, input ${want} A`);
    }
  });
  check("merge-data-17", "negative H charges: the charge check asks with --min-h-charge, the user's value passes, a value above them fails", () => {
    // molecule 1 of A: C 0, H -0.0213, H +0.0213 -- an end-cap H with a negative charge, as in a TPT-TT chain
    const neg = aData().replace("1 1 1 -0.1234567 4 5 5", "1 1 1 0.0 4 5 5")
      .replace("2 1 2 0.0617284 5 5 5", "2 1 2 -0.0213 5 5 5").replace("3 1 2 0.0617283 3 5 5", "3 1 2 0.0213 3 5 5");
    assert(neg.includes("2 1 2 -0.0213 5 5 5"), "the made input changed; update this check");
    const pa = put("a_negh.data", neg);
    const out = join(tmp, "negh.data");
    const r1 = merge([pa, bFile, "-o", out]);
    assert(r1.code === 10 && /NEED: .*re-run with --min-h-charge -0\.0213 /.test(r1.out) && existsSync(out),
           `no option: exit ${r1.code}: ${r1.out.split("\n").filter((l) => l.startsWith("NEED")).join(" | ")}`);
    const r2 = merge([pa, bFile, "-o", out, "--min-h-charge", "-0.0213"]);
    assert(r2.code === 0 && /VERDICT=PASS/.test(r2.out) && /signs, confirmed\s+1 H negative/.test(r2.out),
           `yes: exit ${r2.code}: ${last(r2)}`);
    const r3 = merge([pa, bFile, "-o", join(tmp, "negh2.data"), "--min-h-charge", "-0.01"]);
    assert(r3.code === 3 && /FAIL\s+signs\s+1 of \d+ H not positive/.test(r3.out) && existsSync(join(tmp, "negh2.data.QUARANTINE")),
           `floor above: exit ${r3.code}: ${last(r3)}`);
  });
  // a CH2O molecule (its C has three neighbours: one improper) in a 10 A box at <x>; impropers <coef> after
  // "Improper Coeffs" <comment>
  const imp = (x, coef, comment) => ["I", "", "4 atoms", "3 bonds", "1 impropers", "", "3 atom types", "1 bond types",
    "1 improper types", "", "0 10 xlo xhi", "0 10 ylo yhi", "0 10 zlo zhi", "", "Masses", "", "1 12.011", "2 15.999",
    "3 1.008", "", "Pair Coeffs", "", "1 0.07 3.55", "2 0.21 2.96", "3 0.03 2.42", "", "Bond Coeffs", "", "1 340.0 1.1", "",
    `Improper Coeffs${comment}`, "", `1 ${coef}`, "", "Atoms # full", "",
    `1 1 1 0.3 ${x} 5 5 0 0 0`, `2 1 2 -0.5 ${x + 1.2} 5 5 0 0 0`, `3 1 3 0.1 ${x - 0.6} 5.9 5 0 0 0`,
    `4 1 3 0.1 ${x - 0.6} 4.1 5 0 0 0`, "", "Bonds", "", "1 1 1 2", "2 1 1 3", "3 1 1 4", "", "Impropers", "",
    "1 1 2 1 3 4", ""].join("\n");
  check("merge-data-18", "7c04: two inputs whose impropers are for different improper styles stop with a ValueError naming both; the style an input names after Improper Coeffs goes on to the merged file", () => {
    const cases = [["named", ["2.5 -1 2", "  # cvff"], ["5.0 180.0", "  # harmonic"], /\(cvff\) and .* \(harmonic\) are for different improper styles/],
                   ["counted", ["2.5 -1 2", ""], ["5.0 180.0", ""], /\(3 values\) and .* \(2 values\) are for different improper styles/],
                   ["one named", ["2.5 -1 2", "  # cvff"], ["5.0 180.0", ""], /\(cvff\) and .* \(2 values\) are for different improper styles/]];
    for (const [name, a, b, want] of cases) {
      const r = merge([put(`imp_a_${name.replace(" ", "_")}.data`, imp(2, ...a)), put(`imp_b_${name.replace(" ", "_")}.data`, imp(7, ...b)),
                       "-o", join(tmp, `imp_${name.replace(" ", "_")}.data`), "--no-autoswap", "--box", "10,10,10"]);
      assert(r.code === 1 && want.test(last(r)) && !existsSync(join(tmp, `imp_${name.replace(" ", "_")}.data`)), `${name}: exit ${r.code}: ${last(r)}`);
    }
    const out = join(tmp, "imp_same.data");
    const r = merge([put("imp_a_same.data", imp(2, "2.5 -1 2", "  # cvff")), put("imp_b_same.data", imp(7, "2.5 -1 2", "")),
                     "-o", out, "--no-autoswap", "--box", "10,10,10"]);
    assert(r.code === 0 && /^Improper Coeffs\s+# cvff$/m.test(readFileSync(out, "utf8")), `the same style: exit ${r.code}: ${last(r)}`);
  });
  check("merge-data-19", "fa5e: each atom with molecule id 0 is deleted alone, and the kept ones keep molecule id 0", () => {
    // B: one 2-atom molecule (id 1) far from A, and three atoms of molecule id 0: Na+ and Cl- far from A, a neutral
    // Ar 1.5 A from atom 1 of A
    const b = put("b_mol0.data", ["B", "", "5 atoms", "1 bonds", "", "5 atom types", "1 bond types", "", "0 20 xlo xhi",
      "0 20 ylo yhi", "0 20 zlo zhi", "", "Masses", "", "1 15.999", "2 1.008", "3 22.990", "4 35.453", "5 39.948", "",
      "Pair Coeffs", "", "1 0.1553 3.166", "2 0.0 0.0", "3 0.35 2.41", "4 0.71 4.02", "5 0.24 3.40", "", "Bond Coeffs", "",
      "1 450.0 1.0", "", "Atoms # full", "", "1 1 1 -0.4 15 15 5 0 0 0", "2 1 2 0.4 15 15 6 0 0 0",
      "3 0 3 1.0 15 15 15 0 0 0", "4 0 4 -1.0 15 5 15 0 0 0", "5 0 5 0.0 4 6.5 5 0 0 0", "", "Bonds", "", "1 1 1 2", ""].join("\n"));
    const out = join(tmp, "mol0.data");
    const r = merge([aFile, b, "-o", out, "--no-autoswap"]);
    assert(r.code === 0 && /B mols deleted: 1\b/.test(r.out), `exit ${r.code}: ${(r.out.match(/B mols deleted: \d+/) || [last(r)])[0]}`);
    const zero = atomLines(out).filter((a) => a[1] === 0).map((a) => a[3]);
    assert(zero.join(" ") === "1 -1", `atoms of molecule id 0 in the merged file, by charge: ${JSON.stringify(zero)}, want 1 -1`);
  });
  check("merge-data-20", "6714: a chain bonded to its own image through the walls stops the merge into a longer box, nothing written", () => {
    // A: one 8-atom chain along x in a 10 A box, bonds 1-2 ... 7-8 and 8-1 through the x wall, 1.25 A each; made
    // whole along its bonds, one of them spans the 10 A box: 8.75 A in the 20 A box of B
    const xs = [0, 1, 2, 3, 4, 5, 6, 7].map((k) => 0.625 + 1.25 * k);
    const a = ["A", "", "8 atoms", "8 bonds", "", "1 atom types", "1 bond types", "", "0 10 xlo xhi", "0 10 ylo yhi",
      "0 10 zlo zhi", "", "Masses", "", "1 12.011", "", "Pair Coeffs", "", "1 0.066 3.5", "", "Bond Coeffs", "", "1 268.0 1.25", "",
      "Atoms # full", "", ...xs.map((x, k) => `${k + 1} 1 1 0.0 ${x} 5.0 5.0 0 0 0`), "",
      "Bonds", "", ...xs.map((_, k) => `${k + 1} 1 ${k + 1} ${(k + 1) % 8 + 1}`), ""].join("\n");
    const out = join(tmp, "ring.data");
    const r = merge([put("a_ring.data", a), bFile, "-o", out, "--no-autoswap"]);
    assert(r.code === 1 && /1 bond\(s\) change length in the merged box, nothing written; bond \d+ of A: 1\.250 A in its own box 10\.0,10\.0,10\.0, 8\.750 A in the merged box/.test(last(r)),
           `exit ${r.code}: ${last(r)}`);
    assert(!existsSync(out) && !existsSync(out + ".QUARANTINE"), "a merged file was written");
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
