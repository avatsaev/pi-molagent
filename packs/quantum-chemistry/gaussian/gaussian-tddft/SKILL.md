---
name: gaussian-tddft
description: Write Gaussian TDDFT/TDA excited-state inputs from an optimized log, a prepared .com or a checkpoint - vertical singlets, triplets or 50-50 for a UV-Vis spectrum, excited-state Opt, Freq and Opt Freq of S1, S2, T1, Tn, and an adiabatic excitation energy with its matching ground-state Opt. Use when the user says TDDFT, TD-DFT, TDA, UV spectrum, UV-Vis, absorption spectrum, excited states, triplet states, vertical excitation, optimize S1, optimize T1, S1 frequency, or adiabatic excitation energy.
---

# gaussian-tddft

Writes one `.com` per excited-state job (and for an adiabatic energy a ground-state Opt `.com`), `<base>_excited_state_summary.txt` and with `--json-output` a JSON plan, in the working folder; the jobs themselves are the user's. The log is read by gaussian-parse-output, the atoms of a `.com` by molio, every input is written by gaussian-input-builder's `gaussian_input.py` (`references/jobs.md`).

## Inputs

| input | from | default |
|---|---|---|
| the source: a finished ground-state Opt or Opt Freq `.log`, a prepared `.com`, or a `.chk` with its `.com` | file | — |
| the job: vertical, opt, freq, optfreq; adiabatic | user | vertical |
| the states: singlets, triplets, both; roots S1, T1, …; their number | user | 30 singlets |
| a new method, basis or solvent | user | the source's |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | the source's |

## Steps

1. The source flag, the first rule that fits: a finished ground-state optimization log → `--optimized-output <log>`, plus `--template-input <com>` when its input has Gen/GenECP, an ECP, `SCRF=(…,Read)` or tuned-ω IOPs; no log but a `.chk` → `--oldchk <chk> --template-input <com>`; only a prepared `.com` → `--input-com <com>` (its `<stem>.log`, `_opt.log`, `_optfreq.log` is used when it exists). Only a prepared `.com`: ask "This structure has not been optimized. For production TDDFT the ground state is optimized and frequency-checked first. (a) prepare the ground-state optimization first, or (b) vertical TDDFT on this geometry anyway?" and wait; a → gaussian-input-builder `--job optfreq` and stop.
2. Tuned ω, only when the user asked for it: `grep -i "IOP(3/10[78]" <template or log>`. Both `IOP(3/107=` and `IOP(3/108=`: add `--tuned-omega`. Either missing: STOP; tell the user "This skill never invents IOP values: it needs `--template-input` of an input whose route holds both tuned IOPs (a tuned GS Opt `.com`)."
3. The flags (`references/jobs.md`, Jobs), always explicit:

   | the user says | flags |
   |---|---|
   | UV spectrum, UV-Vis, absorption, vertical excitation, excited states | `--job vertical --manifold singlets` (N states: `--nstates N`) |
   | triplet states; singlets and triplets, 50-50 | `--manifold triplets`; `--manifold both` |
   | optimize S1 (S2, …); optimize T1 | `--job opt --manifold singlets --roots 1` (`1,2,3`); `--manifold triplets --roots 1` |
   | S1 frequency (geometry already S1-optimized); S1 opt freq | `--job freq --roots 1`; `--job optfreq --roots 1` |
   | adiabatic excitation energy | `--job opt --adiabatic --roots 1`; a same-level GS optimized log: `--gs-reference-output <log>` |
   | TDA, Tamm-Dancoff | `--tda` |
   | another functional, basis | `--method <m> --basis <b>` (a Gen/GenECP template: no `--basis`) |
   | in `<solvent>`; dielectric `<e>`; a whole SCRF word | `--solvent <name>` (`--scrf-model SMD` when asked); `--eps <e>`; `--scrf "SCRF=(…)"` |

   `--request "<their words>"` is a label only: its S<n>/T<n> words override `--roots`, so no file or molecule names in it. Roots with `--manifold both` become separate Singlets and Triplets jobs (a 50-50 root is ambiguous): keep them separate.
4. Dry run, nothing written:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-tddft/scripts/excited_state.py <source flags> <flags>
   ```

   Check in `EXCITED-STATE WORKFLOW`: `Charge/mult :` two integers; `Atoms :` above 0 or checkpoint mode; one `- <label>` per job; every `route :` starts with `#P`, has one `TD=(` or `TDA=(` and `NoSymm`; opt and optfreq routes have `Grid=UltraFine` and `XQC`; vertical routes no Opt or Freq; with `--tuned-omega` both IOPs. An optfreq route with IOp words is the Opt step: its `note   : IOp words in the route: …` names the Freq step written after `--Link1--` (Gaussian passes no route IOp to the Freq step of Opt Freq). Each `note   : Left out …` is a word or block the input cannot carry (`references/jobs.md`, Routes). A wrong route: fix the flags of step 3; a route is never edited by hand.
5. `ERROR: Source frequency output contains N imaginary frequency/frequencies (most negative <f> cm^-1). …`: ask "The source has N imaginary frequencies (most negative <f> cm^-1); it is not a minimum. (a) fix it with gaussian-fix-imag, re-optimize, re-check, then TDDFT, or (b) go on anyway for a test?" and wait; a → gaussian-fix-imag and stop; b → `--allow-imaginary-source` in every command.
6. Show every planned label, route and file and ask "These are the excited-state jobs I will write: <list>. Write them?" and wait; no → step 3 with the correction. Files of the same name are replaced: existing `<base>_*.com` → ask "Files from a previous run exist (<names>). Overwrite them?"; no → `--output-prefix <new base>`.
7. Write; cores and memory the user named go in at once (`--nprocshared <cores> --mem <gb>GB`):

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-tddft/scripts/excited_state.py <source flags> <flags> --write
   ```

   Check one `note   : Wrote Gaussian input: <file>` per job and the summary file. `ERROR: %mem/%nprocshared: give …`: ask "How many cores (%nprocshared) and how much memory for Gaussian (%mem, below what the batch job asks for) should each Gaussian job use? Reply as `<cores> <GB>`." and wait; then step 7 with them.
8. Check each file: checkpoint mode has `Geom=Check Guess=Read` and no coordinate lines, else one line per atom after the charge and multiplicity and no `Geom=Check` or `Guess=Read`; `--eps` one `Eps=` block; a `--Link1--` file: after it the same `%chk`, a route with `Freq`, the IOps and `Geom=AllCheck Guess=Read`, no title or atoms; `tail -c 2 <file> | od -An -c` prints `\n  \n`.
9. Report in one message: each file and route; every summary line with `Warning:`, `imaginary`, `B3LYP`, `checkpoint mode`, `adiabatic`, `tuned omega requested`, `No method found`, `No basis found`, `Left out`, `--Link1--`, `Charge line`, `EpsInf:`; that no job ran. Order: a freq job after its opt job; an adiabatic energy needs the GS Opt and the excited-state Opt both finished (E_ad = E(ES opt) − E(GS opt), same level). Next: the user's batch job, gaussian-parse-output (termination; an excited-state Freq with an imaginary mode below −20 cm⁻¹ → gaussian-fix-imag), gaussian-tddft-analysis (spectra, adiabatic energy).

## Results

| printed | next action |
|---|---|
| `EXCITED-STATE WORKFLOW` with the jobs (exit 0) | step 4 checks, then step 6 |
| `note   : Wrote Gaussian input: <file>` (exit 0) | step 8 |
| `ERROR: Source frequency output contains N imaginary frequency/frequencies …` (exit 2) | step 5 |
| `ERROR: %mem/%nprocshared: give --mem and --nprocshared …` (exit 2) | step 7, the question |
| `ERROR: No explicit coordinates available; …` (exit 2) | `--oldchk <chk> --template-input <com>`, or a source with coordinates |
| `ERROR: --oldchk mode requires --template-input or --input-com …` (exit 2) | add `--template-input <com>` |
| `ERROR: a Z-matrix or a line that is no Cartesian atom: …` (exit 2) | structure-convert to Cartesian coordinates, then step 4 |
| `ERROR: Route contains standalone Gen/GenECP but no clear Method/Basis token. …` (exit 2) | ask the user for a template with `Method/Gen` or `Method/GenECP` |
| `ERROR: The route keeps <word>, which needs each atom's Fragment= number, …` (exit 2) | a counterpoise or Guess=Fragment job: `--oldchk <chk> --template-input <com>`, or a `.com` whose atoms are written `O(Fragment=1)` |
| `ERROR: The route keeps <word>, which reads each fragment's charge and multiplicity; a log gives only …` (exit 2) | add `--template-input <com>` with the whole charge line |
| `Warning: B3LYP is usually not recommended for long-range charge-transfer excited states …` | relay it; the functional stays the user's choice |
| `Warning: --output <name> was ignored because multiple excited-state jobs are generated.` | `--output-prefix` |
| any other `ERROR: <text>` (exit 2) | `references/jobs.md`, Errors |

## Options

| option | default | meaning |
|---|---|---|
| `--optimized-output <log>` (`--optimized-log`), `--input-com <com>`, `--oldchk <chk>`, `--template-input <com>` | — | the source; the route and blocks from the template |
| `--no-related-output`, `--use-checkpoint-if-available` | the related log used; `%chk` not used | with `--input-com`; the source's `.chk` as `%OldChk` |
| `--job vertical`, `opt`, `optfreq`, `freq` | from `--request`, else vertical | the job |
| `--manifold singlets`, `triplets`, `both`; `--theory TD`, `TDA`; `--tda` | singlets, TD | the states |
| `--roots`, `--nstates` | 30 (vertical); Root + 3 | roots and NStates (`references/jobs.md`) |
| `--adiabatic`, `--gs-reference-output`, `--force-gs-reference-opt` | — | the adiabatic workflow and its GS Opt |
| `--method`, `--basis` | the route's; wB97XD, 6-31G(d,p) without one | the level of theory |
| `--solvent`, `--scrf-model`, `--eps`, `--scrf` | the route's; IEFPCM | the solvent |
| `--tuned-omega`, `--add-ultrafine`, `--add-xqc` | — | keep tuned IOPs (a note); UltraFine, XQC also for vertical and freq |
| `--allow-imaginary-source`, `--no-geometry-warning` | stop; warn | step 5; drop the geometry reminder |
| `--mem`, `--nprocshared` | the source's | required with `--write` when the source has none |
| `--write`, `--output`, `--output-prefix`, `--summary-output`, `--json-output`, `--request`, `--verbose` | a dry run; `<base>` = the source stem | files and names; a traceback on error |

## Outputs

| file | content |
|---|---|
| `<base>_<label>.com` | one job: `%OldChk` (checkpoint mode), `%chk=<base>_<label>.chk`, `%mem`, `%nprocshared`, the route, title, charge and multiplicity (a counterpoise or Guess=Fragment route: the whole line), the atoms (none in checkpoint mode), the template's blocks, `Eps=`; an optfreq job with IOp words: the Opt step, then `--Link1--` and the Freq step on the same `%chk` |
| `<base>_gs_reference_opt.com` | the ground-state Opt of an adiabatic workflow without a same-level GS reference |
| `<base>_excited_state_summary.txt` | the source, every job (label, file, theory, family, root, NStates, route) and the important notes |
| `--json-output <file>` | the source and the jobs |

Labels: `td_S1_opt`, `tda_T2_freq`, `td_singlets_n30_vertical`, `td_5050_n30_vertical` (`references/jobs.md`).

## Limits

| cannot do | use instead |
|---|---|
| run, submit or watch Gaussian; spectra, excitation energies, the adiabatic energy | the user's batch job; gaussian-tddft-analysis |
| tune ω or write IOP(3/107)/(3/108) values | none: molagent does not tune ω; the IOPs come from the user's own tuning |
| repair imaginary modes | gaussian-fix-imag |
| a ground-state optimization or frequency job alone | gaussian-input-builder, gaussian-freq |
| change charge or multiplicity for triplets (triplet TDDFT runs from the `0 1` reference) | — |
| write Gen/GenECP or ECP blocks | `--template-input` from gaussian-input-builder |
| a Z-matrix source | structure-convert to Cartesian coordinates first |
| an ONIOM input, or a counterpoise or Guess=Fragment job on a log's geometry | the input by hand, or `--oldchk <chk> --template-input <com>` |
