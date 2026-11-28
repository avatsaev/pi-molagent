# opls-pipeline: checks of the result

## Step 5: LigParGen output of each fragment

Each fragment prints `atoms=<n>` with `<n>` greater than 0; for the whole route `<n>` equals the atom count of the structure (`N_STRUCT`, below). A fragment whose `.lammps.lmp` never appears is skipped by Phase B and leaves coefficient gaps.

The structure and its atom count, from `design.json`:

```bash
cd <workdir> && python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(" ".join(f["name"] for f in d["fragments"]), d["input_mol2"])' design.json && awk '/@<TRIPOS>MOLECULE/{getline; getline; print "N_STRUCT="$1; exit}' "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["input_mol2"])' design.json)"
```

A design of one fragment named `whole` with `N_STRUCT` above 200: stop and report; the design and the structure disagree.

## Step 7: `final.lmp`

```bash
cd <workdir> && awk '/^[[:space:]]*[0-9]+[[:space:]]+atoms/{print "FINAL_ATOMS="$1; exit}' final.lmp && for s in "Masses" "Pair Coeffs" "Bond Coeffs" "Angle Coeffs" "Dihedral Coeffs" "Improper Coeffs" "Atoms" "Bonds" "Angles" "Dihedrals" "Impropers"; do printf '%s=%s\n' "$s" "$(grep -cE "^[[:space:]]*$s([[:space:]]|#|$)" final.lmp)"; done && awk '/^[[:space:]]*Masses/{s=1;next} /^[[:space:]]*Atoms/{s=0} s&&NF>=2{print $2}' final.lmp | sort -u | head -20; grep -E '^# 17_fix_improper_centers' fix_imp.log; grep -E '^impropers:' dedupe_imp.log; ls -1 final.lmp.MISSES.txt 2>/dev/null || echo "NO_MISSES_FILE"
```

VMD/TopoTools writes six of the eleven section headers with a leading space (` Masses`, ` Atoms # full`, ` Bonds`, ` Angles`, ` Dihedrals`, ` Impropers`), so every pattern above allows leading whitespace; a pattern anchored at `^` without it counts 0 for all six on a good file.

| check | must print | otherwise |
|---|---|---|
| atom count | `FINAL_ATOMS=` equal to `N_STRUCT` | stop and report: the structure and the force field disagree; the file goes to nobody |
| sections | each of the 11 names with count `1` | a `Coeffs` section with `0`: read `apply_ff.log` (whole route) or `stitch.log` (fragmented route), then `references/failures.md` |
| masses | no mass exactly `12.000`; carbon `12.011` | the mass fix did not apply: read `fix_masses.log` |
| improper centres | `# 17_fix_improper_centers: <total> impropers, <fixed> reordered, ...` in `fix_imp.log` | read `fix_imp.log` |
| improper types | an `impropers:` summary line in `dedupe_imp.log` | read `dedupe_imp.log` |
| missed instances | `NO_MISSES_FILE` | open `final.lmp.MISSES.txt` and report every listed instance to the user as physically meaningless before they run anything |

## Step 8: charges

`lib/check_charges.py` checks that the molecule adds up to a whole number within 0.001 e and to 0 (`--net-charge <q>` only for an ion the user confirmed), that every H is positive and every O and F negative. It prints one line per check and `VERDICT=`.

| printed | next action |
|---|---|
| `VERDICT=FAIL`, and the only failed lines are `molecule totals`, `system total` or both, by at most 0.5 e | the per-fragment CM1A-LBCC leftover. Ask: "final.lmp adds up to <total> e instead of 0. Spread the leftover evenly over all atoms so it is exactly neutral? (yes / no)". Yes: run the command below, then step 8 again. No: the charges are not usable as they are |
| `VERDICT=FAIL`, and the only failed lines are `molecule totals`, `system total` or both, by more than 0.5 e | atoms went unmatched in the stitch: report it; no spreading |
| `VERDICT=FAIL` with a failed `signs` or `charges present` line | the charges were not applied or landed on the wrong atoms: report the failed lines and `fix_charges.log` (whole route) or `stitch.log` (fragmented route); the charges are not usable |
| `VERDICT=NEED` and `NEED:` lines | ask the NEED with its options |

The leftover spread over all atoms, in both files:

```bash
python3 $MOLAGENT_PKG_ROOT/lib/spread_charge.py <workdir>/final.lmp <workdir>/final.mol2
```
