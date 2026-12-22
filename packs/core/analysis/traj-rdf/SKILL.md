---
name: traj-rdf
description: Radial distribution function g(r) and coordination number between two groups of atoms in a trajectory - groups by element or LAMMPS type, over the frames of a LAMMPS text dump, xyz, extended xyz, gro, multi-model pdb, or xtc, trr, dcd through MDAnalysis, by the minimum image, with the running coordination number, the first peak, the first minimum and the coordination number there; pairs within a molecule can be left out. Use when the user asks for an RDF, g(r), pair correlation, solvation shell, coordination number, how many neighbours, or the structure of a liquid or melt.
metadata:
  requires: numpy
---

# traj-rdf

Writes `<outdir>/rdf.csv` and prints the first peak of g(r), the first minimum after it, and the coordination number n(r) at that minimum.

## Inputs

| input | from | default |
|---|---|---|
| `<trajectory>`: `.lammpstrj` or `.dump`, `.xyz`, `.extxyz`, `.gro`, `.pdb`, gzipped or not; `.xtc`, `.trr`, `.dcd`, `.nc` through MDAnalysis (`tools/mdanalysis.md`), with `<topology>` | file | — |
| `<outdir>` | user | — |
| `<a>`, `<b>`: the centre and the neighbour atoms, elements (`O,N`) or types (`type:2`) | user | every atom |
| pairs within a molecule left out or kept | user | kept |
| `<topology>`: the LAMMPS data file of the run, or a mol2 or pdb with the same atoms in order | file | needed only to leave out pairs within a molecule |
| `<python>`: the Python that runs the script, with numpy | config | what `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` prints: `binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3` |

## Steps

1. Run:

   ```bash
   <python> $MOLAGENT_SKILLS/traj-rdf/scripts/rdf.py <trajectory> -o <outdir> --a <a> --b <b>
   ```

   Pairs between molecules only (hydrogen bonds, a solvation shell around a molecule): add `--inter --topology <topology>`. A dump without an `element` column names its atoms by type: `type:<n>`, the types and masses in the data file's `Masses`. Add `--first <i> --last <j> --every <k>` for some frames, `--bin <dr>` or `--rmax <r>` to change the grid.
2. Report the `TRAJECTORY` line, `PEAK`, `MINIMUM` with the coordination number, and `TAIL`.

## Results

| printed | next action |
|---|---|
| `TRAJECTORY <file>: <f> frames, <na> A atoms, <nb> B atoms…, mean volume <v> A3` | report |
| `PEAK r <r> A, g <g>` | the first maximum of g above 1 |
| `PEAK none: …` | no shell is denser than the average: report |
| `MINIMUM r <r> A, g <g>; coordination number n(r) there <n>` | report: `<n>` B atoms around each A atom within the first shell |
| `MINIMUM none before <rmax> A` | the first shell does not close within the range: report |
| `TAIL g over the last fifth of the range: <x>` | near 1 for a liquid; far from 1: too few frames, or a structure larger than the box |
| `STATE=DONE` (exit 0) | step 2 |
| `STATE=NEEDS_INPUT` and `NEED: …` (exit 10) | ask the user for what the NEED names: the topology, a Python with numpy, or a text trajectory |
| `ERROR: no atom is <token>; the elements are …, the types …` (exit 2) | pick `<a>` and `<b>` from the elements or types printed |
| `ERROR: frame <k>: rmax <r> A is more than half the box side …` (exit 1) | a smaller `--rmax`: the box shrank below it |
| `ERROR: … TRICLINIC …` (exit 1) | tell the user only boxes with right angles are taken |
| another `ERROR: …` (exit 1 or 2) | report it |

## Options

| option | default | meaning |
|---|---|---|
| `--a <sel>`, `--b <sel>` | every atom | elements or `type:<n>`, comma-separated |
| `--inter` | off | leave out pairs within one molecule; needs the molecules (`--topology`, or a file with elements) |
| `--topology <file>`, `--box <lx,ly,lz>` | none | as Inputs; the box of frames that have none |
| `--rmax <r>` | half the shortest box side of frame 1 | the range, angstrom |
| `--bin <dr>` | `0.05` | the shell width, angstrom |
| `--first <i>`, `--last <j>`, `--every <k>` | `1`, the last, `1` | the frames read |

## Outputs

| file | content |
|---|---|
| `<outdir>/rdf.csv` | `r_A,g,n_r`: the shell centre, g(r), and the mean count of B atoms within the shell's outer edge |

g(r) is the count of pairs in a shell over what the mean B density would give: the B atoms an A atom can pair with (less itself, and with `--inter` less its own molecule's) over the mean volume. It tends to 1 at long range.

## Limits

| cannot do | use instead |
|---|---|
| a triclinic box | — |
| groups by residue or molecule name, or centres of mass | — |
| a structure factor S(q) | — |
