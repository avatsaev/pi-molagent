# gaussian: an input by hand

The keywords have their pages at `https://gaussian.com/<keyword>/`, such as `https://gaussian.com/opt/`; check each keyword of a route there.

## Sections of an input

From `https://gaussian.com/input/`:

1. Link 0 lines, each starting with `%`.
2. The route section, lines starting with `#` (`#P` for additional output, `https://gaussian.com/route/`), ended by a blank line.
3. The title, ended by a blank line.
4. The charge and multiplicity line, then the molecule specification, ended by a blank line.
5. Further sections the route asks for (ModRedundant lines, a Gen or GenECP basis, SCRF Read input), each ended by a blank line.

The file ends with an empty last line, as every gaussian-* skill writes it. A comment begins with `!`, anywhere on a line; a `#` after a Link 0 line is no comment.

## Link 0 lines

From `https://gaussian.com/link0/`:

| line | meaning |
|---|---|
| `%chk=<file>.chk` | the checkpoint file of this job |
| `%oldchk=<file>.chk` | a checkpoint copied into the one of `%chk` at the start of the job step |
| `%mem=<n>GB` | the dynamic memory; KB, MB, GB, TB or words; 800 MB without the line |
| `%nprocshared=<n>` | the cores of one node, shared memory |

The batch job asks for at least the cores of `%nprocshared` on one node, and for more memory than `%mem`. More memory than the node has gives very poor performance (`https://gaussian.com/running/`); a job over its memory request is stopped by the scheduler.

## Restart from a checkpoint

```
%oldchk=previous.chk
%chk=new.chk
%nprocshared=32
%mem=50GB
#p <route> Geom=Checkpoint Guess=Read
```

After the route: a blank line, the title, a blank line, and the charge and multiplicity line. `Geom=Checkpoint` reads the molecule from the checkpoint and only the charge and multiplicity from the input; `Geom=AllCheck` reads the title, charge and multiplicity too (`https://gaussian.com/geom/`). gaussian-sp writes such an input from a `.chk`. A geometry optimization that stopped continues with `Opt=Restart` and its checkpoint as `%chk`; its route holds the `Opt` keyword only (`https://gaussian.com/opt/`); gaussian-restart writes it, and the restarts of other failures.

## A scan line

A relaxed scan of the dihedral 2-5-6-9, 36 steps of 10 degrees, with `Opt=ModRedundant` in the route; the line goes after the molecule specification and its blank line:

```
D 2 5 6 9 S 36 10.000
```

`S` increments the coordinate by the step size, the number of steps times: 37 points with the start (`https://gaussian.com/opt/`). The step size is a real number: an integer stops the ModRedundant reader with `Wanted a floating point number as input.` (gaussian-scan, `scan_workflow.py`). gaussian-scan writes these lines.

## In the log

| text | meaning |
|---|---|
| `SCF Done:` | the SCF energy of each geometry |
| `Optimization completed` | an optimization converged; in a relaxed scan, once per point |
| `Normal termination of Gaussian` | the job step ended without error |
| `Error termination` | the job stopped; the lines before it name the link that failed; gaussian-diagnose names the cause |

gaussian-parse-output reads these, the last geometry of the log and every other value.
