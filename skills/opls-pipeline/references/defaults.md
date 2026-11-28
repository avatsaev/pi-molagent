# opls-pipeline: defaults

Hardcoded in the scripts unless an override is named.

| item | default | override |
|---|---|---|
| whole vs fragmented threshold | 200 atoms (`WHOLE_ATTEMPT_MAX`); at or below it the whole route is tried first | none; `scripts/08_auto_design.py`. `09_run_pipeline.sh --force-fragment` skips the whole attempt |
| fragment size target | 100–150 atoms, written into `design.json` as `size_target` | none |
| cut-selection hardcap / bridge hardcap / bridge-merge limit / preflight hardcap | 170 / 150 / 130 / 175 atoms | none; four separate values in `scripts/08_auto_design.py`, each gating a different stage |
| trusted-zone radius passed to stitch | `--R 2` (alkyl) | `09b_finalize.sh --R N`; `08_auto_design.py --R-ring-adj 3` sets the wider ring-adjacent radius at design time |
| bridge growth radius | 8 bonds by BFS, grown through a whole ring system wherever the boundary would hit an aromatic, amide or triple bond or any bond inside a ring of any size | `08_auto_design.py --radius N`; forcefield-opls's plan as the Limits of SKILL.md say |
| missing-instance policy in stitch | abort with `ABORT: <N> unresolved misses` | `09b_finalize.sh --best-available` (the deepest-trusted fragment per instance) or `--zero-fill-missing` (`references/rules.md`) |
| assembled input | `09b_finalize.sh <workdir> --assembled` skips fragment compression and stitching and only re-compresses `<workdir>/final.lmp` written by `forcefield-opls/scripts/standin.py` (needs `skeleton.data` and `design.json` in `<workdir>`) | none |
| charge model | CM1A-LBCC | none through this skill; `parameterize.sh --charge-model CM1A` only when called directly |
| BOSS geometry optimization | `-o 0`: no optimization, the input geometry is kept | none through this skill |
| LigParGen output formats requested | `lammps,boss` | none |
| fragment residue name | first character of `--resname-prefix` + 2 digits from `$RANDOM` | `--resname-prefix <NAME>` changes the first character only |
| improper style | `harmonic`, K = 86.6 kcal/mol/rad², equilibrium angle 0°, and K = 136.4 when any of the four atoms is element O | `09b_finalize.sh --improper-style cvff` keeps LigParGen's cvff (K, d = -1, n = 2) |
| VMD box | 70 Å cubic, 90/90/90 | none; in the `09b_finalize.sh` calls to the VMD wrappers |
| VMD topology perception | `topo retypebonds` / `guessangles` / `guessdihedrals` / `guessimpropers tolerance 180` | none |
| polymer N-mer length | 3 monomers when the file name matches `_H=<int>_T=<int>.mol2` | `--n-monomers N`, or `--no-polymer-auto` to skip the build |
| polymer build attempts | 6 in fixed order: iso/30°, iso/60°, syn/180°, atac/30° seed 7, atac/60° seed 7, atac/30° seed 17; regio `ht`, bond length 1.54 Å; the first with 0 atom pairs closer than 0.9 Å wins | none; `scripts/09_run_pipeline.sh`. The last fallback is an RDKit embedding job through the scheduler |
| whole-attempt wait inside Phase A | 480 polls × 5 s (40 min), or 60 s after the job left the queue; without a `DONE` marker by then the driver exits 7 | none |
| stitch coefficient tolerance | 1e-6 | `12_stitch_v2.py --tolerance` (not exposed by the drivers) |
| charge-sum sanity gate (step 8) | \|Σq\| ≤ 0.5 e, a transfer-sanity check only, not a physical requirement | none |
