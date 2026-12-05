---
name: gaussian
description: Entry point of the Gaussian skills - which gaussian-* skill does what, if Gaussian is set up, the skills of a multi-job workflow, and what no skill covers - an input by hand, Link 0 lines, a failed job and its restart. Use when the user asks which Gaussian skill to use, is Gaussian set up, set up Gaussian for molagent, add Gaussian to molagent, how to get from a structure to a UV spectrum, fix my Gaussian input, my Gaussian job failed, or restart from the checkpoint. Not for a new input (use gaussian-input-builder), reading a log (use gaussian-parse-output) or a scan (use gaussian-scan).
---

# gaussian

Sends a Gaussian request to the gaussian-* skill that does it, tells whether Gaussian is set up, and holds the Gaussian knowledge for inputs and jobs that no skill writes.

## Inputs

| input | from | default |
|---|---|---|
| the user's request | user | — |
| Gaussian: `binaries.gaussian_module`, `binaries.gaussian`, `binaries.gaussian_root` | config | — |
| the user's Gaussian input (`.com`, `.gjf`), its log (`.log`, `.out`) and checkpoint (`.chk`) | file | — |

## Steps

1. Find the task in this table, read that skill's SKILL.md at `$MOLAGENT_SKILLS/<name>/SKILL.md` and follow it. A task of several jobs follows `references/workflows.md`. Go on to step 2 only for a task no skill does, or for a question about Gaussian itself.

   | task | skill |
   |---|---|
   | check a structure or SMILES before an input: connectivity, fragments, charge, multiplicity | gaussian-structure-check |
   | one new input from a structure file or a SMILES: route, method, basis, solvent, Gen/GenECP | gaussian-input-builder |
   | a single point from a finished optimization, or check a prepared single point | gaussian-sp |
   | a frequency or Opt Freq input from a finished optimization, or check a prepared one | gaussian-freq |
   | repair imaginary frequencies: displace along the mode, a new Opt Freq input | gaussian-fix-imag |
   | the inputs of an optimally tuned omega workflow, with an external xtune run | gaussian-tuned-omega |
   | TDDFT or TDA excited-state inputs: vertical, Opt, Freq, adiabatic | gaussian-tddft |
   | the inputs of an interaction, binding or counterpoise energy | gaussian-deltae |
   | the inputs of a PES scan: relaxed ModRedundant, rigid, separation, GIC | gaussian-scan |
   | the cation and anion optimizations of an adiabatic IP and EA, and IP and EA from the logs | gaussian-adiabatic-ip-ea |
   | read a finished or crashed log: termination, energies, geometry, frequencies, orbitals, charges | gaussian-parse-output |
   | IR and Raman spectra from a frequency log | gaussian-ir-raman |
   | excited states and UV-Vis spectra from TDDFT logs | gaussian-tddft-analysis |
   | ΔE of the jobs gaussian-deltae prepared | gaussian-deltae-analysis |
   | the energy profile of finished scans | gaussian-scan-analysis |
   | Hirshfeld-CM5 charges written into a force field | dft-charges-v2 |

2. Tell whether Gaussian is set up. Gaussian runs only inside batch jobs: the gaussian-* skills read ready on every machine (they need Python 3; RDKit only for a SMILES, matplotlib only for plots), and `/molagent:doctor` may show `gaussian` as not found where pi runs. The jobs load `binaries.gaussian_module` and start `binaries.gaussian`; read both:

   ```bash
   python3 -c 'import json, os; b = json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("binaries", {}); print("binaries.gaussian_module =", b.get("gaussian_module")); print("binaries.gaussian =", b.get("gaussian"))'
   ```

   An empty module means the jobs load none: then `g16` must be on the jobs' PATH. When that is unknown, tell the user, name the keys and the routes of `$MOLAGENT_PKG_ROOT/tools/gaussian.md` (sections Find, Install and Config), and wait. Gaussian is licensed; molagent never installs it. The `check:` line of that file reads `l1.exe` beside `g16` and starts no Gaussian job; it runs where the module loads, as a short batch job after the user's yes when the module system exists only on the compute nodes.
3. Each gaussian-* skill writes inputs and starts no Gaussian. Each input runs as a batch job of molagent.json's `runner.*` keys, submitted through `$MOLAGENT_PKG_ROOT/lib/molagent_runner.py`, with Gaussian from `binaries.gaussian` and `GAUSS_SCRDIR` from `cluster.scratch_dir`, as gaussian-scan's step 11 says. dft-charges-v2 and dihedral-fit-pipeline submit their own Gaussian jobs. The job asks for the cores of `%nprocshared` on one node and memory above `%mem` (`references/inputs.md`).
4. For an input written or changed by hand: start from the user's own finished input of the same kind; copy its route and `IOp` settings word for word. The method and the basis come from the user: ask when they are not given, and wait. Check every section with `references/inputs.md`, show the user the input and wait for a yes before it runs.
5. For a failed job: run gaussian-parse-output on its log first. Then read the lines before `Error termination` in the log and the job's own output, find the case in the Results below or in `references/inputs.md`, tell the user the cause and the fix, and wait.
6. Report the files written or changed; then stop.

## Results

| printed | next action |
|---|---|
| `binaries.gaussian_module = <module>` (step 2) | the jobs load that module; the check of `tools/gaussian.md` confirms it |
| `binaries.gaussian_module = None` (step 2) | ask the user for the module, the path of `g16`, or whether Gaussian is not available (`tools/gaussian.md`) |
| `Gaussian 16` from the check line (step 2) | the Gaussian files are there and readable; the licence shows in the first real job |
| `Permission denied` on `l1.exe` or `g16` | this user may not read the Gaussian files: the site's licence group (`tools/gaussian.md`, Install) |
| `g16: command not found` in a job | the module is not loaded or `binaries.gaussian_module` names no module of this site; ask the user |
| a job that stops at once naming the scratch folder | `GAUSS_SCRDIR` is missing or not writable: the user corrects `cluster.scratch_dir` |
| `Error termination` (step 5) | the lines before it name the failing link; `references/inputs.md`; a stopped optimization restarts from its checkpoint |
| `Normal termination of Gaussian` with an unconverged optimization | gaussian-parse-output's report; a restart from the checkpoint |

## Options

None.

## Outputs

| file | content |
|---|---|
| `<new_input>.com`: a new input or the user's input copied under a new name | the input written or changed by hand |

## Limits

| cannot do | use instead |
|---|---|
| run Gaussian, check a licence | the user's batch job |
| install Gaussian | the site's help desk or Gaussian, Inc. (`tools/gaussian.md`) |
| periodic DFT (VASP, CP2K) | none yet |
| choose a method or a basis for the user | the user |
