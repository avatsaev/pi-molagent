// ligpargen-from-mol: one check per fixed problem of its scripts (the problem id is in each description).
import { join } from "node:path";
import { writeFileSync, rmSync } from "node:fs";
import { PKG, check, assert, run, report, fixture, tempDir } from "../lib.mjs";

const SCRIPT = join(PKG, "skills", "ligpargen-from-mol", "scripts", "mol_to_smiles.sh");
const PARAM = join(PKG, "skills", "ligpargen-from-mol", "scripts", "parameterize.sh");
const atoms = (text) => +((text.match(/Atoms \(incl H\): *(\d+)/) || [])[1] || -1);
const ident = (input) => {
  const r = run("bash", [SCRIPT, input]);
  assert(r.code !== 3, "RDKit and OpenBabel are not reachable: run inside pi, or set MOLAGENT_EFFECTIVE_CONFIG");
  return r;
};
// The copy lines of the job script that parameterize.sh prints in runner.mode dry-run, started in a
// temporary folder that holds the files named in `files`.
const copyLines = (formats, files) => {
  const dir = tempDir("lpg-dry");
  const cfg = join(dir, "molagent.json");
  writeFileSync(cfg, JSON.stringify({
    ligpargen: { container: "/x/boss.sif", boss_dir: "/x/boss", src_dir: "/x/ligpargen", conda_python: "/x/bin/python" },
    runner: { mode: "dry-run", slurm: { default_partition: "p" } },
  }));
  for (const f of files) writeFileSync(join(dir, f), "");
  const r = run("bash", ["-c", 'cd "$1" && shift && bash "$@"', "_", dir, PARAM, "--smiles", "C", "--molname", "m",
    "--resname", "MMM", "--formats", formats, "--outdir", join(dir, "out")], { MOLAGENT_PKG_ROOT: PKG, MOLAGENT_EFFECTIVE_CONFIG: cfg });
  rmSync(dir, { recursive: true, force: true });
  return { r, copies: r.out.split("\n").filter((l) => l.startsWith("cp $WD/")) };
};

check("ligpargen-from-mol-1", "148e: the identity check counts the hydrogens of a SMILES input and of a file", () => {
  const smi = ident("smiles:c1ccccc1");
  assert(smi.code === 0 && atoms(smi.out) === 12 && /USE_FORMULA: C6H6/.test(smi.out), `benzene from SMILES: ${atoms(smi.out)} atoms\n${smi.out.slice(-300)}`);
  const mol2 = ident(join(PKG, "skills", "opls-pipeline", "examples", "inputs", "pm6.mol2"));
  assert(mol2.code === 0 && atoms(mol2.out) === 158, `pm6.mol2: ${atoms(mol2.out)} atoms`);
});
check("ligpargen-from-mol-2", "148e: the identity check counts the hydrogens of a file without H", () => {
  const pdb = ident(fixture("toluene_noH.pdb"));   // the 7 carbons of toluene, no H
  assert(pdb.code === 0 && atoms(pdb.out) === 15 && /USE_FORMULA: C7H8/.test(pdb.out), `toluene without H (.pdb): ${atoms(pdb.out)} atoms\n${pdb.out.slice(-300)}`);
});
check("ligpargen-from-mol-3", "54db: the boss format copies the .z file and expects no .out file", () => {
  const { r, copies } = copyLines("boss", []);
  assert(r.code === 0 && copies.length === 1 && copies[0].startsWith("cp $WD/*.z "), `job script copies: ${JSON.stringify(copies)}\n${r.err.slice(-300)}`);
});
check("ligpargen-from-mol-4", "b812: the job script keeps the format patterns when the current folder holds matching files", () => {
  const { r, copies } = copyLines("lammps,boss", ["x.lammps.lmp", "x.z"]);
  assert(r.code === 0 && copies.length === 2 && copies[0].startsWith("cp $WD/*.lammps.lmp ") && copies[1].startsWith("cp $WD/*.z "),
    `job script copies, run from a folder with x.lammps.lmp and x.z: ${JSON.stringify(copies)}\n${r.err.slice(-300)}`);
});
report();
