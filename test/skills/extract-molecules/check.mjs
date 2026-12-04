// extract-molecules: one check per fixed problem of its script (the problem id is in each description).
import { writeFileSync, readFileSync, existsSync, rmSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("extract-molecules"), "scripts", "extract.py");
// -B: no __pycache__ is written into the package
const py = (args) => run("python3", ["-B", S, ...args]);
const tmp = tempDir("extract-molecules");
// Two 3-atom molecules (bonds 1-2, 1-3 and angle 2-1-3 each) with 7-digit charges; molecule 2 sits on the x wall.
const parts = (o = {}) => [
  o.title ?? "extract-molecules check", "",
  "6 atoms", "4 bonds", "2 angles", "",
  o.types ?? "1 atom types", "1 bond types", "1 angle types", "",
  ...(o.box ?? ["0.0 10.0 xlo xhi", "0.0 10.0 ylo yhi", "0.0 10.0 zlo zhi"]), ...(o.tilt ? [o.tilt] : []), "",
  ...(o.labels ?? []),
  "Masses", "", "1 12.011", "",
  ...(o.coeffs ?? ["Pair Coeffs", "", "1 0.066 3.5", ""]),
  o.atomsHeader ?? "Atoms # full", "",
  o.atom1 ?? "1 1 1 -0.1234567 2.0 5.0 5.0 0 0 0",
  "2 1 1 0.0617284 3.0 5.0 5.0 0 0 0",
  "3 1 1 0.0617283 1.0 5.0 5.0 0 0 0",
  "4 2 1 -0.1234567 9.6 5.0 5.0 0 0 0",
  "5 2 1 0.0617284 0.6 5.0 5.0 1 0 0",
  "6 2 1 0.0617283 8.6 5.0 5.0 0 0 0", "",
  ...(o.velocities ? ["Velocities", "", "1 0 0 0", "2 0 0 0", "3 0 0 0", "4 0 0 0", "5 0 0 0", "6 0 0 0", ""] : []),
  "Bonds", "", `1 ${o.bondType ?? 1} 1 2`, `2 ${o.bondType ?? 1} 1 3`, `3 ${o.bondType ?? 1} 4 5`, `4 ${o.bondType ?? 1} 4 6`, "",
  "Angles", "", "1 1 2 1 3", "2 1 5 4 6", "",
].join("\n");
const write = (name, text) => { const p = join(tmp, name); writeFileSync(p, text); return p; };
const lines = (p) => readFileSync(p, "utf8").split("\n").map((l) => l.trim());
const atoms = (p) => {
  const l = lines(p); const k = l.findIndex((x) => x.startsWith("Atoms"));
  return l.slice(k + 1).filter((x) => x).slice(0, 3).map((x) => x.split(/\s+/));
};

try {
  check("extract-molecules-1", "a551: every charge is written so that it reads back as the same number", () => {
    const inp = write("q.data", parts()); const out = join(tmp, "q_out.data");
    const r = py([inp, "-m", "2", "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const got = atoms(out).map((a) => Number(a[3]));
    const want = [-0.1234567, 0.0617284, 0.0617283];
    assert(got.every((q, k) => q === want[k]), `charges ${got.join(" ")}, input ${want.join(" ")}`);
  });
  check("extract-molecules-2", "a468, 5f87: the velocities of the chosen atoms are kept, with their new atom ids", () => {
    const text = parts({ velocities: true }).replace("4 0 0 0\n5 0 0 0\n6 0 0 0", "4 0.4 0 0\n5 0.5 0 0\n6 0.6 0 0");
    const inp = write("v.data", text); const out = join(tmp, "v_out.data");
    const r = py([inp, "-m", "2", "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const l = lines(out); const k = l.indexOf("Velocities");
    const v = l.slice(k + 1).filter((x) => x).slice(0, 3).map((x) => x.split(/\s+/).slice(0, 2).join(" "));
    assert(k > 0 && v.join(",") === "1 0.4,2 0.5,3 0.6", `velocities ${JSON.stringify(v)}`);
  });
  check("extract-molecules-3", "e005: a molecule id given twice in -m is refused before anything is written", () => {
    const inp = write("dup.data", parts()); const out = join(tmp, "dup_out.data");
    const r = py([inp, "-m", "2,2", "-o", out]);
    assert(r.code === 2 && /more than once/.test(r.err), `exit ${r.code}: ${r.err.trim().split("\n").pop()}`);
    assert(!existsSync(out) && !existsSync(out + ".QUARANTINE"), "a file was written");
  });
  check("extract-molecules-4", "c9f4: the xy xz yz line of a triclinic box is kept", () => {
    const inp = write("tri.data", parts({ tilt: "2.5 -1.25 0.5 xy xz yz" })); const out = join(tmp, "tri_out.data");
    const r = py([inp, "-m", "1", "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const t = lines(out).find((l) => l.endsWith("xy xz yz"));
    assert(t && t.split(/\s+/).slice(0, 3).map(Number).join(" ") === "2.5 -1.25 0.5", `tilt line: ${t}`);
  });
  check("extract-molecules-5", "4d8e: PairIJ Coeffs and the class2 Coeffs sections are kept", () => {
    const coeffs = ["PairIJ Coeffs", "", "1 1 0.066 3.5", "", "BondBond Coeffs", "", "1 3.5 1.53 1.53", "",
      "BondAngle Coeffs", "", "1 6.0 6.0 1.53 1.53", ""];
    const inp = write("ij.data", parts({ coeffs })); const out = join(tmp, "ij_out.data");
    const r = py([inp, "-m", "1", "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const l = lines(out);
    const missing = coeffs.filter((c) => c && !l.includes(c));
    assert(missing.length === 0, `missing ${JSON.stringify(missing)}`);
  });
  check("extract-molecules-6", "a150: the Type Labels sections are kept, before Masses", () => {
    const labels = ["Atom Type Labels", "", "1 CT", "", "Bond Type Labels", "", "1 CT-CT", "", "Angle Type Labels", "", "1 CT-CT-CT", ""];
    const inp = write("lab.data", parts({ labels })); const out = join(tmp, "lab_out.data");
    const r = py([inp, "-m", "1", "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const l = lines(out);
    const missing = labels.filter((c) => c && !l.includes(c));
    assert(missing.length === 0 && l.indexOf("Atom Type Labels") < l.indexOf("Masses"), `missing ${JSON.stringify(missing)}`);
  });
  check("extract-molecules-7", "f226: a Bonds line with a type label is kept, one it cannot read stops the run", () => {
    const lab = write("bl.data", parts({ bondType: "CT-CT" })); const outl = join(tmp, "bl_out.data");
    const r = py([lab, "-m", "1", "-o", outl]);
    assert(r.code === 0 && lines(outl).includes("1 CT-CT 1 2") && lines(outl).includes("2 CT-CT 1 3"),
           `type label: exit ${r.code}: ${r.err.trim().split("\n").pop()}`);
    const bad = write("bb.data", parts().replace("2 1 1 3", "2 1 1"));
    const out = join(tmp, "bb_out.data");
    const r2 = py([bad, "-m", "1", "-o", out]);
    assert(r2.code === 1 && /DataError: Bonds line with 3 values, 4 needed/.test(r2.err), `short line: exit ${r2.code}: ${r2.err.trim().split("\n").pop()}`);
    assert(!existsSync(out), "a file without the bonds was written");
  });
  check("extract-molecules-8", "7e44, 210e: a header count with a comment or a tab, and a section name with a tab, are read", () => {
    for (const [tag, o] of [["comment", { types: "1 atom types  # one type" }], ["tab", { types: "1\tatom types" }],
      ["section tab", { atomsHeader: "Atoms\t# full" }]]) {
      const inp = write(`hc_${tag.replace(" ", "_")}.data`, parts(o)); const out = join(tmp, `hc_${tag.replace(" ", "_")}_out.data`);
      const r = py([inp, "-m", "1", "-o", out]);
      assert(r.code === 0 && lines(out).includes("1 atom types") && atoms(out).length === 3,
        `${tag}: exit ${r.code}; ${existsSync(out) ? lines(out).find((l) => l.endsWith("atom types")) : r.err.trim().split("\n").pop()}`);
    }
  });
  check("extract-molecules-11", "d314: box, tilt and coordinates are written so that they read back as the same numbers", () => {
    const box = ["0.0 10.123456789012345 xlo xhi", "-0.5 9.5 ylo yhi", "0.0 10.0 zlo zhi"];
    const inp = write("bx.data", parts({ box, tilt: "2.123456789012345 0.0 -1.25 xy xz yz",
      atom1: "1 1 1 -0.1234567 2.0000000000012346 5.0 5.0 0 0 0" }));
    const out = join(tmp, "bx_out.data");
    const r = py([inp, "-m", "1", "-o", out]);
    assert(r.code === 0, `exit ${r.code} ${r.err.trim().split("\n").pop()}`);
    const l = lines(out);
    const nums = (tagged) => l.find((x) => x.endsWith(tagged)).split(/\s+/).slice(0, tagged === "xy xz yz" ? 3 : 2).map(Number);
    assert(nums("xlo xhi")[1] === 10.123456789012345 && nums("ylo yhi")[0] === -0.5, `box ${nums("xlo xhi")} ${nums("ylo yhi")}`);
    assert(nums("xy xz yz")[0] === 2.123456789012345, `tilt ${nums("xy xz yz")}`);
    const a = atoms(out)[0];
    assert(Number(a[4]) === 2.0000000000012346 && a[5] === "5.0000000000", `atom 1: ${a.join(" ")}`);
  });
  check("extract-molecules-10", "72f2: an output path that is the input file is refused and the input stays as it was", () => {
    const text = parts(); const inp = write("same.data", text);
    const r = py([inp, "-m", "1", "-o", inp]);
    assert(r.code === 2 && /names the input file/.test(r.err), `exit ${r.code}: ${r.err.trim().split("\n").pop()}`);
    assert(readFileSync(inp, "utf8") === text, "the input file was changed");
  });
  check("extract-molecules-9", "95b1: --help gives molecule k the atom ids after those of molecule k-1", () => {
    const r = py(["--help"]);
    assert(r.code === 0 && !/2\*N_per_mol\+1\.\.2\*N_per_mol/.test(r.out) && /N1\+1\.\.N1\+N2/.test(r.out), r.out.split("\n").slice(6, 9).join(" "));
  });
  check("extract-molecules-12", "list: one line per run of equal molecules with formula and charge, then the totals", () => {
    const inp = write("ls.data", parts());
    const r = py(["list", inp]);
    const want = ["mols 1-2: 2 x 3 atoms, C3, +0.0000 e each",
                  "atoms 6 of 6 in the header, image flags, no Velocities section"];
    assert(r.code === 0 && r.out.trim() === want.join("\n"), `exit ${r.code}:\n${r.out}${r.err}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
