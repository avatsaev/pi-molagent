// dft-charges-v2: one check per fixed problem of its script (the problem id is in each description).
// Fixtures: test/skills/fixtures/dft-charges-v2 (methanol and its renumbered copies, an ethane "polymer").
import { copyFileSync, readFileSync, writeFileSync, existsSync, rmSync, chmodSync, mkdirSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { PKG, check, assert, run, tempDir, report, fixture, skillDir } from "../lib.mjs";

const S = join(skillDir("dft-charges-v2"), "scripts", "dft_charges.py");
const tmp = tempDir("dft-charges-v2");
for (const f of readdirSync(fixture("dft-charges-v2"))) copyFileSync(join(fixture("dft-charges-v2"), f), join(tmp, f));
const T = (f) => join(tmp, f);
// -B: no __pycache__ is written into the package
const dc = (args, env = {}) => run("python3", ["-B", S, ...args], env);
const last = (r) => (r.out.trim().split("\n").pop() || r.err.trim().split("\n").pop() || "");
const mol2q = (p) => {
  let inside = false;
  const q = {};
  for (const ln of readFileSync(p, "utf8").split("\n")) {
    if (ln.startsWith("@<TRIPOS>")) { inside = ln.startsWith("@<TRIPOS>ATOM"); continue; }
    const w = ln.trim().split(/\s+/);
    if (inside && w.length >= 9) q[+w[0]] = +w[8];
  }
  return q;
};
const lmpAtoms = (p) => {
  const lines = readFileSync(p, "utf8").split("\n");
  const k = lines.findIndex((l) => l.startsWith("Atoms"));
  const out = [];
  for (const l of lines.slice(k + 2)) { if (!l.trim()) break; out.push(l); }
  return out;
};
// renumbered methanol: atom k of the renumbered files is atom ORIG[k] of the log
const ORIG = { 1: 5, 2: 2, 3: 3, 4: 1, 5: 6, 6: 4 };
const CM5 = { 1: -0.05, 2: -0.40, 3: 0.03, 4: 0.04, 5: 0.05, 6: 0.33 };

try {
  check("dft-charges-v2-1", "9306: a log whose atoms are not those of the mol2 in order stops, naming --com; through --com every atom gets its own charge", () => {
    const r = dc(["apply", T("methanol.log"), T("methanol_renum.mol2"), "-o", T("x.mol2")]);
    assert(r.code === 1 && /are not those of .*methanol_renum\.mol2 in file order .*--com/.test(r.out), `no --com: exit ${r.code} ${last(r)}`);
    const r2 = dc(["apply", T("methanol.log"), T("methanol_renum.mol2"), "--com", T("methanol.com"), "-o", T("renum_q.mol2")]);
    assert(r2.code === 0, `--com: exit ${r2.code} ${last(r2)}`);
    const q = mol2q(T("renum_q.mol2"));
    for (const k of [1, 2, 3, 4, 5, 6]) assert(q[k] === CM5[ORIG[k]], `atom ${k}: ${q[k]}, the log's atom ${ORIG[k]} has ${CM5[ORIG[k]]}`);
  });
  check("dft-charges-v2-2", "4360: the three methyl H of renumbered methanol, told apart by the geometry only, each get their own charge", () => {
    const q = mol2q(T("renum_q.mol2"));
    assert([1, 3, 6].every((k) => q[k] === CM5[ORIG[k]]), `methyl H 1, 3, 6: ${q[1]} ${q[3]} ${q[6]}`);
  });
  check("dft-charges-v2-3", "dc86: --target charges forcefield-opls's LAMMPS data file by the bond graph; every other field and comment stays", () => {
    const before = lmpAtoms(T("methanol_renum.lmp"));
    const r = dc(["apply", T("methanol.log"), T("methanol.mol2"), "--target", T("methanol_renum.lmp")]);
    assert(r.code === 0 && /target .*methanol_renum\.lmp: 6 atoms mapped/.test(r.out), `exit ${r.code} ${last(r)}`);
    const after = lmpAtoms(T("methanol_renum.lmp"));
    for (const [k, ln] of after.entries()) {
      const w = ln.split(/\s+/), b = before[k].split(/\s+/);
      assert(+w[3] === CM5[ORIG[+w[0]]], `atom ${w[0]}: ${w[3]}`);
      assert(ln.includes(`# M${ORIG[+w[0]]}`) && +w[4] === +b[4] && w[2] === b[2], `atom ${w[0]} line changed: ${ln}`);
    }
    const q = mol2q(T("methanol.mol2"));
    assert([1, 2, 3, 4, 5, 6].every((k) => q[k] === CM5[k]), "the mol2 sent to Gaussian did not get the log's charges");
  });
  check("dft-charges-v2-4", "7c22: a mol2 without a charge column gets one for every atom, and USER_CHARGES", () => {
    const r = dc(["apply", T("methanol.log"), T("methanol_nocharge.mol2"), "-o", T("nc_q.mol2")]);
    assert(r.code === 0 && /wrote .*: 6 charges/.test(r.out), `exit ${r.code} ${last(r)}`);
    const q = mol2q(T("nc_q.mol2"));
    assert(Object.keys(q).length === 6 && q[6] === 0.33, `charges ${JSON.stringify(q)}`);
    assert(/^USER_CHARGES$/m.test(readFileSync(T("nc_q.mol2"), "utf8")), "no USER_CHARGES line");
  });
  check("dft-charges-v2-5", "9c58, a967: an oligomer of a monomer with LigParGen-style types splits with --head-id and --tail-id into sets of N-2, N-1, N-1 atoms adding up to 0", () => {
    const p = dc(["pick", T("ethane.mol2"), "--head-id", "3", "--tail-id", "6"]);
    assert(p.code === 0 && /HEAD_ELEMENT=H$/m.test(p.out), `pick: exit ${p.code} ${p.out.split("\n").find((l) => l.startsWith("HEAD=")) || last(p)}`);
    const r = dc(["split", "--oligomer", T("ethane_3mer.mol2"), "--log", T("ethane_3mer.log"), "--monomer", T("ethane.mol2"),
      "--head-id", "3", "--tail-id", "6", "--n-units", "3", "--out", T("eth.charges.json")]);
    assert(r.code === 0 && /interior_atoms=6  head_atoms=7  tail_atoms=7/.test(r.out), `split: exit ${r.code} ${last(r)}`);
    const d = JSON.parse(readFileSync(T("eth.charges.json"), "utf8"));
    const sum = (m) => Object.values(m).reduce((a, b) => a + b, 0);
    assert(Math.abs(sum(d.interior)) < 1e-9 && Math.abs(sum(d.head_terminal) + sum(d.tail_terminal)) < 1e-9, "sums not 0");
  });
  check("dft-charges-v2-6", "00e3: the sidecar charges a chain's LAMMPS data file unit by unit and keeps every atom comment", () => {
    const r = dc(["sidecar", "--sidecar", T("eth.charges.json"), "--target", T("ethane_4mer.lmp"), "--n-units", "4", "--out", T("eth4_q.lmp")]);
    assert(r.code === 0 && /patched=26 of 26 atoms/.test(r.out), `exit ${r.code} ${last(r)}`);
    const a = lmpAtoms(T("eth4_q.lmp"));
    assert(a.length === 26 && a.every((l) => / # ETH_[CH]1$/.test(l)), "atom comments lost");
    assert(Math.abs(a.reduce((s, l) => s + +l.split(/\s+/)[3], 0)) < 1e-9, "chain total not 0");
  });
  check("dft-charges-v2-7", "86b9: the Gaussian job takes the .com's cores and memory, the scheduler values and module of molagent.json, and no placeholder is left", () => {
    const d = join(tmp, "job");
    mkdirSync(join(d, "bin"), { recursive: true });
    copyFileSync(T("methanol.com"), join(d, "methanol.com"));
    writeFileSync(join(d, "bin", "submit"), '#!/bin/bash\necho "$@" > "$(dirname "$0")/../submit.args"\necho "Submitted batch job 4242"\n');
    chmodSync(join(d, "bin", "submit"), 0o755);
    const cfg = join(d, "config.json");
    writeFileSync(cfg, JSON.stringify({ runner: { mode: "slurm", slurm: { submitter: join(d, "bin", "submit"), default_partition: "p1",
      account: "a1", qos: "q1", request_walltime_h: 12 } }, cluster: { module_load_cmd: "module load", scratch_dir: "/tmp/$SLURM_JOB_ID",
      preflight: { allocation_cmd: "echo ALLOC" } }, binaries: { gaussian: "g16", gaussian_module: "gaussian/g16" } }));
    const r = dc(["job", join(d, "methanol.com")], { MOLAGENT_EFFECTIVE_CONFIG: cfg, MOLAGENT_PKG_ROOT: PKG });
    assert(r.code === 0 && /Submitted batch job 4242/.test(r.out) && /\$ echo ALLOC/.test(r.out), `exit ${r.code} ${last(r)}`);
    const job = readFileSync(join(d, "run_g16.slurm"), "utf8");
    for (const want of ["#SBATCH --ntasks=4", "#SBATCH --mem=2gb", "#SBATCH --time=12:00:00", "#SBATCH --account=a1",
                        "#SBATCH --partition=p1", "#SBATCH --qos=q1", "module load gaussian/g16", "export GAUSS_SCRDIR=/tmp/$SLURM_JOB_ID",
                        "g16 < methanol.com > methanol.log"]) {
      assert(job.includes(want), `job script lacks ${want}`);
    }
    assert(!job.includes("__"), "a placeholder is left");
    assert(readFileSync(join(d, "submit.args"), "utf8").trim() === join(d, "run_g16.slurm"), "submitter arguments");
  });
} finally {
  rmSync(tmp, { recursive: true, force: true });
}
report();
