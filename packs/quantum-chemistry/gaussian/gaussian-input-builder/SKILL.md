---
name: gaussian-input-builder
description: Write one Gaussian input (.com) from a structure file or a SMILES - Link 0 lines, the route for the job, functional, basis, dispersion, solvent and symmetry, charge and multiplicity, coordinates, Gen/GenECP or SCRF Read blocks - after checking the structure (gaussian-structure-check) and the basis coverage. Use when the user says make a Gaussian input, write a .gjf/.com, prepare a Gaussian job, optimize this in Gaussian, single point in water, TDDFT input, use M06-2X / B3LYP / wB97XD, IEFPCM/SMD/PCM, custom dielectric, mixed solvent, GenECP or LANL2DZ. Not for scans (use gaussian-scan).
---

# gaussian-input-builder

Writes `<title>.com` (and with `--json` `<title>.step2_decision.json`) in `<workdir>`; it never runs Gaussian. Other gaussian skills write their inputs with its `scripts/gaussian_input.py`.

## Inputs

| input | from | default |
|---|---|---|
| `<structure>`: a `.com` `.gjf` `.gau` `.inp` `.xyz` `.pdb` `.mol` `.sdf` `.mol2` file, or a SMILES | user | — |
| `<job>`: sp, opt, freq, optfreq, tddft, nmr, ts, custom | user | — |
| `<method>`, `<basis>` | user | — (`default`: B3LYP; 6-31G(d,p) below 100 atoms, 6-31G(d) from 100) |
| the solvent: gas, a name, a dielectric constant, a mixture | user | gas phase |
| `<charge>`, `<multiplicity>` | user | gaussian-structure-check's provisional pair |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | — |
| `<workdir>`: where the input is written | user | — |

## Steps

1. Ask only what the user has not said, and wait for each answer:
   - "Which calculation? Answer exactly one of: sp, opt, freq, optfreq, tddft, nmr, ts, custom." (custom: "Paste the exact Gaussian route text, without Link0 lines."; a scan → gaussian-scan; an IRC → gaussian-irc)
   - "Which functional/method? Reply with a name (e.g. B3LYP, M062X, wB97XD, PBE0) or `default` (B3LYP with GD3BJ dispersion)." (`default` → `--method default`)
   - "Which basis set? Reply with a name (e.g. 6-31G(d,p), def2SVP, LANL2DZ) or `default` (6-31G(d,p) below 100 atoms, 6-31G(d) from 100)." (`default` → `--basis default`)
   - "Gas phase or a solvent? Reply `gas`, a solvent name, or describe the mixture."
   - "Charge and multiplicity? Reply as two integers `charge multiplicity`, or the state name." (neutral 0 1, cation 1 1, anion -1 1, radical 0 2, radical cation 1 2, radical anion -1 2, triplet 0 3; nothing said → no flags)
   - "How many cores (%nprocshared) and how much memory for Gaussian (%mem, below what the batch job asks for) should this Gaussian job use? Reply as `<cores> <GB>`."
2. Build the flags: `--job` (tddft: `--td-states <n>`; ts: `--ts-noeigentest` only when the user asks for NoEigenTest), `--method`, `--basis`, the solvent flags, `--charge` and `--multiplicity`, `--nprocshared <cores> --mem-gb <gb>`; symmetry only when asked. The tables of job keywords, solvent flags and symmetry keywords: `references/route.md`.
3. Preview, nothing written:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-input-builder/scripts/prepare_input.py --input <structure> <flags> --out-dir <workdir>
   ```

   SMILES: `--smiles "<smiles>" --name <name>` in place of `--input`. Check `STEP 1 VALIDATION SUMMARY` with `Status : PASS` or `WARNING` and a route line starting with `#` in the preview.
4. `Status : WARNING`: report the warning lines. `Stopped: Step 1 returned REVIEW_REQUIRED`: STOP; show the Step-1 messages and ask "Step 1 flagged this structure for review (message above). Fix the structure, or reply `force` to build the input anyway." and wait; a new file → step 3 with it; `force` → step 3 with `--force`.
5. `Requested basis '<b>' may be unavailable or inappropriate for: <elements>`: ask "Basis `<b>` is not available for `<elements>`. Choose: (1) mixed GenECP with LANL2DZ on those atoms, (2) supply Gaussian-format basis/ECP files for those elements, (3) change the basis set, (4) force the requested basis anyway." and wait; then step 3 with that answer's flags (`references/route.md`, basis).
6. Write: step 3's command with `--write --json`. Check `Gaussian input written to: <path>` and `Step-2 JSON summary written to: <path>`.
7. Check the file: lines 1-3 `%chk=`, `%mem=`, `%nprocshared=` with the user's values; line 4 the route with the method, basis and job (custom: the given text); a blank line before each Gen/GenECP or `Eps=` block; the file ends in an empty line (`tail -c 2 <path> | od -An -c` prints `\n  \n`). A wrong item: step 3 with corrected flags; the file is never edited by hand.
8. Report the path, the route line, charge and multiplicity, every warning (basis, mixture approximation, SMD with Eps, symmetry, NoEigenTest, `--force`, `--force-basis`, custom routes are unchecked), and that the job was not submitted. A `ts` job: after it, gaussian-diagnose checks the one imaginary frequency, then gaussian-irc follows the path.

## Results

| printed | next action |
|---|---|
| `Status : PASS` / `WARNING` and the preview (exit 0) | step 4, then step 6 |
| `Not written. Add --write to save the Gaussian input file.` (exit 0) | step 6 |
| `Gaussian input written to: <path>`, `Step-2 JSON summary written to: <path>` (exit 0) | step 7 |
| `Stopped: Step 1 returned REVIEW_REQUIRED. Use --force to continue anyway.` (exit 2) | step 4 |
| `STATE=NEEDS_INPUT` and `NEED: method: …`, `NEED: basis: …` (exit 10) | ask each NEED with its options and wait; step 3 with `--method <answer>`, `--basis <answer>` (`default` as the word) |
| `An IRC starts from a transition state's frequency log and checkpoint … Use gaussian-irc.` (exit 2) | gaussian-irc |
| `Requested basis '<b>' may be unavailable or inappropriate for: <elements>. …` (exit 2) | step 5 |
| `… LANL2DZ is not available/recommended by the conservative built-in rule for: <El>` (exit 2) | step 5, answers 2 or 3 only |
| `--write needs --nprocshared and --mem-gb …` (exit 2) | step 1, cores and memory |
| `--solvent '<word>' names no solvent …` (exit 2) | ask "Which solvent? e.g. water, chloroform, acetonitrile." and wait |
| `A scan input needs its scan line … Use gaussian-scan.` (exit 2) | gaussian-scan |
| `Custom job requires --route with the Gaussian route text.` (exit 2) | step 1, the route text |
| `ERROR: provide --input or --smiles` (exit 1) | step 1, the structure |
| `Could not find Step-1 script '<path>'` (exit 1) | `--step1-script` with gaussian-structure-check's `check_structure.py` |
| any other `ERROR: <text>` (exit 1) | `references/route.md`, Errors: fix the value it names |

## Options

| option | default | meaning |
|---|---|---|
| `--job`, `--route`, `--td-states` | `opt`, —, 10 | the job (`references/route.md`) |
| `--ts-noeigentest` | off | `ts`: NoEigenTest in the Opt options |
| `--method`, `--basis`, `--dispersion` | — (`default`: B3LYP; by atom count); GD3BJ for B3LYP | the level of theory |
| `--solvent`, `--scrf-model`, `--eps`, `--eps-from-solvent-db`, `--mixed-solvent-*`, `--scrf-read-line` | gas phase, IEFPCM | the solvent |
| `--auto-lanl2dz-for-unsupported`, `--element-basis`, `--element-ecp`, `--basis-block-file`, `--ecp-block-file`, `--save-mixed-basis-file`, `--force-basis` | — | the basis gate (step 5) |
| `--symmetry`, `--point-group`, `--symmetry-axis` | no keyword | symmetry keywords |
| `--extra-route <kw>` | — | another route keyword; repeatable |
| `--charge`, `--multiplicity`, `--state` | Step 1's pair | the state |
| `--nprocshared`, `--mem-gb` | — | the user's cores and GB; required with `--write` |
| `--tol`, `--metal-tol`, `--force-distance`, `--force` | 1.20, 1.35 | passed to gaussian-structure-check; continue on REVIEW_REQUIRED |
| `--title`, `--name`, `--chk`, `--output`, `--out-dir` | `<name>_<job>`, `.` | names and folder |
| `--write`, `--json`, `--verbose` | preview only | write; the JSON summary; every note |
| `--functional-db`, `--basis-db`, `--solvent-db`, `--step1-script` | the skill's `data/` files, gaussian-structure-check | other databases or checker |

## Outputs

| file | content |
|---|---|
| `<workdir>/<title>.com` | the Gaussian input (`_01`, `_02` when the name exists) |
| `<workdir>/<title>.step2_decision.json` | output file, title, chk, charge, multiplicity, route, mem_gb, nprocshared, notes |
| `<file>` of `--save-mixed-basis-file` | the mixed Gen/GenECP block |

## Limits

| cannot do | use instead |
|---|---|
| run or submit Gaussian | the user's batch job |
| a scan; an IRC; a single point from an optimized log; frequencies and thermochemistry; imaginary-mode repair; excited-state workflows beyond `TD(NStates=n)`; ΔE and counterpoise | gaussian-scan; gaussian-irc; gaussian-sp; gaussian-freq; gaussian-fix-imag; gaussian-tddft; gaussian-deltae |
| tune omega | none: molagent does not tune omega |
| symmetrize coordinates | GaussView (`references/route.md`, symmetry) |
| check a custom route, or basis numbers of its own | the user's route; the user's files or Basis Set Exchange |
| validate a structure alone; read a Gaussian log | gaussian-structure-check; gaussian-parse-output |
