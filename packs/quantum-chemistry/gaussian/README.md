# Gaussian

Molecular quantum chemistry with Gaussian 16. Each skill of this pack writes inputs or reads logs; none starts Gaussian itself. This file holds the Gaussian knowledge for what no skill does: whether Gaussian is set up, how the jobs run, an input by hand, a failed job.

A task of several jobs: `references/workflows.md`. Hirshfeld-CM5 charges written into a force field: the pack force-fields of the field molecular-dynamics.

## Is Gaussian set up

Tell whether Gaussian is set up. Gaussian runs only inside batch jobs: the gaussian-* skills read ready on every machine (they need Python 3; RDKit only for a SMILES, matplotlib only for plots), and `/molagent:doctor` may show `gaussian` as not found where pi runs. The jobs load `binaries.gaussian_module` and start `binaries.gaussian`; read both:

```bash
python3 -c 'import json, os; b = json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("binaries", {}); print("binaries.gaussian_module =", b.get("gaussian_module")); print("binaries.gaussian =", b.get("gaussian"))'
```

An empty module means the jobs load none: then `g16` must be on the jobs' PATH. When that is unknown, tell the user, name the keys and the routes of `$MOLAGENT_PKG_ROOT/tools/gaussian.md` (sections Find, Install and Config), and wait. Gaussian is licensed. The `check:` line of that file reads `l1.exe` beside `g16` and starts no Gaussian job; it runs where the module loads, as a short batch job after the user's yes when the module system exists only on the compute nodes.

## How the jobs run

Each gaussian-* skill writes inputs and starts no Gaussian. Each input runs as a batch job of site.json's `runner.*` keys, submitted through `$MOLAGENT_PKG_ROOT/lib/molagent_runner.py`, with Gaussian from `binaries.gaussian` and `GAUSS_SCRDIR` from `cluster.scratch_dir`, as gaussian-scan's step 11 says. dft-charges-v2 and dihedral-fit-pipeline submit their own Gaussian jobs. The job asks for the cores of `%nprocshared` on one node and memory above `%mem` (`references/inputs.md`).

## An input by hand

For an input written or changed by hand: start from the user's own finished input of the same kind; copy its route and `IOp` settings word for word. The method and the basis come from the user: ask when they are not given, and wait. Check every section with `references/inputs.md`, show the user the input and wait for a yes before it runs. Report the files written or changed; then stop.

## A failed job or a doubtful result

For a failed job, or a doubtful result: gaussian-diagnose on its log; it names the cause and the skill of the next step.

## Messages

| printed | next action |
|---|---|
| `binaries.gaussian_module = <module>` (Is Gaussian set up) | the jobs load that module; the check of `tools/gaussian.md` confirms it |
| `binaries.gaussian_module = None` (Is Gaussian set up) | ask the user for the module, the path of `g16`, or whether Gaussian is not available (`tools/gaussian.md`) |
| `Gaussian 16` from the check line (Is Gaussian set up) | the Gaussian files are there and readable; the licence shows in the first real job |
| `Permission denied` on `l1.exe` or `g16` | this user may not read the Gaussian files: the site's licence group (`tools/gaussian.md`, Install) |
| `g16: command not found` in a job | the module is not loaded or `binaries.gaussian_module` names no module of this site; ask the user |
| a job that stops at once naming the scratch folder | `GAUSS_SCRDIR` is missing or not writable: the user corrects `cluster.scratch_dir` |
| `Error termination`, no ending, or an unconverged optimization (A failed job or a doubtful result) | gaussian-diagnose |

## Not covered

| cannot do | use instead |
|---|---|
| run Gaussian, check a licence | the user's batch job |
| install Gaussian | the site's help desk or Gaussian, Inc. (`tools/gaussian.md`) |
| periodic DFT (VASP, CP2K) | none yet |
| choose a method or a basis for the user | the user |

<the skills of this pack, with what each does, added by molagent when this file is read>
