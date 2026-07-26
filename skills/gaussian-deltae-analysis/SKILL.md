---
name: gaussian-deltae-analysis
description: Compute the final ΔE from Gaussian jobs that were prepared by the `gaussian-deltae` skill. Reads that skill's JSON manifest plus the finished Gaussian .log/.out files and writes summary, component, delta and JSON tables. Use it when the user asks for a binding energy, interaction energy, stabilization energy, complexation energy, fragmentation energy, dissociation/association ΔE, counterpoise or BSSE-corrected interaction energy, or ΔZPE / ΔH / ΔG of complex formation from already-finished Gaussian outputs. Does not build inputs and does not run or submit Gaussian.
---

# gaussian-deltae-analysis

Produces `PREFIX_deltaE_summary.txt`, `PREFIX_deltaE_components.dat`, `PREFIX_deltaE_results.dat`, `PREFIX_deltaE_analysis.json` (plus `PREFIX_deltaE_warnings.txt` and `PREFIX_counterpoise_summary.dat` when applicable) from a ΔE manifest and finished Gaussian outputs.

Sign convention, fixed: `ΔE = E(complex) − Σ_i factor_i × E(fragment_i)`. Negative means the complex is lower in energy than the separated fragments.

## When to use

- Use when a `*_deltaE_manifest.json` exists AND the Gaussian jobs it lists have finished, and the user asks any of: "binding energy", "interaction energy", "stabilization energy", "complexation energy", "fragmentation energy", "BSSE", "counterpoise", "CP-corrected", "ΔG / ΔH / ΔZPE of complexation".
- Do NOT use to build Gaussian inputs or the manifest → use skill `gaussian-deltae`.
- Do NOT use for single-output questions ("what is the final energy", "is there an imaginary frequency", "what is the thermal correction") → use skill `gaussian-parse-output`.
- Do NOT use for scan / PES point-by-point interaction curves → use skill `gaussian-scan-analysis`.
- Do NOT use to repair imaginary frequencies → use skill `gaussian-fix-imag`.

## Dependencies

None — pure local analysis; reads no config. `scripts/deltae_analysis.py` is Python-3 standard library only (argparse, json, math, re, dataclasses, pathlib), runs in seconds, launches no subprocess, and never contacts a scheduler.

## Inputs / outputs

Inputs:

| item | required | note |
|---|---|---|
| `<name>_deltaE_manifest.json` | yes | written by skill `gaussian-deltae` (`scripts/deltae_workflow.py`). Must be a JSON object containing a `jobs` list. |
| Gaussian `.log` or `.out` for every job in the manifest | yes | found automatically, or mapped with `--output KEY=PATH` |

Outputs — all written into the **current working directory**, not next to the manifest. `PREFIX` = `--output-prefix` if given, else the manifest filename stem with every character outside `[A-Za-z0-9_.-]` replaced by `_`.

| file | written when |
|---|---|
| `PREFIX_deltaE_summary.txt` | always |
| `PREFIX_deltaE_components.dat` | always (TSV) |
| `PREFIX_deltaE_results.dat` | always (TSV; header-only in counterpoise mode) |
| `PREFIX_deltaE_analysis.json` | always (or the `--json-output` path) |
| `PREFIX_deltaE_warnings.txt` | only when there is at least one note/warning |
| `PREFIX_counterpoise_summary.dat` | only in counterpoise mode when the CP output was found |

All `.dat` files are **tab-delimited** and the header line starts with `#`. Parse them by splitting on TAB, never on spaces — the `output_file` column can contain spaces.

## Procedure

### 1. Locate the manifest and read its branch fields

```bash
ANALYZE="$MOLAGENT_PKG_ROOT/skills/gaussian-deltae-analysis/scripts/deltae_analysis.py"
cd <directory that holds the manifest and the Gaussian .log/.out files>
MANIFEST=<path to the *_deltaE_manifest.json>
ls -l "$ANALYZE" "$MANIFEST"
python3 -c "import json,sys;d=json.load(open(sys.argv[1]));print('mode=',d.get('mode'),'counterpoise=',d.get('counterpoise'),'thermo=',d.get('thermo'),'njobs=',len(d.get('jobs',[])))" "$MANIFEST"
```

CHECK: `ls -l` lists both `$ANALYZE` and `$MANIFEST`, the python command prints `njobs=` with a value ≥ 1, and `mode=` is one of `same-geometry`, `optimized-fragments`, `complex-opt-fragment-sp`, `counterpoise`.
ON FAIL: if `$ANALYZE` is not listed, ask the user for the molagent skills root, set `MOLAGENT_PKG_ROOT`, and do not continue. If no manifest file exists, STOP and tell the user to run the `gaussian-deltae` skill first. Never hand-write or reconstruct a manifest, and never proceed without one.

### 2. Set the branch flag

- If `counterpoise= True` OR `mode= counterpoise` → `BRANCH=CP`.
- Otherwise → `BRANCH=NORMAL`.

CHECK: `BRANCH` is exactly `CP` or `NORMAL`.
ON FAIL: STOP and report the manifest `mode` value verbatim.

### 3. Choose the quantity set

Map the user's wording to exactly one flag setting:

| user asks for | flag to add |
|---|---|
| binding / interaction / stabilization / complexation / fragmentation energy (no temperature words) | none (electronic only) |
| "zero-point corrected", "ZPE" | `--thermo zpe` |
| "enthalpy", "ΔH" | `--thermo enthalpy` |
| "Gibbs", "free energy", "ΔG" | `--thermo gibbs` |
| "all thermochemistry", "ZPE + H + G" | `--thermo all` |
| one specific quantity only | `--quantity electronic\|zpe\|thermal\|enthalpy\|gibbs` (repeatable) |

If the user's request is ambiguous between electronic and thermochemical, ask exactly: "Do you want the electronic ΔE only, or the thermochemically corrected value? Allowed answers: electronic / zpe / enthalpy / gibbs / all."

CHECK: at most one of `--thermo` / `--quantity` is used (`--quantity` overrides `--thermo` entirely).
ON FAIL: drop `--thermo` and keep only the explicit `--quantity` flags.

### 4. Run the analysis

`BRANCH=NORMAL`:

```bash
python3 "$ANALYZE" \
  --manifest "$MANIFEST" \
  --output-prefix <PREFIX> \
  <flag from step 3>
```

`BRANCH=CP` (do not pass `--thermo` or `--quantity`; they have no effect on the CP table):

```bash
python3 "$ANALYZE" \
  --manifest "$MANIFEST" \
  --output-prefix <PREFIX>
```

CHECK: exit status 0 and stdout contains `Wrote summary: <PREFIX>_deltaE_summary.txt`.
ON FAIL, match the stderr text:
- `Refusing to overwrite existing file` → ask the user: "Output files with prefix `<PREFIX>` already exist. Overwrite them? Allowed answers: yes / choose-new-prefix." On `yes` rerun the same command with `--force`; otherwise rerun with a different `--output-prefix`.
- `Output paths collide` → rerun with a different `--output-prefix` or a different `--json-output`.
- `Manifest does not contain a jobs list` or `Manifest is not a JSON object` → wrong file; return to step 1.
- `Output override must look like key=path` / `Duplicate output override key` → fix the `--output` arguments in step 5.
- anything else → rerun the identical command with `--debug` appended, report the traceback verbatim, and STOP. Do not edit "$ANALYZE".

### 5. Verify every component was found and parsed

```bash
cat <PREFIX>_deltaE_components.dat
```

CHECK (`BRANCH=NORMAL`, every row whose `role` is `complex` or `fragment`): `status` is `ok`, `normal_termination` is `True`, and `electronic_Ha` is not `NA`.
CHECK (`BRANCH=CP`, the single row whose `role` is `counterpoise_complex`): `status` is `counterpoise` and `output_file` is not `NA`. On that row `energy_label`, `electronic_Ha`, `zpe_sum_Ha`, `enthalpy_Ha`, `gibbs_Ha`, `normal_termination`, `n_imaginary` and `lowest_freq_cm-1` are `NA` **by design** — the CP output is parsed only into `<PREFIX>_counterpoise_summary.dat` in step 6. Never treat those `NA`s as a failed job.
CHECK (only if step 4 used `--prefer-correlated`): the `energy_label` column is the identical string on the `complex` row and on every `fragment` row.
ON FAIL, match the `status` value:
- `missing_output` → locate the real `.log`/`.out`. If they all live in one directory, rerun step 4 adding `--output-dir <that directory>`. Otherwise rerun step 4 adding one `--output` per missing row, using the row's `role` and `label`:
  ```bash
  --output "complex:complex=/abs/path/complex_opt.log" \
  --output "fragment:A=/abs/path/fragA_opt.log" \
  --output "fragment:B=/abs/path/fragB_opt.log" \
  --output "counterpoise_complex:complex=/abs/path/complex_counterpoise.log" \
  ```
  Each key may be given only once.
- `parse_error` or `no_energy` → the Gaussian job produced no usable energy. STOP, name the job, and tell the user to rerun that Gaussian calculation. Do not substitute, estimate or invent any energy.
- `normal_termination` is `False` → the job crashed or is still running. STOP and report which job.
- Rows with role `fragment_duplicate` are skipped by design; their contribution is already carried by the `factor` on the corresponding representative `fragment` row. Do not add them separately and do not treat them as missing.
- `energy_label` differs between the `complex` row and a `fragment` row (e.g. `MP2` vs `SCF`) → components with no parsed correlated energy fell back to `SCF`, so the sum would mix energy types. Rerun step 4 without `--prefer-correlated`, or rerun those Gaussian jobs with the correlated method. Never report a ΔE whose `energy_label` values differ.

### 6. Read the result table

`BRANCH=NORMAL`:

```bash
cat <PREFIX>_deltaE_results.dat
cat <PREFIX>_deltaE_summary.txt
```

CHECK: the row with `quantity` = `electronic` has `delta_Ha`, `delta_eV`, `delta_kcalmol`, `delta_kJmol` all different from `NA`, and one row exists for every quantity requested in step 3.
ON FAIL: read `<PREFIX>_deltaE_warnings.txt` and act on the named missing component per step 5. Report "ΔE could not be computed" — never report a partial sum as the answer.

`BRANCH=CP`:

```bash
cat <PREFIX>_counterpoise_summary.dat
cat <PREFIX>_deltaE_summary.txt
```

CHECK: `cp_corrected_interaction_kcalmol` or `cp_corrected_total_Ha` is not `NA`.
ON FAIL: report exactly "Counterpoise output was parsed, but a CP-corrected interaction energy was not confidently identified; inspect the Gaussian output manually." Do not claim any counterpoise number.
Note for the report: in CP mode `PREFIX_deltaE_results.dat` is header-only **by design**. State "Counterpoise mode active: normal ΔE table was skipped; see CP-corrected interaction energy." Never report it as a missing or failed ΔE.

### 7. Thermochemistry gate — only if step 3 requested zpe / thermal / enthalpy / gibbs

CHECK all three, using `<PREFIX>_deltaE_components.dat`:
1. `n_imaginary` is `0` for every `complex` and `fragment` row. If `n_imaginary` is `NA` on any of those rows, that output has no frequency data — handle it as a check 2 failure, not a check 1 failure.
2. The requested column (`zpe_sum_Ha` for zpe, `enthalpy_Ha` for enthalpy, `gibbs_Ha` for gibbs) is not `NA` for the `complex` row and every `fragment` row. For `--quantity thermal` there is no components column: instead require the `thermal` row of `<PREFIX>_deltaE_results.dat` to have `delta_Ha` different from `NA`.
3. The manifest `mode` from step 1 is NOT `same-geometry` and NOT `complex-opt-fragment-sp`.

ON FAIL:
- Check 1 fails → report the offending `role:label`, its `n_imaginary` and `lowest_freq_cm-1`. State that the thermochemistry is not minimum thermochemistry. Ask exactly: "Structure <role>:<label> has <n> imaginary frequencies (lowest <f> cm^-1). Fix it and rerun, or report the thermochemistry as provisional? Allowed answers: fix / provisional." On `fix`, hand off to the `gaussian-fix-imag` skill, then rerun Gaussian and restart at step 4.
- Check 2 fails → frequency output is missing for at least one species in the cycle. STOP: ΔG / ΔH / ΔZPE require frequency output for the complex AND every fragment used in the cycle. Report which species lacks it. Electronic ΔE needs no frequency and may still be reported.
- Check 3 fails → the fragments are single points at the frozen complex geometry, i.e. not stationary points, so their thermochemistry is meaningless. Ask exactly: "The fragments in this manifest are same-geometry single points, not optimized minima, so ΔG/ΔH/ΔZPE are not physically meaningful. Report the electronic ΔE instead, or proceed anyway? Allowed answers: electronic / proceed-anyway."

### 8. Method/basis consistency check

```bash
cat <PREFIX>_deltaE_warnings.txt
```

CHECK: the file is absent, or it contains no line starting with `- Method/basis tokens differ`.
ON FAIL: report that line verbatim, including any `UNPARSED` token, and warn the user that ΔE across different methods/bases is invalid. Never silently drop an `UNPARSED` token.
Always add to the report, regardless of this check: the parser only compares route tokens; the user must confirm that all jobs used the same functional/method, basis set, solvent/SCRF model, dielectric, custom basis/ECP, and tuned-omega IOPs.

### 9. Report

Report, in this order: the branch (NORMAL or CP); the primary ΔE in kcal/mol with its sign interpretation (negative = complex lower in energy than separated fragments); the other units from the results table; any fragment `factor > 1` that was applied and to which label; every warning surfaced in steps 5–8; and the list of written files.

## Defaults

| item | default | override |
|---|---|---|
| output prefix | manifest filename stem, sanitized | `--output-prefix NAME` |
| quantity set | manifest `thermo` field; `none`/absent → `electronic` only | `--thermo none\|zpe\|enthalpy\|gibbs\|all` |
| individual quantities | derived from `--thermo` | `--quantity electronic\|zpe\|thermal\|enthalpy\|gibbs` (repeatable, overrides `--thermo`) |
| electronic energy source | last `SCF Done` value | `--prefer-correlated` (uses the parsed MP2/MP3/CCSD/CCSD(T) energy when present) |
| output-file search | `--output-dir` if set, then the manifest file's own directory branch, the manifest directory, then the current directory; extensions `.log` then `.out` | `--output-dir DIR`, `--output KEY=PATH` |
| JSON path | `PREFIX_deltaE_analysis.json` | `--json-output PATH` |
| overwrite existing outputs | refused | `--force` |
| tracebacks | off | `--debug` |

`--output` key resolution order per job: `role:label`, `role_label`, `role`, `label`. Prefer the unambiguous `role:label` form.

## Limits

- Must NOT run, submit, or restart Gaussian. This skill only reads finished outputs.
- Must NOT be used without a manifest produced by `gaussian-deltae`; do not synthesize one.
- Must NOT report ΔZPE / ΔH / ΔG unless step 7 passes all three checks.
- Must NOT add `fragment_duplicate` rows into the fragment sum; the representative fragment's `factor` already covers them.
- Must NOT report a ΔE assembled from outputs whose method/basis tokens differ (step 8).
- Must NOT report any energy that appears as `NA`, and must NOT estimate a missing component.
- Must NOT use `--prefer-correlated` for only part of the components — every component must use the same energy type.
- Must NOT be used for scan-point interaction curves → hand off to `gaussian-scan-analysis`.
- Must NOT be used to answer single-output questions → hand off to `gaussian-parse-output`.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ERROR: Manifest does not contain a jobs list.` | wrong JSON file passed to `--manifest` | pass the `*_deltaE_manifest.json` from `gaussian-deltae`; step 1 |
| `ERROR: Refusing to overwrite existing file ... Use --force` | outputs with this prefix exist | ask the user, then `--force` or a new `--output-prefix` |
| `ERROR: Output paths collide.` | `--json-output` equals one of the generated names | change `--output-prefix` or `--json-output` |
| `ERROR: Output override must look like key=path.` | `--output` given without `=` | use `--output "fragment:A=/abs/path/fragA.log"` |
| `ERROR: Duplicate output override key: X` | same key passed twice | pass each `role:label` key once |
| component row `status=missing_output` | `.log`/`.out` not in any searched directory | add `--output-dir` or per-job `--output KEY=PATH`; step 5 |
| component row `status=no_energy` | no `SCF Done` in that output | rerun that Gaussian job; do not invent a value |
| component row `status=parse_error` | unreadable/truncated output file | report the file; rerun that Gaussian job |
| `normal_termination=False` | job crashed or still running | STOP; report which job |
| results table shows `NA` for `delta_Ha` | a complex or fragment value is missing | read `PREFIX_deltaE_warnings.txt`; fix per step 5 |
| results table has header only | counterpoise mode | expected; report the CP table instead (step 6, CP branch) |
| `No recognizable counterpoise/BSSE summary lines were found.` | the output is not a `Counterpoise=N` job, or it failed | verify the CP job ran; do not report a CP number |
| `No CP-corrected interaction energy was directly parsed` | non-standard CP output formatting | tell the user to inspect the Gaussian output manually |
| warning `Method/basis tokens differ` | jobs used different route settings | do not report ΔE; report the mismatch (step 8) |
| warning `Imaginary frequencies found: N` | structure is not a minimum | step 7, check 1 |
| `.dat` columns look shifted when re-parsed | split on spaces instead of TAB | re-parse as TSV; `output_file` may contain spaces |
| unhandled traceback | script bug or unexpected output format | rerun with `--debug`, report the traceback, STOP; do not modify the script |
| `counterpoise_complex` row shows `electronic_Ha=NA`, `normal_termination=NA` | by design: the CP output is parsed only into the CP table | not a failure; read `PREFIX_counterpoise_summary.dat` (step 6, CP branch) |
| `energy_label` differs between rows (e.g. `MP2` vs `SCF`) | `--prefer-correlated` used, but some outputs contain no correlated energy | rerun without `--prefer-correlated`; do not report the mixed ΔE (step 5) |
