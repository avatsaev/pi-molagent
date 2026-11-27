# opls-pipeline: charges from an N-mer Gaussian log

dft-charges-v2 does this for new work: it picks the oligomer length, makes three charge sets (interior, head-terminal, tail-terminal) normalized so a chain of any length is exactly neutral, and records their provenance. `07_charges_from_log.py` stays for reproducing older runs; it writes a single `.lmp` at one chain length.

It applies to a Gaussian log whose atom count differs from `final.lmp`'s: an N-mer log whose charges go onto one repeat unit. For a log of the same molecule, dft-charges-v2 maps the charges directly.

```bash
cd <workdir> && python3 $MOLAGENT_PKG_ROOT/skills/opls-pipeline/scripts/07_charges_from_log.py final.lmp <gaussian_log> final.cm5.lmp --middle-unit <n_units> <unit> && python3 $MOLAGENT_PKG_ROOT/lib/check_charges.py final.cm5.lmp
```

`--middle-unit <n_units> <unit>` matches one unit of the log's graph onto the data file: for a 3-mer log donating its charges to the middle unit, `--middle-unit 3 2`. Leave the flag out when the log and `final.lmp` describe the same molecule.

The result is usable when `final.cm5.lmp` exists, the script printed no unmatched-atom count and the charge check printed `VERDICT=PASS`. Unmatched atoms or a failed graph match: stop, keep `final.lmp` (CM1A-LBCC) as the deliverable, and report that the log's connectivity does not match the data file.
