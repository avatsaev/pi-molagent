# ligpargen-from-mol: a LigParGen run that is not clean

Read what step 4 or 5 printed, then, for a run that reached it, what step 6 printed. Act on the first row that matches.

| step 4, 5 or 6 shows | next action |
|---|---|
| `ERROR: apptainer/singularity not found on node` | report the node and `binaries.apptainer`; ask the user for the runtime's path |
| `FATAL:` (such as `container creation failed`), or a bind or permission error | report it: the container binds the top-level folder of `<outdir>`, of the input and of `ligpargen.boss_dir`, `ligpargen.src_dir` and `ligpargen.conda_python` |
| `Explicit valence for atom`, in a run with `--smiles` | ask the user, with the error line: submit again with `--input <input>` in place of `--smiles`, or stop. On `--input`, run step 4 with it. A `smiles:` input has no file: ask for a structure file and start again at step 1 |
| `AttributeError: 'NoneType' object has no attribute 'group'` and `WARN: no *.lammps.lmp produced` | BOSS returned nothing, as it does for a molecule too large for it: submit nothing again; use forcefield-opls |
| any other error line, a `WARN: no <glob> produced` line, or a missing or empty file | quote those lines to the user and ask; submit nothing again |
| `<n> atoms` other than `N_ATOMS` | LigParGen read another molecule: STOP. After `--input` (such as a file without its H), ask the user: submit again with `--smiles "<use_smiles>"`, or give a file with all its H. After `--smiles`, quote both counts to the user and ask |
| `AUTO DETECTED CHARGE: <q>` (step 6) with `<q>` other than `USE_CHARGE` | LigParGen parameterized another net charge: STOP. After `--smiles`: for a file input, ask the user whether to run step 4 again with `--input <input>`; for a `smiles:` input, ask for a structure file and start again at step 1. After `--input`, quote `<q>` and `USE_CHARGE` to the user and ask |
| `3D coordinates generated with PYBEL` (step 6) | the geometry is a random OpenBabel build: another run gives other coordinates and charges. Tell the user; for a file input, ask: keep it, or run step 4 again with `--input <input>`, at the file's geometry |
