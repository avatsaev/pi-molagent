---
name: extract-molecules
description: Extract a chosen subset of molecules (selected by mol ID) from a LAMMPS `atom_style full` data file and write a new data file containing only those molecules. Renumbers atom IDs chain-grouped (mol 1 = 1..N, mol 2 = N+1..2N, ...) and mol IDs 1..K in selection order, filters bonds/angles/dihedrals/impropers to the selection and remaps their atom references, and copies Masses/Coeffs/box/image flags/inline atom comments verbatim. Use when the user says "extract chains", "keep only molecules 2,3,6", "pull 5 chains out of the bulk system", "drop the solvent and keep the polymer", "make a polymer-only data file", "subset of a LAMMPS data file", or needs contiguous chain-grouped atom IDs for Colvars `atomNumbersRange`.
---

# extract-molecules

Produces one LAMMPS `atom_style full` data file containing only the selected mol IDs, with atom IDs renumbered 1..N grouped chain-by-chain and mol IDs renumbered 1..K in the order the user listed them. Pure Python 3 stdlib; runs locally, no scheduler needed for the extraction itself.

## When to use

- User asks to keep N of M molecules/chains from a bulk data file (e.g. "5 of the 10 chains").
- User asks to strip solvent from a polymer+solvent data file by mol ID.
- User needs mol IDs 1..K with contiguous chain-grouped atom IDs (Colvars `atomNumbersRange`, group definitions, per-chain fixes).
- Do NOT use for these — hand off instead:
  - Combining two data files into one -> `merge-data`.
  - Deleting molecules by distance/overlap rather than by mol ID -> `merge-data`.
  - Fixing/creating image flags, making molecules whole, wrapping into the box -> `wrap-unwrap`.
  - Adding or packing new copies of a molecule -> `solvent-pack`.
  - Selecting by atom ID, atom type, element, or a spatial region -> NOT SUPPORTED. Stop and ask the user for mol IDs.
  - Cutting a molecule in half (keeping part of one mol ID) -> NOT SUPPORTED. The selection unit is a whole mol ID.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| `scripts/extract.py` itself | none | Python 3 standard library only; no config read |
| triclinic pre-check (step 2) | none | `$MOLAGENT_PKG_ROOT/skills/wrap-unwrap/scripts/validate_box.py` (sibling skill, also pure stdlib) |
| LAMMPS binary (step 8 production gate only) | `binaries.lammps`, `binaries.lammps_module`, `binaries.lammps_fallback` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" lammps` |
| submission of that LAMMPS job | `runner.mode`, `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter` | read before any `sbatch` |

Never hardcode a binary path, account, partition, or qos. Steps 1-7 need no environment at all.

## Inputs / outputs

Inputs:
- `$IN` — LAMMPS `atom_style full` data file, orthorhombic box. Atoms lines must be `id mol type q x y z [ix iy iz]`, optional trailing `# comment`. Any other atom style is rejected at step 5.
- `-m $SEL` — mol IDs to extract, comma-separated, in the desired output order. Must be unique and must exist in `$IN`.
- `-o $OUT` — output path.

Outputs (in the working dir):
- `$OUT` — extracted LAMMPS data file.
- `${OUT%.data}_origids.data` — regression copy written with `--keep-original-ids` (steps 6-8).
- stdout summary starting with `EXTRACT done:`.

## Procedure

Set the variables once, and run every command below from the extract-molecules skill directory (`cwd = $MOLAGENT_PKG_ROOT/skills/extract-molecules`, so `scripts/extract.py` resolves):

```bash
IN=<path to input data file>
OUT=<path to output data file>
```

### 1. Get the mol ID selection

If the user already gave explicit mol IDs, use them verbatim and go to step 2. Otherwise list what exists:

```bash
awk '/^Atoms/{f=1;next} /^(Velocities|Bonds|Angles|Dihedrals|Impropers|Masses|Pair|Bond|Angle|Dihedral|Improper)/{f=0} f{sub(/#.*/,""); if (NF>=7 && $1 ~ /^[0-9]+$/) c[$2]++} END{for (m in c) print m, c[m]}' "$IN" | sort -n
```

Then ask the user exactly: "Which mol IDs should I extract? Give a comma-separated list in the order you want them numbered 1..K (e.g. `2,3,6,7,10`)."
Allowed answer: a comma-separated list of integers that appear in the left column above.

- CHECK: the sum of the right-hand column equals the `N atoms` value in the header of `$IN`; the requested IDs all appear in the left column; the requested list has no duplicates.
- ON FAIL: if the sums disagree, the file is not `atom_style full` — stop and tell the user. If an ID is missing or duplicated, show the list above and ask again. Do not guess IDs.

Assign the confirmed list to a variable and reuse it in every later step — do not retype it:

```bash
SEL=<comma-separated mol IDs in the order they should be numbered 1..K>
```

Selection order is load-bearing: the k-th ID in `$SEL` becomes mol ID k in the output.

### 2. Reject triclinic boxes

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/wrap-unwrap/scripts/validate_box.py" "$IN"
```

- CHECK: exit code 0 and stdout contains `OK orthorhombic`.
- ON FAIL (`TRICLINIC ...` on stderr, exit 1): STOP. `scripts/extract.py` does not carry the `xy xz yz` tilt line through, so the output box would silently become orthorhombic and the physics would change. Tell the user this skill does not support triclinic boxes.

### 3. Reject class2 / cross-term / velocity sections

```bash
grep -nE '^(PairIJ Coeffs|BondBond Coeffs|BondAngle Coeffs|MiddleBondTorsion Coeffs|EndBondTorsion Coeffs|AngleTorsion Coeffs|AngleAngleTorsion Coeffs|BondBond13 Coeffs|AngleAngle Coeffs|Velocities)' "$IN"
```

- CHECK: no output (exit status 1 from grep).
- ON FAIL, any `* Coeffs` line matched: STOP. `scripts/extract.py` only writes back `Masses`, `Pair Coeffs`, `Bond Coeffs`, `Angle Coeffs`, `Dihedral Coeffs`, `Improper Coeffs`; every other coeff section is silently dropped and the output force field would be incomplete. Tell the user, do not run the extraction.
- ON FAIL, only `Velocities` matched: ask the user exactly: "This file has a Velocities section. Extraction drops it — the output will have no velocities. Proceed? (yes / no)". `yes` -> continue to step 4. `no` -> stop.

### 4. Check image flags

```bash
awk '/^Atoms/{f=1;next} f{sub(/#.*/,""); if (NF>0 && $1 ~ /^[0-9]+$/) {print NF; exit}}' "$IN"
```

- CHECK: prints `10` (image flags present; they are copied verbatim into the output).
- ON FAIL, prints `7`: the input has no image flags and the output will get `0 0 0` on every atom. If any selected molecule can cross a periodic boundary, STOP and run the `wrap-unwrap` skill (`unwrap.py`) on `$IN` first, then restart at step 2 with the unwrapped file as `$IN`.
- ON FAIL, prints anything other than 7 or 10: STOP — the Atoms section is not `id mol type q x y z [ix iy iz]`. Tell the user.

### 5. Extract (renumbered — this is the file you deliver)

```bash
python3 scripts/extract.py "$IN" -m "$SEL" -o "$OUT"
```

- CHECK: exit code 0 and stdout contains `EXTRACT done:` plus a line `renumbered: atoms 1..<N>, mols 1..<K>` where `<K>` equals the number of IDs in `$SEL`, and the charge check (`CHARGE CHECK` …) ends `VERDICT=PASS`: every molecule and the selection add up to a whole number, the selection to 0, H positive, O and F negative.
- ON FAIL, exit 10 (`VERDICT=NEED`): the selection carries a whole-number charge (an ion was picked), or some H carry a negative charge. Ask each printed NEED question verbatim; on yes re-run with the option it names: `--net-charge <that charge>`, or `--min-h-charge <value>` (the lowest H charge the user confirmed).
- ON FAIL, exit 3 (`VERDICT=FAIL`): the output was renamed `$OUT.QUARANTINE` because `$IN`'s charges are wrong. Report the failed check lines verbatim; never edit charges.
- ON FAIL (`no atoms found with mol_id in [...]` or `selected mol_id X has no atoms`): the ID does not exist in `$IN`. Return to step 1 and re-select.
- ON FAIL (`failed to parse Atoms line ...`): the file is not `atom_style full`. STOP and tell the user.
- ON FAIL (`empty file: ...`): wrong path. STOP and ask for the correct file.

### 6. Check the counts

Read the `atoms/bonds/angles/dihedrals/impropers` numbers from the `EXTRACT done` summary.

- CHECK: if all selected molecules are identical (same species), `atoms` = K × (atoms per molecule from step 1), and the same K-multiple holds for bonds, angles, dihedrals, impropers.
- ON FAIL, counts are not the expected multiple and the molecules were supposed to be identical: STOP. Either a wrong mol ID was selected or the source file has inter-molecular bonds. Re-run step 1's listing and confirm the per-mol atom counts with the user before continuing.
- ON FAIL, `bonds: 0` when the input has bonds: the Bonds section references atom IDs absent from Atoms (typical after `reset_atoms id`). STOP and report it.

Bonds/angles/dihedrals/impropers that reference BOTH a selected and an unselected molecule are dropped by design. If the count shortfall is explained by such cross-molecule terms, say so explicitly to the user before continuing.

### 7. Write the regression copy and compare headers

```bash
python3 scripts/extract.py "$IN" -m "$SEL" -o "${OUT%.data}_origids.data" --keep-original-ids
diff <(grep -E ' (atoms|bonds|angles|dihedrals|impropers|atom types|bond types|angle types|dihedral types|improper types)$' "$OUT") \
     <(grep -E ' (atoms|bonds|angles|dihedrals|impropers|atom types|bond types|angle types|dihedral types|improper types)$' "${OUT%.data}_origids.data")
```

- CHECK: `diff` prints nothing (exit 0).
- ON FAIL: renumbering changed the topology counts — a remap bug. STOP, do not deliver `$OUT`, report the diff.

### 8. Production gate — single-point energy regression

Required before the extracted file is used in any production run. Skip only if the user explicitly says the file is for inspection/visualization only.

```bash
LMP=$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" lammps)
```

Run one single-point energy with `$LMP` on `$OUT` and one on `${OUT%.data}_origids.data`, using the SAME LAMMPS input script (the user's production input with `run 0`), changing only the `read_data` path. Submit per `runner.mode`; if `runner.mode` is `slurm`, build the job from `runner.slurm.account` / `runner.slurm.default_partition` / `runner.slurm.qos` and submit with `runner.slurm.submitter`.

- CHECK: the two total potential energies are bit-identical.
- ON FAIL, energies differ: STOP. This means the topology remap is wrong. Do not use `$OUT`; report both energies and the input script used.
- ON FAIL, no production LAMMPS input script exists: ask the user exactly: "I need a LAMMPS input script (pair/bond/angle/dihedral/improper styles + `run 0`) to verify the extraction. Provide the path, or answer `skip` to accept the file without the energy check." Allowed answers: a path, or `skip`.
- ON FAIL, `resolve_binary.sh` exits 1: report the message it prints (it states the `molagent.json` key to set) and run `/molagent:doctor`. Do not substitute a hardcoded LAMMPS path.

After a successful step 8 (or an explicit user skip), hand off: merging `$OUT` with another system -> `merge-data`; re-wrapping or re-unwrapping it -> `wrap-unwrap`.

## Defaults

| default | value | override |
|---|---|---|
| atom ID renumbering | on: 1..N, grouped by molecule | `--keep-original-ids` |
| mol ID renumbering | on: 1..K in `$SEL` order | `--keep-original-ids` |
| atom order inside a molecule | ascending original atom ID | none (not configurable) |
| topology IDs (bond/angle/... ids) | renumbered contiguously from 1 | `--keep-original-ids` (keeps input topology IDs) |
| Masses + Pair/Bond/Angle/Dihedral/Improper Coeffs | copied verbatim; unused type IDs kept | none |
| type counts in header | copied from input, not reduced | none |
| box dimensions | copied verbatim from input | none |
| image flags | copied verbatim; `0 0 0` if the input had 7 columns | none (fix the input with `wrap-unwrap`) |
| inline `#` comments on Atoms lines | preserved | none |
| Velocities section | dropped | none |
| output precision | charge `%.6f`, coordinates and box `%.10f` | none |

## Limits

- Selection granularity is a whole mol ID. Partial-molecule or per-atom selection -> refuse.
- Data files only. Trajectory frames (`.lammpstrj`) -> refuse; extract from the corresponding data file.
- Does not merge, pack, wrap, unwrap, or reassign types -> `merge-data`, `solvent-pack`, `wrap-unwrap`.

## Failure modes

| symptom | cause | action |
|---|---|---|
| duplicate ID in `$SEL` (e.g. `2,2,5`) | same molecule requested twice; the remap is overwritten and the output is corrupt | dedupe `$SEL` and rerun step 5 |
| LAMMPS reports `Bonds/Angles assigned incorrectly` reading `$OUT` | inconsistent image flags inherited from `$IN` | unwrap `$IN` with `wrap-unwrap`, then re-extract from step 2 |
| LAMMPS warns about unused atom/bond/... types in `$OUT` | type counts are copied from the input, not reduced | harmless, no action |
</content>
</invoke>
