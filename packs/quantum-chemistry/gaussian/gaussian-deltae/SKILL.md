---
name: gaussian-deltae
description: Write the Gaussian inputs of a complex/fragment energy difference from one complex and its fragments - interaction, binding, stabilization, complexation or fragmentation energy, ΔE, ΔH or ΔG of association, counterpoise/BSSE corrected; the complex as .xyz, .com/.gjf or .log/.out; the complex job, one job per fragment or one Counterpoise=N job, and a manifest. Use when the user says interaction energy, binding energy, stabilization energy, complexation energy, dimer minus monomers, BSSE, counterpoise or CP correction. Not for the ΔE of finished jobs (use gaussian-deltae-analysis).
---

# gaussian-deltae

Writes the inputs of ΔE = E(complex) − Σ factor × E(fragment) and the manifest gaussian-deltae-analysis reads; the jobs are the user's. The complex is read by molio (`.xyz`), gaussian-input-builder (`.com`) or gaussian-parse-output (log), every input is written by `gaussian_input.com_text` (`references/workflow.md`).

## Inputs

| input | from | default |
|---|---|---|
| the complex: an optimization `.log`/`.out`, a `.com`/`.gjf` or an `.xyz` | file | — |
| the energy wanted: frozen fragments, optimized complex with fragment single points, optimized fragments, counterpoise | user | — |
| the fragments: atom ranges of the complex, or one structure file per optimized fragment | user | — |
| `<method>`, `<basis>` of every job | user | the template's, else the complex source's route |
| the solvent: a name, a dielectric constant, gas | user | the source route's SCRF word; none: gas phase |
| each fragment's charge and multiplicity | user | `0 1` |
| ZPE, enthalpy or Gibbs energy wanted | user | none |
| `<cores>`, `<gb>`: `%nprocshared`, `%mem` of every job | user | the template's, then the complex source's |

## Steps

1. The mode from the user's words:

   | the user says | `--mode` |
   |---|---|
   | interaction energy at the complex geometry, frozen fragments, same geometry | `same-geometry` |
   | optimize the complex, single points of the fragments | `complex-opt-fragment-sp` |
   | binding energy against separately optimized molecules | `optimized-fragments` |
   | BSSE, counterpoise, CP correction, basis-set superposition error | `counterpoise` |

   None fits: ask "Which energy do you want? (a) interaction energy with fragments frozen at the complex geometry, (b) complex optimized + fragments single-point, (c) binding energy vs. separately optimized isolated fragments, (d) counterpoise/BSSE-corrected interaction energy." and wait. Counterpoise only when the user named BSSE or counterpoise.
2. The complex: a finished optimization log → `--complex-output <log>`, with its `.com` as `--template-input <com>` when that exists (it keeps a Gen/GenECP basis, an SCRF Read block, a connectivity block, a route longer than one log line); a structure or an unrun input → `--complex-input <file>`. Another suffix: structure-convert to `.xyz` first. With an `.xyz` or a route-less source, or a new level: ask "Which functional/method and which basis set should be used for every component?" and wait; `--method <method> --basis <basis>`. The solvent: `--solvent <name>` (model `--scrf-model`), `--eps <e>`, gas: nothing. ZPE, ΔH or ΔG asked: `--thermo zpe`, `enthalpy`, `gibbs` or `all`.
3. The fragments: 1-based atom ranges in the complex's atom order, non-contiguous lists allowed (`--fragment "A:1-40" --fragment "B:41-56,78"`); `optimized-fragments` may take the user's files (`--fragment-file A=<file>`); none given: `--auto-detect-fragments` proposes them in step 4. Two or more fragments; counterpoise: ranges only, every atom in exactly one. A fragment that is not a neutral singlet: `--fragment-charge <label>=<q> --fragment-multiplicity <label>=<m>`. The fragment charges must add up to the complex charge, else ask "The fragment charges (<list>) do not sum to the complex charge (<value>). What are the correct per-fragment charge and multiplicity?" and wait.
4. Dry run, in the folder of the complex file:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-deltae/scripts/deltae_workflow.py <source_flags> --mode <mode> --fragment "<ranges_a>" --fragment "<ranges_b>" <flags>
   ```

   Check `No files written because --write was not used.`, two or more lines under `Fragments` and the same method, basis and solvent on every `route:` line. Show the `Fragments` block and ask "These are the fragment atom ranges I will use: <block>. Confirm they are correct?" and wait; corrected ranges → step 3.
5. Write; cores and memory the user named go in at once:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-deltae/scripts/deltae_workflow.py <source_flags> --mode <mode> --fragment "<ranges_a>" --fragment "<ranges_b>" <flags> --nprocshared <cores> --mem <gb>GB --confirm-fragments --write
   ```

   Check `Wrote summary:`, `Wrote manifest:` and one `Wrote input:` per planned job.
6. Check the inputs:

   ```bash
   head -n 12 *_deltaE_*.com *_counterpoise.com 2>/dev/null
   ```

   Each has `%chk`, `%mem`, `%nprocshared`, a `#P` route, a title and a charge line; a counterpoise input has `2 × (1 + N)` integers on it (`0 1 0 1 0 1` for a neutral dimer) and `(Fragment=n)` on every atom. An `Opt Freq` job whose route has IOp words is two job steps: the `Opt`, then after `--Link1--` the same Link 0 and a `Freq … Geom=AllCheck Guess=Read` route with the same IOp words. Report every `Warning:`, `removed …` and `replaces …` line under `Notes` of the summary.
7. Report the files, the route, the geometry source, `%mem` and `%nprocshared` and whose they are, and that no job ran. Next the user's Gaussian jobs; each finished log is checked:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-parse-output/scripts/parse_output.py <job_log>
   ```

   It must end normally; an `Opt Freq` log of the complex or of an optimized fragment must have no imaginary frequency below −20 cm⁻¹ (else gaussian-fix-imag, the `Opt Freq` again; a transition state only when the user says so). Fragment single points at the complex geometry get no frequency check. With every log finished:

   ```bash
   python3 $MOLAGENT_SKILLS/gaussian-deltae-analysis/scripts/deltae_analysis.py --manifest <prefix>_deltaE_manifest.json
   ```

## Results

| printed | next action |
|---|---|
| `No files written because --write was not used.` (exit 0) | step 4, the question |
| `Wrote summary:`, `Wrote manifest:`, `Wrote input:` (exit 0) | step 6 |
| `ERROR: Refusing to write production inputs until fragments are confirmed. …` (exit 1) | step 4 |
| `ERROR: Auto-detection found only one fragment; refusing to write production inputs. …` (exit 1) | the molecules touch: ask for explicit, non-contiguous ranges; step 3 |
| `ERROR: %mem/%nprocshared: give --mem and --nprocshared …` (exit 1) | ask "How many cores (%nprocshared) and how much memory for Gaussian (%mem, below what the batch job asks for) should each Gaussian job use? Reply as `<cores> <GB>`." and wait; step 5 |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` (exit 1) | ask "Files from a previous run exist (<name>). Overwrite them?" and wait; yes → step 5 with `--force`, no → with another `--output-prefix` |
| `ERROR: Both --method and --basis are required …`, `ERROR: No route/method-basis found. …` (exit 1) | step 2, the question |
| `ERROR: Counterpoise requires every atom in exactly one fragment. Missing atoms: <ranges>`, `ERROR: Atom <n> appears in more than one fragment.` (exit 1) | step 3 |
| `ERROR: the basis set section of <file> gives its atoms by center number ('<numbers> 0'); …` (exit 1) | ask "The basis set of <file> names atoms by number (<numbers>). Which element symbols should head it (such as O H 0)?" and wait; the answer in a copy of the file, step 4 |
| any other `ERROR: <text>` (exit 1); a usage line (exit 2) | `references/workflow.md`, Errors |
| `removed geom=connectivity …`, `removed dangling connectivity block …` under `Notes` | the connectivity rule of `references/workflow.md`: report it |
| `IOp words in the route: each Opt Freq job is an Opt step and a --Link1-- Freq step …` under `Notes` | report it: the frequencies run with the route's IOp words (a tuned ω), which Gaussian passes to no automatic Freq step |
| `--eps <e> replaces the SCRF Read block of the <source> (<lines>) …` under `Notes` | report it: those lines (`EpsInf=`, …) are not written |
| `<file>: left out its ModRedundant lines, which no job here reads: …` under `Notes` | report it: the source was made for a scan or a constrained optimization; these jobs neither scan nor freeze |
| `Guess=Read of the source route is left out of every job that writes a new checkpoint …` under `Notes` | report it: those jobs start from Gaussian's own guess; the Freq step after `--Link1--` reads the Opt step's checkpoint |
| `Warning: same-geometry fragment frequencies …`, `Warning: complex-opt-fragment-sp with thermochemistry …`, `Warning: --freq-fragments-only is not sufficient …` | report it; a ΔG/ΔH cycle needs `--mode optimized-fragments --thermo <set>` |
| `factor: <n>` above 1 | identical optimized fragments share one job; the analysis multiplies its energy |

## Options

| option | default | meaning |
|---|---|---|
| `--complex-output <log>`, `--complex-input <file>`, `--template-input <com>` | — | the complex; the route and blocks of the template |
| `--fragment <label>:<ranges>` (or `<label>=<ranges>`), `--fragment-file <label>=<file>` | — | the fragments (repeatable) |
| `--fragment-charge <label>=<q>`, `--fragment-multiplicity <label>=<m>`, `--complex-charge`, `--complex-multiplicity` | `0 1`; the complex source's (an `.xyz`: `0 1`) | charges |
| `--auto-detect-fragments`, `--confirm-fragments` | — | propose fragments by distance; confirm them |
| `--mode` (`same-geometry`, `complex-opt-fragment-sp`, `optimized-fragments`, `counterpoise`), `--bsse`, `--counterpoise` | `same-geometry` | the jobs (`references/workflow.md`) |
| `--method`, `--basis` | the source's route | both or neither |
| `--solvent`, `--scrf-model`, `--eps` | the source route's SCRF word (none: gas phase); `IEFPCM` | `SCRF=(<model>,Solvent=<name>)`, `SCRF=(<model>,Read)` and `Eps=<e>` in place of the source's SCRF Read block |
| `--extra-keyword` | — | a route word (repeatable) |
| `--thermo` (`none`, `zpe`, `enthalpy`, `gibbs`, `all`), `--freq-fragments-only` | `none` | Opt Freq jobs |
| `--no-deduplicate-identical-fragments`, `--deduplicate-sp-exact` | identical optimized fragments share one job; SP jobs one each | the jobs of identical fragments |
| `--mem`, `--nprocshared` | the template's, then the complex source's | required with `--write` when neither has them |
| `--output-prefix`, `--summary`, `--manifest-json` | the complex file's stem | the names |
| `--write`, `--force` | a dry run; no overwriting | write; overwrite, and write unconfirmed fragments |

## Outputs

| file | content |
|---|---|
| `<prefix>_deltaE_complex_sp.com` or `<prefix>_deltaE_complex_opt.com` | the complex job |
| `<prefix>_deltaE_<label>_sp.com` or `<prefix>_deltaE_<label>_opt.com` | one job per fragment (one per set of identical optimized fragments) |
| `<prefix>_counterpoise.com` | the one job of `counterpoise`: `Counterpoise=N`, fragment-tagged atoms |
| `<prefix>_deltaE_workflow_summary.txt` | fragments, planned jobs with routes, notes, next steps (also printed) |
| `<prefix>_deltaE_manifest.json` | mode, thermo, the jobs (role, label, file, job, charge, multiplicity, route, factor) for gaussian-deltae-analysis |

## Limits

| cannot do | use instead |
|---|---|
| run or submit Gaussian; compute ΔE | the user's batch job; gaussian-deltae-analysis |
| one molecule without fragments; an optimization or frequency job alone; a scan | gaussian-sp; gaussian-freq; gaussian-scan |
| a complex of unknown charge or connectivity | gaussian-structure-check first |
| another structure format; a Z-matrix | structure-convert to `.xyz` first |
| a basis set section that names its atoms by center number (`1 2 3 0`): it stops | the basis by element (`O H 0`) in a copy of the `.com` or template |
| read the fragment pairs of a counterpoise charge line (only the complex's pair is read) | `--fragment-charge`, `--fragment-multiplicity` |
| a fragment frequency at the complex geometry (`same-geometry` gives only the complex `Opt Freq`) | `--mode optimized-fragments --thermo <set>` |
