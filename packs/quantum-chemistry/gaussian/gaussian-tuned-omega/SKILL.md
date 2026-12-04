---
name: gaussian-tuned-omega
description: Prepare every Gaussian input of an optimally-tuned-omega workflow for a range-separated functional (wB97XD, LC-wPBE, LC-BLYP, CAM-B3LYP) - the single point an external xtune run tunes, the tuned ground-state Opt from xtune's *-tuned.gjf, a separate tuned Freq, a displaced tuned Opt when that Freq has an imaginary mode, and the gaussian-tddft command that keeps the tuned IOPs. Use when the user says tuned omega, optimally tuned, omega tuning, gap tuning, non-empirical tuning, IOP(3/107), IOP(3/108), tune wB97XD, tuned range-separated functional or xtune.
---

# gaussian-tuned-omega

Writes, one stage per run, the Gaussian inputs of a tuned-omega workflow in the working folder, with `<stage>_tuned_omega_summary.txt`, and prints the xtune and gaussian-tddft commands; it runs no job, and IOP(3/107)/IOP(3/108) are only copied from xtune's `*-tuned.gjf` or a tuned `.com`. Logs are read by gaussian-parse-output, inputs by gaussian-input-builder, the normal modes by gaussian-fix-imag (`references/stages.md`).

## Inputs

| input | from | default |
|---|---|---|
| `<opt_log>`: the finished untuned ground-state Opt `.log` | file | — |
| `<molecule>`: the start of the new file names | default | `<opt_log>` without `_opt.log` (else `.log`) |
| `<xtune>`: the xtune program | config | `binaries.xtune`, else `xtune_g16_python3.py` in the folder |
| criterion, omega bound of xtune | user | `Jn2`, `0.0,0.3` |
| `<tuned_gjf>`: xtune's `*-tuned.gjf` | file | — |
| `<tuned_opt_log>`, `<tuned_freq_log>`: the logs of the tuned jobs the user ran | file | — |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` | user | the starting file's |

## Steps

Every command runs in the molecule's folder and writes there; every stage runs first as shown (a dry run: `Dry run only. Add --write to write files.`), then once more with `--write`. Cores and memory the user named go in at once (`--nprocshared <cores> --mem <gb>GB`). Files of the same name are replaced: when they exist, ask "Files from a previous run exist (<names>). Overwrite them?" and wait; no → another `--output-prefix`.

1. Check the untuned optimization:

   ```bash
   grep -c "Normal termination" <opt_log>; grep -cE "Optimization completed|Stationary point found" <opt_log>; grep -ci "IOP(3/10[78]" <opt_log>
   ```

   The first two counts 1 or more, the third 0 → step 2. Not finished → STOP: the ground-state optimization finishes first (gaussian-freq, gaussian-input-builder). The third above 0: ask "This geometry was already computed with tuned IOPs. Do you want (a) reuse the existing omega and skip to the tuned GS Opt/Freq stage, or (b) re-tune omega from scratch?" and wait; a → step 5 with its `.com` as `<tuned_gjf>`; b → step 2.
2. The xtune program: `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" xtune` prints its path → `<xtune>`; exit 1 → `ls xtune_g16_python3.py` in the folder → `<xtune>` = `xtune_g16_python3.py`; neither: ask "Where is the xtune program (xtune_g16_python3.py)? Reply with its path." and wait.
3. The tuning single point (`references/stages.md`, prepare-tuning-input):

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py --stage prepare-tuning-input --source <opt_log> --xtune-script <xtune> --criterion Jn2 --omega-bound 0.0,0.3
   ```

   Check `Stage: prepare-tuning-input` and the command `python <xtune> -c Jn2 -b 0.0,0.3 <opt_log stem>_wt.com`; after `--write`, `grep -m1 "^#P" <opt_log stem>_wt.com` has `SP` and no `Opt`, `Freq`, `TD` or `TDA`. `--method <m> --basis <b>` (both) only when the user asks for another level of theory. The xtune run makes the N+1 and N-1 inputs itself: charge and multiplicity stay those of the source.
4. Give the user the printed xtune command; xtune runs Gaussian, the user starts it. Afterwards:

   ```bash
   grep -io "IOP(3/10[78][^)]*)" <tuned_gjf>
   ```

   `<tuned_gjf>` is `<opt_log stem>_wt-tuned.gjf`. Both a `3/107=` and a `3/108=` value → step 5. No file → STOP: xtune has not finished. One value or none → STOP: report that xtune found no tuned omega; IOP values come only from xtune. The two values differ: ask "xtune wrote different values for IOP(3/107) and IOP(3/108). Use them as written?" and wait; no → STOP.
5. The tuned ground-state Opt:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py --stage prepare-tuned-opt --tuned-gjf <tuned_gjf> --source <opt_log> --output-prefix <molecule>_tuned_opt
   ```

   `<tuned_opt_com>` is `<molecule>_tuned_opt.com`, `<tuned_opt_log>` its log. Check `grep -m1 "^#P" <tuned_opt_com>`: both IOPs with the values of step 4, `Opt`, no `Freq`. Relay `Removed Guess=Read because no matching checkpoint/--oldchk was available.` (no `.chk` beside the `*-tuned.gjf`; `--oldchk <chk>` keeps Guess=Read). The user runs `<tuned_opt_com>`.
6. The tuned Freq, a separate job, once `grep -c "Normal termination" <tuned_opt_log>` is 1 or more:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py --stage prepare-tuned-freq --tuned-opt-output <tuned_opt_log> --template-input <tuned_opt_com> --output-prefix <molecule>_tuned_freq
   ```

   Check one note: `Prepared checkpoint-based tuned GS Freq input with Geom=Check and Guess=Read.` (no coordinate lines) or `Prepared explicit-coordinate tuned GS Freq input because no checkpoint was found.`; the route has `Freq`, both IOPs, no `Opt`. The user runs `<molecule>_tuned_freq.com`; `<tuned_freq_log>` is its log.
7. The frequencies, once the Freq ended: `grep "Frequencies --" <tuned_freq_log> | head -3`. Nothing printed → STOP: wait for the Freq job, or rerun it. Every value −20 cm⁻¹ or above → step 9; report the ones between −20 and 0 (fixed only when the user asks: `--imag-threshold <t>` in step 8). A value below −20 cm⁻¹ → step 8.
8. The displaced tuned Opt:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py --stage fix-imag --tuned-freq-output <tuned_freq_log> --template-input <tuned_opt_com> --direction +1 --output-prefix <molecule>
   ```

   Check `ls <molecule>_imag*_tuned_opt.com`: one `<molecule>_imag<f>_plus_tuned_opt.com`, its route `Opt` with both IOPs; relay `For tuned omega, the imaginary-frequency fix generated tuned Opt input only. …`. `No significant imaginary frequency found; …` → step 9. The user runs it; then step 6 with its log as `<tuned_opt_log>` and the same `<tuned_opt_com>`, and step 7. The same mode again: ask "The +1 displacement returned to the same imaginary mode. Try the opposite direction as well?" and wait; yes → this step with `--direction both`; no → STOP and report.
9. The TDDFT command:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tuned-omega/scripts/tuned_omega.py --stage tddft-command --tuned-freq-output <tuned_freq_log> --template-input <tuned_opt_com> --tddft-request "UV spectrum"
   ```

   Check `Stage: tddft-command` and the command `python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tddft/scripts/excited_state.py --optimized-output <tuned_freq_log> --template-input <tuned_opt_com> … --tuned-omega --write`. Go on in gaussian-tddft, in this folder, with these source flags and `--tuned-omega`; every route there keeps the IOP pair, a route without it → STOP and report.

## Results

| printed | next action |
|---|---|
| `Stage: <stage>` and `Dry run only. Add --write to write files.` (exit 0) | the step's checks, then the same command with `--write` |
| `Written files:` and the files (exit 0) | the step's checks |
| `Removed Guess=Read because no matching checkpoint/--oldchk was available.` | relay it; `--oldchk <chk>` to keep Guess=Read |
| `No significant imaginary frequency found; no displaced tuned Opt input was generated.` (exit 0) | step 9 |
| `ERROR: %mem/%nprocshared: give --mem and --nprocshared …` (exit 2) | ask "How many cores and how much memory will these Gaussian jobs get? Reply as `<cores> <GB>`." and wait; the step again with them |
| `ERROR: No complete tuned-omega IOP pair found. …` (exit 2) | the file is no xtune result or tuned `.com`: step 4 |
| `ERROR: Charge/multiplicity could not be read. …` (exit 2) | ask "Charge and multiplicity? Reply as two integers." and wait; `--charge --multiplicity` |
| `ERROR: --imag-index K is out of range; found N significant imaginary mode(s).` (exit 2) | an index up to N |
| `ERROR: Could not parse any Gaussian frequency normal modes from the output.` (exit 2) | `<tuned_freq_log>` is no frequency job: step 6 |
| any other `ERROR: <text>` (exit 2) | `references/stages.md`, Errors |
| `usage: …` and `error: …` (exit 2) | correct the option the line names |

## Options

| option | default | meaning |
|---|---|---|
| `--stage` | `auto` | `prepare-tuning-input`, `prepare-tuned-opt`, `prepare-tuned-freq`, `fix-imag`, `tddft-command`; `auto` picks one by the flags given (`references/stages.md`) |
| `--source`, `--tuned-gjf`, `--tuned-opt-output`, `--tuned-freq-output`, `--template-input` | — | the starting files of the stages |
| `--xtune-script`, `--criterion`, `--omega-bound` | `xtune_g16_python3.py`, `Jn2`, `0.0,0.3` | the printed xtune command |
| `--method`, `--basis` | the source's | both together: the method/basis of the tuning input |
| `--symmetry`, `--symmetry-keyword` | `none` | `none` removes NoSymm/Symmetry words; `preserve`, `nosymm`, `follow`, `loose`; an exact word |
| `--charge`, `--multiplicity`, `--title`, `--oldchk` | the files' | the state, the title, the old checkpoint |
| `--mem`, `--nprocshared` | the starting files' | required with `--write` when none has them |
| `--imag-threshold`, `--imag-index`, `--direction`, `--scale` | −20 cm⁻¹, 1, `+1`, 1.0 | fix-imag: the K-th imaginary mode below the threshold, most negative first; `+1`, `-1` or `both`; × the printed vector |
| `--fix-imag` | off | with `--stage auto` and `--tuned-freq-output`: the fix-imag stage |
| `--excited-script`, `--tddft-request` | gaussian-tddft's `excited_state.py`, `UV spectrum` | the printed TDDFT command |
| `--output`, `--output-prefix`, `--summary`, `--manifest-json` | `references/stages.md` | names; the JSON manifest only with `--write` |
| `--write`, `--verbose` | a dry run; off | write the files; a traceback after an `ERROR:` line |

## Outputs

| file | content |
|---|---|
| `<source stem>_wt.com` | the tuning single point: the source route with `SP` for its job words, the source geometry |
| `<tuned_gjf stem>_tuned_opt.com` | the tuned Opt: the xtune route with `Opt`, its IOPs |
| `<tuned_opt_log stem>_tuned_freq.com` | the tuned Freq: `%OldChk`, `Geom=Check Guess=Read` with a checkpoint, else the log's last geometry |
| `<prefix>_imag<f>_<plus or minus>_tuned_opt.com` | the displaced tuned Opt; `<prefix>`: `--output-prefix`, else the log stem; `<f>`: one decimal, `_imag42.5_` |
| `<stage>_tuned_omega_summary.txt`; `--manifest-json <file>` | with `--write`: the files, commands, warnings, notes and the manifest |

`--output <file>` or `--output-prefix <p>` (`<p>.com`) replace the first three names. Every `.com`: `%OldChk` (checkpoint inputs), `%chk=<file stem>.chk`, `%mem`, `%nprocshared`, the other Link 0 lines of its source, the route as `#P …`, title, charge and multiplicity, the atoms, the source's blocks.

## Limits

| cannot do | use instead |
|---|---|
| run xtune or Gaussian, submit or watch a job; tune omega or write an IOP value | the user's batch jobs; xtune |
| a tuned `Opt Freq` in one job | the separate `prepare-tuned-opt` and `prepare-tuned-freq` stages |
| excited states with tuned IOPs that already exist | gaussian-tddft with `--template-input <tuned .com>` |
| a plain wB97XD job; an untuned Opt or Freq | gaussian-input-builder; gaussian-freq |
| imaginary modes of an untuned frequency job | gaussian-fix-imag |
| an unchecked structure (charge, multiplicity, molecule count) | gaussian-structure-check |
| spectra and excitation energies | gaussian-tddft-analysis |
