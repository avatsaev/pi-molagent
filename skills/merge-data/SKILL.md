---
name: merge-data
description: Merge two LAMMPS `atom_style full` data files into one, in pure Python, without running LAMMPS. File A is preserved whole and keeps the low atom IDs (the polymer / solute); file B is the solvent — every B molecule with an atom within a cutoff of any A atom is deleted. Types, atom IDs and molecule IDs of B are offset after A; Masses and all Coeffs sections are concatenated; inline atom-label comments survive. Use for requests like "merge these two data files", "combine polymer and solvent", "insert my polymer into a solvent box", "make a polymer+solvent LAMMPS data file", "solvate this system", or the tail end of a chi / Flory-Huggins setup. Orthorhombic only; triclinic is hard-rejected.
---

# merge-data

Produces one LAMMPS `atom_style full` data file containing all of A plus the non-overlapping
molecules of B, in a box that is the per-axis union of the two inputs.

## When to use

- The user asks to merge / combine / concatenate two LAMMPS data files.
- The user asks to put a polymer (or solute) into an existing solvent box.
- The user has run `solvent-pack` once per species and now needs the species combined.
- **Do NOT use** to create the solvent box itself → use `solvent-pack`.
- **Do NOT use** to pull a subset of molecules out of one file → use `extract-molecules`.
- **Do NOT use** to only wrap/unwrap a single file → use `wrap-unwrap`.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| python3 stdlib interpreter | none | system `python3` on the login node; no scheduler, no config lookup |
| sibling `wrap-unwrap` skill scripts (`pbc_core.py`, `io_lammps.py`) | none — hardcoded relative import inside `scripts/merge_core.py` | must exist at `$SKILL_DIR/../wrap-unwrap/scripts/`; verified in Procedure step 1 |

## Inputs / outputs

Inputs — two LAMMPS data files, both `atom_style full`, both orthorhombic:

| requirement | enforced by |
|---|---|
| `Atoms` line = `id mol type q x y z [ix iy iz]` (7 or 10 columns) | hard error |
| no `xy xz yz` tilt (or all three = 0) | hard error |
| every Bond/Angle/Dihedral/Improper references an existing atom ID | hard error |
| B box length ≥ A box length **in all three axes** | hard error |

Sections read: `Masses`, `Pair Coeffs`, `Bond Coeffs`, `Angle Coeffs`, `Dihedral Coeffs`,
`Improper Coeffs`, `Atoms`, `Bonds`, `Angles`, `Dihedrals`, `Impropers`. `Velocities` is parsed
but always dropped.

Output — one file at the `-o` path:

| output property | value |
|---|---|
| atom IDs | `1..N_A` = all of A, unchanged order; `N_A+1..N` = surviving B atoms |
| molecule IDs | `1..M_A` (A) then `M_A+1..` (B) |
| type IDs | concatenated, **never deduplicated**: `n_atom_types = n_atom_types(A) + n_atom_types(B)` (same for bond/angle/dihedral/improper); downstream input scripts must use the new indices |
| atom-line comments | inline `#` comments on Atoms lines preserved verbatim |
| box | per-axis union of A and B unless `--box` is given |

## Procedure

Run every command below from `$WORKDIR` (the directory that should hold the merged output), not
from the skill directory. Scripts are invoked by absolute path via `$SKILL_DIR`.

### 0. Set paths

```bash
SKILL_DIR="<absolute path to this skill's directory, i.e. the folder containing this SKILL.md>"
WORKDIR="<absolute path to the directory holding the two input data files>"
A="$WORKDIR/<polymer_or_solute_file>.data"
B="$WORKDIR/<solvent_file>.data"
cd "$WORKDIR"
```

- CHECK: `ls "$SKILL_DIR/scripts/merge.py" "$A" "$B"` prints all three paths with no
  `No such file or directory`.
- ON FAIL: stop and ask the user for the correct path(s); do not guess or search the filesystem.

### 1. Confirm the sibling skill is present

```bash
ls "$SKILL_DIR/../wrap-unwrap/scripts/pbc_core.py" "$SKILL_DIR/../wrap-unwrap/scripts/io_lammps.py"
```

- CHECK: both paths print, no `No such file`.
- ON FAIL: stop and tell the user the `wrap-unwrap` skill must be installed next to `merge-data`;
  do not copy or edit any file.

### 2. Read both box headers

```bash
grep -E "xlo xhi|ylo yhi|zlo zhi|xy xz yz" "$A" "$B"
```

- CHECK 1: no `xy xz yz` line appears, or its first three numbers are all `0`.
- ON FAIL 1: stop. Tell the user triclinic boxes are rejected and the system must be rebuilt
  orthorhombic.
- CHECK 2: compute `L = hi - lo` per axis for each file. The **solvent** file's `L` must be
  `>=` the **polymer** file's `L` in x, y and z (tolerance `1e-3` Å).
- ON FAIL 2: stop and ask the user:
  `"The solvent box is smaller than the polymer box in axis <x|y|z> (<Lsolv> < <Lpoly>). Re-run solvent-pack with a box at least <Lpoly> in that axis. Do you want me to do that? (yes / no)"`
  Do **not** tile or replicate the solvent to work around this — replicating a packed solvent file
  creates atom overlaps at the tile boundaries and explosive single-point energies.

### 3. Run the merge

The script decides A/B order itself (the file with more atoms per molecule becomes A); you do not
need to precompute this.

```bash
python3 "$SKILL_DIR/scripts/merge.py" "$A" "$B" -o merged.data
```

Optional flags (see Defaults): `--overlap-cutoff 3.0`, `--box Lx,Ly,Lz`, `--no-wrap`,
`--no-autoswap`, `--net-charge Q`.

- CHECK 1: exit status 0, and stdout contains the lines `overlap check: <n> B mol(s) to delete`,
  `merged: N=<n> (<n_A> A + <n_B> B kept)`, `CHARGE SUMMARY:`, `wrote merged.data` and
  `VERDICT=PASS`. Exit 3 or 10 is the charge check — step 5.
- ON FAIL 1: read the traceback and match its message against the Failure modes table. Do not
  retry with different flags until the message has been matched.
- CHECK 2: stdout does **not** contain a line starting with `WARN: atoms/mol ratio`.
- ON FAIL 2: the two files have similar-sized molecules, so auto-swap may have picked the wrong
  one as A. Re-run forcing the polymer/solute file into the first positional slot:
  ```bash
  python3 "$SKILL_DIR/scripts/merge.py" "$A" "$B" -o merged.data --no-autoswap
  ```
  (reassign `A`/`B` first if the polymer/solute file is not already in `$A`), then re-check
  against CHECK 1.

### 4. Check the deletion count is sane

From the `merged:` line, compute `deleted_atoms = N_B_input - N_B_kept`
(`N_B_input` is printed on the `B = ...` line).

- CHECK: `0 < B mols deleted` and `deleted_atoms / N_B_input < 0.50`.
- ON FAIL, `B mols deleted == 0`: the two systems do not overlap at all. Report it to the user —
  usually the two boxes have different origins (`lo` not equal) so the polymer sits in vacuum
  outside the solvent. Ask: `"No solvent molecules were removed. Should I re-run with --box <Lx,Ly,Lz> to force a common origin at 0? (yes / no)"`
- ON FAIL, `deleted_atoms / N_B_input >= 0.50`: more than half the solvent was removed. Report the
  number and ask whether to lower `--overlap-cutoff` (allowed answers: a number in Å, or `keep`).

### 5. Check the charges

merge.py ends with the charge check (`lib/check_charges.py`, block `CHARGE CHECK` …
`VERDICT=`): every molecule and the whole system add up to a whole number, the system to 0
(`--net-charge Q` only after the user confirmed an ion system), H is positive, O and F negative.

- CHECK: `VERDICT=PASS` (exit 0), and no line starting with
  `!! WARNING: deleted B carries net charge`.
- ON FAIL, exit 10 (`VERDICT=NEED`): the system carries a whole-number charge — usually charged
  solvent molecules were deleted. Ask the printed NEED question verbatim; on yes re-run step 3 with
  `--net-charge <that charge>`.
- ON FAIL, exit 3 (`VERDICT=FAIL`): the output was renamed `merged.data.QUARANTINE`. Report the
  failed check lines verbatim; it is an input's charges that are wrong (wrong signs, missing, or a
  molecule not adding up), so run `python3 "$MOLAGENT_PKG_ROOT/lib/check_charges.py"` on each input
  to say which. Never edit charges.

### 6. Verify the written file

```bash
head -20 merged.data
grep -c "" merged.data
```

- CHECK: the header `atoms` / `bonds` / `atom types` counts equal the numbers printed on the
  `merged:` and `types:` lines of step 3, and the three box lines match the intended box.
- ON FAIL: report the mismatch; do not hand-edit the file.

### 7. Only if a third species must be added

```bash
C="$WORKDIR/<third_species_file>.data"
python3 "$SKILL_DIR/scripts/merge.py" merged.data "$C" -o merged2.data --no-autoswap
```

- The already-merged file **must** be the first positional argument, and `--no-autoswap` is
  mandatory — a merged file has a mixed atoms-per-molecule value and auto-swap would pick wrongly.
- CHECK / ON FAIL: same as steps 3–6.

## Defaults

| setting | default | override |
|---|---|---|
| overlap cutoff (whole B molecule deleted if any atom is within this of any A atom, PBC min-image) | 3.0 Å | `--overlap-cutoff <float>` |
| merged box | per-axis union: `lo = min(lo_A, lo_B)`, `hi = max(hi_A, hi_B)` | `--box Lx,Ly,Lz` (forces `lo = 0,0,0`, `hi = L`) |
| wrap both inputs into the merged box after the box is chosen | on | `--no-wrap` |
| auto-swap so the larger-molecule file becomes A | on | `--no-autoswap` |
| Velocities | always dropped | none — re-equilibrate after merging |
| output title line | `merged via python merge skill` | none |

Ordering constraint that must not be changed: the merged box is chosen **before** wrapping, and
both inputs are then wrapped into that merged box. Image flags therefore reference the merged box
dimensions. Wrapping into each input's own box instead makes LAMMPS fail with
`bond atom missing in image check`.

## Limits

- **atom_style**: only `full` (7 or 10 Atoms columns). `atomic` (5 cols) and `molecular` (6/9 cols)
  are hard-rejected — convert the file first.
- **Charge**: deleting overlapping B molecules can leave a net charge. The charge check reports it
  and stops for a decision; this skill never re-neutralizes.
- **Two files per invocation.** For three or more species, chain as in step 7.
- **Overlap deletion is one-directional**: A never loses atoms. If the user wants the *other* file
  preserved, swap the positional arguments and pass `--no-autoswap`.
- **Image flags of the inputs are trusted.** If a molecule in an input is broken across PBC and its
  `ix iy iz` are wrong/absent, it stays broken. Run the `wrap-unwrap` skill on that input first.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `NotImplementedError: triclinic box not supported (v1)` | input header has non-zero `xy xz yz` | stop; tell user to rebuild orthorhombic |
| `NotImplementedError: Only atom_style full is supported ...` | Atoms section is `atomic` / `molecular` | stop; ask user to convert to `atom_style full` |
| `ValueError: Solvent (B) box smaller than polymer (A) box in axis [...]` | B box shorter than A in ≥1 axis | regenerate solvent box with `solvent-pack`; never tile |
| `ValueError: Bond references atom ID not in Atoms section` | file written after `reset_atoms id` desynced Bonds | re-export the data file without `reset_atoms id` |
| `ValueError: Angles/Dihedrals/Impropers entry id=... references atom N not in Atoms section` | truncated or hand-edited data file | re-export the input; do not patch |
| `ValueError: empty file: <path>` | zero-byte input | check the upstream step that produced it |
| `WARN: atoms/mol ratio is <x> (close) — auto-swap may be non-deterministic` | the two systems have similar molecule sizes | step 3 CHECK 2 — re-run with `--no-autoswap`, polymer file first |
| `WARN: small box vs cutoff (L=..., cutoff=...) — using single-cell scan` | a box dimension < 3 × cutoff | result is still correct, only slower; proceed |
| `!! WARNING: deleted B carries net charge <q> e` | charged solvent molecules removed | step 5 — ask the user before proceeding |
| `VERDICT=NEED` / exit 10 | the merged system carries a whole-number charge | step 5 — ask the NEED question |
| `VERDICT=FAIL` / exit 3, `merged.data.QUARANTINE` | an input's charges are wrong | step 5 — check each input, report |
| `B mols deleted: 0` | boxes have different origins, systems do not overlap | step 4 — re-run with `--box` |
| LAMMPS reports `bond atom missing in image check` on the merged file | merge was run with `--no-wrap` | re-run the merge without `--no-wrap` |
| LAMMPS reports huge/NaN initial energy | inputs' `Pair Coeffs` use different mixing or the solvent was tiled | check `Pair Coeffs` block ordering in the merged file; never tile |
