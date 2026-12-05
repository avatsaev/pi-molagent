# lammps: an input deck by hand

Every command has its page at `https://docs.lammps.org/<command>.html`, such as `https://docs.lammps.org/read_data.html`; check each line there, for the release that `lmp -h` prints. A keyword outside this file is checked on its page before it goes into an input.

## Order of the commands

1. `units`, `atom_style`, `dimension`, `newton`, `boundary`.
2. `pair_style`, `bond_style`, `angle_style`, `dihedral_style`, `improper_style`: before `read_data` when the data file holds their Coeffs sections. A data file is read without styles only with the `nocoeff` keyword of `read_data` (`read_data.html`).
3. `read_data` (or `read_restart`); `read_dump` after it.
4. `kspace_style` after `read_data`. PPPM keeps the box shape it was defined for and stops with `ERROR: Must redefine kspace_style after changing to triclinic box` when the data file's box is triclinic (LAMMPS source `src/KSPACE/pppm.cpp`, `init()`). lammps-run writes `pair_modify`, `kspace_style` and `special_bonds` after `read_data` (`$MOLAGENT_SKILLS/lammps-run/scripts/deck.py`).
5. `neighbor`, `neigh_modify`.
6. Variables, computes, `thermo_style`.
7. Fixes: thermostat, barostat, outputs.
8. Dumps, restarts.
9. `run`.

The four parts of an input, initialization, system definition, settings and run, are described in `https://docs.lammps.org/Commands_structure.html`.

## The styles of the package's data files

forcefield-opls, merge-data, solvent-pack and lammps-run use the OPLS-AA styles. lammps-run takes them from `lammps_defaults` of molagent.json, whose built-in values are these:

```lammps
units            real
atom_style       full
dimension        3
newton           on
boundary         p p p

pair_style       lj/cut/coul/long 12.0
pair_modify      mix geometric tail yes
kspace_style     pppm 1.0e-4
bond_style       harmonic
angle_style      harmonic
improper_style   cvff
dihedral_style   nharmonic
special_bonds    lj/coul 0.0 0.0 0.5
```

- Geometric mixing and 1-4 interactions scaled by 0.5 are the OPLS-AA convention (W. L. Jorgensen, D. S. Maxwell, J. Tirado-Rives, J. Am. Chem. Soc. 118, 11225, 1996).
- `improper_style` follows the data file: the style named after `Improper Coeffs` (`Improper Coeffs  # cvff`), else 3 coefficient values cvff, 2 harmonic (lammps-run's Inputs). `read_data` compares such a comment with the style in force and warns when they differ (`read_data.html`).
- The packages these styles need are in the Check section of `$MOLAGENT_PKG_ROOT/tools/lammps.md`.

## Checklist before a run

1. Every group, variable and compute is defined before its first use.
2. Every `unfix` and `uncompute` matches an earlier `fix` or `compute`.
3. The type counts, offsets and `extra/*` keywords of `read_data` match the header lines of the data file.
4. A group by type names the types of the data file. Count the atoms of each type (atom_style full: the third column of Atoms is the type) and compare with the group:

   ```bash
   awk '/^Atoms/,/^Bonds/' state.data | awk 'NF>=7 {print $3}' | sort -n | uniq -c
   ```

   with the data file's name in place of `state.data`.
5. Several `fix ave/chunk` that share one `compute chunk/atom` induce the same time windows (Nevery, Nrepeat, Nfreq), else LAMMPS stops with an error (`compute_chunk_atom.html`).
6. A variable of more than one letter is written `${name}`: `$xx` reads the variable `x` followed by the letter x (`Commands_parse.html`).
7. With a reference input of the same kind, compare the two line by line (`diff`) and explain every difference.
8. Per-molecule radius of gyration is `compute gyration/chunk` on a `compute chunk/atom molecule`.
9. `fix restrain dihedral` holds the angle at the typed value + 180 on lammps/7Feb2024 and lammps/22Jul2025 (measured with `compute dihedral/local`), not at the typed value as `fix_restrain.html` says. To hold angle A, type `((A + 360) mod 360) - 180`: A = 60 gives -120.

## Computes per molecule and per dihedral

```lammps
compute          mol_chunks all chunk/atom molecule
compute          rg all gyration/chunk mol_chunks
compute          msd_all all msd com yes
compute          dih_prop all property/local dtype datom1 datom2 datom3 datom4
compute          dih_phi all dihedral/local phi
```

Pages: `compute_chunk_atom.html`, `compute_gyration_chunk.html`, `compute_msd.html`, `compute_property_local.html`, `compute_dihedral_local.html`.

## Outputs of a run that is continued later

| output | keyword |
|---|---|
| a dump | `dump_modify … append yes` adds the snapshots to the end of the existing file; `no` writes a new file over it (`dump_modify.html`) |
| `fix print` | `file <name>` writes a new file; `append <name>` adds to an existing one (`fix_print.html`) |
| restart files | `restart N file1 file2` writes two files in turn (`restart.html`) |
