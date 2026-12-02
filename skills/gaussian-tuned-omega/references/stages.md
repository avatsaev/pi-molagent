# gaussian-tuned-omega — stages, routes, files and messages

Source: `scripts/tuned_omega.py`; every row ran in `test_folder/gaussian-tuned-omega` (251 cases: the user's tuned-omega
workflow of DTDO_8_3d, DTDO_9_3d and DTDO_10_3d — the normal Opt logs, xtune's `*-tuned.gjf`, the tuned Opt and Freq
jobs, the TDDFT jobs —, 3 of the user's logs with imaginary modes, and made-up water inputs).

## Stages

| stage | starting files | writes | route |
|---|---|---|---|
| prepare-tuning-input | `--source`: the untuned Opt log, or a `.com` | `<source stem>_wt.com` | the source route without its SP, OptFreq, Opt, Freq, TD, TDA, IRC, NMR words, then `SP`; `--method` with `--basis` replace its first method/basis word (an SCRF word stays) |
| prepare-tuned-opt | `--tuned-gjf`; `--source` gives other coordinates | `<tuned stem>_tuned_opt.com` | the xtune route without job and Geom words, then `Opt`; IOPs, method/basis, SCRF and Gen kept; `Guess=Read` (also `Guess=(Read,…)`) kept only with `--oldchk` or `<tuned stem>.chk` beside the `*-tuned.gjf` or in the folder, else removed with a warning |
| prepare-tuned-freq | `--tuned-opt-output`: the tuned Opt log; `--template-input`: the tuned Opt `.com` | `<log stem>_tuned_freq.com` | the template route without job, Geom and Guess words, then `Freq`; with a checkpoint `Geom=Check Guess=Read` and no coordinates |
| fix-imag | `--tuned-freq-output`: the tuned Freq log; `--template-input` | `<prefix>_imag<f>_<plus or minus>_tuned_opt.com` | as prepare-tuned-opt, then without Geom and Guess words: an explicit geometry, no `%OldChk` |
| tddft-command | `--template-input`; the geometry log: `--tuned-freq-output`, else `--tuned-opt-output`, else `--source` | the summary only (with `--write`) | the printed `python3 $MOLAGENT_PKG_ROOT/skills/gaussian-tddft/scripts/excited_state.py --optimized-output <log> --template-input <com> --request <request> --tuned-omega --write`, the paths as given; run it from the same folder |

Every route then passes `--symmetry-keyword <word>` (the NoSymm and Symmetry words replaced by it), else `--symmetry`:
`none` removes NoSymm and Symmetry words, `preserve` keeps them, `nosymm`, `follow`, `loose` put `NoSymm`,
`Symmetry=Follow`, `Symmetry=Loose` in their place. Every route is written `#P …`; a method that starts with P, N or T
(`# PBE0/…`) keeps its letter. The IOP words are taken from the route only when both 3/107 and 3/108 are set
(`IOP(3/107=a) IOP(3/108=b)` or `IOP(3/107=a,3/108=b)`).

`--stage auto`, the first that fits: `--tuned-freq-output` with `--fix-imag` → fix-imag; `--tuned-freq-output`, or
`--template-input` with `--tuned-opt-output` or `--source` and `--tddft-request` → tddft-command (`--tuned-opt-output`
with `--tddft-request` skips the Freq stage); `--tuned-opt-output` → prepare-tuned-freq; `--tuned-gjf` →
prepare-tuned-opt; else prepare-tuning-input.

## Geometry, state and Link 0

- A log (every name but `.com`, `.gjf`, `.gau`, `.inp`) is read by gaussian-parse-output: its last geometry as given
  (Input orientation, else Z-Matrix, else Standard), its last `Charge = … Multiplicity = …` line, its first route as
  printed, `%chk`, `%mem`, `%nprocshared` (`%nproc`, else `Will use up to N processors`). On the 39 cases that read a
  log with both orientations the input holds the log's last Input orientation; every distance equals the Standard
  one within 2.1e-6 Å (`test_folder/gaussian-tuned-omega/harness/frames.py`).
- fix-imag takes the last Standard orientation (else Input), the frame Gaussian prints the normal modes in.
  `--tuned-opt-output` and `--tuned-freq-output` are read as logs, whatever their suffix.
- A `.com` or `.gjf` is read by gaussian-input-builder's `read_gaussian_input`, its atoms by molio (labels as written,
  freeze flags understood, a Z-matrix stops); a template gives its Link 0, route, charge, multiplicity and blocks.
- Charge and multiplicity: `--charge`, `--multiplicity`; else the starting file's; prepare-tuned-freq and fix-imag:
  the log's, then the template's.
- Link 0: `%OldChk` (a checkpoint input), `%chk=<output stem>.chk`, `%mem` and `%nprocshared` from `--mem`,
  `--nprocshared`, else the first starting file that has them — prepare-tuning-input: the source; prepare-tuned-opt:
  the `*-tuned.gjf`, then `--source`; prepare-tuned-freq and fix-imag: the template, then the log — none: `--write`
  stops; then the other Link 0 lines of the source, the `*-tuned.gjf` or the template (`%rwf`, …; prepare-tuning-input
  also keeps a `.com` source's `%OldChk`).
- The checkpoint of prepare-tuned-freq: `--oldchk`; else the log's `%chk` (else `%OldChk`) in the folder or beside
  the log, else `<log stem>.chk` beside it; else the same for the template; written by its file name. None: the log's
  last geometry.
- Title: `--title`, else `Omega tuning input from <file>`, `Tuned-omega GS optimization from <file>`, `Tuned-omega GS
  frequency from <file>`, `Tuned omega imag-mode fix from <file>; mode M, F cm-1, direction <plus or minus>`.
- A log route of more than 70 characters is wrapped by Gaussian inside a word and read back with a space there
  (`NoSym m`, gaussian-parse-output 20261202-ssaiev-7be8): check the route of `<source stem>_wt.com` word by word.

## The imaginary mode (fix-imag)

| item | rule |
|---|---|
| modes | gaussian-fix-imag's reader: every `Frequencies --` group with its `Atom AN` table; a log without one stops |
| imaginary, significant | below 0 cm⁻¹; and below `--imag-threshold` (−20 cm⁻¹; a mode at exactly −20.0 is not significant) |
| chosen | the `--imag-index`-th significant mode, the most negative first, also across two frequency jobs of one log |
| displacement | new = old ± `--scale` × the printed vector, in the Standard frame (gaussian-fix-imag's displace_atoms) |
| name | `<--output-prefix, else the log stem>_imag<f without its sign, 1 decimal>_<plus or minus>_tuned_opt.com`; `--output` has no effect |

## Names and manifest

`--output <file>`: the one input of prepare-tuning-input, prepare-tuned-opt, prepare-tuned-freq; `--output-prefix
<p>`: `<p>.com` there, the start of the fix-imag names, and passed on in the TDDFT command; `--summary <file>`
(default `<stage>_tuned_omega_summary.txt`); `--manifest-json <file>`: the manifest, only with `--write` (a dry run
warns `--manifest-json was not written because this is a dry run. Add --write to write files.`). Files of the same
name are replaced.

| stage | manifest keys |
|---|---|
| prepare-tuning-input | `tuning_input`, `xtune_command`, `expected_tuned_gjf` (`<input stem>-tuned.gjf`), `criterion`, `omega_bound` |
| prepare-tuned-opt | `tuned_gjf`, `tuned_iops`, `tuned_opt_input`, `expected_tuned_opt_output`, `ready_for_tuned_freq_after_opt_finishes` |
| prepare-tuned-freq | `tuned_template_input`, `tuned_opt_output`, `tuned_iops`, `tuned_freq_input`, `expected_tuned_freq_output`, `checkpoint_mode` |
| fix-imag | `tuned_freq_output`, `tuned_template_input`, `tuned_iops`, `imaginary_frequencies`, `significant_imaginary_threshold`, `selected_mode_index`, `selected_frequency_cm-1`, `generated_tuned_opt_inputs` |
| tddft-command | `tuned_template_input`, `tuned_geometry_source`, `tuned_iops`, `tddft_request`, `command` |

## Between the stages

The jobs are the user's batch jobs, built from `molagent.json`: Gaussian from `binaries.gaussian` and
`binaries.gaussian_module`, the scheduler from `runner.mode` and `runner.slurm.*`, `GAUSS_SCRDIR` from
`cluster.scratch_dir` (`$MOLAGENT_PKG_ROOT/lib/molagent_runner.py` submits them); xtune from `binaries.xtune`, started with `python` as printed. xtune makes and runs the
N, N+1 and N-1 inputs of every omega from the tuning input (the user's `DTDO_8_3d_omega_xtune2.log`).

## Errors (exit 2, `ERROR: <text>`)

| text | fix |
|---|---|
| `--source is required for stage prepare-tuning-input.` | `--source <opt_log>` |
| `Could not read coordinates from source. Provide an optimized Gaussian output or input with coordinates.` | a source with a geometry |
| `Could not find a route in the source. Provide --method and --basis.` | `--method` and `--basis` |
| `Charge/multiplicity could not be read. Provide --charge and --multiplicity.` | `--charge`, `--multiplicity` |
| `--tuned-gjf is required for stage prepare-tuned-opt.` | the xtune result |
| `No complete tuned-omega IOP pair found. Need both IOP(3/107=...) and IOP(3/108=...).` | the real `*-tuned.gjf` or the tuned `.com` |
| `No coordinates available for tuned GS Opt input.` | `--source <opt_log>` |
| `--tuned-opt-output is required for stage prepare-tuned-freq.` | the tuned Opt log |
| `--template-input is required so tuned IOPs/solvent/basis are preserved.` | `--template-input <tuned_opt_com>` |
| `No tuned optimization checkpoint and no final geometry found; cannot prepare tuned freq input.` | `--oldchk <chk>`, or rerun the tuned Opt |
| `--tuned-freq-output is required for stage fix-imag.` | the tuned Freq log |
| `Could not read final geometry from tuned frequency output.` | rerun the tuned Freq job |
| `Could not parse any Gaussian frequency normal modes from the output.` | a frequency log |
| `--imag-index K is out of range; found N significant imaginary mode(s).` | an index up to N |
| `--template-input is required so gaussian-tddft can preserve tuned IOPs.` | `--template-input <tuned_opt_com>` |
| `Provide --tuned-freq-output, --tuned-opt-output, or --source for the optimized/frequency-checked tuned geometry.` | one of them |
| `Could not find Gaussian route section in <file>` | a `.com` with a `#` route line |
| `a Z-matrix or a line that is no Cartesian atom: …` | structure-convert to Cartesian coordinates |
| `%mem/%nprocshared: give --mem and --nprocshared (not given, and the starting file has none).` | `--mem <gb>GB --nprocshared <cores>` |
| `[Errno 2] No such file or directory: '<file>'` | the path |
