---
name: gaussian-freq
description: Write one Gaussian frequency input from a finished optimization - its .log, its .chk (Geom=Check, Guess=Read) or a .com with the optimized coordinates - or check that a prepared input is a correct Freq or Opt Freq job; Raman, VCD, ROA, anharmonic, hindered rotor, ReadIsotopes with temperature and pressure, HPModes, Stable=Opt. Use when the user says freq, frequency, vibrational frequencies, opt freq, frequency after the optimization, Raman, VCD, ZPE, enthalpy, Gibbs free energy, thermochemistry, or check my frequency input.
---

# gaussian-freq

Writes one frequency input `<new>.com` and checks Gaussian inputs as frequency jobs; the job itself is the user's. The log is read by gaussian-parse-output, the atoms of a `.com` by molio, the input is written by gaussian-input-builder's `gaussian_input.py` (`references/modes.md`).

## Inputs

| input | from | default |
|---|---|---|
| the source: an optimization `.log`/`.out`, its `.chk`, a `.com` with optimized coordinates, or a prepared `.com` | file | — |
| `<request>`: the user's words | user | — |
| the Freq options: Raman, VCD, ROA, anharmonic, isotopes, … | user | plain `Freq` |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | the source's |
| `<new>.com`: the new input's name | user | a name no file in the folder has |

## Steps

1. List the sources in the user's folder:

   ```bash
   ls -1 *.com *.gjf *.gau *.inp *.log *.out *.chk 2>/dev/null
   ```

   The first rule that fits gives the mode flags (`references/modes.md`): an optimization log → `--optimized-output <log>`, plus `--template-input <com>` with its `.com` (needed for a Gen/GenECP basis, an SCRF Read block, extra keywords); else its `.chk` → `--oldchk <chk> --template-input <com>` (no `.com`: `--method <m>`); else a prepared `.com` → `--input-com <com>`, step 2; else a `.com` the user calls optimized → `--optimized-input <com>`. Several files fit: ask "Which file is the finished optimization?" and wait. None: gaussian-input-builder first.
2. `--input-com` only, the check first:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-freq/scripts/freq_workflow.py --input-com <com> --request "<request>"
   ```

   `Status : PASS` or `WARNING` (exit 0): report every `Warnings` line, also "Frequency-only job assumes the provided coordinates are already optimized …". `Status : REVIEW_REQUIRED` and `Route section does not contain Freq.` (exit 2): step 4 builds the frequency input from the finished optimization, or gaussian-input-builder `--job freq` / `--job optfreq` writes a new one.
3. The flags from the user's words:

   | the user says | flags |
   |---|---|
   | freq, frequency; opt freq; optimization then frequency | `--request "<their words>"` |
   | Raman; no Raman | `--raman`; `--no-raman` (one of the two) |
   | VCD; ROA; anharmonic; hindered rotor; projected | `--vcd`; `--roa`; `--anharmonic`; `--hindered`; `--projected` |
   | reuse the force constants; high-precision modes | `--readfc`; `--hpmodes` |
   | isotopes, another temperature or pressure | `--read-isotopes` with `--temperature <K>`, `--pressure <atm>`, `--scale <s>`, `--isotope-line <line>` |
   | wavefunction stability | `--stable-check` (a "stable structure" means no imaginary frequency: gaussian-fix-imag after the job) |
   | another Freq option | `--freq-option <Option>` (repeatable) |

   The `--request` words raman, vcd, roa, anharmonic, hindered, projected, isotope, hpmodes, numerical add their option by themselves; anharmonic costs far more than harmonic, so only when asked.
4. Write; cores and memory the user named go in at once (`--nprocshared <cores> --mem <gb>GB`):

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-freq/scripts/freq_workflow.py <mode flags> <flags> --request "<request>" --output <new>.com --write
   ```

   Check `Wrote frequency input: <new>.com`. `ERROR: %mem/%nprocshared: give …`: ask "How many cores (%nprocshared) and how much memory for Gaussian (%mem, below what the batch job asks for) should this Gaussian job use? Reply as `<cores> <GB>`." and wait; then step 4 with them.
5. The geometry must be a finished optimization. With a log, also in checkpoint mode (which prints no warning of its own):

   ```bash
   grep -c "Optimization completed" <log>; grep -c "Normal termination of Gaussian" <log>
   ```

   A count of 0, or `WARNING: 'Optimization completed' was not found …` / `WARNING: 'Normal termination of Gaussian' was not found …`: STOP; tell the user the optimization did not finish and wait for their decision. `NOTE: output: the optimization completed, but the log's last step or job did not end normally …`: tell the user which step did not end normally and go on. `No safe source of final optimized geometry was available.`: the user asked opt freq → gaussian-input-builder `--job optfreq`; else ask "No optimized geometry was found. Use the starting coordinates anyway, for testing only? Reply yes or no." and wait; yes → step 4 with `--allow-initial-coordinates`, the file called "testing only". `WARNING: using %OldChk=<chk>, but the checkpoint file was not found …`: ask whether the `.chk` will exist where Gaussian runs; no → step 4 with `--no-auto-oldchk`. `Left out <words>: …`: the input leaves out a part of the source Gaussian would not read (Geom=Connectivity without its table, a table without Geom=Connectivity, Geom=Check or Guess=Read beside written coordinates, ModRedundant lines); step 7 names it.
6. Check the written file:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-freq/scripts/freq_workflow.py --input-com <new>.com --request "<request>"
   tail -c 2 <new>.com | od -An -c
   ```

   `Status : PASS` or `WARNING`, a `Route` with `Freq` and the asked options, and `od` prints `\n  \n`. A warning of a missing `Eps=` block, basis block or charge/multiplicity: step 4 with `--template-input`, `--eps` or `--charge <c> --multiplicity <m>`; the file is only ever rewritten by step 4.
7. Report in one message: the path, the route, the geometry source (`Using checkpoint mode with %OldChk=…`, or `Final geometry source: last <orientation> block in <log>`), `%mem` and `%nprocshared` and whose they are, every warning and `Left out` note; that no job ran and imaginary frequencies are unknown until it does; next the user's batch job, then gaussian-parse-output (thermochemistry), gaussian-fix-imag (imaginary modes), gaussian-ir-raman (spectra).

## Results

| printed | next action |
|---|---|
| `Wrote frequency input: <path>` (exit 0) | step 5, then step 6 |
| `Related Gaussian output found: <log>` | the geometry comes from that log: step 5 checks it |
| `Using checkpoint mode with %OldChk=<chk>.` | the geometry comes from the checkpoint: step 5 checks the log |
| `Status : REVIEW_REQUIRED`, `Route section does not contain Freq.` (exit 2) | step 2 |
| `No related completed output/checkpoint was found. The prepared input itself already contains a frequency workflow; …` | the input is already a frequency job: report it |
| `Prepared input is Opt-only and no related completed .log/.out or checkpoint was found. …` | opt freq asked: gaussian-input-builder `--job optfreq`; else the optimization runs first |
| `ERROR: %mem/%nprocshared: give --mem and --nprocshared …` (exit 1) | step 4, the question |
| `ERROR: Could not determine charge/multiplicity …`, `ERROR: Checkpoint mode with Geom=Check needs charge/multiplicity. …` (exit 1) | ask "Charge and multiplicity? Reply as two integers." and wait; step 4 with `--charge --multiplicity` |
| `ERROR: --method is required when building from --oldchk without --template-input` (exit 1) | step 4 with `--template-input <com>` or `--method <m>` |
| `ERROR: <option>: a frequency input written with coordinates keeps its source's solvent …` (exit 1) | the frequencies keep the optimization's solvent: tell the user; another dielectric needs checkpoint mode, step 4 with `--oldchk <chk>` and a template with `SCRF=(<model>,Read)` |
| `ERROR: <option>: the route has no SCRF=(<model>,Read) …` (`--eps`, `--scrf-read-line` or both; exit 1) | the frequencies keep the optimization's solvent: tell the user; a template with `SCRF=(<model>,Read)`, or step 4 without `--template-input`, with `--scrf-model <model> --eps <e>` |
| `ERROR: <com>: its charge line '<line>' gives each fragment's charge and multiplicity too, …` (exit 1) | step 4 without `--charge` and `--multiplicity` |
| `ERROR: The route keeps <word>, which needs each atom's Fragment= number, …` (exit 1) | a counterpoise or Guess=Fragment log: step 4 with `--oldchk <chk> --template-input <com>` |
| `ERROR: The route keeps <word>, which reads each fragment's charge and multiplicity; …` (exit 1) | step 4 with `--template-input <com>` (its whole charge line) |
| `ERROR: Do not request both --raman and --no-raman.`, `ERROR: Invalid frequency option '<x>'` (exit 1) | step 3: one of the two; a bare Gaussian word such as `Numer` |
| `ERROR: a Z-matrix or a line that is no Cartesian atom: …` (exit 1) | structure-convert to Cartesian coordinates, then step 4 |
| `NOTE: --optimized-output expects a .log/.out file. …` | the `.com` was checked as `--input-com`: step 2 |
| any other `ERROR: <text>` (exit 1) | `references/modes.md`, Errors |

## Options

| option | default | meaning |
|---|---|---|
| `--optimized-output <log>`, `--template-input <com>`, `--no-auto-oldchk`, `--force-oldchk-from-output` | the log's route; checkpoint mode when the log's `.chk` exists | from a log |
| `--oldchk <chk>`, `--geom-mode check` or `allcheck` | `check`, `Guess=Read` | from a checkpoint |
| `--optimized-input <com>` | — | from a `.com` with optimized coordinates |
| `--input-com <com>`, `--no-related-output`, `--force-oldchk-from-input`, `--allow-initial-coordinates` | a check; with `--write` the related log or `.chk` | a prepared input |
| `--method`, `--basis`, `--scrf-model`, `--solvent`, `--extra-keyword` | `ChkBasis` | the route without a template (`--oldchk` alone; a log without a route) |
| `--eps`, `--scrf-read-line` | — | SCRF Read lines: checkpoint mode only, under `SCRF=(…,Read)`; else a stop |
| `--raman`, `--no-raman`, `--vcd`, `--roa`, `--anharmonic`, `--hindered`, `--projected`, `--readfc`, `--read-isotopes`, `--hpmodes`, `--freq-option`, `--stable-check` | plain `Freq` | the Freq word; `Stable=Opt` |
| `--temperature`, `--pressure`, `--scale`, `--isotope-line` | 298.15 K, 1.0 atm | the ReadIsotopes block (only with `--read-isotopes`) |
| `--mem`, `--nprocshared` | the source's | required with `--write` when the source has none |
| `--chk`, `--title`, `--charge`, `--multiplicity` | `<stem>_freq.chk`, the source's | names and state |
| `--output`, `--write` | `<stem>_freq.com` next to the source, a preview | the file; write it |

## Outputs

| file | content |
|---|---|
| `<new>.com` | `%OldChk` (from a checkpoint), `%chk`, `%mem`, `%nprocshared`; the route with the Freq word; title, charge and multiplicity; the geometry (none with Geom=Check; only the route with Geom=AllCheck); the source's Gen/GenECP and SCRF Read blocks, the ReadIsotopes block before them; a counterpoise or Guess=Fragment source's whole charge line; an empty last line |

The default `<stem>_freq.com` (stem without `_opt`, `_sp`, `_freq`, `_optfreq`) replaces a file of that name: step 4 always names `<new>.com`.

## Limits

| cannot do | use instead |
|---|---|
| run, submit or watch Gaussian; frequencies, ZPE, G or spectra of a finished job | the user's batch job; gaussian-parse-output; gaussian-ir-raman |
| repair imaginary modes | gaussian-fix-imag |
| choose the level of theory or solvent of a new input | gaussian-input-builder |
| keep a template's Freq options (the Freq word comes from the flags and `--request`) | the option flags of step 3 |
| change the level or solvent of a template (`--method`, `--solvent` apply only without one) | a new optimization at that level: gaussian-input-builder |
| a Z-matrix source | structure-convert to Cartesian coordinates first |
| a counterpoise or Guess=Fragment job from a log alone (no Fragment= labels, no fragment pairs) | its `.com`: `--template-input`, or `--optimized-input` |
| check that the geometry is optimized at the same method and basis | the user's knowledge of the optimization |
