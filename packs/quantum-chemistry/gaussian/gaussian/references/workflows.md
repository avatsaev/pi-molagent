# gaussian: workflows of several jobs

Each step is one skill; read its SKILL.md at `$MOLAGENT_SKILLS/<name>/SKILL.md` and follow it. "job" is a Gaussian batch job of the input the step before wrote (the SKILL.md, step 3); its log is the input of the next step. Each skill asks for the cores and memory of its jobs, and for the method and basis.

## Single point at an optimized geometry

| step | skill | gives |
|---|---|---|
| 1 | gaussian-structure-check | PASS, WARNING or REVIEW_REQUIRED for the structure or SMILES |
| 2 | gaussian-input-builder, job opt | the optimization input; job |
| 3 | gaussian-parse-output on the log | termination and convergence |
| 4 | gaussian-sp from the optimization log (a new level, a solvent, CM5 charges) | the single-point input; job |
| 5 | gaussian-parse-output on its log | the energy and the charges |

## Frequencies and the IR spectrum

| step | skill | gives |
|---|---|---|
| 1 | gaussian-freq from the optimization log | the Freq input; job |
| 2 | gaussian-fix-imag on the Freq log | the imaginary modes; one below −20 cm⁻¹ gives a displaced Opt Freq input; job; again until every frequency is real |
| 3 | gaussian-ir-raman on the last Freq log | IR sticks, the broadened spectrum, Raman activities |

## UV-Vis spectrum with a tuned range-separated functional

| step | skill | gives |
|---|---|---|
| 1 | gaussian-tuned-omega, stage prepare-tuning-input, from the untuned optimization log | the single point xtune tunes and the xtune command; the user runs xtune, which runs Gaussian |
| 2 | gaussian-tuned-omega, stage prepare-tuned-opt, from xtune's `*-tuned.gjf` | the tuned optimization; job |
| 3 | gaussian-tuned-omega, stage prepare-tuned-freq | the tuned Freq; job; an imaginary mode below −20 cm⁻¹ gives a displaced tuned Opt first |
| 4 | gaussian-tuned-omega, stage tddft-command | the gaussian-tddft command that keeps the tuned IOPs |
| 5 | gaussian-tddft with that command | the TDDFT input; job |
| 6 | gaussian-tddft-analysis on its log | the excited states and the UV-Vis spectrum |

Without tuning: gaussian-tddft from the optimization log, then gaussian-tddft-analysis.

## Binding energy with counterpoise

| step | skill | gives |
|---|---|---|
| 1 | gaussian-deltae, dry run, with the complex and its fragments | the fragments and the planned jobs; the user confirms them |
| 2 | gaussian-deltae, written | one `Counterpoise=N` input (or the complex and one input per fragment) and a manifest; jobs |
| 3 | gaussian-deltae-analysis with the manifest | ΔE, counterpoise corrected |

## Energy profile of a scan

| step | skill | gives |
|---|---|---|
| 1 | gaussian-scan, dry run, then written | the scan inputs and a manifest; jobs |
| 2 | gaussian-parse-output on each log | termination and convergence |
| 3 | gaussian-scan-analysis with the manifest | the energy table, minimum, maximum and barrier, plots |

## Adiabatic IP and EA

| step | skill | gives |
|---|---|---|
| 1 | gaussian-adiabatic-ip-ea, prepare, from the optimized neutral log | the cation and anion optimizations; jobs |
| 2 | gaussian-adiabatic-ip-ea, analyze, with the three logs | IP_ad and EA_ad in eV |

## For a force field

| task | skill |
|---|---|
| CM5 charges in an OPLS-AA force field | dft-charges-v2, which writes and submits its own Gaussian job |
| torsion scans for fitted dihedral coefficients | dihedral-fit-pipeline, which writes its scans with gaussian-scan |
