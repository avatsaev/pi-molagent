---
name: gaussian-sp
description: Write one Gaussian single-point (SP) input from a finished optimization - its .log, its .chk (Geom=Check, Guess=Read) or a .com with the optimized coordinates - or check that a prepared input is a correct SP; a new level of theory, a solvent (IEFPCM, SMD, PCM, custom dielectric), Hirshfeld/CM5, Mulliken or Merz-Kollman charges. Use when the user says single point, SP energy, energy at a higher level, single point in water, CM5 charges, partial charges, population analysis, or check my single-point input.
---

# gaussian-sp

Writes one single-point input `<new>.com` and checks Gaussian inputs as single points; the job itself is the user's. The log is read by gaussian-parse-output, the atoms of a `.com` by molio, the input is written by gaussian-input-builder's `gaussian_input.py` (`references/modes.md`).

## Inputs

| input | from | default |
|---|---|---|
| the source: an optimization `.log`/`.out`, its `.chk`, a `.com` with optimized coordinates, or a prepared `.com` | file | — |
| `<request>`: the user's words | user | — |
| a new method or basis | user | the source's |
| the solvent: gas, a name, a dielectric constant | user | the source's |
| the charges: CM5/Hirshfeld, Mulliken, Merz-Kollman, none | user | none |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | the source's |
| `<new>.com`: the new input's name | user | a name no file in the folder has |

## Steps

1. List the sources in the user's folder:

   ```bash
   ls -1 *.com *.gjf *.gau *.inp *.log *.out *.chk 2>/dev/null
   ```

   The first rule that fits gives the mode flags (`references/modes.md`): an optimization log → `--optimized-output <log>`, plus `--template-input <com>` with its `.com` (needed for a Gen/GenECP basis, an SCRF Read block, extra keywords); else its `.chk` → `--oldchk <chk> --template-input <com>`; else a `.com` the user calls optimized → `--optimized-input <com>`; else a prepared `.com` → `--input-com <com>`, step 2. Several files fit: ask "Which file is the finished optimization?" and wait. None: gaussian-input-builder first.
2. `--input-com` only, the check first:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-sp/scripts/sp_workflow.py --input-com <com> --request "<request>"
   ```

   `Status: PASS` or `WARNING` (exit 0): report every `Warnings` line. `Status: REVIEW_REQUIRED` (exit 2): the input is the `Detected job` (opt, freq, …); step 4 writes its single point.
3. The flags from the user's words:

   | the user says | flags |
   |---|---|
   | in `<solvent>` | `--solvent <name>` (IEFPCM; SMD or PCM asked: `--scrf-model SMD`) |
   | dielectric constant `<e>` | `--eps <e>` (in place of `--solvent`) |
   | gas phase, the source had a solvent | `--remove-scrf` |
   | CM5 or Hirshfeld charges | `--population cm5` (writes `Pop=Hirshfeld`) |
   | Mulliken, full population | `--population mulliken` (`Pop=Full`) |
   | ESP, Merz-Kollman | `--population mk` (`Pop=MK`) |
   | no charges | `--population none --no-auto-pop-from-request` |
   | at `<method>`/`<basis>` (e.g. M062X/def2SVP) | `--method <m> --basis <b>`; with `--oldchk` or a `.chk` found also `--no-guess-read` |
   | another route keyword | `--extra-keyword <kw>` (repeatable) |

   Charges of any kind: an explicit `--population`. The `--request` words CM5, Hirshfeld, charge analysis, partial or atomic charges, population analysis add `Pop=Hirshfeld` by themselves.
4. Write; cores and memory the user named go in at once (`--nprocshared <cores> --mem <gb>GB`):

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-sp/scripts/sp_workflow.py <mode flags> <flags> --request "<request>" --output <new>.com --write
   ```

   Check `Wrote Gaussian input: <new>.com`. `ERROR: %mem/%nprocshared: give …`: ask "How many cores (%nprocshared) and how much memory for Gaussian (%mem, below what the batch job asks for) should this Gaussian job use? Reply as `<cores> <GB>`." and wait; then step 4 with them.
5. The notes printed with it:
   - `WARNING: … does not contain 'Optimization completed'` or `… normal Gaussian termination`: STOP; tell the user the geometry is no finished optimization and wait for their decision.
   - `NOTE: … the optimization completed, but the log's last step or job did not end normally …`: tell the user which step did not end normally (the log's end) and go on.
   - `No related optimized .log/.out file was found. …`: ask "No optimized geometry was found. Build the single point from the starting coordinates anyway, for testing only? Reply yes or no." and wait; yes → step 4 with `--allow-input-coordinates`, the file called "testing only"; no → stop.
   - `Checkpoint name was found (<chk>), but the file was not found …`: the log's coordinates were used. `WARNING: using %OldChk=<chk>, but the checkpoint file was not found …`: ask whether the `.chk` will exist where Gaussian runs; no → step 4 with `--no-auto-oldchk`.
   - `Left out <words>: …`: the input leaves out a part of the source Gaussian would not read (Geom=Connectivity without its table, a table without Geom=Connectivity, Geom=Check or Guess=Read beside written coordinates, ModRedundant lines); step 7 names it.
6. Check the written file:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-sp/scripts/sp_workflow.py --input-com <new>.com --request "single point"
   tail -c 2 <new>.com | od -An -c
   ```

   `Status: PASS` or `WARNING`, `Detected job` `sp` or `sp_from_checkpoint`, a route free of Opt, Freq, TD, NMR, IRC and Force, the asked population keyword, and `od` prints `\n  \n`. A warning of a missing `Eps=` block, basis block or charge/multiplicity: step 4 with `--template-input`, `--eps` or `--charge <c> --multiplicity <m>`; the file is only ever rewritten by step 4.
7. Report in one message: the path, the route, the geometry source (the checkpoint, or the last geometry of `<log>`), `%mem` and `%nprocshared` and whose they are, every warning and `Left out` note; that no job ran and no energy exists yet; next the user's batch job, then gaussian-parse-output for the energy and charges, dft-charges-v2 for CM5 charges in OPLS.

## Results

| printed | next action |
|---|---|
| `Wrote Gaussian input: <path>` (exit 0) | step 5, then step 6 |
| `Using checkpoint mode with %OldChk=<chk>.` | the geometry comes from the checkpoint: step 7 says so |
| `Status: REVIEW_REQUIRED`, `Route appears to be '<job>', not a single-point job.` (exit 2) | step 4 |
| `ERROR: %mem/%nprocshared: give --mem and --nprocshared …` (exit 1) | step 4, the question |
| `ERROR: Could not determine charge/multiplicity …`, `ERROR: Geom=Check checkpoint input needs charge/multiplicity. …` (exit 1) | ask "Charge and multiplicity? Reply as two integers." and wait; step 4 with `--charge --multiplicity` |
| `ERROR: --method is required when no template route is available.` (exit 1) | step 4 with `--template-input <com>` or `--method <m>` |
| `ERROR: <com>: its charge line '<line>' gives each fragment's charge and multiplicity too, …` (exit 1) | step 4 without `--charge` and `--multiplicity` |
| `ERROR: The route keeps <word>, which needs each atom's Fragment= number, …` (exit 1) | a counterpoise or Guess=Fragment log: step 4 with `--oldchk <chk> --template-input <com>` |
| `ERROR: The route keeps <word>, which reads each fragment's charge and multiplicity; …` (exit 1) | step 4 with `--template-input <com>` (its whole charge line) |
| `ERROR: a Z-matrix or a line that is no Cartesian atom: …` (exit 1) | structure-convert to Cartesian coordinates, then step 4 |
| `ERROR: Could not find a Standard orientation or Input orientation coordinate table …` (exit 1) | step 4 with `--oldchk <chk>` or `--optimized-input <com>` |
| `NOTE: --optimized-output expects a .log/.out file. …` | the `.com` was checked as `--input-com`: step 2 |
| any other `ERROR: <text>` (exit 1) | `references/modes.md`, Errors |

## Options

| option | default | meaning |
|---|---|---|
| `--optimized-output <log>`, `--template-input <com>`, `--no-auto-oldchk`, `--force-oldchk-from-output` | the log's route; checkpoint mode when the log's `.chk` exists | from a log |
| `--oldchk <chk>`, `--geom-mode check` or `allcheck`, `--no-guess-read` | `check`, `Guess=Read` | from a checkpoint |
| `--optimized-input <com>` | — | from a `.com` with optimized coordinates |
| `--input-com <com>`, `--no-related-output`, `--force-oldchk-from-input`, `--allow-input-coordinates` | a check; with `--write` the related log | a prepared input |
| `--method`, `--basis` | the source's; `ChkBasis` from a checkpoint, `6-31G(d,p)` without a route | the level of theory |
| `--scrf-model`, `--solvent`, `--eps`, `--scrf-read-line`, `--remove-scrf` | the source's; IEFPCM | the solvent |
| `--population`, `--pop-keyword`, `--no-auto-pop-from-request`, `--request` | none | the charges |
| `--extra-keyword`, `--no-explicit-sp` | `SP` written | route keywords |
| `--mem`, `--nprocshared` | the source's | required with `--write` when the source has none |
| `--chk`, `--title`, `--charge`, `--multiplicity` | `<stem>_sp.chk`, the source's | names and state |
| `--output`, `--write` | `<stem>_sp.com` next to the source, a preview | the file; write it |

## Outputs

| file | content |
|---|---|
| `<new>.com` | `%OldChk` (from a checkpoint), `%chk`, `%mem`, `%nprocshared`; the SP route; title, charge and multiplicity (a counterpoise or Guess=Fragment source: its whole charge line); the geometry (none with Geom=Check; only the route with Geom=AllCheck); the source's Gen/GenECP and SCRF Read blocks (one PCM block); an empty last line |

The default `<stem>_sp.com` (stem without `_opt`, `_freq`, `_sp`, …) replaces a file of that name: step 4 always names `<new>.com`.

## Limits

| cannot do | use instead |
|---|---|
| run, submit or watch Gaussian; an energy or a charge value | the user's batch job; gaussian-parse-output |
| an optimization or Opt Freq input; frequencies; imaginary modes; excited states; scans; ΔE and counterpoise | gaussian-input-builder; gaussian-freq; gaussian-fix-imag; gaussian-tddft; gaussian-scan; gaussian-deltae |
| a Z-matrix source | structure-convert to Cartesian coordinates first |
| a counterpoise or Guess=Fragment job from a log alone (no Fragment= labels, no fragment pairs) | its `.com`: `--template-input`, or `--optimized-input` |
| a Gen/GenECP basis by `--basis Gen` alone (no block is written) | `--template-input` with the block |
| `Pop=CM5` (Gaussian has no such keyword) | `--population cm5`: `Pop=Hirshfeld` prints CM5 |
| a custom SMD solvent (`--eps` sets only the dielectric constant) | Gaussian's SMD Read input, written by the user |
| CM5 charges into a force field | dft-charges-v2 |
