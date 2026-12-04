# gaussian-scan-analysis — what it reads, defaults, notes

Source: `scripts/scan_analysis.py`; every case ran in `test_folder/gaussian-scan-analysis` (the user's 22
relaxed-scan logs and 6 other logs, an external scan whose points are 5 of the user's logs, gaussian-scan's relaxed
manifest, an external-rigid DME-dimer scan with made-up single-point logs carrying counterpoise, frequency and
thermochemistry lines, fragment manifests, made-up logs for each termination and optimization case; counterpoise
logs: Gaussian's own counterpoise test logs and made-up scans in their layout, in `test_folder/gaussian-scan`). The SCF
energies, termination, optimization flags, frequencies, thermochemistry and the counterpoise corrected energy and BSSE
are read by gaussian-parse-output, the geometries by molio.

## What a point is

| source | points |
|---|---|
| one log (`--log`, or a manifest of `relaxed`, `rigid-gaussian`, `gic-relaxed`, `auto-gic-relaxed`) | the last SCF energy (a counterpoise job: the full system's, below) before each `Optimization completed` / `Stationary point found` (else every such SCF energy, with a warning); the geometry is the last orientation block before that marker, as molio reads it: Input orientation, else Z-Matrix, else Standard |
| a manifest of `external-rigid`, `external-relaxed` | one log per job (`expected_output_file`, found next to the manifest, then in the working directory, then as `input_file` with `.log` / `.out`): its last SCF energy (a counterpoise job: the full system's), its last geometry |

The `coordinate` column of a one-log ModRedundant scan is the start value Gaussian prints for the first scanned
coordinate (Initial Parameters, `Scan`) plus `i` times the step of its `S` line (DME `D 2 5 6 9 S 36 10.0`:
-0.0001, 9.9999, …); a log without an `S` line keeps the point index. External modes: the manifest's
displacement. The `actual_coordinate` column is measured on each geometry: `--coord`, else the first `B/A/D/L … S`
line of the manifest, else the fragment centre distance of `--fragment-fixed` and `--fragment-moving`.

Energy-table columns: `scan_index coordinate actual_coordinate E_Ha relE_eV relE_kcalmol relE_kJmol output_found
normal_termination opt_converged n_imag lowest_freq_cm1 output_file`; missing values are `NA`; a failed point keeps
its row; a counterpoise scan has a second comment line naming the energy of the relative energies. `normal_termination` is 1 when the log's last job step ended normally (an Opt step that ended normally and a
Freq step that failed: 0); `opt_converged` is 1 when an optimization completed, 0 when it stopped, the job ended in
error or the SCF failed, `NA` when the log holds no optimization.

Frequencies of a one-log scan go to each point when the log has one frequency block per point, else only the last
point carries them. Thermochemistry needs `Opt Freq` points; counterpoise needs `Counterpoise=` jobs.

A counterpoise job prints, per geometry, the full system's SCF energy (after `Counterpoise: doing full-system
calculation.`), one per fragment calculation (each fragment in the full system's basis, `..., NewBq=T`, then in its
own, `... using the basis set of the fragment.`), then `Counterpoise corrected energy` and `BSSE energy`. A point's
`E_Ha` is the full system's SCF energy (the uncorrected energy); the counterpoise table holds the values printed after
it, per point of a one-log scan too: `cp_corrected_Ha`, `bsse_Ha`, and `raw_interaction_Ha`, the full system's SCF
energy minus the fragments' SCF energies in their own basis. `raw_interaction_Ha` is `NA` when the corrected energy
is not built from these SCF energies (a post-SCF job: MP2 prints its counterpoise energies at the MP2 level, from its
`EUMP2` energies) or a fragment calculation is missing.

A counterpoise scan (a point's log prints `Counterpoise: doing`) has its profile on each point's counterpoise-corrected
energy, the surface Gaussian optimizes a counterpoise job on: `relE_*`, the minimum, maximum and barrier of the
summary, the `--reference` point, `energy_found` of the convergence report, the `--extract-geometry` minimum and
maximum, and in compare mode the comparison tables (a comment line names the counterpoise scans). `E_Ha` stays the
full system's SCF energy. A point without a corrected energy has no relative energy, `energy_found` 0 and a warning.
The interaction curve (`--interaction-energy`) uses `E_Ha`.

## Defaults

| option | default |
|---|---|
| mode | single (`--manifest` or `--log`); `--compare`; `--interaction-energy` (checked first, before `--compare`) |
| `--reference`, `--reference-point` | `minimum`; an invalid or missing point falls back to `minimum` with a note |
| `--center-mode` | `centroid`; `com` uses molio's standard atomic weights, 12.0 for a dummy atom |
| `--label` | the manifest stem without `_scan_manifest` |
| `--output-prefix` | the label (single), `scan_compare`, `interaction_scan`; sanitized (`[^A-Za-z0-9_.-]` → `_`), so no path |
| `--extract-geometry`, `--points "3,5"` | `none`; `all` is min and max; `all_points` is every point with a geometry and ignores `--points` |
| `--plot` | off; needs matplotlib, without it the tables are written and no `.png` |
| overwriting | refused; `--force` |
| errors | one `ERROR:` line, exit 2; `--debug` prints the traceback |

Compare mode aligns datasets by `scan_index` only; each dataset has its own reference (default its minimum), so
`delta_relE_kcalmol` is a difference of relative energies; `--reference first` gives each the first point as zero.
Interaction mode: `E_int(R) = E_complex(R) - sum_i E_fragment_i(R)` from absolute SCF energies at the same
`scan_index`; the fragment datasets are read with `--reference none`.

## Notes and warnings

| text | meaning |
|---|---|
| `No usable energies were found. Check whether the Gaussian jobs finished and output paths match the manifest.` | no log found, or no `SCF Done` in it (a counterpoise scan: no corrected energy) |
| `Energy    : the counterpoise-corrected energy (relative energies, minimum, maximum, barrier); E_Ha is the full system's SCF energy (uncorrected)` | a counterpoise scan (the summary's header) |
| `No counterpoise corrected energy found; this point has no relative energy (a counterpoise scan's profile uses the corrected energy).` | a point of a counterpoise scan whose log has no corrected energy after its energy (stopped, or no counterpoise job) |
| `Output file not found.`, `No SCF energy found.`, `No final geometry found.` | a point's log is missing, stopped before the first SCF, has no orientation block |
| `Using all SCF energies as fallback; for relaxed scans this may include intermediate optimization steps.` | no optimization marker: the rows are SCF steps, not scan points |
| `Frequency data could not be mapped cleanly to this scan point; n_imaginary is NA, not zero.` | frequency blocks and points differ in number |
| `Duplicate scan_index value(s) found: ...` | the manifest repeats an index; alignment breaks |
| `Reference point <N> has no valid energy; fell back to minimum.`, `Reference mode 'point' was requested but no reference point was provided; fell back to minimum.` | the reference used is the minimum |
| `No valid energies found; relative energies could not be computed.` | every point failed |
| `No thermochemistry table was written because no ZPE/enthalpy/Gibbs thermochemistry data were found.` | the points had no frequency job |
| `Endpoint scan points may be reported as local extrema; …` | the first and last points count as extrema |
| `ERROR: compare item must look like label=path. Got: <s>`, `ERROR: Duplicate compare label: <L>`, `Duplicate fragment-manifest label: <L>` | the `LABEL=path` items |
