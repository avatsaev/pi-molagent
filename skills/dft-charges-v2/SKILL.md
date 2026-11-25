---
name: dft-charges-v2
description: THE single entry point for DFT atomic charges. Computes Hirshfeld-CM5 charges with Gaussian (default M06-2X/6-31G(d), Opt, gas phase) and hands back a mol2 whose charge column is filled. Two modes. MOLECULE mode takes one finite molecule and returns `<name>.mol2` with CM5 charges. POLYMER mode takes ONE monomer mol2 plus user-supplied HEAD/TAIL, picks an odd oligomer length that fits a Gaussian budget, runs the oligomer, and returns the monomer mol2 plus a `<monomer>.charges.json` sidecar holding three charge sets — interior, head-terminal, tail-terminal — so a chain of ANY length can later be built with correct charges and exact neutrality. Use when the user says DFT charges, CM5 charges, Hirshfeld charges, M06-2X charges, partial charges, atomic charges, "charges for my monomer", "charges for a polymer", "charges before the force field", "replace the LigParGen charges", or "mol2 with charges". Supersedes `dft-charges` and `opls-pipeline` step 11.
---

# dft-charges-v2

Produces DFT charges and nothing else: no bonded terms, no LJ parameters, no
atom types, no force field. The deliverable is always a mol2 with column 9
filled, plus — in polymer mode — one JSON sidecar.

Charges are **always computed before** the force field. `forcefield-opls`
overwrites the mol2 charge column with CM1A-LBCC, so the sidecar/mol2 produced
here is the reference that gets copied back **after** the force field is built.

## When to use

- The user wants DFT / CM5 / Hirshfeld / M06-2X charges for any molecule.
- The user wants a mol2 with a filled charge column, to hand to `forcefield-opls`.
- The user wants charges for a polymer repeat unit that will be used at several
  chain lengths.
- The user hands over a finished Gaussian log and wants its CM5 charges put on a
  structure (skip to step 8, extraction-only path).

Do NOT use when:
- The user wants the force field itself → `forcefield-opls`.
- The user wants CM1A-LBCC charges only → they come free with `forcefield-opls`.
- The user wants a generic Gaussian input with no charge purpose →
  `gaussian-input-builder`; a single point → `gaussian-sp`; frequencies →
  `gaussian-freq`.
- The user wants to read some other quantity out of a log →
  `gaussian-parse-output`.
- The user wants ESP / Merz-Kollman / CHELPG charges → not supported here; this
  skill produces Hirshfeld-CM5 only (see Limits).
- The molecule is an ion → see Limits, this skill is neutral-only.

Superseded skills — do not invoke them for charges:
- `dft-charges` (single molecule, SP only, required an existing `final.lmp`).
- `opls-pipeline` step 11 (`07_charges_from_log.py`, N-mer → one repeat unit).

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| Gaussian binary | `binaries.gaussian` | written into the job script |
| Gaussian module | `binaries.gaussian_module` | `module load` line in `scripts/run_g16.slurm`; STOP and ask if unset |
| scheduler account / partition / qos / submitter | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter` | read in step 6 |
| Gaussian scratch | `cluster.scratch_dir` | `GAUSS_SCRDIR` in the job script |
| python | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| CM5 extraction | — | `$MOLAGENT_PKG_ROOT/skills/dft-charges/scripts/02_extract_cm5.py` (reused unchanged) |
| connectivity reference `.com` | — | `$MOLAGENT_PKG_ROOT/skills/dft-charges/scripts/00_make_gaussian_com.py` |
| atom-graph mapping | — | `$MOLAGENT_PKG_ROOT/skills/dft-charges/scripts/03_map_atoms.py` |
| mol2 charge writer | — | `$MOLAGENT_PKG_ROOT/skills/dft-charges/scripts/04_apply_to_mol2.py` |
| oligomer construction | — | `$MOLAGENT_PKG_ROOT/skills/polymer-builder/scripts/build_polymer.py` |
| MM relax of the built oligomer (mandatory, step 3b) | `binaries.lammps`, `binaries.lammps_module` | sibling skill `lammps-run` (`scripts/lammps.sh --mode relax`) |
| Gaussian input writer | — | `$MOLAGENT_PKG_ROOT/skills/gaussian-input-builder/scripts/prepare_input.py` |

`prepare_input.py` imports `numpy` and `networkx` through
`gaussian-structure-check`. Those must NOT be imported on a login node
(RULE #0), so step 4 runs it inside a one-core job.

## Inputs / outputs

Inputs:
- MOLECULE mode: one structure file. `.mol2` is used directly; `.mol/.sdf/.pdb/.xyz`
  must be converted first with `bash "$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh" prep <input> <tmpdir>`.
- POLYMER mode: one monomer `.mol2`, plus **HEAD and TAIL atom IDs from the user**
  (RULE #3 — never derived, never guessed).
- Extraction-only path: a finished Gaussian `.log` containing a CM5 block, plus
  the structure its charges belong on.

Outputs, all in `$WORKDIR`, nothing else written there:

| mode | file | content |
|---|---|---|
| molecule | `<name>.mol2` | input geometry + connectivity, column 9 = CM5, Σq = 0 |
| polymer | `<monomer>.mol2` | the monomer, column 9 = interior charges |
| polymer | `<monomer>.charges.json` | three charge sets + full provenance |
| both | `<stem>.com`, `run_g16.slurm`, `<stem>.log`, `<stem>.chk` | inside `$WORKDIR/gaussian/` only |

Sidecar schema (`<monomer>.charges.json`):

```json
{
  "monomer_mol2": "ptb7th.mol2",
  "monomer_atoms": 123,
  "head": 7, "tail": 45,
  "regio": "ht", "tacticity": "iso",
  "oligomer_n": 5, "oligomer_atoms": 605,
  "level": "M062X/6-31G(d) Opt pop=Hirshfeld gas",
  "source_log": "gaussian/ptb7th_5mer_opt.log",
  "charge_model": "Hirshfeld-CM5",
  "normalization": "interior sum 0; head+tail sum 0 jointly",
  "interior":      {"1": -0.0712, "2": 0.1033, "...": 0.0},
  "head_terminal": {"1": -0.0688, "...": 0.0},
  "tail_terminal": {"1": -0.0701, "...": 0.0}
}
```

Keys of the three maps are **monomer** atom IDs (1-based, as in
`monomer_mol2`). `interior` omits both HEAD-H and TAIL-H. `head_terminal` omits
TAIL-H only. `tail_terminal` omits HEAD-H only.

## Procedure

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/dft-charges-v2"
DFTC="$MOLAGENT_PKG_ROOT/skills/dft-charges/scripts"
WORKDIR=<absolute output directory>
mkdir -p "$WORKDIR/gaussian"
cd "$WORKDIR"
```

### 1. Pick the mode

Apply the first matching rule:

1. The user supplied a finished Gaussian `.log` and asked to apply its charges →
   **extraction-only**, go to step 8.
2. The user called the structure a monomer / repeat unit, or asked for charges
   that will be reused at several chain lengths → **POLYMER mode**.
3. Otherwise → **MOLECULE mode**.

CHECK: the mode is one of `extraction-only`, `polymer`, `molecule`.
ON FAIL: ask the user verbatim: "Is this one finite molecule, or a polymer
repeat unit whose charges must work at any chain length?" Allowed answers:
`molecule` or `monomer`.

### 2. Ensure the input is a mol2

```bash
case "$INPUT" in
  *.mol2) STRUCT="$INPUT" ;;
  *) bash "$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh" prep "$INPUT" "$WORKDIR/prep" ;;
esac
```

For the non-mol2 branch, wait for the job, then
`bash "$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh" status "$WORKDIR/prep"`,
take `prep/prepared/input.converted.mol2` as `$STRUCT`, move it to
`$WORKDIR/<name>.mol2` and `rm -rf "$WORKDIR/prep"` so no scratch tree survives.

CHECK: `STATE=PREPARED`, and `DETAIL=` reports the expected atom count.
ON FAIL: report the printed message. If `DETAIL` says
`bond_orders=perceived`, tell the user the input carried no bond orders so
OpenBabel guessed them, which will affect later OPLS atom typing but not the
charges.

### 3. POLYMER mode only — HEAD/TAIL and oligomer length

Ask the user verbatim, through `ask_user_question`:
"Give the HEAD and TAIL atom IDs of this monomer, as two integers."
Allowed answers: two integers. **Never derive them** (RULE #3).

```bash
python3 "$SKILL_DIR/scripts/10_pick_oligomer.py" "$STRUCT" --head-id "$HEAD" --tail-id "$TAIL"
```

The flags are `--head-id` / `--tail-id`, deliberately NOT `--head` / `--tail`.
This script builds nothing, and guard G4 blocks any command carrying
`--head`/`--tail` without `--n-monomers`. The ids are used only to check they
exist and to report their elements; the sizing rule depends solely on the atom
count. `build_polymer.py` below keeps the real `--head`/`--tail`, where G4 must
keep firing.

It prints `N_UNITS=<odd n>` `OLIGOMER_ATOMS=<count>` `VERDICT=<ok|too_big|too_small>`
using the rule in Defaults. Report those three numbers to the user, then build:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/polymer-builder/scripts/build_polymer.py" \
    "$STRUCT" \
    --head "$HEAD" --tail "$TAIL" --n-monomers "$N_UNITS" \
    --regio ht --tacticity iso \
    --output-prefix "$WORKDIR/gaussian/oligomer"
```

The monomer is the ONLY positional argument; the output goes to
`--output-prefix`, which gets `.mol2` appended. Passing the output as a second
positional fails with `unrecognized arguments`.

`--regio ht` is mandatory here and is recorded in the sidecar. With `ht` every
`flips[k]` is `False`, so unit 1 keeps HEAD-H and unit n keeps TAIL-H
deterministically. Any other regio makes the terminal identity vary per unit and
the three sets stop being well defined.

CHECK: `oligomer.mol2` exists, its atom count equals `OLIGOMER_ATOMS`, and it
contains `resid` values `1..N_UNITS`.
ON FAIL: `VERDICT=too_big` → the monomer alone exceeds the budget; STOP and ask
the user whether to truncate sidechains first. A build failure → report
`build_polymer.py`'s message verbatim; do not hand-edit the monomer.

### 3b. POLYMER mode only — MM-relax the oligomer before Gaussian (mandatory)

`build_polymer.py` writes a raw tiled geometry and screens overlaps only at
0.9 A, so a chain can leave the builder with non-bonded contacts near 1.3 A —
shorter than a real C-H bond. Gaussian's SCF does not survive that: it fails with
`SCF has not converged. Gradients and post-SCF results would be GARBAGE!!` and
`Error termination via Lnk1e in l701.exe`, a few Opt steps in, after burning
hours. Never send a freshly built oligomer straight to Gaussian.

```bash
S="$MOLAGENT_PKG_ROOT/skills/lammps-run/scripts/lammps.sh"
bash "$S" plan "$WORKDIR/gaussian/oligomer.mol2" "$WORKDIR/gaussian/relax" --mode relax
bash "$S" run  "$WORKDIR/gaussian/relax"
bash "$S" status "$WORKDIR/gaussian/relax"
```

`--mode relax` takes the mol2 as-is and builds a generic cleanup field with no
charges; those parameters are not a deliverable and only the coordinates are used.
Omit `--cpus`: `plan` sizes it from the atom count.

Wait for `STATE=DONE`, then move the relaxed coordinates back into the mol2. This
is required because the LAMMPS `.data` carries no `resid`, and step 8 groups atoms
by `resid` to identify units:

```bash
cd "$WORKDIR/gaussian"
cp oligomer.mol2 oligomer_raw.mol2
python3 "$SKILL_DIR/scripts/12_relaxed_coords_to_mol2.py" \
    relax/results/relaxed.data oligomer_raw.mol2 oligomer.mol2
rm -f oligomer_raw.mol2
```

That script rewrites only the x/y/z columns and element-checks every atom against
the data file's mass before writing anything.

CHECK, all three:
- `lammps.sh status` prints `STATE=DONE` and `relax finished and passed every check`
- the transfer prints `patched=` equal to `OLIGOMER_ATOMS`
- `resid` still runs `1..N_UNITS`, counts `N-1`, `N-2` repeated, `N-1`

ON FAIL:
- `STATE` not `DONE` → report what `lammps.sh status` printed; never fall back to
  the unrelaxed geometry
- `element mismatch` → the `.data` is not this structure; STOP
- `resid` lost → the wrong columns were overwritten; STOP, do not patch by hand

Cheap sanity check worth doing before spending DFT time: the shortest non-bonded
contact (excluding 1-2 and 1-3 pairs) should exceed ~2.0 A. On a validated
polystyrene 11-mer the relax moved it from 1.363 A to 2.174 A and cut contacts
under 2.2 A from 50 to 1, after which the SCF converged and the Opt finished in
51 steps.

### 4. Confirm the level of theory, then write the Gaussian input

Report to the user: atom count of the species that will be calculated, and the
default level `M062X/6-31G(d) Opt pop=Hirshfeld`, gas phase, charge 0
multiplicity 1. Ask through `ask_user_question` whether to keep it or override
method/basis. Do not submit before the answer.

Then, in a one-core job (numpy/networkx must not load on the login node):

```bash
sbatch --account="$ACCOUNT" --partition="$PARTITION" --qos="$QOS" \
    "$SKILL_DIR/scripts/build_com.slurm"
```
with `STRUCT_IN`, `OUT_DIR="$WORKDIR/gaussian"`, `TITLE`, `METHOD`, `BASIS`,
`NPROC`, `MEMGB` exported. It runs `prepare_input.py` with
`--job opt --extra-route "pop=Hirshfeld"`, applies the step-5 status gate of
`gaussian-input-builder`, copies only `$TITLE.com` into `$OUT_DIR`, and leaves no
preview/JSON/log files behind.

`ROUTE` override: exporting `ROUTE="<route text>"` instead makes the job write
that route verbatim via `--job custom`, replacing `--job opt --method --basis
--extra-route`. Use it only when the route cannot be expressed by the normal
flags. The one real case is a relaxed-criterion restart,
`ROUTE="M062X/6-31G(d) Opt=Loose pop=Hirshfeld"` (step 7b), because `--job opt`
plus `--extra-route Opt=Loose` would emit an ambiguous `Opt Opt=Loose`. Custom
mode performs NO route, basis or functional validation — state that when
reporting, and never use it to sidestep a gate.

CHECK: `$WORKDIR/gaussian/$TITLE.com` exists; line 4 contains both the method/basis
and `pop=Hirshfeld`; the file ends with a real empty line
(`tail -c 2 ... | od -An -c` shows `\n \n`).
ON FAIL: `Status=REVIEW_REQUIRED` → STOP, show the Step-1 messages, ask the user
before forcing. Missing `pop=Hirshfeld` → STOP; CM5 cannot be produced without it.

### 5. Write the job script with matching resources

```bash
sed -e "s/__JOBNAME__/$TITLE/g" -e "s/__NTASKS__/$NPROC/g" \
    -e "s/__MEMGB__/$MEMGB/g" -e "s/__WALLTIME__/$WALLTIME/g" \
    -e "s/__ACCOUNT__/$ACCOUNT/g" -e "s/__PARTITION__/$PARTITION/g" \
    -e "s/__QOS__/$QOS/g" -e "s|__GAUSS_MODULE__|$GAUSS_MODULE|g" \
    "$SKILL_DIR/scripts/run_g16.slurm.in" > "$WORKDIR/gaussian/run_g16.slurm"
```

CHECK: `%nprocshared` in the `.com` equals `--ntasks` in the slurm file, and
`%mem` equals `--mem`. Assert it, do not eyeball it:

```bash
cd "$WORKDIR/gaussian"
python3 "$SKILL_DIR/scripts/15_assert_resources.py" "$TITLE.com" run_g16.slurm
grep -c "__" run_g16.slurm
```

CHECK: `15_assert_resources.py` prints `RESOURCES MATCH` and exits 0, AND
`grep -c "__"` prints `0` — any surviving double-underscore token means a `sed`
substitution was missed and the job would fail or run with a wrong value.

ON FAIL: the script prints which value disagrees. Regenerate the `.com` with
`--nprocshared`/`--mem-gb` set to the job's real values; never hand-edit either file.

### 6. Preflight, then submit

```bash
va && job-limits "$ACCOUNT"
cd "$WORKDIR/gaussian" && "$SUBMITTER" run_g16.slurm
```

CHECK: preflight returned parseable output with free CPU ≥ `$NPROC`, and the
submitter printed `Submitted batch job <JOBID>`.
ON FAIL: submission before a successful preflight is blocked (G3). If the
partition or qos is rejected, retry with `runner.slurm.fallback_partitions` in
order; then ask the user. Never invent a partition.

### 7. Validate the finished log

```bash
cd "$WORKDIR/gaussian"
grep -c "Normal termination of Gaussian" "$TITLE.log"
grep -c "Optimization completed" "$TITLE.log"
grep -c "Hirshfeld charges, spin densities, dipoles, and CM5 charges" "$TITLE.log"
```

CHECK: all three ≥ 1.
ON FAIL: no `Normal termination` → read the slurm output and the last 40 lines of
the log, report the Gaussian error, do not resubmit blindly. No
`Optimization completed` → the geometry is not a stationary point; STOP and report.
No CM5 block → `pop=Hirshfeld` was missing; the log is unusable.

Then check the CM5 block sits at the OPTIMIZED geometry, not the starting one.
Existence is not enough: Gaussian can print the population analysis at the first
point and converge later, in which case all three checks above still pass while
the charges belong to the input structure.

```bash
OPT_LINE=$(grep -n "Optimization completed" "$TITLE.log" | head -1 | cut -d: -f1)
CM5_LINE=$(grep -n "Hirshfeld charges, spin densities, dipoles, and CM5 charges" "$TITLE.log" | tail -1 | cut -d: -f1)
echo "OPT_LINE=$OPT_LINE CM5_LINE=$CM5_LINE"
```

CHECK: `CM5_LINE` is greater than `OPT_LINE`.
ON FAIL: the CM5 block precedes convergence. Do not use it blindly — extract the
final geometry and measure how far it moved from the job's input geometry:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py" \
    "$TITLE.log" --write-geometry --geometry-format xyz \
    --geometry-output /tmp/final.xyz --no-summary-file --quiet
```

If the maximum per-atom displacement is 0, both are the same structure and the
charges are valid — report the measured number, do not just assert it. If it is
non-zero, the charges are from the wrong geometry: run a separate single point
with `pop=Hirshfeld` at the final geometry and use that log instead.

Observed on a 470-atom PM6 trimer: `CM5_LINE=6313` vs `OPT_LINE=10614`, and the
displacement measured 0.0000 A, so the log was usable. Every existing check had
passed regardless.

### 7b. Opt stalled on displacement with converged forces

A system with long floppy sidechains can satisfy the force and energy criteria
and never satisfy `Maximum Displacement`, because the sidechains slide on a flat
surface at no energy cost. Observed on the same PM6 trimer: 510 steps over
6 d 22 h, `Maximum Force` 13x below threshold, energy flat to 1e-10 Hartree, and
`Maximum Displacement` oscillating 0.004–0.010 against a 0.0018 threshold with no
trend. It would have consumed the whole walltime and produced nothing.

Diagnose:

```bash
grep -E "Maximum Force|Maximum Displacement" "$TITLE.log" | tail -12
grep "SCF Done" "$TITLE.log" | tail -5
```

When Force reads `YES`, Displacement reads `NO`, and the last SCF energies agree
to ~1e-9 Hartree or better, the geometry is already a minimum and further tight
steps will not converge it. Report that with the numbers and let the USER decide;
never cancel a running job on your own initiative. If they choose a restart:

```bash
# 1. last geometry out of the stalled log
python3 "$MOLAGENT_PKG_ROOT/skills/gaussian-parse-output/scripts/parse_output.py" \
    "$TITLE.log" --write-geometry --geometry-format xyz \
    --geometry-output "$WORKDIR/gaussian/last.xyz" --no-summary-file --quiet
# 2. CHECK its element order still matches oligomer.mol2 — step 8 maps on that
# 3. preserve the stalled run, then cancel the job
mv "$TITLE.log" "${TITLE}_tight_STALLED.log"
# scancel <the job id>
# 4. rebuild with a relaxed criterion through the ROUTE override of step 4:
#    ROUTE="M062X/6-31G(d) Opt=Loose pop=Hirshfeld"  STRUCT_IN=.../last.xyz
```

The PM6 restart converged in 1 step and 21 minutes with a measured geometry
change of 0.0000 A, confirming the stall was the criterion and not the structure.

CHECK: the restart log passes every step-7 gate, including the
CM5-after-convergence line check.
ON FAIL: do not loosen further. Report and ask.

### 8. Extract and deliver

**MOLECULE mode / extraction-only:**

```bash
cd "$WORKDIR"
python3 "$DFTC/02_extract_cm5.py" gaussian/"$TITLE".log /tmp/q.$$
python3 "$DFTC/00_make_gaussian_com.py" "$NAME.mol2" /tmp/ref.$$.com ref
python3 "$DFTC/03_map_atoms.py" /tmp/ref.$$.com "$NAME.mol2" /tmp/map.$$
python3 "$DFTC/04_apply_to_mol2.py" "$NAME.mol2" /tmp/q.$$ /tmp/map.$$ /tmp/out.$$.mol2 &&
  mv /tmp/out.$$.mol2 "$NAME.mol2"; rm -f /tmp/q.$$ /tmp/ref.$$.com /tmp/map.$$
```

CHECK: `02_extract_cm5` reports the same atom count as the mol2;
`03_map_atoms` reports `all elements match per-pair`; `04_apply_to_mol2` reports
that many atoms patched with `total q` at most 1e-9 in magnitude, and its charge
check (`lib/check_charges.py`) ends `VERDICT=PASS`: H positive, O and F negative,
the molecule adding up to 0.
ON FAIL `VERDICT=FAIL`: the patched file was quarantined and `$NAME.mol2` was not
replaced. Wrong signs mean the CM5 charges landed on the wrong atoms (a bad map) —
STOP and report the failed lines; never edit charges.
ON FAIL: an atom-count or element-histogram mismatch means the log is not this
molecule — STOP and report; never force the map.

**POLYMER mode:**

```bash
cd "$WORKDIR"
python3 "$SKILL_DIR/scripts/20_split_units.py" \
    --oligomer gaussian/oligomer.mol2 \
    --log      gaussian/"$TITLE".log \
    --monomer  "$MONOMER.mol2" \
    --head "$HEAD" --tail "$TAIL" --n-units "$N_UNITS" --regio ht \
    --level "$LEVEL" \
    --out "$MONOMER.charges.json" \
    --write-monomer-mol2 "$MONOMER.mol2"
```

It groups the log's CM5 charges by the oligomer's `resid`, takes unit
`(n+1)/2` as interior, unit 1 as head-terminal, unit n as tail-terminal, maps each
unit's atoms back to monomer atom IDs, applies the normalization in Defaults,
writes the sidecar, and fills the monomer mol2's column 9 with the interior set.

CHECK: the script prints `interior_atoms=N-2`, `head_atoms=N-1`,
`tail_atoms=N-1`, `sum_interior` at most 1e-9, `sum_head_plus_tail` at most 1e-9.
ON FAIL: any per-unit atom count that disagrees with those three expected values
means the oligomer was not built with `--regio ht` or HEAD/TAIL are wrong —
STOP, report, and re-ask the user for HEAD/TAIL.

### 9. Report

State: the mode, the species actually calculated and its atom count, the level of
theory, the deliverable paths, Σq of the mol2, and — in polymer mode — the three
set sizes and `oligomer_n`. Say explicitly that no force field was produced and
that `forcefield-opls` will overwrite these charges, so they must be copied back
from the sidecar afterwards.

CHECK: the report names every file written and no file that was not.

### 10. Applying the sidecar to a built chain (called by other skills)

```bash
python3 "$SKILL_DIR/scripts/30_apply_sidecar.py" \
    --sidecar "$MONOMER.charges.json" --target <built polymer .mol2 or .lmp> \
    --n-units <chain length> --out <patched file>
```

It refuses to run when the target's `regio` or monomer atom count disagrees with
the sidecar.

CHECK: printed `patched=<all atoms>`, `total_q` at most 1e-6 in magnitude, and the
charge check of the written file ends `VERDICT=PASS` (on `VERDICT=FAIL` the output
was renamed `<out>.QUARANTINE`: report the failed lines, do not use it).
ON FAIL: a count mismatch means the chain was not built from this monomer, or with
a different regio — STOP; do not patch.

## Defaults

| item | default | override |
|---|---|---|
| method | `M062X` | confirmed with the user each run (step 4) |
| basis | `6-31G(d)` | same |
| job type | `Opt` | same |
| population keyword | `pop=Hirshfeld` (the only source of CM5) | none — required |
| solvation | gas phase | none |
| charge / multiplicity | `0` / `1` | none — see Limits |
| oligomer length | largest **odd** n with `n × monomer_atoms ≤ 250`, preferring the n whose total lands in 150–200; never below 3 | `--n-units` on `10_pick_oligomer.py` |
| interior unit index | `(n+1)/2` | none |
| regio / tacticity for the oligomer | `ht` / `iso` | none — `ht` is required for well-defined terminal sets |
| MM relax before Gaussian, polymer mode | mandatory (step 3b) | none — a raw built oligomer diverges the SCF |
| normalization | interior set → Σ = 0 exactly; head and tail sets → Σ(head)+Σ(tail) = 0 jointly, preserving their difference | none |
| charge precision | 6 decimals | none |
| `%nprocshared` / `%mem` | 64 / 160GB, asserted equal to the job's `--ntasks` / `--mem` | `NPROC` / `MEMGB` |
| Gaussian route construction | `--job opt --method --basis --extra-route pop=Hirshfeld` | `ROUTE` env on `build_com.slurm` writes the route verbatim via `--job custom`; no validation (step 4) |
| walltime | `runner.slurm.request_walltime_h` | `WALLTIME` |
| Gaussian scratch | `cluster.scratch_dir` | none |
| files left in `$WORKDIR` | the mol2 and, in polymer mode, the sidecar; everything Gaussian lives in `$WORKDIR/gaussian/` | none |

## Limits

- **Downstream force field: build polymers from the MONOMER, never from the
  assembled chain.** `forcefield-opls` cross-checks molecular identity with
  OpenBabel and RDKit, and the InChI library refuses molecules above ~1024 atoms
  (`ERROR: Too many atoms [did you forget 'LargeMolecules' switch?]`). RDKit then
  returns an empty InChI, the skill compares it against OpenBabel's valid string
  and reports a bond-order mismatch that does not exist. Verified on a 1094-atom
  PM6 7-mer: both toolkits agreed on the formula `C476H534F14O14S56`, yet the run
  FAILED. Passing the monomer with `--head/--tail/--n-monomers` makes the skill
  check identity on a small basis oligomer instead (3-mer, 470 atoms) and then
  apply it to the full chain — which is how the working PTB7-Th 10-mer force
  field was produced. There is no flag to skip that gate; do not look for one.

- **Hirshfeld-CM5 only.** No ESP, Merz-Kollman, CHELPG or Mulliken path exists
  here. `pop=Hirshfeld` is the only population keyword written.
- **Net charge 0 only.** `02_extract_cm5.py` forces the sum to exactly zero, so an
  ion would silently receive wrong charges. For a charged species: STOP.
- **One species per run.** Never point this at a packed box or a multi-molecule
  data file.
- **`regio ht` only, in polymer mode.** Under `alt` or `random`, `flips[k]` varies
  and the surviving cap H differs per unit, so interior / head / tail stop being
  well defined. The sidecar records the regio and `30_apply_sidecar.py` refuses a
  mismatch.
- **The oligomer is a model, not the chain.** Charges come from an n-mer;
  applying them to a much longer chain assumes the interior unit is converged with
  respect to n. For a strongly conjugated backbone, say so when reporting.
- **This skill produces no force field.** Bonded terms, LJ, atom types and masses
  are `forcefield-opls`'s job, and it will overwrite the charge column — the
  sidecar exists precisely so the charges can be restored afterwards.
- **HEAD/TAIL come from the user.** Always. No fallback, no inference (RULE #3).
- **Login node runs stdlib only.** Steps 1–3 and 8–10 are pure stdlib and
  login-safe. Step 4 (`prepare_input.py`, numpy/networkx) and step 6 (Gaussian)
  must go through the scheduler.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `binaries.gaussian_module` unset | Gaussian module name not configured | STOP, ask the user for the module name, then `/molagent:doctor`. Never guess it |
| `g16: command not found` in the slurm output | module not loaded on the compute node | check the `module load` line in `run_g16.slurm`; confirm the module name with the user |
| `VERDICT=too_big` from `10_pick_oligomer.py` | monomer alone is above the budget | ask the user whether to truncate sidechains; do not silently use a trimer |
| `VERDICT=too_small` | even a high odd n stays under 150 atoms | report it; the chosen n is still valid, just cheap |
| `build_polymer.py` reports overlapping atoms | bad HEAD/TAIL, or a geometry that cannot tile | report verbatim; re-ask for HEAD/TAIL; never hand-edit the monomer |
| `Status=REVIEW_REQUIRED` in step 4 | structure validator flagged the geometry | show the messages, ask the user before adding `--force` |
| `%nprocshared` ≠ `--ntasks`, or `%mem` ≠ `--mem` | resources set in one file only | regenerate the `.com` with explicit `--nprocshared`/`--mem-gb`; never hand-edit |
| no `Normal termination of Gaussian` | crash, walltime, or full scratch | read the slurm output; fix the cause before resubmitting |
| no `Optimization completed` | Opt did not converge | STOP; the geometry is not a stationary point |
| `CM5 header not found in <log>` | job ran without `pop=Hirshfeld` | regenerate the `.com`; that log cannot be used |
| CM5 block line number is BELOW the `Optimization completed` line | Gaussian printed the population analysis at the first point | measure the input-to-final displacement (step 7). Zero → same structure, charges valid. Non-zero → rerun a single point with `pop=Hirshfeld` at the final geometry |
| `Maximum Force` YES but `Maximum Displacement` NO for hundreds of steps | floppy sidechains sliding on a flat surface; the tight criterion is unreachable | step 7b: report the numbers, let the user decide, then restart from the last geometry with `ROUTE="... Opt=Loose ..."` |
| `forcefield-opls` FAILED with `InChI mismatch` on a long chain, and `identity.txt` starts with `ERROR: Too many atoms` | the chain exceeds the ~1024-atom InChI limit, so RDKit returned an empty string | not a bond-order problem. Re-run `forcefield-opls` from the MONOMER with `--head/--tail/--n-monomers`; see Limits |
| `SCF has not converged` + `Error termination via Lnk1e in l701.exe` | the oligomer geometry was not MM-relaxed; contacts near 1.3 A | do step 3b, then rebuild the `.com` from the relaxed coordinates. Do not reach for `SCF=XQC` first — the geometry is the cause |
| `[molagent G4] partial polymer request: --n-monomers still missing` | a command carried `--head`/`--tail` without `--n-monomers` | the sizing and split scripts take `--head-id`/`--tail-id`; only `build_polymer.py` uses `--head`/`--tail`, and there all three flags must be present |
| `ERROR: atom count mismatch` from `03_map_atoms.py` | log is a different molecule | STOP and report; never force the map |
| `interior_atoms` ≠ N−2 | oligomer not built with `--regio ht`, or wrong HEAD/TAIL | STOP; rebuild the oligomer; re-ask for HEAD/TAIL |
| `sum_interior` above 1e-9 | normalization did not run | bug in `20_split_units.py`; report, do not patch by hand |
| `30_apply_sidecar.py` reports a regio mismatch | chain built with a different regio than the charges | rebuild the chain with `ht`, or recompute charges for that regio |
| sidecar and monomer mol2 separated | the pair must travel together | the sidecar names `monomer_mol2` and its atom count; re-pair them before use |
