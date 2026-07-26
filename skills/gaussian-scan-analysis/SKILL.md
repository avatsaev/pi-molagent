---
name: gaussian-scan-analysis
description: Post-process finished Gaussian PES scan jobs into an energy profile. Reads the `scan_manifest.json` written by the `gaussian-scan` skill plus the completed `.log`/`.out` files and writes an energy + relative-energy table, a per-point convergence report, a summary with minimum / maximum / barrier and recommendations, and optionally PES plots, XYZ geometry extracts, a thermochemistry table, a counterpoise/BSSE table, multi-dataset comparison tables (method / basis / solvent), and an interaction-energy curve from complex + fragment scans. Use when the user says "analyze my scan", "plot the PES", "torsion/dihedral profile", "where is the minimum of the scan", "what is the rotation barrier", "energy vs distance curve", "compare the scan in gas and solvent", "interaction-energy curve from my scan", or "extract the lowest-energy geometry of the scan". Does not build Gaussian inputs and never runs or submits Gaussian.
---

# gaussian-scan-analysis

Turns a finished Gaussian scan into tables, a summary, plots and extracted
geometries. Input is a scan manifest JSON (or a single Gaussian log); output is a
set of `PREFIX_*` files in the current working directory.

## When to use

- The Gaussian scan jobs have finished and the user wants the profile, the
  minimum, the maximum/barrier, a PES plot, or the lowest-energy geometry.
- The user wants two or more finished scans overlaid (method / basis / solvent
  comparison) or their point-by-point energy differences.
- The user wants ΔE_int(R) from a finished complex scan plus finished fragment
  scans, or a counterpoise/BSSE-per-point summary of a finished scan.
- Do NOT use when:
  - the scan inputs do not exist yet, or the user wants to build/modify scan
    `.com` files → use `gaussian-scan`.
  - the user wants a single log inspected (termination, energy, geometry,
    charges, HOMO/LUMO) → use `gaussian-parse-output`.
  - the user wants OPLS `nharmonic` dihedral coefficients fitted to the torsion
    scan → use `dihedral-fit-pipeline`.
  - the user wants a binding/interaction ΔE at fixed geometries prepared by the
    ΔE builder (not a scan) → use `gaussian-deltae-analysis`.
  - imaginary frequencies must be removed → use `gaussian-fix-imag`.
  - the user wants excited states at scan geometries → extract the geometries
    here (step 8), then use `gaussian-tddft` and `gaussian-tddft-analysis`.

## Dependencies

None — pure local analysis; reads no config.

`scripts/scan_analysis.py` is Python-3 stdlib only. `--plot` additionally
imports `matplotlib`; if that import fails the script writes every table
normally, writes no `.png`, and prints no error.

## Inputs / outputs

**Inputs**

| item | form |
|---|---|
| scan manifest (preferred) | `--manifest BASE_scan_manifest.json` — the JSON written by `gaussian-scan`; supplies `scan_mode`, `jobs[].scan_index`, `jobs[].coordinate_value`, `jobs[].expected_output_file`, `scan_lines`, `notes` |
| Gaussian outputs | one `.log`/`.out` per manifest job. A relative `expected_output_file` is resolved against the manifest's own directory, then against the CWD, then as `input_file` with suffix `.log` / `.out` |
| single log (degraded) | `--log job.log` — yields exactly ONE row (see Limits) |
| comparison datasets | `--compare LABEL=path.json` (repeatable; path may also be a `.log`) |
| fragment datasets | `--fragment-manifest LABEL=path.json` (repeatable; interaction mode only) |

**Outputs** (written into the current working directory; `PREFIX` = `--output-prefix`)

| mode | files |
|---|---|
| single, always | `PREFIX_scan_energy_table.dat`, `PREFIX_scan_convergence_report.txt`, `PREFIX_scan_summary.txt` |
| single, conditional | `PREFIX_thermochemistry_scan.dat` (only if ZPE/H/G found), `PREFIX_counterpoise_scan_summary.dat` (only if CP/BSSE found) |
| single, `--plot` | `PREFIX_pes_kcalmol.png`, `PREFIX_pes_eV.png` |
| single, `--extract-geometry` | `PREFIX_minimum.xyz`, `PREFIX_maximum.xyz`, `PREFIX_point_NNNN.xyz` |
| compare | `PREFIX_comparison_all_points.dat`, `PREFIX_comparison_aligned_pes.dat`, `PREFIX_comparison_pairwise_delta_energy.dat`, `PREFIX_comparison_minimum_barrier_summary.dat`, `PREFIX_comparison_notes.txt`; with `--plot` also `PREFIX_comparison_pes_overlay_kcalmol.png` |
| interaction | `PREFIX_interaction_energy_curve.dat`; with `--plot` also `PREFIX_interaction_energy_curve.png` |

Energy-table columns: `scan_index coordinate actual_coordinate E_Ha relE_eV
relE_kcalmol relE_kJmol output_found normal_termination opt_converged n_imag
lowest_freq_cm1 output_file`. Missing values are written as `NA`; failed points
are kept as rows and never dropped.

## Procedure

### 1. Set the working directory and the script path

```bash
SCAN_ANALYSIS="$MOLAGENT_PKG_ROOT/skills/gaussian-scan-analysis/scripts/scan_analysis.py"
cd <directory containing the scan manifest and the Gaussian .log files>
ls -l *_scan_manifest.json *.log *.out 2>/dev/null
```

CHECK: the manifest JSON is listed, and at least one `.log` or `.out` is listed.
ON FAIL (no manifest): ask the user verbatim: "Where is the scan manifest JSON
written by the scan builder (`*_scan_manifest.json`)?" Allowed answers: a file
path, or `none`. If `none`, go to step 2 and use the `--log` row of the mode
table — do not invent a manifest.
ON FAIL (no logs): stop. The Gaussian jobs have not run; this skill does not run
them.

### 2. Pick exactly one run mode

| user request | mode | required flags |
|---|---|---|
| profile / minimum / barrier / plot of ONE scan | single | `--manifest FILE` (or `--log FILE`, never both) |
| overlay or difference between 2+ finished scans | compare | `--compare L1=F1 --compare L2=F2` (no `--manifest`, no `--log`) |
| ΔE_int(R) from a complex scan + fragment scans | interaction | `--manifest COMPLEX --fragment-manifest A=... [--fragment-manifest B=...] --interaction-energy` |

CHECK: exactly one row of the table applies, and the flag combination matches
that row exactly.
ON FAIL: ask the user verbatim: "Do you want (a) one scan analyzed, (b) several
finished scans compared, or (c) an interaction-energy curve from a complex scan
plus its fragment scans?" Allowed answers: `a`, `b`, `c`. Do not run more than
one mode in one command: `--interaction-energy` is evaluated first and silently
takes precedence over `--compare`.

Single mode → step 3. Compare mode → step 9. Interaction mode → step 10.

### 3. Confirm every scan point has an output file

```bash
python3 -c "import json,sys;m=json.load(open(sys.argv[1]));print(len(m.get('jobs',[])),m.get('scan_mode'))" BASE_scan_manifest.json
ls -l *.log *.out 2>/dev/null | wc -l
```

CHECK: for `scan_mode` `external-rigid` or `external-relaxed`, the number of
`.log`/`.out` files is ≥ the number of manifest jobs. For `scan_mode` `relaxed`,
`rigid-gaussian`, `gic-relaxed`, `auto-gic-relaxed` the manifest has 1 job and 1
log holding all points.
ON FAIL (fewer logs than jobs): continue anyway — the script keeps the missing
points as rows marked `NA` — but report the missing count to the user at step 5
and do not build a profile from a partial set without the user's approval.

### 4. Run the single-scan analysis

```bash
python3 "$SCAN_ANALYSIS" \
  --manifest BASE_scan_manifest.json \
  --plot \
  --output-prefix scan_analysis
```

CHECK: exit status 0, and stdout contains `Wrote: scan_analysis_scan_energy_table.dat`,
`Wrote: scan_analysis_scan_convergence_report.txt` and
`Wrote: scan_analysis_scan_summary.txt`.
ON FAIL (`ERROR: ...` on stderr): look the message up in Failure modes; rerun
with `--debug` only if the message is not listed.
ON FAIL (`ERROR: Refusing to overwrite existing file <path>. Use --force to
overwrite.`): ask the user verbatim: "Output files from a previous analysis
exist (<path>). Overwrite them?" Allowed answers: `yes` → rerun the same command
with `--force`; `no` → rerun with a different `--output-prefix`. Note that files
written before the error remain on disk.

### 5. Convergence gate — mandatory before any number is reported

```bash
cat scan_analysis_scan_convergence_report.txt
```

CHECK: every data row has `output_found=1`, `normal_termination=1`,
`energy_found=1`; count the rows that fail this.
ON FAIL (≥ 1 failing row): report the failing `scan_index` values and their
`warnings` text to the user, then ask verbatim: "Scan point(s) <list> failed or
are incomplete. Rerun them before I report the profile, or analyze the remaining
points as a partial profile?" Allowed answers: `rerun` → stop here and tell the
user the remedies: smaller scan step size, restart from the nearest converged
point, `SCF=XQC`, larger `MaxCycle`, better initial geometry, or rerunning only
the problematic point (input building goes back to `gaussian-scan`); `partial` →
continue, and label every downstream number as a partial profile. Never
interpolate over a missing point and never delete its row.

Also read the `warnings` column for
`Using all SCF energies as fallback; for relaxed scans this may include
intermediate optimization steps.` — if present, the rows are SCF steps, not
converged scan points; report this and do not quote a barrier from them.

### 6. Coordinate-axis gate

```bash
head -3 scan_analysis_scan_energy_table.dat
```

CHECK: the `coordinate` and/or `actual_coordinate` column holds the physical
scan values the user expects (Å for `B`, degrees for `A`/`D`).
ON FAIL (`coordinate` counts 0,1,2,… and row 0 shows `NA`): this is the
single-log path (`relaxed` / `rigid-gaussian` / `gic-relaxed` /
`auto-gic-relaxed`); the x-axis is the scan-point INDEX, point 0 carries no
coordinate and is therefore omitted from the PES plot. Tell the user this
explicitly and quote energies by `scan_index`.
ON FAIL (`actual_coordinate` is `NA` everywhere and a geometry-derived value is
required): add the coordinate explicitly and rerun step 4 with `--force`:

```bash
python3 "$SCAN_ANALYSIS" --manifest BASE_scan_manifest.json --plot \
  --output-prefix scan_analysis --force \
  --coord "D:1,2,3,4"
```

`--coord` takes `B:i,j` (distance, Å), `A:i,j,k` (angle, deg), `D:i,j,k,l`
(dihedral, deg); indices are 1-based in the order of the log's final geometry
block. For fragment scans use instead:

```bash
  --fragment-fixed "1-12" --fragment-moving "13-24" --center-mode centroid
```

`--coord` overrides the fragment flags when both are given. Never report the
requested `coordinate` and the geometry-derived `actual_coordinate` as the same
quantity; after a relaxed optimization they differ.

### 7. Read the summary and apply the frequency gate

```bash
cat scan_analysis_scan_summary.txt
```

CHECK: the `Recommendations` block names a `Best/minimum point`, a
`Highest-energy point`, and an `Approximate scan energy range/barrier`.
ON FAIL (`No usable energies were found. Check whether the Gaussian jobs
finished and output paths match the manifest.`): the logs were not found or
contain no `SCF Done` line — verify the log paths from the `output_file` column
and go back to step 3.

Then apply these rules to the numbers before reporting them:

- `n_imag > 0` at the minimum → report it as NOT a confirmed minimum; state that
  it may be a saddle point or a failed optimization, and hand off to
  `gaussian-fix-imag` if the user wants it repaired.
- `n_imag = 0` AND `lowest_freq_cm1 = NA` → no frequency data exist in that log;
  report "no frequency data", never "confirmed minimum". Frequencies are not
  required for an electronic PES profile — do not request them for that purpose.
- Warning `Frequency data could not be mapped cleanly to ...` in the convergence
  report → the frequency-to-point mapping is unreliable; quote frequencies only
  for the point that carries them.
- Note `Duplicate scan_index value(s) found: ...` → alignment is broken; stop
  and tell the user to fix the manifest/output set before any comparison or
  interaction-energy analysis.
- Local extrema: the first and last points are reported as local extrema by
  construction; say so when listing minima/maxima.

### 8. Extract geometries (only when the user asks for a structure)

```bash
python3 "$SCAN_ANALYSIS" \
  --manifest BASE_scan_manifest.json \
  --output-prefix scan_analysis \
  --extract-geometry min \
  --force
```

`--extract-geometry min` → `PREFIX_minimum.xyz`; `max` → `PREFIX_maximum.xyz`;
`all` → both min and max; `all_points` → one `PREFIX_point_NNNN.xyz` per point
that has a geometry (and it discards `--points`); `--points "3,5"` adds those
scan indices (ignored unless `--extract-geometry` is not `none`).

CHECK: the manifest has one job per scan point (`external-rigid` /
`external-relaxed`) AND stdout lists one `Wrote: ...xyz` per requested geometry.
ON FAIL (single-log manifest — `relaxed`, `rigid-gaussian`, `gic-relaxed`,
`auto-gic-relaxed`): do NOT use the written file as the minimum. Only the LAST
point of a single scan log carries a geometry, so the script writes that final
geometry under the `_minimum.xyz` name. Tell the user the per-point geometries
are not available from this log and stop.
ON FAIL (no `.xyz` line printed): no point carried a parsed geometry — report
`No final geometry found.` from the convergence report and stop.

### 9. Compare mode

```bash
python3 "$SCAN_ANALYSIS" \
  --compare gas=gas_scan_manifest.json \
  --compare methanol=methanol_scan_manifest.json \
  --plot \
  --output-prefix solvent_scan_compare
```

CHECK: stdout lists `_comparison_all_points.dat`, `_comparison_aligned_pes.dat`,
`_comparison_pairwise_delta_energy.dat`,
`_comparison_minimum_barrier_summary.dat`, `_comparison_notes.txt`.
ON FAIL (`ERROR: compare item must look like label=path. Got: <s>`): rewrite the
item as `LABEL=path`.
ON FAIL (`ERROR: Duplicate compare label: <L>`): give each dataset a unique
label.
ON FAIL (`ERROR: --compare cannot be combined with --manifest or --log.`):
remove `--manifest` / `--log`.

Then:

```bash
grep -c "NA" solvent_scan_compare_comparison_aligned_pes.dat
```

CHECK: no `NA` in the aligned table, i.e. every dataset has every `scan_index`.
ON FAIL: the grids differ; report which `scan_index` values are missing from
which label and do not claim the curves are on the same grid. Alignment is by
`scan_index` only — never by row position.

Each dataset is referenced independently (default: its own minimum), so
`delta_relE_kcalmol` is a difference of RELATIVE energies. If the user wants a
common zero, rerun the same command with `--reference first` and say which
reference was used.

### 10. Interaction-energy mode

```bash
python3 "$SCAN_ANALYSIS" \
  --manifest complex_scan_manifest.json \
  --fragment-manifest A=fragA_scan_manifest.json \
  --fragment-manifest B=fragB_scan_manifest.json \
  --interaction-energy \
  --plot \
  --output-prefix interaction_curve
```

Computes `E_int(R) = E_complex(R) − Σ_i E_fragment_i(R)` from absolute SCF
energies at matching `scan_index`. Fragment datasets are forced to
`--reference none` inside the script; never pass a fragment dataset through a
relative-energy reference.

CHECK: stdout contains `Wrote: interaction_curve_interaction_energy_curve.dat`,
and the `E_interaction_Ha` column is non-`NA` for every scan index.
ON FAIL (`ERROR: --interaction-energy requires --manifest for the complex
scan.`): add `--manifest`.
ON FAIL (`ERROR: --interaction-energy requires at least one --fragment-manifest
label=manifest.json`): add every fragment manifest — all fragments of the
complex, or the sum is wrong.
ON FAIL (`NA` rows): the complex and fragment scans do not share those
`scan_index` values, or a fragment point has no energy. Report the indices and
stop; do not interpolate and do not renumber a manifest to force a match.

### 11. Conditional tables

```bash
ls -l scan_analysis_thermochemistry_scan.dat scan_analysis_counterpoise_scan_summary.dat 2>/dev/null
```

CHECK: `scan_analysis_thermochemistry_scan.dat` exists only if the user asked
for ZPE/ΔH/ΔG; `scan_analysis_counterpoise_scan_summary.dat` exists only if the
user asked for BSSE.
ON FAIL (thermochemistry requested, file absent): the summary carries the note
`No thermochemistry table was written because no ZPE/enthalpy/Gibbs
thermochemistry data were found.` Report that the scan jobs had no frequency
calculation; thermochemistry requires `Opt Freq` scan points — go back to
`gaussian-scan`. Never present thermochemistry for `external-rigid` SP scan
points or for any point that is not a stationary structure.
ON FAIL (counterpoise requested, file absent): the logs contain no counterpoise
output; report that and stop.

### 12. Report and hand off

Report: minimum `scan_index` + coordinate + energy, maximum + barrier in
kcal/mol, the number of failed/incomplete points, the reference used, whether
the x-axis is a physical coordinate or a scan index, and every note relayed from
steps 5–7.

- User wants excited states along the scan → step 8 geometries → `gaussian-tddft`
  → `gaussian-tddft-analysis`, keeping the `scan_index` label on every job so
  results map back to scan points.
- User wants the imaginary mode removed → `gaussian-fix-imag`.
- User wants OPLS dihedral coefficients from the profile → `dihedral-fit-pipeline`.
- User wants more scan points → `gaussian-scan`.

## Defaults

| quantity | default | override |
|---|---|---|
| run mode | single (`--manifest` XOR `--log`) | `--compare` / `--interaction-energy` |
| relative-energy reference | `minimum` | `--reference {minimum,first,point,none}` |
| reference point index | none (invalid/missing → falls back to `minimum` with a note) | `--reference-point N` |
| actual coordinate | inferred from the manifest's first `B/A/D/L … S` scan line; else none | `--coord "TYPE:atoms"` |
| fragment coordinate | not computed | `--fragment-fixed "1-12" --fragment-moving "13-24"` |
| fragment center type | `centroid` | `--center-mode {centroid,com}` |
| dataset label (single) | manifest stem with `_scan_manifest` removed | `--label` |
| output prefix, single | dataset label, sanitized | `--output-prefix` |
| output prefix, compare | `scan_compare` | `--output-prefix` |
| output prefix, interaction | `interaction_scan` | `--output-prefix` |
| plots | not written | `--plot` |
| geometry extraction | `none` | `--extract-geometry {none,min,max,all,all_points}`, `--points "3,5"` |
| overwriting existing outputs | refused (exit 2) | `--force` |
| error detail | one `ERROR:` line on stderr, exit 2 | `--debug` (full traceback) |

## Limits

- **Never builds Gaussian inputs and never runs or submits Gaussian.** Missing
  or failed points are rerun via `gaussian-scan`, not here.
- **`--log` yields exactly ONE row** — the last `SCF Done` energy of that file.
  It cannot produce a multi-point profile from a relaxed-scan log. If no
  manifest exists, say so; do not present the single row as a PES.
- **`--center-mode com` silently assigns mass 12.0 to any element outside the
  script's table** (H–Ca, Br, I, Fe, Ni, Cu, Zn, Ag, Au, Hg, Pb). For any other
  element use `--center-mode centroid`.
- **`--reference none` disables relative energies**: `relE_*` columns become
  `NA` and no PES plot is produced. Use it only for absolute-energy datasets.
- **All outputs land in the current working directory.** `--output-prefix` is
  sanitized (`[^A-Za-z0-9_.-]` → `_`), so it cannot carry a directory path;
  `cd` to the target directory first.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Provide exactly one of --manifest or --log for single analysis, or use --compare.` | both or neither given | pass exactly one |
| `ERROR: --compare cannot be combined with --manifest or --log.` | mixed modes | drop `--manifest`/`--log` |
| `ERROR: compare item must look like label=path. Got: <s>` | missing `=` | rewrite as `LABEL=path` |
| `ERROR: Duplicate compare label: <L>` / `Duplicate fragment-manifest label: <L>` | repeated label | give unique labels |
| `ERROR: --interaction-energy requires --manifest for the complex scan.` | no complex manifest | add `--manifest` |
| `ERROR: --interaction-energy requires at least one --fragment-manifest label=manifest.json` | no fragments | add every fragment manifest |
| `ERROR: Refusing to overwrite existing file <path>. Use --force to overwrite.` | previous outputs present | ask the user, then `--force` or a new `--output-prefix`; earlier files of this run are already on disk |
| summary says `No usable energies were found. Check whether the Gaussian jobs finished and output paths match the manifest.` | logs missing or no `SCF Done` | verify `output_file` paths; put the logs next to the manifest |
| convergence row warning `Output file not found.` | `expected_output_file` unresolvable | run the analysis from the manifest's directory, or fix the manifest paths |
| convergence row warning `No SCF energy found.` | job crashed before the first SCF | rerun that scan point via `gaussian-scan` |
| convergence row warning `No final geometry found.` | no orientation block in the log | no geometry extraction possible for that point |
| warning `Using all SCF energies as fallback; for relaxed scans this may include intermediate optimization steps.` | no `Stationary point found` / `Optimization completed` marker | rows are SCF steps, not scan points — do not quote a barrier |
| warning `Frequency data could not be mapped cleanly to this scan point; n_imaginary is NA, not zero.` | freq blocks ≠ energies (restart/failed Opt+Freq log) | treat frequencies as unavailable for that point |
| note `Duplicate scan_index value(s) found: ...` | manifest/output set has repeated indices | fix the manifest before comparing or computing interaction energies |
| note `Reference point <N> has no valid energy; fell back to minimum.` / `Reference mode 'point' was requested but no reference point was provided; fell back to minimum.` | bad `--reference point` usage | pass a valid `--reference-point`, or accept the minimum reference and say so |
| note `No valid energies found; relative energies could not be computed.` | every point failed | go back to the convergence gate (step 5) |
| note `No thermochemistry table was written because no ZPE/enthalpy/Gibbs thermochemistry data were found.` | scan jobs had no frequency | rebuild scan points with `Opt Freq` via `gaussian-scan` |
| `--plot` given, tables written, no `.png` | `matplotlib` not importable in this interpreter | report it; the numbers in the tables are unaffected |
| `--extract-geometry` given, no `Wrote: *.xyz` | no point carried a parsed geometry | see `No final geometry found.` above |
| `NA` cells in `*_comparison_aligned_pes.dat` | datasets do not share those `scan_index` values | report the missing indices; do not force-align |
| `NA` cells in `*_interaction_energy_curve.dat` | complex/fragment index mismatch or a fragment point without energy | rerun the missing fragment points; never interpolate |
