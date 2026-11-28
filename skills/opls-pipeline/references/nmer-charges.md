# opls-pipeline: charges from an N-mer Gaussian log

dft-charges-v2 does this for new work: it picks the oligomer length, makes three charge sets (interior, head-terminal, tail-terminal) normalized so a chain of any length is exactly neutral, and records their provenance. `07_charges_from_log.py` reproduces older runs; it writes a single `.lmp` at one chain length.

It applies to a Gaussian log whose atom count differs from `final.lmp`'s: an N-mer log whose charges go onto one repeat unit. For a log of the same molecule, dft-charges-v2 maps the charges directly.

```bash
cd <workdir> && python3 $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/07_charges_from_log.py final.lmp <gaussian_log> final.cm5.lmp --middle-unit <n_units> <unit>; e=$?; echo "CHARGES_EXIT=$e"; [ $e -eq 0 ] && python3 $MOLAGENT_PKG_ROOT/lib/check_charges.py final.cm5.lmp
```

`--middle-unit <n_units> <unit>` matches one unit of the log's graph onto the data file: for a 3-mer log donating its charges to the middle unit, `--middle-unit 3 2`. Leave the flag out when the log and `final.lmp` describe the same molecule.

The result is usable when `CHARGES_EXIT=0`, `final.cm5.lmp` exists, the script printed no unmatched-atom count and the charge check printed `VERDICT=PASS`.

| printed | next action |
|---|---|
| `CHARGES_EXIT=1` and `ERROR: no CM5 header in <log>`, `ERROR: malformed CM5 row`, `ERROR: no Standard/Input orientation block in log`, `ERROR: CM5 N=<n> != geometry N=<m>` or `ERROR: CM5/geometry element mismatch at <i>` | the file is not a finished Gaussian run with CM5 charges: ask the user for that log |
| `CHARGES_EXIT=1` and `ERROR: no atoms parsed from <lmp>` | the first argument is not a LAMMPS data file: use `final.lmp` |
| unmatched atoms, or `CHARGES_EXIT=1` and `ERROR: log has <n> atoms, not divisible by <n_units> units`, `ERROR: coord_align_match failed for polymer unit` or `ERROR: both graph-iso and coord_align_match failed` | stop, keep `final.lmp` (CM1A-LBCC) as the deliverable, and report that the log's connectivity does not match the data file |
| `CHARGES_EXIT=2` and `usage:` | correct the command |
