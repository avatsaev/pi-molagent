---
name: traj-msd
description: Mean-squared displacement and diffusion coefficient of the molecules in a trajectory - of the centres of mass (or of the atoms) over every time origin, from a LAMMPS text dump, xyz, extended xyz, gro, multi-model pdb, or xtc, trr, dcd through MDAnalysis, followed across the box walls; the diffusion coefficient from a straight-line fit where the motion is diffusive, in A2/ps, cm2/s and m2/s. Use when the user asks for MSD, mean-squared displacement, diffusion coefficient, self-diffusion, mobility, or whether the molecules move or are caged.
metadata:
  requires: numpy
---

# traj-msd

Writes `<outdir>/msd.csv` and prints the diffusion coefficient with its error, the fit window and alpha, the log-log slope that says whether the motion there is diffusive.

## Inputs

| input | from | default |
|---|---|---|
| `<trajectory>`: `.lammpstrj` or `.dump`, `.xyz`, `.extxyz`, `.gro`, `.pdb`, gzipped or not; `.xtc`, `.trr`, `.dcd`, `.nc` through MDAnalysis (`tools/mdanalysis.md`), with `<topology>`, frames evenly spaced in time | file | — |
| `<outdir>` | user | — |
| `<dt>` and its unit: the time of one step, the `timestep` of the LAMMPS input in the unit of its `units` (`real`: fs, `metal`: ps); the user when there is no input file | file | a gro: its `t=` in ps, no `<dt>` |
| `<topology>`: the LAMMPS data file of the run (bonds, molecules, masses), or a mol2 or pdb with the same atoms in order | file | bonds from the distances, masses of the elements; a dump without an `element` or `mass` column needs it |
| molecules or atoms; which molecules | user | the centres of mass of all molecules |
| `<python>`: the Python that runs the script, with numpy | config | what `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` prints: `binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3` |

## Steps

1. Find `<dt>`: the `timestep` line of the run's LAMMPS input and its `units` line. Not found: ask the user and wait.
2. Run:

   ```bash
   <python> $MOLAGENT_SKILLS/traj-msd/scripts/msd.py <trajectory> -o <outdir> --dt <dt> --time-unit fs --topology <topology>
   ```

   Add `--min-atoms <n>` or `--mols <a,b>` for some molecules, `--atoms` for the atoms' own MSD, `--first <i> --last <j> --every <k>` for some frames.
3. Report `TIME`, `FIT` with alpha, and `D` with its error and unit; then the verdict.

## Results

| printed | next action |
|---|---|
| `TRAJECTORY <file>: <f> frames, <a> atoms, <n> molecules\|atoms (<source of the bonds>)` | report |
| `TIME <dt> ps between frames, longest lag <t> ps; system centre of mass moved <d> A (taken out\|kept)` | report; the whole system's drift is taken out unless `--keep-drift` |
| `FIT lags <a>..<b> ps (<n> points): alpha <x>` | the fit window and the log-log slope there: 1 diffusive, below caged or too short, 2 ballistic |
| `D <v> A2/ps = <v> cm2/s = <v> m2/s, error <e> A2/ps (<g> groups of molecules); Dx … Dy … Dz …` | report; the error is the spread of D over 5 groups of the molecules, `nan` with fewer than 5 |
| `WARNING: an atom moved <f> of the box between two frames …` | the MSD is wrong: frames closer in time are needed |
| `NOTE: alpha <x> is not within 0.1 of 1 …` | tell the user D is not a diffusion coefficient yet: a longer run, or a later `--fit` window |
| `VERDICT=PASS` (exit 0) | report D |
| `VERDICT=DOUBT` (exit 3) | as the NOTE |
| `STATE=NEEDS_INPUT` and `NEED: …` (exit 10) | ask the user for what the NEED names: `<dt>`, the topology, a Python with numpy, or a text trajectory |
| `ERROR: the frames are not evenly spaced in time …` (exit 1) | pick a part that is, with `--first`, `--last`, `--every` |
| `ERROR: <n> frames; the MSD needs at least 10`, `ERROR: the fit window holds …` (exit 2) | more frames, or a wider `--fit` |
| another `ERROR: …` (exit 1 or 2) | report it |

## Options

| option | default | meaning |
|---|---|---|
| `--dt <x>`, `--time-unit fs\|ps\|ns` | none, `fs` | the time of one step of a LAMMPS dump; for frames without a time (xyz, dcd): the time between two frames of the file; gro, xtc, trr and nc frames take their own time |
| `--topology <file>`, `--box <lx,ly,lz>` | none | as Inputs; the box of frames that have none |
| `--atoms` | off | the MSD of each atom instead of each molecule's centre of mass |
| `--min-atoms <n>`, `--mols <a,b>` | `1`, all | which molecules, numbered from 1 in the order of their first atom |
| `--fit <a,b>` | `0.1,0.5` | the fit window, as fractions of the longest lag |
| `--keep-drift` | off | keep the motion of the whole system's centre of mass |
| `--first <i>`, `--last <j>`, `--every <k>` | `1`, the last, `1` | the frames read |

## Outputs

| file | content |
|---|---|
| `<outdir>/msd.csv` | `lag_frames,time_ps,msd_A2,msd_x,msd_y,msd_z,origins`: the MSD per lag, averaged over every origin and molecule |

D = slope / 6 of the MSD over the fit window (slope / 2 per axis). 1 A2/ps = 1e-4 cm2/s = 1e-8 m2/s.

## Limits

| cannot do | use instead |
|---|---|
| the finite-size correction of D (it grows with the box) | — |
| frames unevenly spaced in time (a log-spaced dump) | — |
| a triclinic box | — |
