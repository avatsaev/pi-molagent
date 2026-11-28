---
name: ligpargen-from-mol
description: INTERNAL — forcefield-opls runs its scripts. It checks with RDKit and OpenBabel which molecule a structure is, runs one LigParGen v2.1 + BOSS 5.1 job on that molecule, and copies the requested force-field formats out. Use when forcefield-opls or a maintainer runs mol_to_smiles.sh or parameterize.sh. Not for an OPLS-AA force field, LigParGen parameters or a LAMMPS data file as the user asks for them (use forcefield-opls).
---

# ligpargen-from-mol

Writes OPLS-AA parameters for one whole molecule of at most 200 atoms, with CM1A-LBCC charges, or CM1A charges when its net charge `USE_CHARGE` is not 0, at a geometry LigParGen builds from `USE_SMILES` (with `--input`, at the input geometry): `<outdir>/<safe_name>.lammps.lmp` and any other requested format, after RDKit and OpenBabel agree which molecule it is.

## Inputs

| input | from | default |
|---|---|---|
| `<input>`: one molecule as `smiles:<smiles>`, or an absolute path to `.mol2`, `.sdf`, `.mol`, `.pdb` or `.xyz`; `.pdb` and `.xyz` carry no bond orders, so OpenBabel perceives them | user | — |
| `<molname>`: a short name; `<safe_name>` is it with every character outside `A-Za-z0-9_-` replaced by `_` | user | — |
| `<resname>`: 3-character residue code | user | the first 3 letters of `<molname>`, upper case, padded with `X` |
| `<outdir>`: absolute output folder, on storage the compute nodes see | user | — |
| formats | config | `ligpargen.default_formats`, else `lammps` |
| charge model | config | `ligpargen.charge_model`, else CM1A-LBCC |
| where step 1 runs | config | `cluster.login_node_python_stdlib_only` (default `true`) |
| BOSS container, BOSS folder, LigParGen source and its python | config | `ligpargen.container`, `ligpargen.boss_dir`, `ligpargen.src_dir`, `ligpargen.conda_python`, read by `lib/resolve_ligpargen.sh` |
| RDKit and OpenBabel, when not on `PATH` | config | `ligpargen.conda_profile`, `ligpargen.conda_env` (default `ligpargen`) |
| container runtime | config | `binaries.apptainer`, else `apptainer` or `singularity` on the compute node's `PATH` |
| scheduler | config | `runner.mode` (default `slurm`), `runner.slurm.default_partition`, `runner.slurm.account`, `runner.slurm.qos`, `runner.slurm.submitter` (default `sbatch`) |
| package root and effective config | run | `$MOLAGENT_PKG_ROOT`, `$MOLAGENT_EFFECTIVE_CONFIG`, set by pi |

## Steps

1. Identify the molecule. OpenBabel and RDKit each read the input (RDKit reads a `.mol2` directly, keeping its bond orders), their InChIs must agree, and the InChI is turned back into a canonical SMILES without explicit H, `USE_SMILES`. On a login node with `cluster.login_node_python_stdlib_only` true, run the second command: it writes the check as a job script, submits it through `runner.slurm`, waits for the job, then up to 60 s for its output file to show. Else run the first.

   ```bash
   mkdir -p <outdir>/.slurm && bash $MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol/scripts/mol_to_smiles.sh "<input>" > <outdir>/.slurm/identity.txt 2>&1; echo "IDENT_EXIT=$?"; grep -E "^(VERDICT|USE_|  OB|  RD)|Atoms \(incl H\)" <outdir>/.slurm/identity.txt
   ```

   ```bash
   mkdir -p <outdir>/.slurm && rm -f <outdir>/.slurm/identity.txt && printf '#!/bin/bash\nbash %q %q\n' $MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol/scripts/mol_to_smiles.sh "<input>" > <outdir>/.slurm/identity.sh && SB=$(python3 -c 'import json,os; s=(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner") or {}).get("slurm") or {}; print(" ".join([s.get("submitter") or "sbatch", "--wait", "--nodes=1", "--ntasks=1", "--time=00:10:00", "--mem=4gb", "--partition=" + str(s.get("default_partition") or "")] + ["--%s=%s" % (k, s[k]) for k in ("account", "qos") if s.get(k)]))') && $SB --output=<outdir>/.slurm/identity.txt <outdir>/.slurm/identity.sh; e=$?; for i in $(seq 30); do [ -s <outdir>/.slurm/identity.txt ] && break; sleep 2; done; echo "IDENT_EXIT=$e"; grep -E "^(VERDICT|USE_|  OB|  RD)|Atoms \(incl H\)" <outdir>/.slurm/identity.txt
   ```

   Report `USE_SMILES`, `USE_FORMULA` and `USE_CHARGE` to the user before submitting: `USE_SMILES` is the form LigParGen parameterizes, the net charge comes from the structure alone, and the user confirms both are the intended form and protonation state.

2. Check the size: atoms with H (the total that `WHOLE_ATTEMPT_MAX` of opls-pipeline's `08_auto_design.py` limits to 200), heavy atoms, and valence orbitals (4 per heavy atom, 1 per H).

   ```bash
   python3 -c 'import re,sys; t=open(sys.argv[1]).read(); n=int(re.search(r"Atoms \(incl H\): *(\d+)",t).group(1)); f=re.search(r"^USE_FORMULA: (\S+)",t,re.M).group(1); h=sum(int(c or 1) for c in re.findall(r"H(\d*)(?![a-z])",f)); print("N_ATOMS=%d HEAVY=%d ORBITALS=%d" % (n, n-h, 4*(n-h)+h))' <outdir>/.slurm/identity.txt
   ```

3. Choose the formats, the residue name and the charge model. Formats come from `default_formats` or the user's list; one LigParGen run writes them all, and `--formats` picks the ones copied out. Add `--charge-model <charge_model>` when the printed charge model is set and is not CM1A-LBCC, and `--opt 1`, `2` or `3` only when the user asks for a BOSS optimization.

   ```bash
   python3 -c 'import json,os; lg=json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("ligpargen") or {}; print("default_formats=" + ",".join(lg.get("default_formats") or ["lammps"]), "charge_model=" + str(lg.get("charge_model")))'
   ```

4. Submit with `USE_SMILES` from step 1. Put `--input <input>` in place of `--smiles "<use_smiles>"` only when the user chose it after a valence error, another net charge or an OpenBabel geometry (`references/failures.md`), or for a zwitterion (Limits). With `runner.mode` local the container runs here in the foreground: on a login node, ask the user to set `runner.mode` to `slurm` first.

   ```bash
   set -o pipefail; bash $MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol/scripts/parameterize.sh --smiles "<use_smiles>" --molname <molname> --resname <resname> --formats <formats> --outdir <outdir> 2>&1 | tee <outdir>/.slurm/submit.txt; echo "SUBMIT_EXIT=$?"
   ```

5. Check the files: every requested file is there and not empty, and the job output has no `WARN: no … produced` line. For other formats than `lammps`, list `*.gmx.itp *.gmx.gro`, `*.openmm.xml *.openmm.pdb`, `*.charmm.prm *.charmm.rtf *.charmm.pdb`, `*.tinker.xyz *.tinker.key`, `*.q.prm *.q.lib *.q.pdb`, `*.desmond.cms`, `*.xplor.top *.xplor.param`, `*.pqr` or `*.z`. Any other output goes to `references/failures.md`. With `runner.mode` slurm, wait for the job and read its log:

   ```bash
   while squeue -h -j <job_id> 2>/dev/null | grep -q .; do sleep 30; done; grep "^DONE " <outdir>/.slurm/<safe_name>_<job_id>.log; ls -l <outdir>/*.lammps.lmp; grep -m1 " atoms$" <outdir>/<safe_name>.lammps.lmp; grep -c "^WARN: no " <outdir>/.slurm/<safe_name>_<job_id>.log; grep -n -iE "error|Traceback|not found|Explicit valence" <outdir>/.slurm/<safe_name>_<job_id>.err | head -20
   ```

   With `runner.mode` local, the job ran in step 4 and its output is in `submit.txt`:

   ```bash
   grep "^DONE " <outdir>/.slurm/submit.txt; ls -l <outdir>/*.lammps.lmp; grep -m1 " atoms$" <outdir>/<safe_name>.lammps.lmp; grep -c "^WARN: no " <outdir>/.slurm/submit.txt; grep -n -iE "error|Traceback|not found|Explicit valence" <outdir>/.slurm/submit.txt | head -20
   ```

6. Check what LigParGen read: this command prints the net charge it found, the charge model it used and how it built the geometry; a charge other than `USE_CHARGE` or an OpenBabel geometry goes to `references/failures.md`. Then report the SMILES and formula of step 1, `USE_CHARGE`, `N_ATOMS`, these lines, the `--opt` level, every produced file with its size, and the job log.

   ```bash
   grep -h -E "AUTO DETECTED CHARGE|CHARGE ALGORITHM USED|3D coordinates generated" <outdir>/.ligpargen_work/<safe_name>/<safe_name>.log
   ```

## Results

| printed | next action |
|---|---|
| `IDENT_EXIT=0`, `VERDICT: ✅ InChI MATCH`, `USE_SMILES` without a `.`, `USE_FORMULA`, `USE_CHARGE` | step 2 |
| `IDENT_EXIT=0` and `USE_SMILES` with a `.` | the input holds more than one molecule: STOP; one run per molecule |
| `IDENT_EXIT=1`, `VERDICT: ⚠ InChI MISMATCH` with the `OB:` and `RD:` InChIs; an empty InChI means that tool made none, and the first lines of `identity.txt` say why (`Explicit valence …`: RDKit could not read the input; `Unrecognized bond type …`) | STOP: show both InChIs and ask the user for a corrected file or a SMILES; use neither |
| `IDENT_EXIT=1`, no `VERDICT` line, and `identity.txt` ends in a Python traceback | the input could not be read: STOP; ask the user for another file or a SMILES |
| `IDENT_EXIT=0` and no `identity.txt` (step 1's job) | run the grep of step 1 again; still no file: read the job's state with `sacct -j <job_id> -X -n -o State,ExitCode` (`<job_id>` from `Submitted batch job`), then ask the user |
| `IDENT_EXIT=2`: usage, or `ERROR: input file not found` | check `<input>` |
| `IDENT_EXIT=3` (exit 3), `ERROR: obabel/RDKit not on PATH and ligpargen.conda_profile not set` | the user sets `ligpargen.conda_profile` and `ligpargen.conda_env`, then runs `/molagent:doctor` |
| `N_ATOMS` above 200 | STOP; use forcefield-opls |
| `N_ATOMS` at most 200, and `HEAVY` above 106 or `ORBITALS` above 494 | tell the user LigParGen may return nothing at this size: it ran at 101 heavy atoms and 490 orbitals and at 99 and 494, and returned nothing at 108 and 506 and at 113 and 508. Go on; on empty output, act on the first matching row of `references/failures.md` |
| `JOB_ID=`, `SCRIPT=`, `OUTDIR=`, `WAIT:`, `SUBMIT_EXIT=0` | step 5, first command |
| `DRY_RUN=1` and the job script (`runner.mode` dry-run) | show the script; nothing was submitted |
| `RUN_MODE=local`, then `DONE local` (`DONE <job_id>` inside a batch job) and `SUBMIT_EXIT=0` | step 5, second command |
| `ERROR: apptainer/singularity not found on node` with `SUBMIT_EXIT=2` (`runner.mode` local) | act on the first matching row of `references/failures.md` |
| step 5: `DONE` in the job log or `submit.txt`, every requested file non-empty, `<n> atoms` equal to `N_ATOMS`, `WARN` count 0, no error line | step 6 |
| step 5: anything else, the job log there (`runner.mode` slurm) or `submit.txt` (local) | act on the first matching row of `references/failures.md` |
| step 6: `AUTO DETECTED CHARGE: <q>` with `<q>` equal to `USE_CHARGE`, and no `3D coordinates generated with PYBEL` line | report as step 6 says; done |
| step 6: anything else | act on the first matching row of `references/failures.md` |
| `SUBMIT_EXIT=1` (exit 1), `ERROR: Missing LigParGen config keys: …` | the user adds exactly those keys to molagent.json, then runs `/molagent:doctor` |
| `SUBMIT_EXIT=1` (exit 1), `MOLAGENT_PKG_ROOT` or `MOLAGENT_EFFECTIVE_CONFIG is not set`, or `ERROR: MOLAGENT_EFFECTIVE_CONFIG not set or missing` | run it inside pi; if molagent was never set up, the user runs `/molagent:init`, then `/molagent:doctor` |
| `SUBMIT_EXIT=2` (exit 2): `Missing --<flag>`, `Need --smiles or --input`, `--smiles and --input are mutually exclusive`, `Input file not found`, `Unknown format: <fmt>`, `Unknown arg: <arg>` | correct the options; the partition comes only from molagent.json |
| `SUBMIT_EXIT=4` (exit 4), `ERROR: runner.slurm.default_partition not set in molagent.json.` | the user sets it, and account or qos if the site needs them, then runs `/molagent:doctor` |
| `SUBMIT_EXIT=5` (exit 5), `ERROR: computed an empty container bind list` | report it with `<outdir>` |
| `sbatch: error:` or another rejection of the partition, account or qos by the submitter (step 1 with `IDENT_EXIT=1` and no `identity.txt`, or `SUBMIT_EXIT=1`) | quote the rejection; ask the user which values to put in molagent.json |
| step 5, `runner.mode` slurm: the job left the queue with no `.log` | read `<outdir>/.slurm/submit.txt`, then ask the user |

## Options

Options of `parameterize.sh`:

| option | default | meaning |
|---|---|---|
| `--smiles "<smiles>"` | — | the molecule: `USE_SMILES` of step 1 |
| `--input <file>` | — | the molecule as a file with all its H, instead of `--smiles`; only on the user's choice |
| `--molname <name>` | — | names the files `<safe_name>.*` |
| `--resname <abc>` | — | 3-character residue code |
| `--formats <list>` | — | comma-separated, from the 10 formats `lammps`, `gromacs`, `openmm`, `charmm`, `tinker`, `q`, `desmond`, `xplor`, `pqr`, `boss` |
| `--outdir <folder>` | — | where the files are copied |
| `--charge-model CM1A\|CM1A-LBCC` | CM1A-LBCC | LigParGen charge model |
| `--opt 0\|1\|2\|3` | 0 | BOSS optimization level; 0 = single point at the starting geometry |

## Outputs

| file | content |
|---|---|
| `<outdir>/<safe_name>.lammps.lmp` | the LAMMPS parameters; the other requested formats beside it |
| `<outdir>/.slurm/identity.txt` | the identity check of step 1 |
| `<outdir>/.slurm/identity.sh` | the job script of step 1 on a compute node |
| `<outdir>/.slurm/<safe_name>.slurm` | the job script: 1 node, 1 task, 4 GB, 30 min |
| `<outdir>/.slurm/<safe_name>_<job_id>.log`, `<outdir>/.slurm/<safe_name>_<job_id>.err` | job output (`runner.mode` slurm) |
| `<outdir>/.slurm/submit.txt` | what the submission printed; in `runner.mode` local, also the job output |
| `<outdir>/.ligpargen_work/<safe_name>/` | LigParGen's working folder with its log `<safe_name>.log`, emptied when the job starts |
| `<outdir>/parameterized.log` | one line per run, written even when the run failed |

## Limits

| cannot do | use instead |
|---|---|
| a molecule above 200 atoms, or one BOSS returns nothing for | forcefield-opls |
| a polymer chain | forcefield-opls with `--head`, `--tail` and `--n-monomers` |
| several molecules, a box or a mixture | one run per molecule; solvent-pack and merge-data |
| a zwitterion through `--smiles`: `USE_SMILES` is its neutral form (`[NH3+]CC(=O)[O-]` gives `NCC(=O)O`, `USE_CHARGE` 0), and so is the force field | on the user's choice, `--input <file>` with the zwitterion's structure and all its H: glycine's `.sdf` kept the zwitterion, its `.mol2` failed in LigParGen; for a `smiles:` input, ask for a structure file and start again at step 1 |
| DFT (CM5) charges | dft-charges-v2 |
| other job resources than 1 node, 1 task, 4 GB, 30 min | none; ask the user |
| a partition on the command line (`--partition` exits 2), or `runner.slurm.fallback_partitions` | `runner.slurm.default_partition` in molagent.json |
| counting rings, atoms or side chains | structure-analyze |
