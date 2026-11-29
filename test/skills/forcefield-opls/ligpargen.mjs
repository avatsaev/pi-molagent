// forcefield-opls, LigParGen scripts: one check per fixed problem of the scripts (the problem id is in each description).
import { join } from "node:path";
import { writeFileSync, rmSync } from "node:fs";
import { PKG, check, assert, run, fixture, tempDir } from "../lib.mjs";

const IDENTITY = join(PKG, "skills", "forcefield-opls", "scripts", "identity.py");
const RDKIT_ENV = join(PKG, "skills", "forcefield-opls", "scripts", "rdkit_env.sh");
const PARAM = join(PKG, "skills", "forcefield-opls", "scripts", "parameterize.sh");
// identity.py run with RDKit from ligpargen.conda_profile / conda_env, as prep and the job run it
const ident = (...args) => {
  const r = run("bash", ["-c", '. "$1" && rdkit_env && shift && python3 "$@"', "_", RDKIT_ENV, IDENTITY, ...args]);
  assert(r.code !== 3 && !/rdkit_env/.test(r.err), `RDKit is not reachable: run inside pi, or set MOLAGENT_EFFECTIVE_CONFIG\n${r.err.slice(-300)}`);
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

check("ligpargen-from-mol-1", "identity: a molecule LigParGen reads as given passes, with the formula and charge it gets", () => {
  const pm6 = join(PKG, "skills", "forcefield-opls", "examples", "inputs", "pm6.mol2");
  const r = ident(pm6);
  assert(r.code === 0 && /VERDICT: PASS/.test(r.out) && /USE_FORMULA: C68H78F2O2S8/.test(r.out) && /USE_CHARGE: 0/.test(r.out) && /ATOMS: 158/.test(r.out),
         `pm6.mol2: exit ${r.code}\n${r.out.slice(-300)}`);
});
check("ligpargen-from-mol-2", "identity: a mol2 that lacks the hydrogens, or names a charge the input does not have, fails", () => {
  const noH = fixture("toluene_noH.pdb");
  const dir = tempDir("ident");
  const mol2 = join(dir, "toluene_noH.mol2");
  writeFileSync(mol2, ["@<TRIPOS>MOLECULE", "t", " 7 7 0 0 0", "SMALL", "NO_CHARGES", "", "@<TRIPOS>ATOM",
    "1 C1 2.490 -0.008 -0.012 C.3 1 T", ...[[0.990, 0.003], [0.280, 1.210], [-1.116, 1.207], [-1.813, 0.000], [-1.114, -1.206], [0.281, -1.205]]
      .map(([x, y], k) => `${k + 2} C${k + 2} ${x} ${y} 0 C.ar 1 T`),
    "@<TRIPOS>BOND", "1 1 2 1", "2 2 3 ar", "3 3 4 ar", "4 4 5 ar", "5 5 6 ar", "6 6 7 ar", "7 7 2 ar", ""].join("\n"));
  const r = ident(mol2, noH);
  rmSync(dir, { recursive: true, force: true });
  assert(r.code === 1 && /VERDICT: FAIL/.test(r.out) && /unpaired electrons/.test(r.out), `toluene without H: exit ${r.code}\n${r.out.slice(-300)}`);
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
