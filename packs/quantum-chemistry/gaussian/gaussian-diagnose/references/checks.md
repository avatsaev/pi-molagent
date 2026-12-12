# gaussian-diagnose: the checks, the causes and their next steps

Source of every rule: `scripts/diagnose.py`; checks in `test/skills/gaussian-diagnose/check.mjs`.

## What the job was for (`EXPECT`, from the routes of all jobs)

| route | expect | judged |
|---|---|---|
| `Opt=TS`, `Opt=QST2`, `Opt=QST3` | `saddle` | ending, optimization, exactly 1 imaginary frequency |
| `Opt Freq`, `Freq` | `minimum` | ending, optimization, 0 imaginary, the frequency step, spin, bonds |
| `Opt` | `opt` | ending, optimization, spin, bonds |
| `IRC`, `Scan`, a ModRedundant scan | `other` | the ending only |
| anything else | `sp` | ending, spin |

A log of several jobs (Link1) is judged on the routes of all its jobs together; the frequency step Gaussian adds to
an `Opt Freq` route is part of that job. `ROUTE` prints the last job's route. A normal ending alone is never a pass
(coragent `validation`, Apache-2.0); a log without a route card gives `DOUBT`, `CAUSE=no_route`.

## Failed jobs (`VERDICT=FAIL`)

The first cause whose words stand in the last 200 lines before `Error termination` wins; the step limit is
searched in the whole last job, after the curvature test.

| `CAUSE=` | the log's words | next |
|---|---|---|
| `wrong_curvature` | `Wrong number of Negative eigenvalues` (the curvature test of a TS optimization) | a new transition-state guess from the user, or their yes to `Opt=(TS,CalcAll)` |
| `step_limit` | `Number of steps exceeded` | gaussian-restart: the geometry of lowest RMS force |
| `route` | `QPErr`, `syntax error was detected` | gaussian-input-builder: the route word named |
| `charge_multiplicity` | `The combination of multiplicity … electrons is impossible` | ask the user, then gaussian-input-builder |
| `charge_multiplicity_fragment` | the same, after `Counterpoise: doing calculation for fragment` | each fragment's pair from the user, then gaussian-deltae |
| `basis` | `Atomic number out of range for … basis`, `No basis functions`, `basis set data`, `ECP … not found` | gaussian-input-builder, its basis step |
| `molecule` | `End of file in ZSymb`, `End of file reading`, `Error in Z-matrix`, `Small interatomic distances`, `Problem with the distance matrix` | gaussian-structure-check, then gaussian-input-builder |
| `scf` | `SCF has not converged`, `Convergence failure -- run terminated` | gaussian-restart: SCF=XQC, then QC |
| `coordinates` | `FormBX had a problem`, `Tors failed for dihedral`, `Bend failed for angle`, `Linear angle in Tors`/`Bend`, `Error in internal coordinate system` | gaussian-restart: Opt=Cartesian from the last geometry |
| `memory` | `could not allocate memory`, `Out-of-memory error`, `galloc:` | gaussian-restart with `--mem-gb` |
| `disk` | `Erroneous write`, `FileIO operation`, `No space left on device`, `Disk quota exceeded`, `write error` | free the scratch folder or the quota, then gaussian-restart |
| `missing_file` | `No such file or directory`, `Unable to open` | the file named must exist where Gaussian runs |
| `cut_off_freq` | no ending; the optimization completed, the frequency step did not end | gaussian-freq |
| `cut_off` | no ending: killed, out of time, or still running | gaussian-restart |
| `unknown_error` | none of the above; the `DETAIL` lines are the last before `Error termination` | the user |

The words and their fixes: ChemGraph `skills/gaussian/references/troubleshooting.md` (Apache-2.0), AQME
`qcorr.py` (MIT), the Gaussian manual (gaussian.com/opt, gaussian.com/scf); the checks of `check.mjs`.

## Doubtful results (`VERDICT=DOUBT`) and failed checks of a normal ending

| `CAUSE=` | the check | next |
|---|---|---|
| `opt_not_converged` (FAIL) | no `Optimization completed` or `Stationary point found` | gaussian-restart |
| `extra_imaginary` (FAIL) | a minimum with a mode at or below −20 cm⁻¹ | gaussian-fix-imag |
| `small_imaginary` | a minimum whose imaginary modes all lie above −20 cm⁻¹ (gaussian-fix-imag's threshold) | gaussian-fix-imag, which asks |
| `ts_no_imaginary` (FAIL), `ts_extra_imaginary` (FAIL) | a transition state with 0, or more than 1, imaginary frequency | a new guess from the user |
| `no_route` | no route card in the log: only the ending was read | the log with its route, or `--expect` |
| `no_frequencies` | a minimum or a transition state without a frequency table | gaussian-freq |
| `freq_not_stationary` | the frequency step's convergence table: a force `NO` | gaussian-restart: Opt=CalcFC |
| `spin_contaminated` | `<S**2>` after annihilation more than 10 % from s(s+1); a singlet: after above 10 % of before (AQME `qcorr.py`, `s2_threshold` 10) | gaussian-sp with `--extra-keyword Stable=Opt` |
| `connectivity_changed` | the bonds (gaussian-structure-check's distance rule, H–H left out) of the first and the last geometry differ, each distance past its cutoff by 10 % | show the user the bonds formed and broken with their two distances; a start geometry with atoms too close shows as bonds broken |

A frequency step whose forces are converged and only a displacement says `NO` passes: the forces are zero within
Gaussian's thresholds and the displacement is a prediction along a flat mode.
