# molagent — Quantum (Gaussian) Skill Catalogue

Reference for the **15 `gaussian-*` skills** bundled with molagent. These skills
cover the full lifecycle of a Gaussian DFT / TDDFT calculation as
**file-building** and **file-parsing** tools — they do **not** execute Gaussian
themselves. The user runs `g16` separately (typically via SLURM; see
[`steering/knowledge/gaussian.md`](https://github.com/avatsaev/pi-molagent/blob/main/steering/knowledge/gaussian.md) for the
canonical template).

> The Gaussian skills share their building blocks with the rest of the package.
> Structure files are read and written by structure-convert's `molio`, Gaussian
> input text by gaussian-input-builder's `gaussian_input.py`, the values of Gaussian
> logs by gaussian-parse-output's `parse_output.py`. The OPLS-AA / LAMMPS side uses them
> too: `dft-charges-v2` writes its Gaussian input with gaussian-input-builder and
> reads its CM5 charges with gaussian-parse-output; `dihedral-fit-pipeline` writes
> its torsion scans with gaussian-scan.

---

## At a glance

```
                ┌─────────────────────────────────────────────────────────────────┐
                │ Step 1                                                          │
                │   gaussian-structure-check  ── check SMILES / xyz / pdb / .com  │
                └─────────────────────────────┬───────────────────────────────────┘
                                              ↓ (structure + charge/mult)
                ┌─────────────────────────────────────────────────────────────────┐
                │ Step 2 — input builders (write .com, do not run g16)            │
                │                                                                 │
                │   gaussian-input-builder  (generic .com writer + DB validation) │
                │     │                                                           │
                │     │ its gaussian_input.py writes the inputs of ↓              │
                │   gaussian-sp           Single point from an optimization       │
                │   gaussian-freq         Frequency + thermochemistry             │
                │   gaussian-fix-imag     Repair imaginary modes (iterative)      │
                │   gaussian-tuned-omega  Inputs of an ω-tuning (xtune) workflow  │
                │   gaussian-tddft        Excited states (TDDFT / TDA)            │
                │   gaussian-deltae       ΔE / binding / counterpoise             │
                │   gaussian-scan         PES scans (6 modes)                     │
                │   gaussian-adiabatic-ip-ea   Cation / anion Opt (prepare)       │
                └─────────────────────────────┬───────────────────────────────────┘
                                              ↓ (one or many .com files)
                                          ┌───────┐
                                          │ USER  │ runs g16 (SLURM)
                                          └───┬───┘
                                              ↓ (.log / .out files)
                ┌─────────────────────────────────────────────────────────────────┐
                │ Step 4 — output analyzers (read .log/.out, do not run g16)      │
                │                                                                 │
                │   gaussian-parse-output      Generic parser (status, E, geo, …) │
                │   gaussian-ir-raman          IR spectrum, Raman, scaling factor │
                │   gaussian-tddft-analysis    UV-vis + MO contributions          │
                │   gaussian-deltae-analysis   Assemble final binding / ΔE        │
                │   gaussian-scan-analysis     Energy vs scan coord + min/max     │
                │   gaussian-adiabatic-ip-ea   IP_ad / EA_ad (analyze)            │
                └─────────────────────────────────────────────────────────────────┘
```

---

## Skill catalogue

| Skill | Step | Script | One-line purpose | Inputs | Outputs | Pairs with |
|---|---|---|---|---|---|---|
| `gaussian-structure-check` | 1 | `check_structure.py` | Check structure, connectivity, fragments, valence/coordination, charge/multiplicity: PASS, WARNING or REVIEW_REQUIRED | SMILES; com/gjf/gau/inp, xyz, pdb/ent, mol, sdf, mol2 | summary (full report with `--details`); `<prefix>_step1_structure_check.json` with `--json` | runs before everything in step 2 |
| `gaussian-input-builder` | 2 | `prepare_input.py` (module `gaussian_input.py`) | Generic `.com` writer; validates functional / basis / solvent against local DBs | structure file or SMILES + job / method / basis / solvent flags | one `.com`; `<title>.step2_decision.json` with `--json` | its `gaussian_input.py` writes the inputs of every 2-x skill |
| `gaussian-sp` | 2-0 | `sp_workflow.py` | Single-point energy from a finished optimization; checks a prepared input as a single point | the optimization `.log`, its `.chk`, or a `.com` with optimized coordinates; a prepared `.com` | one `.com` (no `Opt`, no `Freq`) | `gaussian-parse-output` |
| `gaussian-freq` | 2-1 | `freq_workflow.py` | Frequency / thermochemistry from a finished optimization; checks a prepared `Freq` or `Opt Freq` input | the optimization `.log`, its `.chk`, or a `.com` with optimized coordinates; a prepared `.com` | one `.com` (`Freq`) | `gaussian-fix-imag`, `gaussian-ir-raman` |
| `gaussian-fix-imag` | 2-2 | `fix_imaginary.py` | Repair imaginary modes by displacing along the normal mode | prior frequency `.log` with imag freqs | new `.com` (`Opt Freq`) | iterate until all real, then `gaussian-ir-raman` |
| `gaussian-tuned-omega` | 2-3 | `tuned_omega.py` | Inputs of an optimally-tuned-ω workflow for a range-separated functional (ωB97XD, LC-ωPBE, LC-BLYP, CAM-B3LYP); xtune tunes ω | the untuned Opt `.log`; xtune's `*-tuned.gjf`; the tuned Opt and Freq `.log`s | the tuning SP `.com`, tuned Opt and Freq `.com`s, a displaced tuned Opt `.com`; the xtune and gaussian-tddft commands | `gaussian-tddft` |
| `gaussian-tddft` | 2-4 | `excited_state.py` | Excited-state TDDFT / TDA: vertical, Opt, Freq, Opt Freq, adiabatic | a finished ground-state Opt `.log`, a prepared `.com`, or a `.chk` with its `.com` | one `.com` per job (`TD` or `TDA`) + a summary | `gaussian-tddft-analysis` |
| `gaussian-deltae` | 2-5 | `deltae_workflow.py` | ΔE / interaction / binding / counterpoise (BSSE) inputs | the complex (`.xyz`, `.com`, `.log`) + fragment atom ranges or files | complex `.com` + per-fragment `.com`s, or one `Counterpoise=N` `.com`; a manifest | `gaussian-deltae-analysis` |
| `gaussian-scan` | 2-6 | `scan_workflow.py` | PES scan in 6 modes (relaxed, rigid-gaussian, external-rigid, external-relaxed, gic-relaxed, auto-gic-relaxed) | one geometry (`.xyz`, `.com`, `.log`) + scan coordinates or fragments | one or many `.com`s + a manifest | `gaussian-scan-analysis` |
| `gaussian-adiabatic-ip-ea` | 2-7, 4-5 | `adiabatic_ip_ea.py` | Adiabatic IP and EA: the cation and anion Opt inputs (`prepare`), IP_ad and EA_ad (`analyze`) | the optimized neutral `.log`; then the neutral, cation and anion Opt `.log`s | cation and anion Opt `.com`s; IP_ad / EA_ad tables (eV) | (terminal) |
| `gaussian-parse-output` | 4-0 | `parse_output.py` | Generic `.log/.out` parser: status, energies, geometry, freqs, thermochemistry, HOMO/LUMO, charges | any Gaussian output | `<stem>_summary.txt`; JSON, geometry, SCF energies, charges on request | use specialised analyzers for richer reports |
| `gaussian-ir-raman` | 4-1 | `ir_spectrum.py` | IR sticks + Gaussian/Lorentzian-broadened IR spectrum, Raman activities, method/basis scaling factors | `.log` of a `Freq` job | IR sticks, broadened IR spectrum, summary; activity table and plot on request | (terminal) |
| `gaussian-tddft-analysis` | 4-2 | `tddft_analysis.py` | UV-vis spectrum + MO contributions + multi-calc comparison + optimized-state and adiabatic energies | `.log`s from `gaussian-tddft` | state tables, UV-vis spectrum and plots, comparison tables, adiabatic energies | (terminal) |
| `gaussian-deltae-analysis` | 4-3 | `deltae_analysis.py` | Assemble final ΔE / binding (electronic, ZPE, H, G); counterpoise-corrected interaction energy | gaussian-deltae's manifest + the finished `.log`s | ΔE tables and summary (BSSE-corrected from a `Counterpoise=N` log) | (terminal) |
| `gaussian-scan-analysis` | 4-4 | `scan_analysis.py` | Energy vs scan coord, minimum / maximum / barrier, plots; scan comparisons, interaction curves | gaussian-scan's manifest + `.log`s, or one scan `.log` | energy table, convergence report, summary; plots and xyz geometries on request | (terminal) |

All scripts live under `skills/<name>/scripts/` and run with plain `python3` —
no GPU, no LAMMPS. They are stdlib-only, with two optional
imports made only inside the function that needs them (never at module load):
RDKit for a SMILES (`gaussian-structure-check`, and `gaussian-input-builder`
through it), and matplotlib for `--plot` of `gaussian-ir-raman`,
`gaussian-tddft-analysis` and `gaussian-scan-analysis`.

---

## Data files (reference DBs)

Two skills ship reference tables that drive validation / defaults:

| Skill | File | Purpose | Env-var override |
|---|---|---|---|
| `gaussian-input-builder` | `data/functionals.txt` | DFT functional keyword aliases | `GAUSSIAN_FUNCTIONAL_DB` |
| `gaussian-input-builder` | `data/basis_sets.txt`  | Basis-set availability + element ranges | `GAUSSIAN_BASIS_DB` |
| `gaussian-input-builder` | `data/solvents.txt`    | Solvent dielectric constants for SCRF | `GAUSSIAN_SOLVENT_DB` |
| `gaussian-ir-raman`      | `data/vibrational_scaling.txt` | Method/basis → scale-factor lookup | `GAUSSIAN_SCALING_DB` |

All defaults are resolved at runtime via `Path(__file__)` so the scripts work
from any CWD. Override by setting the env var, or by passing the corresponding
CLI flag (`--functional-db`, `--basis-db`, `--solvent-db`, `--scaling-db`); the
flag wins over the env var.

Additionally, `gaussian-input-builder` cross-loads the `gaussian-structure-check`
script as a Python module (`importlib.util.spec_from_file_location`) to share
the structure-validation code. The path is resolved relative to the
`skills/` root and is overridable via `GAUSSIAN_STEP1_SCRIPT` or `--step1-script`.

---

## Typical usage

Each command runs in the folder of the user's files; `$MOLAGENT_PKG_ROOT` is the
package root (the extension sets it). Every command below exits 0. A `(user)`
line is a job the user runs, with the file it gives; `→` names the files a
command writes. `--nprocshared 16 --mem 32GB` (`--mem-gb 32` for
gaussian-input-builder) stand for the cores and memory the user names for the
job, and `--request` carries the user's words, as each skill's SKILL.md asks.

### Single-point energy on a SMILES

```bash
# 1. Pre-flight structure check (RDKit builds the 3D structure)
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-structure-check/scripts/check_structure.py \
    --smiles "Cc1ccccc1" --name toluene --state neutral --json
#   → toluene_step1_structure_check.json

# 2. The optimization input (a single point starts from a finished optimization)
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-input-builder/scripts/prepare_input.py \
    --smiles "Cc1ccccc1" --name toluene --state neutral --job opt --method M062X --basis "6-31G(d,p)" \
    --nprocshared 16 --mem-gb 32 --write --json
#   → toluene_opt.com, toluene_opt.step2_decision.json

# (user) runs Gaussian: toluene_opt.com → toluene_opt.log

# 3. The single point in chloroform with CM5 charges, at the optimized geometry
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-sp/scripts/sp_workflow.py \
    --optimized-output toluene_opt.log --solvent chloroform --population cm5 \
    --request "single point in chloroform with CM5 charges" \
    --nprocshared 16 --mem 32GB --output toluene_sp.com --write
#   → toluene_sp.com

# (user) runs Gaussian: toluene_sp.com → toluene_sp.log

# 4. Parse the output: energy, charges
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py toluene_sp.log --write-charges
#   → toluene_sp_summary.txt, toluene_sp_Charges.txt
```

### Frequency + IR spectrum

```bash
# mol_opt.log: the user's finished optimization
# 1. The Freq input at the optimized geometry
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-freq/scripts/freq_workflow.py \
    --optimized-output mol_opt.log --request "freq" \
    --nprocshared 16 --mem 32GB --output mol_freq.com --write
#   → mol_freq.com

# (user) runs Gaussian: mol_freq.com → mol_freq.log

# 2. Check for imaginary modes; one below -20 cm^-1 gets a displaced Opt Freq input
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-fix-imag/scripts/fix_imaginary.py --freq-output mol_freq.log
#   → nothing written
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-fix-imag/scripts/fix_imaginary.py --freq-output mol_freq.log \
    --write --details --nprocshared 16 --mem 32GB --output mol_fixed.com
#   → mol_fixed.com

# (user) runs Gaussian: mol_fixed.com → mol_fixed.log
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-fix-imag/scripts/fix_imaginary.py --freq-output mol_fixed.log
#   → nothing written (an imaginary mode left: mol_freq.log again with --direction=-1, the skill's SKILL.md)

# 3. Once all real, the IR spectrum with the scale factor of the route's method/basis
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-ir-raman/scripts/ir_spectrum.py mol_fixed.log --use-scaling-factor
#   → mol_fixed_ir_sticks.dat, mol_fixed_ir_spectrum.dat, mol_fixed_ir_summary.txt
```

### TDDFT with ω-tuning (CT-prone chromophore)

```bash
# mol_opt.log: the user's finished ground-state optimization, without tuned IOPs
# 1. The single point xtune tunes, and the xtune command
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py \
    --stage prepare-tuning-input --source mol_opt.log \
    --xtune-script xtune_g16_python3.py --criterion Jn2 --omega-bound 0.0,0.3 \
    --nprocshared 16 --mem 32GB --write
#   → mol_opt_wt.com, prepare-tuning-input_tuned_omega_summary.txt

# (user) runs xtune (it runs Gaussian): python xtune_g16_python3.py -c Jn2 -b 0.0,0.3 mol_opt_wt.com → mol_opt_wt-tuned.gjf

# 2. The tuned ground-state Opt, with xtune's IOP(3/107) and IOP(3/108)
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py \
    --stage prepare-tuned-opt --tuned-gjf mol_opt_wt-tuned.gjf --source mol_opt.log \
    --output-prefix mol_tuned_opt --nprocshared 16 --mem 32GB --write
#   → mol_tuned_opt.com, prepare-tuned-opt_tuned_omega_summary.txt

# (user) runs Gaussian: mol_tuned_opt.com → mol_tuned_opt.log

# 3. The tuned Freq, a separate job
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py \
    --stage prepare-tuned-freq --tuned-opt-output mol_tuned_opt.log \
    --template-input mol_tuned_opt.com --output-prefix mol_tuned_freq \
    --nprocshared 16 --mem 32GB --write
#   → mol_tuned_freq.com, prepare-tuned-freq_tuned_omega_summary.txt

# (user) runs Gaussian: mol_tuned_freq.com → mol_tuned_freq.log
#   (an imaginary mode below -20 cm^-1: the fix-imag stage first, see the skill's SKILL.md)

# 4. The gaussian-tddft command that keeps the tuned IOPs
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py \
    --stage tddft-command --tuned-freq-output mol_tuned_freq.log \
    --template-input mol_tuned_opt.com --tddft-request "UV spectrum"
#   → nothing written (prints the excited_state.py command)

# 5. Vertical TDDFT, 20 singlets, at the tuned level
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tddft/scripts/excited_state.py \
    --optimized-output mol_tuned_freq.log --template-input mol_tuned_opt.com \
    --request "UV spectrum" --job vertical --manifold singlets --nstates 20 --tuned-omega \
    --nprocshared 16 --mem 32GB --output mol_td.com --write
#   → mol_td.com, mol_tuned_freq_excited_state_summary.txt

# (user) runs Gaussian: mol_td.com → mol_td.log

# 6. The UV-vis spectrum, Lorentzian with HWHM 0.15 eV (FWHM 0.3 eV)
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tddft-analysis/scripts/tddft_analysis.py mol_td.log \
    --uvvis --plot --line-shape lorentzian --hwhm-ev 0.15
#   → mol_td_tddft_summary.txt, mol_td_tddft_states.dat, mol_td_uvvis_sticks.dat,
#     mol_td_uvvis_spectrum.dat, mol_td_uvvis_spectrum_wavelength.dat,
#     mol_td_uvvis_spectrum_energy_normalized.png, mol_td_uvvis_spectrum_wavelength_normalized.png
```

### Binding energy (counterpoise)

```bash
# complex.xyz: the complex, here a water dimer (atoms 1-3 and 4-6)
# 1. Dry run: the fragments and the planned job
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-deltae/scripts/deltae_workflow.py \
    --complex-input complex.xyz --mode counterpoise \
    --fragment "A:1-3" --fragment "B:4-6" --method wB97XD --basis "6-31G(d,p)"
#   → nothing written

# 2. The fragments confirmed: one Counterpoise=2 job and the manifest
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-deltae/scripts/deltae_workflow.py \
    --complex-input complex.xyz --mode counterpoise \
    --fragment "A:1-3" --fragment "B:4-6" --method wB97XD --basis "6-31G(d,p)" \
    --nprocshared 16 --mem 32GB --confirm-fragments --write
#   → complex_counterpoise.com, complex_deltaE_workflow_summary.txt, complex_deltaE_manifest.json

# (user) runs Gaussian: complex_counterpoise.com → complex_counterpoise.log

# 3. The counterpoise-corrected interaction energy
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-deltae-analysis/scripts/deltae_analysis.py \
    --manifest complex_deltaE_manifest.json --output-prefix complex
#   → complex_deltaE_summary.txt, complex_deltaE_components.dat, complex_deltaE_results.dat,
#     complex_counterpoise_summary.dat, complex_deltaE_analysis.json
```

### PES scan

```bash
# dme.xyz: the molecule, here 1,2-dimethoxyethane (dihedral 2-5-6-9)
# 1. Dry run of a relaxed dihedral scan in one Gaussian job: 36 steps of 10 degrees
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py \
    --input dme.xyz --scan-mode relaxed --coord D:2,5,6,9:36:10.0 \
    --method wB97XD --basis "6-31G(d,p)"
#   → nothing written

# 2. Write it
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-scan/scripts/scan_workflow.py \
    --input dme.xyz --scan-mode relaxed --coord D:2,5,6,9:36:10.0 \
    --method wB97XD --basis "6-31G(d,p)" --mem 32GB --nprocshared 16 --write
#   → dme_relaxed_relaxed_scan.com, dme_relaxed_scan_workflow_summary.txt, dme_relaxed_scan_manifest.json

# (user) runs Gaussian: dme_relaxed_relaxed_scan.com → dme_relaxed_relaxed_scan.log

# 3. Check the log, then the energy profile
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py dme_relaxed_relaxed_scan.log
#   → dme_relaxed_relaxed_scan_summary.txt
python3 $MOLAGENT_PKG_ROOT/skills/gaussian-scan-analysis/scripts/scan_analysis.py \
    --manifest dme_relaxed_scan_manifest.json --plot --output-prefix dme
#   → dme_scan_energy_table.dat, dme_scan_convergence_report.txt, dme_scan_summary.txt,
#     dme_pes_kcalmol.png, dme_pes_eV.png
```

See each skill's `SKILL.md` for the authoritative flag list.

---

## What these skills do NOT do

- **Do not run Gaussian.** No script starts `g16` or submits a job; the user
  runs each input (the canonical SLURM template is in
  [`steering/knowledge/gaussian.md`](https://github.com/avatsaev/pi-molagent/blob/main/steering/knowledge/gaussian.md)).
  gaussian-scan's last step has its inputs run as batch jobs, submitted as
  molagent.json's `runner` says through `lib/molagent_runner.py`;
  `dft-charges-v2`, outside this set, submits its own Gaussian job the same way.
- **Do not heavy-compute on the login node.** No NumPy/SciPy/Torch anywhere;
  RDKit and matplotlib are imported only for a SMILES and for `--plot`.
- **Do not stand apart from the OPLS-AA / LAMMPS skills.** They import
  structure-convert's `molio`, gaussian-input-builder's `gaussian_input.py` and
  gaussian-parse-output's `parse_output.py` (see the note at the top);
  gaussian-scan takes its covalent radii from `lib/check_contacts.py`,
  gaussian-tuned-omega its normal modes and displacements from gaussian-fix-imag's
  `fix_imaginary.py`.

---

## Dependency / readiness

The extension's env-probe (`extension/env-check.ts → SKILL_REQUIREMENTS`)
declares **no binary dependencies** for any `gaussian-*` skill. They are listed
as ready on every host (`SKILLS ready` in the session context, the Skill
Readiness table of `/molagent:doctor`); the scripts need Python 3.

Runtime dependencies (only required for the specific features that use them):

| Feature | Imports |
|---|---|
| `--smiles` of `gaussian-structure-check` and `gaussian-input-builder` | RDKit |
| `--plot` of `gaussian-ir-raman`, `gaussian-tddft-analysis`, `gaussian-scan-analysis` | matplotlib |
| (everything else)                   | Python stdlib only |

Without RDKit a SMILES stops with `ERROR: Could not generate a 3D structure
from SMILES with RDKit: …` (exit 1), and the skill asks the user for a
coordinate file (`.xyz`, `.pdb`, `.mol`, `.mol2`, `.sdf`, `.com`). Without
matplotlib `--plot` writes no PNG; the tables are written as without it.

---

## Cross-references

- [`steering/knowledge/gaussian.md`](https://github.com/avatsaev/pi-molagent/blob/main/steering/knowledge/gaussian.md) —
  how to *run* Gaussian (the SLURM template, g16 module, `%nprocshared` and
  `%mem` matching, `GAUSS_SCRDIR`, restarts, ModRedundant syntax).
  Load in-session with `/gaussian`.
- [`steering/knowledge/hpc.md`](https://github.com/avatsaev/pi-molagent/blob/main/steering/knowledge/hpc.md) — where the
  site's account, partition and walltime live, the allocation check before a
  submission, the SLURM template, modules. Load with `/hpc`.
- [`docs/CONFIG.md`](#config) — molagent.json schema. No key is required by
  the `gaussian-*` scripts; everything is CLI / env-var driven.
  gaussian-tuned-omega's steps find xtune with `lib/resolve_binary.sh xtune`
  (`binaries.xtune`, else PATH, else `xtune_g16_python3.py` in the folder);
  gaussian-scan's batch jobs follow `runner.*`, `binaries.gaussian` and
  `cluster.scratch_dir`.
- Each skill's `SKILL.md` — authoritative flag list and per-skill design notes.

---

## Adding a new gaussian-* skill

Follow the `skill-standard` skill (`skills/skill-standard/SKILL.md`); in short:

1. Create `skills/gaussian-<name>/SKILL.md` with YAML frontmatter, and the
   sections of the standard (Inputs, Steps, Results, Options, Outputs, Limits):

   ```yaml
   ---
   name: gaussian-<name>
   description: <What it does>. Use when <trigger phrases>. Not for <case> (use <skill>).
   ---
   ```

   The description is one line of at most 600 characters;
   `python3 skills/skill-standard/scripts/skill_check.py skills/gaussian-<name>`
   checks the form.

2. Drop the executable at `skills/gaussian-<name>/scripts/<verb>.py`. Read and
   write structures with `molio`, Gaussian inputs with `gaussian_input.py`, logs
   with `parse_output.py` (the Reuse table of
   `skills/skill-standard/references/standard.md`). Resolve any reference-data
   path via `Path(__file__).resolve().parent.parent / "data" / "..."`.

3. Register the skill in `extension/env-check.ts → SKILL_REQUIREMENTS` with its
   binary deps (typically `[]` — Gaussian itself is not a dep because these
   skills don't execute it).

4. Put its checks in `test/skills/gaussian-<name>/check.mjs`.

5. Append a row to the catalogue table above.
