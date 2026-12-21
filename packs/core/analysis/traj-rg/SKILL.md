---
name: traj-rg
description: Radius of gyration (mass-weighted) and end-to-end distance of each molecule in each frame of a trajectory - LAMMPS text dump, xyz, extended xyz, gro, multi-model pdb, or xtc, trr, dcd through MDAnalysis - with each molecule made whole across the box walls; the mean per molecule size and a per-frame series for an equilibration check. Use when the user asks for Rg, radius of gyration, chain size, end-to-end distance, how extended or collapsed the chains are, or whether the chain size has settled.
---

# traj-rg

Writes `<outdir>/rg.csv` and `<outdir>/rg_frames.csv` and prints, per molecule size, the mean Rg with its error, `<Rg²>`, `<Ree²>` and their ratio.

## Inputs

| input | from | default |
|---|---|---|
| `<trajectory>`: `.lammpstrj` or `.dump`, `.xyz`, `.extxyz`, `.gro`, `.pdb`, gzipped or not; `.xtc`, `.trr`, `.dcd`, `.nc` through MDAnalysis (`tools/mdanalysis.md`), with `<topology>` | file | — |
| `<outdir>` | user | — |
| `<python>`: the Python that runs the script; for a binary trajectory, one with MDAnalysis | config | `python3`; for a binary trajectory what `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` prints: `binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3` |
| `<topology>`: the LAMMPS data file of the run (bonds, molecules, masses), or a mol2 or pdb with the same atoms in order | file | the bonds from the distances of frame 1, the masses of the elements; a dump without an `element` or `mass` column needs it |
| the molecules: all, a size, or numbers | user | every molecule of at least 2 atoms |
| the frames | user | all |

## Steps

1. Run:

   ```bash
   <python> $MOLAGENT_SKILLS/traj-rg/scripts/rg.py <trajectory> -o <outdir> --topology <topology>
   ```

   Add `--min-atoms <n>` to leave out the solvent (molecules smaller than the chains), `--mols <a,b>` for some molecules, `--first <i> --last <j> --every <k>` for some frames.
2. Report the `TRAJECTORY` line and each `SIZE` line: Rg with its error, `<Ree²>/<Rg²>` (6 for an ideal chain, 12 for a rod).
3. The user asks whether the chain size has settled: equilibration-check on `<outdir>/rg_frames.csv` with `--columns rg_<n>`.

## Results

| printed | next action |
|---|---|
| `TRAJECTORY <file>: <f> frames, <a> atoms, <m> molecules (<source of the bonds>)` | report; `<m>` other than the molecules the user expects: the bonds are wrong, give `--topology` |
| `SIZE <n> atoms: <k> molecules, Rg <mean> +- <sem> A …` | step 2; `<sem>` is over the molecules' time averages, `nan` for one molecule |
| `STATE=DONE` (exit 0) | step 2 |
| `STATE=NEEDS_INPUT` and `NEED: …` (exit 10) | ask the user for what the NEED names; a binary trajectory without MDAnalysis: as the NEED says |
| `ERROR: no molecule …` (exit 2) | the numbers or the size match no molecule: report how many there are |
| `ERROR: frame <k>: …` (exit 1) | report it: the atoms change between frames, or a frame cannot be read |
| `ERROR: … TRICLINIC …` (exit 1) | tell the user only boxes with right angles are taken |
| `ERROR: …` (exit 1 or 2) | report it |

## Options

| option | default | meaning |
|---|---|---|
| `--topology <file>` | none | as Inputs |
| `--box <lx,ly,lz>` | none | the box of frames that have none (an xyz without `Lattice=`) |
| `--min-atoms <n>` | `2` | leave out molecules of fewer atoms |
| `--mols <a,b>` | all | molecule numbers, from 1 in the order of their first atom |
| `--first <i>`, `--last <j>`, `--every <k>` | `1`, the last, `1` | the frames read |

## Outputs

| file | content |
|---|---|
| `<outdir>/rg.csv` | `frame,step,mol,atoms,rg,ree` per molecule and frame, angstrom |
| `<outdir>/rg_frames.csv` | per frame, for each molecule size `n`: `rg_<n>`, `ree_<n>`, `ree2_<n>`, the means over the molecules |

Rg is weighted by mass. Ree joins the two heavy atoms (mass above 1.5) farthest apart along the bonds: the chain ends of a linear chain. Positions in angstrom; a gro is read from nm.

## Limits

| cannot do | use instead |
|---|---|
| a triclinic box | — |
| a molecule longer than half the box along a wall it crosses | — |
| Rg of a group of atoms that is not a molecule | — |
| judge whether Rg has settled | equilibration-check on `rg_frames.csv` |
