// ligpargen-from-mol: one check per fixed problem of its scripts (the problem id is in each description).
import { join } from "node:path";
import { PKG, check, assert, run, report } from "../lib.mjs";

const SCRIPT = join(PKG, "skills", "ligpargen-from-mol", "scripts", "mol_to_smiles.sh");
const atoms = (text) => +((text.match(/Atoms \(incl H\): *(\d+)/) || [])[1] || -1);
const ident = (input) => {
  const r = run("bash", [SCRIPT, input]);
  assert(r.code !== 3, "RDKit and OpenBabel are not reachable: run inside pi, or set MOLAGENT_EFFECTIVE_CONFIG");
  return r;
};

check("ligpargen-from-mol-1", "148e: the identity check counts the hydrogens of a SMILES input and of a file", () => {
  const smi = ident("smiles:c1ccccc1");
  assert(smi.code === 0 && atoms(smi.out) === 12 && /USE_FORMULA: C6H6/.test(smi.out), `benzene from SMILES: ${atoms(smi.out)} atoms\n${smi.out.slice(-300)}`);
  const mol2 = ident(join(PKG, "skills", "opls-pipeline", "examples", "inputs", "pm6.mol2"));
  assert(mol2.code === 0 && atoms(mol2.out) === 158, `pm6.mol2: ${atoms(mol2.out)} atoms`);
});
report();
