// solvent-pack: one check per fixed problem of its scripts (the problem id is in each description).
// pack_io and the batch route of pack.py are standard library; the checks that pack need numpy and say so without it.
import { writeFileSync, readFileSync, existsSync, rmSync, chmodSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, skillDir } from "../lib.mjs";

const S = join(skillDir("solvent-pack"), "scripts");
const tmp = tempDir("solvent-pack");
const put = (name, text) => { const p = join(tmp, name); writeFileSync(p, text); return p; };
// Python with pack_io imported; -B: no __pycache__ is written into the package
const io = (code) => run("python3", ["-B", "-c", `import sys\nsys.path.insert(0, ${JSON.stringify(S)})\nimport pack_io\n${code}`]);
const last = (r) => (r.err.trim().split("\n").pop() || r.out.trim().split("\n").pop() || "");
const readErr = (path) => `
try:
    pack_io.read_molecule(${JSON.stringify(path)}) if not ${JSON.stringify(path)}.endswith(".lmp") else pack_io.read_lammps(${JSON.stringify(path)})
    print("READ")
except pack_io.FormatError as e:
    print("FormatError:", e)`;

// a C, H, Cl molecule in a LigParGen-style mol2: its atom types are no element symbols
const mol2 = (bonds = ["1 1 2 1", "2 1 3 1"]) => ["@<TRIPOS>MOLECULE", "chm", ` 3 ${bonds.length} 0 0 0`, "SMALL", "USER_CHARGES", "",
  "@<TRIPOS>ATOM", "1 C 0.0 0.0 0.0 CHL3_C1 1 RES -0.0500", "2 H 1.09 0.0 0.0 CHL3_H1 1 RES 0.1000",
  "3 Cl -0.6 1.5 0.0 CHL3_Cl1 1 RES -0.0500", "@<TRIPOS>BOND", ...bonds, ""].join("\n");
// a C-H-H molecule in a 10 A box; atom 2 written across the x wall with image flag -1
const data = ({ pair = ["Pair Coeffs", "", "1 0.066 3.5", "2 0.03 2.5"], q = ["-0.1234567", "0.0617284", "0.0617283"] } = {}) => [
  "chh", "", "3 atoms", "2 bonds", "", "2 atom types", "1 bond types", "",
  "0 10 xlo xhi", "0 10 ylo yhi", "0 10 zlo zhi", "", "Masses", "", "1 12.011", "2 1.008", "", ...pair, "",
  "Bond Coeffs", "", "1 340.0 1.09", "", "Atoms # full", "",
  `1 1 1 ${q[0]} 0.5 5.0 5.0 0 0 0`, `2 1 2 ${q[1]} 9.41 5.0 5.0 -1 0 0`, `3 1 2 ${q[2]} 0.5 6.09 5.0 0 0 0`, "",
  "Bonds", "", "1 1 1 2", "2 1 1 3", ""].join("\n");

try {
  check("solvent-pack-1", "4f37: a mol2 whose types are no element symbols gets its elements from the atom names, so the mass is right", () => {
    const r = io(`d, m = pack_io.read_molecule(${JSON.stringify(put("chm.mol2", mol2()))})
mm = {t: x for t, x, _ in d['masses']}
print("%.3f" % sum(mm[a['type']] for a in d['atoms']), m['notes'])`);
    assert(r.code === 0 && r.out.startsWith("48.469 ") && /read from their names/.test(r.out), `exit ${r.code}: ${r.out.trim() || last(r)}`);
  });
  check("solvent-pack-2", "5828: pdb atom lines off their columns are read by their fields, with a NOTE", () => {
    const pdb = put("off.pdb", ["ATOM      1 TOL_RES A   1    1.000   1.000   0.000  1.00  0.00  C",
      "ATOM      2 TOL_RES A   1   -0.412   1.000   0.000  1.00  0.00  H", "END", ""].join("\n"));
    const r = io(`d, m = pack_io.read_molecule(${JSON.stringify(pdb)})
print(len(d['atoms']), [x for _, x, _ in d['masses']], m['notes'])`);
    assert(r.code === 0 && /^2 \[12\.011, 1\.008\]/.test(r.out) && /not in PDB columns/.test(r.out), `exit ${r.code}: ${r.out.trim() || last(r)}`);
  });
  check("solvent-pack-3", "6705: a LAMMPS data molecule written across its box wall is read whole, with its image flags", () => {
    const r = io(`d = pack_io.read_lammps(${JSON.stringify(put("wall.lmp", data()))})
a, b = d['atoms'][0], d['atoms'][1]
print("%.4f" % (((a['x'] - b['x']) ** 2 + (a['y'] - b['y']) ** 2 + (a['z'] - b['z']) ** 2) ** 0.5))`);
    assert(r.code === 0 && r.out.trim() === "1.0900", `bond 1-2: exit ${r.code}: ${r.out.trim() || last(r)}`);
  });
  check("solvent-pack-4", "5b78: a data file with PairIJ Coeffs, a class2 Coeffs section or Type Labels stops, naming the section", () => {
    const ij = put("ij.lmp", data({ pair: ["PairIJ Coeffs", "", "1 1 0.066 3.5", "1 2 0.0445 2.958", "2 2 0.03 2.5"] }));
    const c2 = put("c2.lmp", data().replace("Atoms # full", "BondBond Coeffs\n\n1 3.5 1.0 1.0\n\nAtoms # full"));
    const tl = put("tl.lmp", data().replace("Masses", "Atom Type Labels\n\n1 c3\n2 hc\n\nMasses"));
    for (const [p, sec] of [[ij, "PairIJ Coeffs"], [c2, "BondBond Coeffs"], [tl, "Atom Type Labels"]]) {
      const r = io(readErr(p));
      assert(r.code === 0 && r.out.includes(`FormatError: ${p}: ${sec} section.`), `${sec}: ${r.out.trim() || last(r)}`);
    }
  });
  check("solvent-pack-5", "b6a5: a mol2 with two MOLECULE records stops instead of packing all its atoms as one molecule", () => {
    const p = put("two.mol2", mol2() + mol2());
    const r = io(readErr(p));
    assert(r.code === 0 && /FormatError: .*: 2 molecules or frames in one file/.test(r.out), r.out.trim() || last(r));
  });
  check("solvent-pack-6", "ff09: a format other than mol2, pdb, xyz and LAMMPS data stops naming structure-convert, also mol2 text named .gro", () => {
    const r = io(readErr(put("chm.gro", mol2())));
    assert(r.code === 0 && /unrecognised format \(GROMACS gro\).*structure-convert/.test(r.out), r.out.trim() || last(r));
  });
  check("solvent-pack-7", "2528: the packed data file keeps every charge exactly", () => {
    const out = join(tmp, "exact.lmp");
    const r = io(`d = pack_io.read_lammps(${JSON.stringify(put("q.lmp", data()))})
pack_io.write_lammps(d, ${JSON.stringify(out)}, "t")`);
    assert(r.code === 0 && existsSync(out), `exit ${r.code}: ${last(r)}`);
    const lines = readFileSync(out, "utf8").split("\n");
    const k = lines.findIndex((l) => l.startsWith("Atoms"));
    const q = lines.slice(k + 2, k + 5).map((l) => l.split(/\s+/)[3]);
    assert(q.join(" ") === "-0.1234567 0.0617284 0.0617283", `charges ${q.join(" ")}`);
  });
  check("solvent-pack-8", "b215: the conformer dump is read up to its last complete frame", () => {
    const frame = (t, rows) => ["ITEM: TIMESTEP", `${t}`, "ITEM: NUMBER OF ATOMS", "2", "ITEM: BOX BOUNDS pp pp pp",
      "-20 20", "-20 20", "-20 20", "ITEM: ATOMS id type xu yu zu", ...rows];
    const p = put("cut.dump", [...frame(0, ["1 1 0.0 0.0 0.0", "2 2 1.0 0.0 0.0"]), ...frame(100, ["1 1 0.1 0.0 0.0"])].join("\n") + "\n");
    const r = io(`print(pack_io.read_frames(${JSON.stringify(p)}, 2))`);
    assert(r.code === 0 && r.out.trim() === "[{1: (0.0, 0.0, 0.0), 2: (1.0, 0.0, 0.0)}]", `exit ${r.code}: ${r.out.trim() || last(r)}`);
  });
  check("solvent-pack-9", "b600, 4e1e: the batch job gets --allow-dense and --min-h-charge, and its preflight, submitter, account and modules from molagent.json", () => {
    const sub = put("fake_submit.sh", '#!/bin/bash\necho "$@" > "$(dirname "$0")/submit.args"\necho "Submitted batch job 4242"\n');
    chmodSync(sub, 0o755);
    const cfg = put("config.json", JSON.stringify({
      runner: { mode: "slurm", slurm: { submitter: sub, default_partition: "part1", account: "acct1", qos: "q1" } },
      cluster: { module_load_cmd: "module load", extra_modules: ["gcc/1"],
                 preflight: { allocation_cmd: "echo ALLOC", limits_cmd: "echo LIMITS {account}" } },
      binaries: { lammps: "lmp_x", lammps_module: "lammps/x" } }));
    const neg = data({ q: ["-0.1", "0.1213", "-0.0213"] });
    const inp = put("negh.lmp", neg);
    const r = run("python3", ["-B", join(S, "pack.py"), "--input", inp, "--count", "10", "--density", "0.5",
      "--allow-dense", "--min-h-charge", "-0.0213", "--yes"], { MOLAGENT_EFFECTIVE_CONFIG: cfg, MOLAGENT_PKG_ROOT: PKG });
    assert(r.code === 0 && /Submitted batch job 4242/.test(r.out), `exit ${r.code}: ${last(r)}`);
    assert(/\$ echo ALLOC\n\s+ALLOC/.test(r.out) && /\$ echo LIMITS acct1\n\s+LIMITS acct1/.test(r.out), "preflight lines missing");
    const det = join(tmp, "negh_packed", "details");
    const yaml = readFileSync(join(det, "pack_negh_compute.yaml"), "utf8");
    assert(/^allow_dense: true$/m.test(yaml) && /^min_h_charge: -0\.0213$/m.test(yaml) && /^submit: false$/m.test(yaml), `YAML:\n${yaml}`);
    const job = readFileSync(join(det, "submit_pack_negh.slurm"), "utf8");
    for (const want of ["#SBATCH --partition=part1", "#SBATCH --account=acct1", "#SBATCH --qos=q1", `#SBATCH --output=${det}/pack_%j.log`,
                        "module load gcc/1", "module load lammps/x", "--yes --no-submit"]) {
      assert(job.includes(want), `job script lacks ${want}`);
    }
    assert(readFileSync(join(tmp, "submit.args"), "utf8").trim() === join(det, "submit_pack_negh.slurm"), "submitter arguments");
  });
  check("solvent-pack-10", "3966: a mol2 bond that names an atom the file lacks is left out, with a NOTE", () => {
    const r = io(`d, m = pack_io.read_molecule(${JSON.stringify(put("dangle.mol2", mol2(["1 1 2 1", "2 1 3 1", "3 3 4 1"])))})
print(len(d['bonds']), m['notes'])`);
    assert(r.code === 0 && /^2 /.test(r.out) && /1 bonds name atoms that are not in the file/.test(r.out), `exit ${r.code}: ${r.out.trim() || last(r)}`);
  });
  check("solvent-pack-11", "ff9a: a molecule with a rounding leftover from a whole number is packed from a copy with the leftover spread, so any count adds up; the input stays as it was", () => {
    const inp = put("left.lmp", data({ q: ["-0.1231567", "0.0617284", "0.0617283"] }));
    const before = readFileSync(inp, "utf8");
    const r = run("python3", ["-B", "-c", `import sys
sys.path.insert(0, ${JSON.stringify(S)})
import pack, pack_io
out = pack.spread_leftover(${JSON.stringify(inp)}, ${JSON.stringify(join(tmp, "det"))})
q = [a['charge'] for a in pack_io.read_lammps(out)['atoms']]
print(out.split('/')[-1], abs(sum(q) * 1000) < 1e-9, q)
print(pack.spread_leftover(${JSON.stringify(put("whole.lmp", data()))}, ${JSON.stringify(join(tmp, "det2"))}).split('/')[-1])`]);
    assert(r.code === 0 && /SPREAD  atoms 1-3 \(3 atoms\): total \+0\.0003 e -> 0 e/.test(r.out) && /^left_spread\.lmp True /m.test(r.out),
           `exit ${r.code}: ${r.out.trim() || last(r)}`);
    assert(/^whole\.lmp$/m.test(r.out) && !existsSync(join(tmp, "det2", "whole_spread.lmp")), `whole molecule: ${r.out.trim()}`);
    assert(readFileSync(inp, "utf8") === before, "the input file changed");
  });
  check("solvent-pack-12", "5516: the style a data file names after Improper Coeffs (Improper Coeffs  # cvff) goes on to the file solvent-pack writes and to the conformer run's improper_style; a file without it is written without it", () => {
    const src = join(skillDir("forcefield-opls"), "examples", "outputs", "whole_vs_fragmented", "whole", "final.lmp");
    const bare = put("bare.lmp", readFileSync(src, "utf8").replace(/^Improper Coeffs\s+#\s*cvff$/m, "Improper Coeffs"));
    const r = io(`styles = ['bond_style       harmonic', 'improper_style   harmonic']
for path, out in ((${JSON.stringify(src)}, ${JSON.stringify(join(tmp, "named_out.lmp"))}), (${JSON.stringify(bare)}, ${JSON.stringify(join(tmp, "bare_out.lmp"))})):
    d = pack_io.read_lammps(path)
    pack_io.write_lammps(d, out, 'check')
print(pack_io.with_data_styles(styles, pack_io.read_lammps(${JSON.stringify(src)}))[1])`);
    const header = (p) => existsSync(p) ? (readFileSync(p, "utf8").split("\n").find((l) => l.startsWith("Improper Coeffs")) || "") : "none";
    assert(r.code === 0 && /^improper_style   cvff$/m.test(r.out), `conformer improper_style: exit ${r.code}: ${r.out.trim().slice(-300) || last(r)}`);
    assert(/^Improper Coeffs\s+# cvff$/.test(header(join(tmp, "named_out.lmp"))), `written: ${header(join(tmp, "named_out.lmp"))}`);
    assert(header(join(tmp, "bare_out.lmp")).trim() === "Improper Coeffs", `written without the comment: ${header(join(tmp, "bare_out.lmp"))}`);
  });
  check("solvent-pack-13", "33af: the conformer run of an input without the comment takes the improper_style of its improper coefficient lines, 3 values cvff, 2 values harmonic; an input without impropers gets cvff", () => {
    const ex = join(skillDir("forcefield-opls"), "examples", "outputs");
    const bare = (name, p) => put(name, readFileSync(p, "utf8").replace(/^Improper Coeffs\s+#\s*\S+$/m, "Improper Coeffs"));
    const three = bare("three.lmp", join(ex, "whole_vs_fragmented", "whole", "final.lmp"));
    const two = bare("two.lmp", join(ex, "improper_styles", "harmonic", "final.lmp"));
    const none = put("none.lmp", data());
    const r = io(`styles = ['bond_style       harmonic', 'improper_style   harmonic']
for path in (${JSON.stringify(three)}, ${JSON.stringify(two)}, ${JSON.stringify(none)}):
    print(pack_io.with_data_styles(styles, pack_io.read_lammps(path))[1])`);
    const got = r.out.trim().split("\n").filter((l) => l.startsWith("improper_style")).map((l) => l.split(/\s+/)[1]).join(" ");
    assert(r.code === 0 && got === "cvff harmonic cvff", `improper_style of 3 values, 2 values, none: ${got} (exit ${r.code}) ${last(r)}`);
  });
  check("solvent-pack-14", "atoms-renumbered-but-bonds-not: a data file whose Atoms lines stand in any order, with gaps in the ids, is read by atom id, so its bonds join the same atoms; a bond to an atom the file lacks stops", () => {
    const rows = ["1 1 1 -0.1234567 0.5 5.0 5.0 0 0 0", "2 1 2 0.0617284 9.41 5.0 5.0 -1 0 0", "3 1 2 0.0617283 0.5 6.09 5.0 0 0 0"];
    const plain = data();
    const mixed = plain.replace(rows.join("\n"), [rows[2].replace(/^3/, "31"), rows[0].replace(/^1/, "11"), rows[1].replace(/^2/, "21")].join("\n"))
      .replace("1 1 1 2\n2 1 1 3", "1 1 11 21\n2 1 11 31");
    assert(mixed !== plain && mixed.includes("2 1 11 31"), "the fixture was not changed");
    const r = io(`for p in (${JSON.stringify(put("plain.lmp", plain))}, ${JSON.stringify(put("mixed.lmp", mixed))}):
    d = pack_io.read_lammps(p)
    print([(a['id'], a['type'], a['charge'], round(a['x'], 6), a['y']) for a in d['atoms']], d['bonds'])`);
    const [one, two] = r.out.trim().split("\n");
    assert(r.code === 0 && one && one === two, `exit ${r.code}: ${r.out.trim() || last(r)}`);
    const lost = io(readErr(put("lost.lmp", plain.replace("2 1 1 3", "2 1 1 9"))));
    assert(/FormatError: .*names atom 9, which is not in Atom/.test(lost.out), lost.out.trim() || last(lost));
  });
  check("solvent-pack-15", "conformer-jobs-cannot-find-lammps: the batch job reads a copy of the settings in its run folder; it asks 1 core without and 8 with conformers; --conformers without a LAMMPS in the settings submits nothing", () => {
    const sub = put("fake_submit2.sh", '#!/bin/bash\necho "Submitted batch job 4243"\ntouch "$(dirname "$0")/submitted"\n');
    chmodSync(sub, 0o755);
    const settings = (binaries) => JSON.stringify({ runner: { mode: "slurm", slurm: { submitter: sub, default_partition: "p" } }, cluster: {}, binaries });
    const go = (name, binaries, ...more) => {
      const inp = put(`${name}.lmp`, data()), cfg = put(`${name}.json`, settings(binaries));
      const r = run("python3", ["-B", join(S, "pack.py"), "--input", inp, "--count", "10", "--density", "0.5", ...more, "--yes"],
        { MOLAGENT_EFFECTIVE_CONFIG: cfg, MOLAGENT_PKG_ROOT: PKG });
      return { r, det: join(tmp, `${name}_packed`, "details") };
    };
    const a = go("plainjob", { lammps: "lmp_x" }), b = go("confjob", { lammps: "lmp_x" }, "--conformers");
    for (const [{ r, det }, cores, name] of [[a, 1, "plainjob"], [b, 8, "confjob"]]) {
      assert(r.code === 0, `${name}: exit ${r.code}: ${last(r)}`);
      const job = readFileSync(join(det, `submit_pack_${name}.slurm`), "utf8");
      assert(job.includes(`export MOLAGENT_EFFECTIVE_CONFIG="${join(det, "config.json")}"`), `${name}: the job does not name its settings`);
      assert(JSON.parse(readFileSync(join(det, "config.json"), "utf8")).binaries.lammps === "lmp_x", `${name}: settings not copied`);
      assert(job.includes(`#SBATCH --ntasks=${cores}\n`), `${name}: not ${cores} core(s)`);
    }
    rmSync(join(tmp, "submitted"));
    const c = go("nolammps", {}, "--conformers");
    assert(c.r.code === 1 && /names none \(binaries\.lammps\)/.test(c.r.err) && !existsSync(join(tmp, "submitted")), `without LAMMPS: exit ${c.r.code}: ${last(c.r)}`);
  });
  check("solvent-pack-16", "species written for two improper styles do not go into one box; a named and an unnamed cvff do", () => {
    const d = (lines, name) => `{'pair_coeffs': [], 'bond_coeffs': [], 'angle_coeffs': [], 'dihedral_coeffs': [], 'improper_coeffs': ${JSON.stringify(lines)}, 'coeff_comments': ${name ? `{'improper_coeffs': '${name}'}` : "{}"}}`;
    const r = io(`print(pack_io.joint_styles([('A', ${d(["1 2.5 -1 2"], "cvff")}), ('B', ${d(["1 10.5 -1 2"])})]))
try:
    pack_io.joint_styles([('A', ${d(["1 2.5 -1 2"], "cvff")}), ('B', ${d(["1 86.6 0.0"])})])
except pack_io.FormatError as e:
    print(e)`);
    assert(r.code === 0 && /^\{'improper_coeffs': 'cvff'\}/.test(r.out) && /'A' is written for cvff, 'B' for harmonic/.test(r.out), `exit ${r.code}: ${r.out.trim() || last(r)}`);
  });
  const numpy = run("python3", ["-c", "import numpy"]).code === 0;
  const packHere = (args) => run("python3", ["-B", join(S, "pack.py"), ...args, "--yes", "--no-submit"], { MOLAGENT_PKG_ROOT: PKG });
  check("solvent-pack-17", "a blend by count, and a box too full for its molecules: exit 1 and no file, never fewer molecules than asked", () => {
    if (!numpy) return "no numpy: not run";
    const a = put("a.lmp", data()), b = put("b.lmp", data().replace("chh", "chh2")), out = join(tmp, "blend.lmp");
    const r = packHere(["--input", a, "--input", b, "--count", "3,5", "--density", "0.05", "--output", out]);
    assert(r.code === 0 && /Every copy is whole: 8 molecules, 24 atoms, 16 bonds/.test(r.out), `blend: exit ${r.code}: ${last(r)}`);
    const t = readFileSync(out, "utf8");
    assert(/^\s*4\s+atom types$/m.test(t) && /^\s*16\s+bonds$/m.test(t), "types or bonds of the blend");
    const full = join(tmp, "full.lmp");
    const f = packHere(["--input", a, "--count", "60", "--box-cubic", "9", "--min-dist", "2.0", "--allow-dense", "--max-attempts", "50", "--output", full]);
    assert(f.code === 1 && /\[STOP\] the box is too full/.test(f.err) && !existsSync(full), `full: exit ${f.code}: ${last(f)}`);
  });
  check("solvent-pack-18", "atoms-renumbered-but-bonds-not: a written file whose bonds join other atoms than the molecule's fails the check and is renamed .QUARANTINE", () => {
    if (!numpy) return "no numpy: not run";
    const inp = put("swap.lmp", data()), out = join(tmp, "swap_box.lmp");
    const r = run("python3", ["-B", "-c", `import sys
sys.path.insert(0, ${JSON.stringify(S)})
import pack, pack_io
write = pack_io.write_lammps
def scrambled(c, path, title):
    for b in c['bonds']:
        if b['j'] % 3 == 2:
            b['i'] += 2
    write(c, path, title)
pack_io.write_lammps = scrambled
pack.main(['--input', ${JSON.stringify(inp)}, '--count', '4', '--density', '0.05', '--output', ${JSON.stringify(out)}, '--yes', '--no-submit'])`], { MOLAGENT_PKG_ROOT: PKG });
    assert(r.code === 1 && /\[FAIL\]  'swap': 4 bonds with another length/.test(r.out) && !existsSync(out) && existsSync(`${out}.QUARANTINE`), `exit ${r.code}: ${r.out.trim().slice(-300)} ${last(r)}`);
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
