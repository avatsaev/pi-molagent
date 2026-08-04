---
name: gaussian-tddft-analysis
description: Post-process finished Gaussian TDDFT / TDA outputs. Reads one or more completed `.log`/`.out` files and writes an excited-state table (S1, S2, …, T1, T2, … with energy, wavelength, oscillator strength and dominant orbital transitions), UV-Vis stick + broadened spectra and plots, multi-calculation comparison tables and overlays (functional / basis set / solvent), transition dipole and rotatory-strength (ECD/CD) summaries, and optimized excited-state / adiabatic excitation energies from TD-Opt outputs. Use when the user says "analyze my TDDFT", "plot the UV-Vis spectrum", "what is the S1 energy", "what is the absorption maximum / lambda max", "oscillator strength", "HOMO-LUMO character of S1", "compare B3LYP vs wB97XD excited states", "gas vs solvent absorption", "S1-T1 gap from my optimized logs", "adiabatic excitation energy", "0-0 / emission energy", or "ECD / rotatory strength". Does not build Gaussian inputs and never runs or submits Gaussian.
---

# gaussian-tddft-analysis

Turns finished Gaussian TDDFT/TDA logs into state tables, UV-Vis spectra, comparison
tables and optimized-state / adiabatic energies. Input is one or more Gaussian
`.log`/`.out` files; output is a set of `PREFIX_*` files written next to the working
directory. The source logs are never modified.

## When to use

- One finished TDDFT/TDA log and the user wants excited-state energies, wavelengths,
  oscillator strengths, dominant orbital character, or a simulated UV-Vis spectrum.
- Two or more finished TDDFT/TDA logs to compare (functional, basis set, solvent, or
  any user-defined label) as tables and overlaid spectra.
- Finished TD/TDA **Opt** logs and the user wants the optimized excited-state total
  energy, an adiabatic excitation energy, or differences such as S2−S1 or T2−T1.
- Transition electric/magnetic dipoles, rotatory strengths, ECD/CD, or E-M angle from
  a finished log.
- Do NOT use when:
  - the TDDFT/TDA input does not exist yet, or the user wants to build/modify a
    TD/TDA `.com` → use `gaussian-tddft`.
  - the user wants a general single-log inspection (termination, SCF energy,
    geometry, thermochemistry, HOMO/LUMO of the ground state, charges) →
    use `gaussian-parse-output`.
  - the user wants a ground-state PES / torsion profile → use `gaussian-scan-analysis`.
  - the user wants a binding / interaction ΔE → use `gaussian-deltae-analysis`.
  - imaginary frequencies must be removed → use `gaussian-fix-imag`.

## Dependencies

None — pure local analysis; reads no config.

`scripts/tddft_analysis.py` is Python-3 stdlib only. `--plot` additionally imports
`matplotlib`; see Limits for what happens per mode when that import fails.

## Inputs / outputs

**Inputs**

| item | form |
|---|---|
| single TDDFT/TDA output | positional `logfile` — one Gaussian `.log`/`.out` |
| comparison set | `--compare LABEL=logfile` (repeatable, minimum 2) |
| optimized excited-state outputs | `--excited-opt LABEL=logfile` (repeatable); LABEL must be exactly `S1`, `S2`, `T1`, … (see step 8) |
| ground-state reference | `--gs-reference gs_opt.log` — a **same-level** GS optimized output; its last `SCF Done` energy is the S0 reference |

**Outputs** — `STEM` = `--output-prefix`, or the sanitized log stem in single mode,
`tddft_comparison` in compare mode, `excited_opt` in excited-opt mode.

| mode | files |
|---|---|
| single, always | `STEM_tddft_summary.txt`, `STEM_tddft_states.dat` |
| single, `--uvvis` or `--plot` | `STEM_uvvis_sticks.dat`, `STEM_uvvis_spectrum.dat`, `STEM_uvvis_spectrum_wavelength.dat` |
| single, `--plot` | `STEM_uvvis_spectrum_energy_{normalized,raw}.png`, `STEM_uvvis_spectrum_wavelength_{normalized,raw}.png` |
| single, `--write-extra-summary` | `STEM_tddft_extra_summary.txt` (only if transition-property tables exist in the log) |
| compare, always | `STEM_comparison_summary.txt`, `STEM_comparison_all_states.dat`, `STEM_comparison_aligned_states.dat`, `STEM_comparison_pairwise_states.dat`, `STEM_comparison_uvvis_peak_summary.dat`, `STEM_comparison_orbital_character.dat` |
| compare, `--uvvis` or `--plot` | `STEM_comparison_uvvis_spectra.dat`, `STEM_comparison_uvvis_spectra_wavelength.dat` |
| compare, `--plot` | `STEM_comparison_uvvis_{energy,wavelength}_all_{normalized,raw}.png` (modes `all`/`both`), `STEM_comparison_A_vs_B_{energy,wavelength}_{normalized,raw}.png` (modes `pairwise`/`both`), `STEM_comparison_state_energies.png` |
| excited-opt, always | `STEM_excited_opt_summary.txt`, `STEM_excited_opt_energy_summary.dat` |
| excited-opt, `--gs-reference` | `STEM_adiabatic_energy_summary.dat` |
| excited-opt, ≥ 2 states with a TD total energy | `STEM_excited_state_energy_differences.dat` |
| any mode, `--json-output PATH` | `PATH` (JSON manifest listing every written file) |

State-table columns: `state gaussian_state energy_eV wavelength_nm
oscillator_strength orbital_involved`. `state` is `S1, S2, …` (singlets),
`T1, T2, …` (triplets), `U1, …` (family not identified). Missing values are written
as `NA`, never as `None`.

## Procedure

### 1. Set the script path and the working directory

```bash
TDDFT_ANALYSIS="$MOLAGENT_PKG_ROOT/skills/gaussian-tddft-analysis/scripts/tddft_analysis.py"
cd <directory containing the finished TDDFT/TDA logs>
ls -l *.log *.out 2>/dev/null
```

CHECK: at least one `.log` or `.out` is listed.
ON FAIL: stop. The Gaussian jobs have not run; this skill never runs or submits
Gaussian. If the input must still be built, hand off to `gaussian-tddft`.

### 2. Pick exactly one run mode

| user request | mode | required flags |
|---|---|---|
| states / spectrum / orbital character of ONE log | single | positional `logfile` only |
| 2 or more finished logs compared | compare | `--compare L1=f1 --compare L2=f2 …` (≥ 2), no positional logfile |
| optimized excited-state energy, adiabatic energy, S2−S1 / T2−T1 | excited-opt | `--excited-opt L=f …` (no positional logfile), plus `--gs-reference` for adiabatic |
| adiabatic energy from ONE TD-Opt log | excited-opt | positional `logfile` + `--gs-reference gs_opt.log --adiabatic --opt-label S1` |

CHECK: exactly one row applies and the flag combination matches that row exactly.
ON FAIL: ask the user verbatim: "Do you want (a) one TDDFT log analyzed, (b) several
finished TDDFT logs compared, or (c) optimized excited-state / adiabatic energies from
TD-Opt logs?" Allowed answers: `a`, `b`, `c`.

These combinations are rejected by the script — never build them:
`--compare` with any of `--excited-opt` / `--adiabatic` / `--gs-reference`;
`--compare` with a positional logfile; `--excited-opt` with a positional logfile.

Single mode → step 3. Compare mode → step 6. Excited-opt mode → step 8.

### 3. Run the single-file analysis

```bash
python3 "$TDDFT_ANALYSIS" molecule_tddft.log --output-prefix tddft
```

CHECK: exit status 0 and stdout contains `Wrote summary: tddft_tddft_summary.txt` and
`Wrote: tddft_tddft_states.dat`.
ON FAIL (`ERROR: Refusing to overwrite existing file <path>. Use --force to
overwrite.`): ask the user verbatim: "Output files from a previous analysis exist
(<path>). Overwrite them?" Allowed answers: `yes` → rerun the same command with
`--force`; `no` → rerun with a different `--output-prefix`. Files written before the
error remain on disk.
ON FAIL (`ERROR: file not found: <path>`): the positional logfile does not exist.
Re-list the directory with `ls -l *.log *.out` and rerun with the exact filename; do
not add `--debug`.
ON FAIL (any other `ERROR:` line): look it up in Failure modes; add `--debug` only if
the message is not listed there.

### 4. Parse gate — mandatory before any number is reported

```bash
head -20 tddft_tddft_summary.txt
wc -l tddft_tddft_states.dat
```

CHECK, all four:
1. `Job type` is one of `vertical_tddft`, `td_opt`, `td_freq`, `td_optfreq`.
2. `TD keyword` is `TD` or `TDA`, not `not detected`.
3. `tddft_tddft_states.dat` has more than 1 line (line 1 is the header).
4. The `Warnings` block is absent, or every warning listed there is handled below.

ON FAIL (`Job type: not_tddft` / `TD keyword: not detected`): the route has no
`TD=`/`TDA=`/`TD(`/`TDA(` token. A bare `TD` keyword without options or parentheses is
not detected. Report the `Route` line from the summary; if `Excited State` blocks were
parsed anyway the state numbers are still usable, otherwise stop — this is not a
TDDFT output.
ON FAIL (`No 'Excited State' blocks were found.`): the job crashed before the TD step
or is not a TD job. Check termination with `gaussian-parse-output` and stop.
ON FAIL (`Could not find alpha/beta electron count; orbital labels use raw orbital
numbers.`): report orbital transitions as raw orbital indices (`43->44`), never as
`H->L`.
ON FAIL (`Open-shell output detected (alpha electrons != beta electrons)…`): the
`H`/`L` labels use alpha indexing and the default contribution factor of 2.0 assumes
paired alpha/beta excitations. State both caveats when quoting percentages; override
with `--transition-factor 1.0` only if the user requests the unpaired convention.
ON FAIL (`Triplet-only output detected…`): do not produce a UV-Vis spectrum. Report
the triplet table only.

Then, before reporting: if `Job type` is `td_opt` or `td_optfreq`, the energies in this
table are **vertical excitation energies at the optimized excited-state geometry**, not
at the S0 geometry. Say so, and use step 8 for optimized/adiabatic energies.

### 5. UV-Vis spectrum (only when the user asks for a spectrum, λmax, or a plot)

```bash
python3 "$TDDFT_ANALYSIS" molecule_tddft.log --output-prefix tddft \
  --uvvis --plot --force
```

CHECK: stdout lists `tddft_uvvis_sticks.dat`, `tddft_uvvis_spectrum.dat`,
`tddft_uvvis_spectrum_wavelength.dat`, and (for the default `--plot-domain both
--plot-scale normalized`) the two files
`tddft_uvvis_spectrum_energy_normalized.png` and
`tddft_uvvis_spectrum_wavelength_normalized.png`.
ON FAIL (warning `UV/Vis spectrum was requested, but no singlet states were found. No
spectrum written.`): the calculation produced no singlet states. Do not switch to
triplets — rerun the TD job with `Singlets` or `50-50` via `gaussian-tddft`.
ON FAIL (warning `No positive-oscillator-strength singlet states were available for
UV/Vis broadening.`): every singlet has f = 0. Report that there is no allowed
absorption in the computed window; do not plot.
ON FAIL (warning `Plot was requested but could not be written: <exc>`): the `.dat`
files are complete and correct; report that no PNG could be produced.

Broadening flags, use only when the user gives a value:
`--line-shape {gaussian,lorentzian}`, `--hwhm-ev <eV>`, `--e-min <eV>`, `--e-max <eV>`,
`--step-ev <eV>`, `--plot-domain {energy,wavelength,both}`,
`--plot-scale {normalized,raw,both}`.

Always state that this spectrum is simulated from discrete oscillator strengths with a
chosen broadening; never call it an experimental or measured spectrum.

### 6. Compare mode

```bash
python3 "$TDDFT_ANALYSIS" \
  --compare B3LYP=b3lyp_tddft.log \
  --compare wB97XD=wb97xd_tddft.log \
  --compare M062X=m062x_tddft.log \
  --compare-mode both \
  --uvvis --plot \
  --output-prefix functional_compare
```

Restrict the pairwise output with `--pairs B3LYP:wB97XD` (repeatable; `LABEL1:LABEL2`
or `LABEL1,LABEL2`). Omit `--pairs` to get every pair.

CHECK: stdout contains `Wrote comparison summary: functional_compare_comparison_summary.txt`
and lists `_comparison_all_states.dat`, `_comparison_aligned_states.dat`,
`_comparison_pairwise_states.dat`, `_comparison_uvvis_peak_summary.dat`,
`_comparison_orbital_character.dat`.

```bash
grep -n "warning:" functional_compare_comparison_summary.txt
```

CHECK: `grep` prints no line.
ON FAIL: each printed `warning:` line belongs to the label named on the `- LABEL: ...`
line above it; handle it with the matching ON FAIL of step 4 for that log before
quoting any compared number.
ON FAIL (`ERROR: Comparison mode needs at least two --compare LABEL=logfile
entries.`): add the missing logs.
ON FAIL (`ERROR: --compare must be LABEL=logfile. Got: <s>`): rewrite the item as
`LABEL=path`.
ON FAIL (`ERROR: Duplicate comparison label: <L>`): give each log a unique label.
ON FAIL (`ERROR: Unknown pair labels in <s>. Known labels: …`): use labels that were
declared with `--compare`.
ON FAIL (`ERROR: <path>` for a `--compare` file): the log path does not exist; fix it.

### 7. Reordering gate — mandatory before quoting any compared state

```bash
cat functional_compare_comparison_orbital_character.dat
grep -c "NA" functional_compare_comparison_aligned_states.dat
```

CHECK: for each state label, the dominant orbital transition is the same across all
labels, and the aligned table has no `NA`.
ON FAIL (dominant orbital character differs between labels for the same state, e.g.
`S2 B3LYP H-1->L:65.0%` vs `S2 wB97XD H->L+1:70.4%`): report explicitly that state
reordering may have occurred and that S2 in one calculation is not necessarily the same
physical excitation as S2 in the other. Comparison is by state ORDER only. Do not
quote the ΔE for that state as a functional/solvent shift without this caveat.
ON FAIL (`NA` present): one calculation has fewer states than another (different
`NStates`). Report which labels lack which states; do not treat `NA` as zero.

Pairwise sign convention, fixed and to be quoted with every number:
`deltaE_eV = E(label2) − E(label1)`, `delta_lambda_nm = λ(label2) − λ(label1)`,
`delta_f = f(label2) − f(label1)`; `shift` is `blue-shift` when `delta_lambda_nm < 0`,
`red-shift` when `> 0`.

`_comparison_uvvis_peak_summary.dat` reports the first singlet with
`f >= 0.01` and the singlet with the largest `f`. Override the threshold with
`--bright-threshold 0.02`.

### 8. Excited-opt / adiabatic mode

```bash
python3 "$TDDFT_ANALYSIS" \
  --excited-opt S1=s1_opt.log \
  --excited-opt S2=s2_opt.log \
  --excited-opt T1=t1_opt.log \
  --gs-reference gs_opt.log \
  --output-prefix adiabatic_compare

cat adiabatic_compare_excited_opt_energy_summary.dat
```

For a single TD-Opt log use the positional form instead:

```bash
python3 "$TDDFT_ANALYSIS" s1_opt.log \
  --gs-reference gs_opt.log --adiabatic --opt-label S1 \
  --output-prefix s1_ad
```

Label rule, not optional: each `--excited-opt` label and `--opt-label` must match
`S<number>` or `T<number>` exactly (`S1`, `S2`, `T1`). Only such a label selects the
state directly; any other label falls back to `Root=N` from the route, and a positional
log without `--opt-label` is labelled `optimized_state` and uses the route fallback.

CHECK: stdout contains `Wrote excited-opt summary: adiabatic_compare_excited_opt_summary.txt`,
and `adiabatic_compare_excited_opt_energy_summary.dat` has `OK` (not
`missing_TD_total_energy`, not `no_optimized_state_identified`) in the last column of
every row.
ON FAIL (`ERROR: --adiabatic requires --gs-reference.`): add `--gs-reference`, or drop
`--adiabatic`. Never report an adiabatic table of `NA` values.
ON FAIL (`ERROR: Duplicate excited-opt label: <L>`): one label per state; two files
cannot both be `S1`.
ON FAIL (`ERROR: --excited-opt must be LABEL=logfile, for example S1=s1_opt.log.
Got: <s>`): rewrite the item.
ON FAIL (row column `no_optimized_state_identified`): the route carries no `Root=` and
no state has a `Total Energy, E(TD-HF/TD-DFT)` line — this log is not a TD/TDA Opt
output. Stop and tell the user which log is wrong.
ON FAIL (row column `missing_TD_total_energy`): the optimization did not reach the
final excited-state energy; the adiabatic and difference rows will be `NA`. Report the
job as incomplete; do not substitute the vertical energy.

Then, before reporting adiabatic numbers:

```bash
for f in s1_opt.log s2_opt.log t1_opt.log gs_opt.log; do echo "== $f"; grep -m1 -E "^ *#" "$f"; done
```

(list every `--excited-opt` log plus the `--gs-reference` log; for the positional form
list only that log and `gs_opt.log`).

CHECK: the GS reference log uses the SAME functional, basis set and solvent model as
the excited-state optimizations. Every route printed must carry the same functional,
basis set and solvent/SCRF keywords.
ON FAIL: stop and tell the user the reference is at a different level; the script does
not verify this and will silently subtract mismatched energies.

`E_ad = E(TD total energy at the optimized excited-state geometry) − E(last SCF Done
in the GS reference)`, reported in Ha, eV and kcal/mol.
`STEM_excited_state_energy_differences.dat` holds
`deltaE = E(label2 optimized) − E(label1 optimized)` for every pair.

### 9. Keep the three energy definitions separate when reporting

- Vertical excitation: `E(Sn at S0 geometry) − E(S0 at S0 geometry)` — the `energy_eV`
  column of a `vertical_tddft` job (step 3).
- Adiabatic excitation: `E(Sn at Sn optimized geometry) − E(S0 at S0 optimized
  geometry)` — only from step 8 WITH `--gs-reference`.
- Vertical emission: `E(Sn at Sn optimized geometry) − E(S0 at Sn optimized geometry)`
  — NOT produced by this skill.

Never label an optimized-state total-energy difference (step 8) as a vertical
excitation-energy difference, and never compute an adiabatic energy from the
excited-state optimization log alone.

### 10. Transition-property / ECD summary (only when the user asks)

```bash
python3 "$TDDFT_ANALYSIS" molecule_tddft.log --output-prefix tddft \
  --write-extra-summary --force
```

CHECK: stdout lists `tddft_tddft_extra_summary.txt`; its columns are
`state label energy_eV wavelength_nm f DipS Osc_table R_velocity R_length
E_M_angle_velocity_deg cos_E_M_angle`.
ON FAIL (warning `Extra summary was requested, but no transition property tables were
found.`): the log has no transition dipole / rotatory-strength blocks. Report that the
TD job must be rerun with the property output enabled (`gaussian-tddft`); do not
fabricate rotatory strengths.

`E_M_angle_velocity_deg` is read from the velocity-gauge rotatory-strength table;
`cos_E_M_angle = cos(E_M_angle_velocity_deg)`.

### 11. Report and hand off

Report: the state table (label, eV, nm, f, dominant orbital character), which job type
produced it, λmax and the first bright state, every warning relayed from steps 4-8, and
— in compare mode — the reordering verdict from step 7.

- User wants more states, a different manifold, or state-specific solvation →
  `gaussian-tddft`.
- User asks whether the job terminated normally, or wants ground-state energy /
  geometry / charges → `gaussian-parse-output`.
- User wants excited states along a torsion profile → `gaussian-scan-analysis` to
  extract geometries, then `gaussian-tddft`, then back here.

## Defaults

| quantity | default | override |
|---|---|---|
| run mode | single (positional logfile) | `--compare` / `--excited-opt` |
| output prefix, single | sanitized log stem (`[^A-Za-z0-9_.-]` → `_`) | `--output-prefix` |
| output prefix, compare | `tddft_comparison` | `--output-prefix` |
| output prefix, excited-opt | `excited_opt` | `--output-prefix` |
| orbital contribution factor | `2.0` (percent = coeff² × factor × 100; closed-shell paired α/β convention) | `--transition-factor` |
| minimum contribution shown | `3.0` % | `--min-contribution-percent`, or `--include-all-transitions` |
| bright-state threshold | `f >= 0.01` | `--bright-threshold` |
| UV-Vis files | not written | `--uvvis` (implied by `--plot`) |
| plots | not written | `--plot` |
| plot domain | `both` (energy and wavelength) | `--plot-domain {energy,wavelength,both}` |
| plot scale | `normalized` | `--plot-scale {normalized,raw,both}` |
| line shape | `gaussian` | `--line-shape {gaussian,lorentzian}` |
| HWHM | `0.333` eV | `--hwhm-ev` |
| energy grid min / max | `min(E)−1.5` eV (floored at 0.01) / `max(E)+1.5` eV, over singlets with f > 0 | `--e-min` / `--e-max` |
| energy grid step | `0.005` eV | `--step-ev` |
| states in comparison energy plot | first `10` singlet `S<n>` labels | `--max-states-plot` |
| comparison plot mode | `both` (all-overlay + pairwise) | `--compare-mode {all,pairwise,both}` |
| comparison pairs | every pair of labels | `--pairs LABEL1:LABEL2` (repeatable) |
| extra transition-property summary | not written | `--write-extra-summary` |
| JSON manifest | not written | `--json-output PATH` |
| overwriting existing outputs | refused (exit 2) | `--force` |
| error detail | one `ERROR:` line on stderr, exit 2 | `--debug` (full traceback) |

## Limits

- **Never builds Gaussian inputs and never runs or submits Gaussian.** Missing states,
  a different manifold, or a rerun go through `gaussian-tddft`.
- **UV-Vis spectra are built from SINGLET states only.** Triplet states are parsed and
  tabulated but must never be broadened into an ordinary absorption spectrum.
- **The broadened spectrum is a simulation**, produced by convolving discrete
  oscillator strengths — never present it as an experimental spectrum.
- **Compare mode aligns states by label order (S1↔S1, S2↔S2, T1↔T1), not by physical
  identity.** Always run step 7 before quoting a shift.
- **`--adiabatic` requires `--gs-reference`**, and the reference must be a GS
  optimization at the same functional / basis / solvent. The script does not check the
  level of theory.
- **The GS reference energy is the LAST `SCF Done` value** in that file; a multi-job or
  restarted GS log whose last job is not the final optimization gives a wrong S0.
- **In a multi-job log the LAST route containing `TD=`/`TDA=`/`TD(`/`TDA(` is used.** A
  bare `TD` keyword with no options is not recognized as a TD route.
- **In a TD/TDA Opt log, the last printed block per Gaussian state number is used** —
  the final optimized geometry. Never quote the first block of such a log.
- **`--compare` requires ≥ 2 entries** and cannot be combined with `--excited-opt`,
  `--adiabatic`, `--gs-reference`, or a positional logfile. `--excited-opt` cannot be
  combined with a positional logfile.
- **`--json-output` must not equal the summary path** for the chosen prefix.
- **`--output-prefix` is used verbatim as a path prefix**; if it contains `/`, that
  directory must already exist. Otherwise all outputs land in the current working
  directory.
- **`matplotlib` failure is not equally safe in all modes**: in single mode the plot
  failure becomes a warning and every `.dat` is still written; in compare mode the
  spectrum overlay raises and the run exits 2 after partial output (only the
  state-energy plot fails silently). Rerun compare mode without `--plot` if matplotlib
  is unavailable.
- **Orbital percentages of an open-shell (α ≠ β) output are not trustworthy at the
  default factor 2.0**, and `H`/`L` labels use alpha indexing.
- **Existing outputs are never overwritten without `--force`**; files written before the
  refusal remain on disk.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` | previous outputs present | ask the user (step 3), then `--force` or a new `--output-prefix`; earlier files of this run are already on disk |
| `--compare cannot be combined with --excited-opt/--adiabatic/--gs-reference.` | mixed modes | pick one mode from the step-2 table |
| `--compare cannot be combined with a positional logfile.` | mixed modes | drop the positional logfile |
| `--excited-opt cannot be combined with a positional logfile; use --opt-label with positional logfile or --excited-opt LABEL=file.` | mixed modes | use one form or the other |
| `Provide a logfile for single-file analysis, use repeated --compare LABEL=logfile entries, or use --excited-opt LABEL=logfile.` | no input given | supply an input per step 2 |
| `ERROR: Comparison mode needs at least two --compare LABEL=logfile entries.` | 0 or 1 `--compare` | add logs, or use single mode |
| `ERROR: --compare must be LABEL=logfile. Got: <s>` / `ERROR: --excited-opt must be LABEL=logfile, for example S1=s1_opt.log. Got: <s>` | missing `=` | rewrite as `LABEL=path` |
| `ERROR: Empty comparison label in: <s>` / `ERROR: Empty label in --excited-opt item: <s>` | label side blank | give the label a name |
| `ERROR: Duplicate comparison label: <L>` / `ERROR: Duplicate excited-opt label: <L>` | repeated label | unique label per file |
| `ERROR: --pairs must look like LABEL1:LABEL2. Got: <s>` | no `:` or `,` | rewrite as `LABEL1:LABEL2` |
| `ERROR: Unknown pair labels in <s>. Known labels: …` | pair label never declared | use a `--compare` label |
| `ERROR: --adiabatic requires --gs-reference.` | no GS reference | add `--gs-reference`, or drop `--adiabatic` |
| `ERROR: Provide --excited-opt LABEL=logfile, or a positional TD-Opt logfile with --adiabatic/--gs-reference.` | excited-opt mode with no file | add the file |
| `ERROR: --json-output cannot be the same as the summary file: <path>` | JSON path collides with the summary | choose another JSON path |
| `ERROR: file not found: <path>` | positional single-mode logfile does not exist | re-list the directory and rerun with the exact filename |
| `ERROR: <path>` (bare path) | a `--compare` / `--excited-opt` / `--gs-reference` file does not exist | fix the path |
| `ERROR: Energy grid maximum must be larger than minimum.` | `--e-max <= --e-min` | fix the window |
| `ERROR: Energy grid step must be positive.` | `--step-ev <= 0` | pass a positive step |
| summary: `Job type: not_tddft` / `TD keyword: not detected` | route has no `TD=`/`TDA=`/`TD(`/`TDA(`, or a bare `TD` keyword | report the route; use the states only if `Excited State` blocks were parsed |
| warning `No 'Excited State' blocks were found.` | job crashed before the TD step, or not a TD job | check termination with `gaussian-parse-output`, rerun via `gaussian-tddft` |
| warning `Could not find alpha/beta electron count; orbital labels use raw orbital numbers.` | no `N alpha electrons N beta electrons` line | report raw orbital indices, not `H->L` |
| warning `Open-shell output detected (alpha electrons != beta electrons)…` | α ≠ β | flag the labels and the factor-2 convention; consider `--transition-factor` |
| warning `Triplet-only output detected…` | `TD=(Triplets,…)` | tabulate triplets; no UV-Vis spectrum |
| warning `UV/Vis spectrum was requested, but no singlet states were found. No spectrum written.` | no singlet states in the log | rerun the TD job with `Singlets` or `50-50` via `gaussian-tddft` |
| warning `No positive-oscillator-strength singlet states were available for UV/Vis broadening.` | every singlet has f = 0 | report no allowed absorption; do not plot |
| warning `Plot was requested but could not be written: <exc>` | matplotlib missing/failing (single mode) | report it; the `.dat` files are unaffected |
| warning `Extra summary was requested, but no transition property tables were found.` | log has no dipole/rotatory blocks | rerun the TD job with property output; never fabricate values |
| `_excited_opt_energy_summary.dat` row ends `no_optimized_state_identified` | not a TD/TDA Opt log, or no `Root=` and no TD total energy | identify the wrong log and stop |
| `_excited_opt_energy_summary.dat` row ends `missing_TD_total_energy` | optimization never printed `Total Energy, E(TD-HF/TD-DFT)` | report the job as incomplete; do not substitute the vertical energy |
| `_adiabatic_energy_summary.dat` full of `NA` | GS reference has no `SCF Done`, or the state has no TD total energy | verify the GS log finished; rerun the failed job |
| `NA` cells in `_comparison_aligned_states.dat` | calculations used different `NStates` | report which labels lack which states; never read `NA` as 0 |
| same state label, different dominant orbital across labels | state reordering between functional / basis / solvent | report the reordering caveat; do not present the ΔE as a pure shift |
| compare mode exits 2 with a traceback-free `ERROR:` after some files were written | matplotlib unavailable during the comparison overlay | rerun compare mode without `--plot` |
