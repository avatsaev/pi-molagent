# lammps: command line, packages, GPU, KOKKOS, PLUMED, Colvars

Jobs are written by the skills: lammps-run writes and submits its own `job.sh`; solvent-pack and the
dihedral-fit-pipeline submit theirs. Each takes the scheduler values from `runner.*` of molagent.json and LAMMPS from
`binaries.lammps` after `binaries.lammps_module` is loaded, else `binaries.lammps_fallback`.

## Command-line switches

From `https://docs.lammps.org/Run_options.html`:

| switch | meaning |
|---|---|
| `-in <file>` | the input script |
| `-log <file>` | the log file; without it `log.lammps` |
| `-sf <style>` (`-suffix`) | use the `gpu`, `intel`, `kk`, `omp` or `opt` variant of each style that has one |
| `-pk <style> <args>` (`-package`) | the `package` command with these arguments, as at the top of the input |
| `-k on …` (`-kokkos`) | turn KOKKOS on, with its devices and threads |
| `-h` | the help text: the version, and the packages and styles built into this executable |

## Packages

A style or fix of a package works only in a build with that package; `lmp -h` lists them. LAMMPS stops at its line with `Unrecognized … style`.

| input needs | package |
|---|---|
| `fix plumed` | PLUMED (`fix_plumed.html`) |
| `fix colvars` | COLVARS (`fix_colvars.html`) |
| `-sf gpu` | GPU |
| `-k on` with `-sf kk` | KOKKOS |

When the build of `binaries.lammps` lacks a package, ask the user for a build that has it; its path goes to `binaries.lammps_fallback` or `binaries.lammps` (`$MOLAGENT_PKG_ROOT/tools/lammps.md`).

## GPU package

The GPU variants run only with `-sf gpu` (or the `suffix` and `package gpu` commands in the input); without them every style runs on the CPU. Some builds with the GPU package stop at start on a node without a GPU (`Cuda driver error 100`, the Check section of `tools/lammps.md`). A GPU run asks for a partition whose `cluster.partitions` entry has a `gpu_limit` above 0, and for a GPU.

Switches of a GPU run: `-sf gpu -pk gpu 1 binsize 12.0 pair/only off`, with `-in` and `-log` as above. `binsize` is the bin size of the neighbor lists built on the GPU; `pair/only` decides whether the suffix applies to every style that has a GPU variant (`package.html`).

## KOKKOS

Switches of a KOKKOS run on one GPU: `-k on g 1 -sf kk` and `-pk kokkos newton on neigh half gpu/aware off` (`package.html`, `Speed_kokkos.html`). With OpenMP threads, set `export OMP_PROC_BIND=spread; export OMP_PLACES=threads` (`Speed_kokkos.html`).

## PLUMED

`plumed.dat` must begin with `UNITS LENGTH=A ENERGY=kcal/mol TIME=fs` for `units real`. PLUMED reads its input in nm, kJ/mol and ps without a `UNITS` line, whatever the LAMMPS units are, and the line must stand at the beginning of the file (`https://www.plumed.org/doc-v2.9/user-doc/html/_u_n_i_t_s.html`). One `fix plumed` at a time (`fix_plumed.html`).

## Colvars

```lammps
fix col all colvars colvars.in
```

`colvars.in` defines the collective variables and their biases, such as `harmonicWalls` with `lowerWalls` on the distance of the centres of mass of two chains. The bias energy is left out of the potential energy of the thermo output unless `fix_modify <fix_id> energy yes` is set; the default is `energy no` (`fix_colvars.html`). Each Colvars keyword is checked in the Colvars manual, `https://colvars.github.io/master/colvars-refman-lammps.html`.
