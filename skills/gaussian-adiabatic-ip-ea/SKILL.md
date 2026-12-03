---
name: gaussian-adiabatic-ip-ea
description: Prepare the cation and anion geometry optimizations of an adiabatic ionization potential and electron affinity from an optimized neutral Gaussian log, keeping its geometry, method, basis, solvent and tuned-omega IOPs, and compute IP_ad = E(cation) - E(neutral) and EA_ad = E(neutral) - E(anion) in eV from the finished neutral, cation and anion optimizations. Use when the user says adiabatic IP, adiabatic EA, ionization potential, electron affinity, ionization energy, cation and anion optimizations, or the final IP/EA after tuned omega or M06-2X.
---

# gaussian-adiabatic-ip-ea

Writes `<molecule>_cation_opt.com` and `<molecule>_anion_opt.com` from the optimized neutral log (`prepare`) and, once the user's jobs ended, the IP_ad and EA_ad tables (`analyze`); the logs are read by gaussian-parse-output, the inputs written by gaussian-input-builder's `gaussian_input.py` (`references/rules.md`).

## Inputs

| input | from | default |
|---|---|---|
| `<neutral_log>`: the finished, unconstrained optimization of the neutral | file | — |
| `<neutral_com>`: its input, when the route or the blocks of `Gen`, `GenECP`, `SCRF=(…,Read)` or `Geom=Connectivity` come from it | file | the log's first route |
| `<molecule>`: the start of the new file names | default | the stem of `<neutral_log>` |
| `<cores>`, `<gb>`: `%nprocshared` and `%mem` of the ion jobs | user | the template's, then the log's |
| the ions' charges and multiplicities | default | the neutral's charge + 1 and − 1 (the log's, else 0), multiplicity 2 |
| `<cation_log>`, `<anion_log>`: the user's finished ion optimizations | file | — |

## Steps

1. Check the neutral log:

   ```bash
   grep -c "Normal termination of Gaussian" <neutral_log>; grep -c "Optimization completed" <neutral_log>; grep -m1 -A1 "^ #" <neutral_log>
   ```

   Both counts 1 or more and a route without `ModRedundant` or `Scan` → step 3. A count of 0: STOP; the neutral optimization has not finished. A `ModRedundant` or `Scan` route (a constrained scan) → step 2.
2. A scan point is no minimum of the neutral: take the scan's lowest point, then an unconstrained neutral optimization at the scan's level:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-scan-analysis/scripts/scan_analysis.py --log <scan_log> --extract-geometry min --output-prefix <molecule>
   ```

   `<molecule>_minimum.xyz` goes to gaussian-input-builder as an Opt with the scan route's method, basis, IOPs and solvent; the user runs it; its log is `<neutral_log>` of step 1.
3. Write the ion inputs; cores and memory the user named go in at once (`--nprocshared <cores> --mem <gb>GB`):

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-adiabatic-ip-ea/scripts/adiabatic_ip_ea.py prepare --neutral-log <neutral_log> --prefix <molecule>
   ```

   Check the three `Wrote:` lines, then:

   ```bash
   cat <molecule>_adiabatic_ip_ea_prepare_summary.txt
   ```

   `Route:` has the neutral's method/basis, both `IOP(3/107=…)` and `IOP(3/108=…)` when the neutral has them, its SCRF word, `Opt` and no `Freq`. `Neutral charge/mult:` with an even multiplicity (a radical): ask "The neutral has multiplicity <m>. Which multiplicities do the cation and the anion have? Reply as two integers." and wait; then step 3 with `--cation-multiplicity`, `--anion-multiplicity` and `--force`. Each `NOTE:` line names a route word taken out or replaced and why: tell the user.
4. Give the user the two inputs; the jobs are the user's. Once both ended, their logs are `<cation_log>` and `<anion_log>`.
5. Compute IP_ad and EA_ad:

   ```bash
   python3 $MOLAGENT_PKG_ROOT/skills/gaussian-adiabatic-ip-ea/scripts/adiabatic_ip_ea.py analyze --neutral-log <neutral_log> --cation-log <cation_log> --anion-log <anion_log> --output-prefix <molecule>
   ```

   Check `IP_ad = <ip> eV`, `EA_ad = <ea> eV` and the two `Wrote:` lines. A `WARNING: the <role> log … does not contain …` line: STOP; report that job as unfinished and the two numbers as not adiabatic, and wait. A `NOTE: the <role> log <log>: the optimization completed, but …` line: tell the user which step did not end normally and go on. A `NOTE: the <role> log <log> is an Opt Freq whose route has IOp words, …` line: tell the user that the optimization's energy is used, not the Freq step's (both are in the line). A `NOTE: the <role> log <log> holds <n> jobs: …` line: tell the user which job's energy and route are used. A `WARNING: the logs differ in …` line (method/basis, IOp values, solvent or dispersion of the route of the job each energy comes from, an `R`, `U` or `RO` before the method aside): STOP; report that an IP/EA across levels of theory is invalid, and wait.
6. Report IP_ad and EA_ad in eV, the three energies in Ha from `<molecule>_adiabatic_ip_ea_summary.md`, the level of theory and the three logs; that no job ran.

## Results

| printed | next action |
|---|---|
| `Wrote: <file>` three times (exit 0) | step 3's checks |
| `NOTE: removed <word> from the route: <reason>`, `NOTE: <word> became <word> in the route: <reason>` | tell the user the word and the reason; step 3's checks |
| `NOTE: --extra-keyword <word> replaces the route's <word>` | tell the user; step 3's checks |
| `WARNING: <neutral_log> does not contain 'Optimization completed'. …`, `WARNING: <neutral_log> does not contain normal Gaussian termination.` | STOP: the neutral is no finished optimization; step 1 |
| `NOTE: <neutral_log>: the optimization completed, but the log's last step or job did not end normally …` | tell the user which step did not end normally and go on |
| `IP_ad = <ip> eV`, `EA_ad = <ea> eV`, `Wrote: <file>` twice (exit 0) | step 5's checks |
| `NOTE: the <role> log <log>: the optimization completed, but the log's last step or job did not end normally …` | tell the user which step did not end normally and go on |
| `NOTE: the <role> log <log> is an Opt Freq whose route has IOp words, …`, `NOTE: the <role> log <log> holds <n> jobs: …` | tell the user which energy and job are used; step 5's checks |
| `WARNING: the <role> log <log> does not contain …`, `WARNING: the logs differ in <part> (…)` | step 5: STOP |
| `ERROR: <word> needs a basis/ECP block, …` or `ERROR: <word> needs SCRF Read lines (Eps=...), …` (exit 1) | ask "The route word <word> needs the basis/ECP block or the SCRF Read lines of the neutral's input. Which .com or .gjf file was the neutral job's input?" and wait; step 3 with `--template-input <neutral_com>` |
| `ERROR: <word> reads the basis from the neutral's checkpoint, …` (exit 1) | ask "The neutral read its basis from a checkpoint (<word>). Which .com or .gjf file names the basis the ion jobs use?" and wait; step 3 with `--template-input` that file |
| `ERROR: --extra-keyword <word> sets … of the route's <word> but not …` (exit 1) | step 3 with one `--extra-keyword` that sets every setting the line names |
| `ERROR: <word> needs each atom's Fragment= number and each fragment's charge and multiplicity, …` (exit 1) | ask "The neutral's route has <word>, a counterpoise or fragment-guess job; the ion inputs cannot carry its fragments. Which .com or .gjf has the route the ion jobs use?" and wait; step 3 with `--template-input` that file |
| `ERROR: %mem/%nprocshared: give …` (exit 1) | ask "How many cores and how much memory will the cation and anion jobs get? Reply as `<cores> <GB>`." and wait; step 3 with them |
| `ERROR: Refusing to overwrite <file>; use --force` (exit 1) | ask "Ion inputs of an earlier run exist (<file>). Overwrite them?" and wait; yes → step 3 with `--force`, no → another `--prefix` |
| `ERROR: Summary output exists; use --force` (exit 1) | ask "The summary of an earlier run exists. Overwrite it?" and wait; yes → step 5 with `--force`, no → another `--output-prefix` |
| `ERROR: No usable Gaussian route found in <log>; provide --template-input` (exit 1) | step 3 with `--template-input <neutral_com>` |
| `ERROR: No final orientation geometry found in <log>` (exit 1) | the file is no Gaussian log with a geometry: step 1 |
| `ERROR: No SCF Done energy found in <log>` (exit 1) | that job never finished an SCF: STOP; it runs again |
| any other `ERROR: <text>` (exit 1) | `references/rules.md`, Errors |
| `usage: …` and `error: …` (exit 2) | correct the option the line names |

## Options

| option | default | meaning |
|---|---|---|
| `prepare --neutral-log` | — | the optimized neutral log (required) |
| `--template-input` | the log's first route | a `.com` or `.gjf` whose route, `%mem` and `%nprocshared` go before the log's; its basis/ECP, SCRF Read and connectivity blocks go into the inputs when the route needs them |
| `--output-dir`, `--prefix` | `.`, the log's stem | the folder (made when missing), the start of the names |
| `--neutral-charge`, `--neutral-multiplicity` | the log's last `Charge = … Multiplicity = …` line, else 0 and 1 | the neutral; its multiplicity is only printed |
| `--cation-charge`, `--anion-charge` | the neutral's charge + 1, − 1 | the ions' charges |
| `--cation-multiplicity`, `--anion-multiplicity` | 2, 2 | the ions' multiplicities |
| `--extra-keyword` | — | a route word (repeatable): in place of the route's words of its name, with a `NOTE:` line (`Opt=Tight` replaces `Opt`; an IOp word the IOp words whose settings it sets), else after `Opt` |
| `--mem`, `--nprocshared` | the template's, then the log's (`%nproc` counts) | required when neither has them |
| `analyze --neutral-log`, `--cation-log`, `--anion-log` | — | the three finished logs (required) |
| `--output-prefix` | the neutral log's stem | the start of the summary names; a folder in it must exist |
| `--force` | off | prepare: replace the two inputs; analyze: the two summaries |

## Outputs

| file | content |
|---|---|
| `<prefix>_cation_opt.com`, `<prefix>_anion_opt.com` | `%chk=<file stem>.chk`, `%mem`, `%nprocshared`; the Opt route; a title; charge and multiplicity; the neutral's last geometry as given; the template's blocks the route needs; a blank last line |
| `<prefix>_adiabatic_ip_ea_prepare_summary.txt` | the neutral log, the route, the three charges and multiplicities, the two inputs; replaced on every run |
| `<prefix>_adiabatic_ip_ea_summary.tsv` | the three logs, their normal termination (1 or 0: the last job or step ends with `Normal termination of Gaussian`), the energies (Ha, 12 decimals), IP_ad and EA_ad (eV, 6 decimals) |
| `<prefix>_adiabatic_ip_ea_summary.md` | the three energies, IP_ad and EA_ad; a Notes list for each Opt Freq with IOp words and each log of several jobs; a Warnings list for each unfinished log and each part of the level of theory the logs differ in |

IP_ad = E(cation) − E(neutral) and EA_ad = E(neutral) − E(anion), each E the last `SCF Done` of its whole system (a counterpoise log's fragment calculations left out; an Opt Freq whose route has IOp words: the optimization's last); 1 Hartree = 27.211386245988 eV.

## Limits

| cannot do | use instead |
|---|---|
| run, submit or watch Gaussian jobs | the user's batch jobs |
| a basis/ECP block, SCRF Read lines or a connectivity table from a log alone | `--template-input <neutral_com>` (`references/rules.md`) |
| the ion jobs' guess or geometry from the neutral's checkpoint | the neutral's last geometry and a new `%chk` |
| compare the logs' other route words (the integration grid, `SCF=` settings) | `grep -m1 -A1 "^ #" <neutral_log> <cation_log> <anion_log>` |
| the ions of a counterpoise or fragment-guess job (`Counterpoise=`, `Guess=Fragment=`) | the user's inputs, with each fragment's charge and multiplicity |
| tune omega or write IOP values | gaussian-tuned-omega |
| the lowest point of a scan | gaussian-scan-analysis, then a new neutral optimization |
| vertical IP/EA (the ions at the neutral geometry); HOMO and LUMO energies | gaussian-sp; gaussian-parse-output |
| check a structure's charge and multiplicity | gaussian-structure-check |
