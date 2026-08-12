---
name: ligpargen-from-mol
description: INTERNAL — called by the forcefield-opls skill. Do not invoke directly and do not offer it to the user; for any request about OPLS, OPLS-AA, LigParGen, force fields, parameterizing a molecule or making a LAMMPS data file, use forcefield-opls instead, which calls this. Runs one LigParGen v2.1 + BOSS 5.1 job for a single molecule of ~200 atoms or fewer and copies the requested force-field format(s) out.
---

# ligpargen-from-mol

Produces OPLS-AA parameters for one whole molecule: `<outdir>/<name>.lammps.lmp`
(plus any other requested format) with CM1A-LBCC charges, at the input geometry,
written by a scheduler job. Also writes an identity record of the molecule that
was actually parameterized.

## When to use

- The user wants OPLS-AA parameters for a single solvent, small drug, monomer or
  dimer-sized molecule of **≤ 200 atoms, hydrogens included**.
- Do NOT use when the molecule has **> 200 atoms** → hand off to
  `opls-pipeline` (fragment, parameterize each fragment, stitch back).
- Do NOT use to replace the CM1A-LBCC charges with DFT/CM5 charges → run this
  skill first, then `dft-charges`.
- Do NOT use to build a periodic box or a multi-molecule system → parameterize
  the single molecule here, then `solvent-pack` / `merge-data`.
- Do NOT use to count rings, atoms or sidechains of an input structure →
  `structure-analyze`.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| package root + effective config | `$MOLAGENT_PKG_ROOT`, `$MOLAGENT_EFFECTIVE_CONFIG` (env, not config keys) | both scripts abort with `:?` guards if unset; set by the molagent extension |
| BOSS container, BOSS dir, LigParGen source, conda python | `ligpargen.container`, `ligpargen.boss_dir`, `ligpargen.src_dir`, `ligpargen.conda_python` | `lib/resolve_ligpargen.sh`, called by `scripts/parameterize.sh`; any missing key aborts with the exact key name |
| container runtime | `binaries.apptainer` | read by `scripts/parameterize.sh` into the job script; if the path is not executable on the compute node the job falls back to `command -v apptainer` then `command -v singularity` |
| RDKit + OpenBabel for the identity check | `ligpargen.conda_profile`, `ligpargen.conda_env` (default `ligpargen`) | `scripts/mol_to_smiles.sh` uses `obabel`/`rdkit` from `PATH` first; only if they are absent does it source `conda_profile` and activate `conda_env` |
| run mode | `runner.mode` (`slurm` / `local` / `dry-run`) | read by `scripts/parameterize.sh`; default `slurm` |
| account / partition / qos / submitter | `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter` | read by `scripts/parameterize.sh`; `account` and `qos` directives are omitted when empty; `default_partition` is mandatory in `slurm` mode |
| charge model | `ligpargen.charge_model` | NOT read by any script: `scripts/parameterize.sh` hardcodes the flag default `CM1A-LBCC`. Read the key yourself in step 5 and pass `--charge-model` when it differs. |
| output formats | `ligpargen.default_formats` | NOT read by any script: `--formats` is a required flag. Read the key yourself in step 4. |
| job resources (1 node, 1 task, 4 GB, 30 min) | none | hardcoded in the job script written by `scripts/parameterize.sh`; no flag changes them. If a molecule needs more, stop and ask the user. |
| `runner.slurm.fallback_partitions` | `runner.slurm.fallback_partitions` | NOT read by any script and `parameterize.sh` rejects a `--partition` flag with `exit 2`. A rejected partition can only be fixed in molagent.json. |

Never hardcode a container path, account, partition or qos into a command, and
never pick a partition from live cluster load.

## Inputs / outputs

Inputs:
- ONE of: `smiles:<SMILES>` **or** an absolute path to `.xyz` / `.pdb` / `.mol` /
  `.mol2` / `.sdf`.
- A molecule name (`--molname`) and a 3-character residue name (`--resname`).
- A comma-separated format list (`--formats`), keys: `lammps`, `gromacs`,
  `openmm`, `charmm`, `tinker`, `q`, `desmond`, `xplor`, `pqr`, `boss`.

Outputs, all under `$OUTDIR`:
- `<SAFE>.lammps.lmp` (and/or the globs of the other requested formats).
- `.slurm/identity.txt` — the dual-tool identity report from step 2.
- `.slurm/<SAFE>.slurm` — the generated job script.
- `.slurm/<SAFE>_<JOBID>.log` and `.slurm/<SAFE>_<JOBID>.err` — job output.
- `.ligpargen_work/<SAFE>/` — LigParGen working directory (wiped at job start).
- `parameterized.log` — one appended line per run. It is appended
  unconditionally and always ends in `ok`, so it never proves success; only the
  file checks in step 8 do.

`<SAFE>` is `MOLNAME` with every character outside `A-Za-z0-9_-` replaced by `_`.

## Procedure

All commands use absolute paths and may be run from any directory.

### 1. Set variables and preflight the environment

```bash
: "${MOLAGENT_PKG_ROOT:?MOLAGENT_PKG_ROOT not set}"
: "${MOLAGENT_EFFECTIVE_CONFIG:?MOLAGENT_EFFECTIVE_CONFIG not set}"
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/ligpargen-from-mol"
INPUT=<absolute structure-file path, or the literal string smiles:SMILES>
MOLNAME=<short molecule name>
OUTDIR=<absolute output directory>
mkdir -p "$OUTDIR/.slurm"
SAFE=$(printf '%s' "$MOLNAME" | tr -c 'A-Za-z0-9_-' '_')
ls -1 "$SKILL_DIR/scripts/mol_to_smiles.sh" "$SKILL_DIR/scripts/parameterize.sh" "$MOLAGENT_EFFECTIVE_CONFIG"
echo "SAFE=$SAFE OUTDIR=$OUTDIR"
```

CHECK: all three paths are listed by `ls -1` AND `SAFE=` is non-empty.
ON FAIL: if a `:?` guard fired, or the config file does not exist, STOP and tell
the user to run `/molagent:init` then `/molagent:doctor`. If a script path is
missing, the skill is installed incompletely — STOP and report it. Do not
substitute your own paths.

### 2. Identify the molecule (never guess)

```bash
bash "$SKILL_DIR/scripts/mol_to_smiles.sh" "$INPUT" > "$OUTDIR/.slurm/identity.txt" 2>&1
echo "IDENT_EXIT=$?"
cat "$OUTDIR/.slurm/identity.txt"
```

The script parses the input twice — OpenBabel directly, and RDKit (a `.mol2` is
read straight by RDKit to keep its bond orders; anything else goes through an
OpenBabel SDF conversion) — and compares the two **InChI** strings. It then
round-trips the InChI back to a clean canonical SMILES with no explicit `[H]`
and no valence-forcing brackets, printed as `USE_SMILES`.

CHECK: `IDENT_EXIT=0` AND the file contains a line with `InChI MATCH`.
ON FAIL:
- `IDENT_EXIT=1` → the two InChIs disagree. STOP. Show the user both `OB:` and
  `RD:` InChI lines and ask them to fix the file or supply a SMILES directly.
  Do NOT auto-fix bond orders and do NOT proceed with either candidate.
- `IDENT_EXIT=2` → bad usage or input file not found; re-check `$INPUT`.
- `IDENT_EXIT=3` → `obabel`/RDKit are absent and `ligpargen.conda_profile` is
  unset. STOP and tell the user to set `ligpargen.conda_profile` +
  `ligpargen.conda_env` in molagent.json and run `/molagent:doctor`.
- `RDKIT_ERR: failed to sanitize any representation` → STOP and ask for a SMILES.

Capture the accepted values:

```bash
USE_SMILES=$(awk '/^USE_SMILES: /{sub(/^USE_SMILES: /,"");print;exit}' "$OUTDIR/.slurm/identity.txt")
USE_FORMULA=$(awk '/^USE_FORMULA: /{sub(/^USE_FORMULA: /,"");print;exit}' "$OUTDIR/.slurm/identity.txt")
USE_CHARGE=$(awk '/^USE_CHARGE: /{sub(/^USE_CHARGE: /,"");print;exit}' "$OUTDIR/.slurm/identity.txt")
echo "USE_SMILES=$USE_SMILES"; echo "USE_FORMULA=$USE_FORMULA"; echo "USE_CHARGE=$USE_CHARGE"
```

CHECK: `USE_SMILES=` is non-empty AND `USE_FORMULA=` is non-empty.
ON FAIL: re-read `identity.txt`; if the `USE_SMILES:` line is absent the verdict
was not a match — go back to the `IDENT_EXIT=1` action above.

Report the formula and `USE_CHARGE` to the user before submitting anything.

### 3. Size gate (hard, before any submission)

The limit is on **total atoms, hydrogens included** — the same quantity
`08_auto_design.py` gates on (`WHOLE_ATTEMPT_MAX`). Take it from the
`Atoms (incl H):` line, which already counts them:

```bash
# the line is indented in identity.txt, so do not anchor this at ^
NATOMS=$(awk '/Atoms \(incl H\)/{print $NF; exit}' "$OUTDIR/.slurm/identity.txt")
echo "N_ATOMS=$NATOMS"
```

CHECK: `N_ATOMS` is an integer, `1 <= N_ATOMS <= 200`.
ON FAIL:
- `N_ATOMS > 200` → do NOT submit. BOSS fails silently above that. Tell the user
  now (not after a confusing empty output) and hand off to the `opls-pipeline`
  skill.
- `N_ATOMS` empty or `0` → the identity report was not captured; redo step 2.

This gate previously counted **heavy** atoms, derived from the formula. That is
the wrong quantity: heavy count is always lower than total, so a molecule with
199 heavy atoms and roughly 380 total passed a gate meant to stop it and went
straight into BOSS's silent failure.

### 4. Fix the residue name and the format list

```bash
python3 -c 'import json,os;lg=(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("ligpargen") or {});print("default_formats="+",".join(lg.get("default_formats") or ["lammps"]))'
```

```bash
FORMATS=lammps
RESNAME=<the user's 3-character residue code, or leave unset to derive it>
if [ -z "${RESNAME:-}" ]; then
  RESNAME=$(printf '%s' "$MOLNAME" | tr -cd 'A-Za-z' | tr 'a-z' 'A-Z' | cut -c1-3)
  while [ ${#RESNAME} -lt 3 ]; do RESNAME="${RESNAME}X"; done
fi
echo "FORMATS=$FORMATS RESNAME=$RESNAME"
```

Set `FORMATS` to the printed `default_formats` value, or to the
comma-separated list the user asked for. One LigParGen run produces every
format; `--formats` only selects which files are copied out.

CHECK: `RESNAME` is exactly 3 characters AND every entry in `FORMATS` is one of
`lammps gromacs openmm charmm tinker q desmond xplor pqr boss`.
ON FAIL: an unlisted format makes step 7 exit 2 with `Unknown format: <fmt>` —
correct the list and ask the user which of the listed formats they meant. If
`RESNAME` is shorter than 3 characters, pad it with `X`; if longer, cut to 3.

### 5. Confirm the charge model and optimization level

```bash
python3 -c 'import json,os;lg=(json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("ligpargen") or {});print("charge_model="+str(lg.get("charge_model")))'
EXTRA_ARGS=""
```

CHECK: the printed value is `charge_model=CM1A-LBCC` or `charge_model=None`
→ leave `EXTRA_ARGS` empty; the script's own default is already `CM1A-LBCC`.
ON FAIL: any other value (for example `CM1A`) → run
`EXTRA_ARGS="--charge-model CM1A"` (substituting the printed value), because no
script reads this key. If the command raises
`KeyError: 'MOLAGENT_EFFECTIVE_CONFIG'`, keep `EXTRA_ARGS` empty.

Keep `-o 0` (the script default, a single point at the input geometry). Add
`--opt 1|2|3` only if the user explicitly asks for a BOSS geometry optimization.

### 6. Read the scheduler settings from config

```bash
MODE=$(python3 -c 'import json,os;print((json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner") or {}).get("mode","slurm"))')
ACCOUNT=$(python3 -c 'import json,os;print(((json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner") or {}).get("slurm") or {}).get("account",""))')
PARTITION=$(python3 -c 'import json,os;print(((json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"])).get("runner") or {}).get("slurm") or {}).get("default_partition",""))')
echo "MODE=$MODE ACCOUNT=$ACCOUNT PARTITION=$PARTITION"
```

CHECK: `MODE=slurm` AND `PARTITION` is non-empty.
ON FAIL:
- `MODE=slurm` and `PARTITION` empty → STOP; step 7 would exit 4. Tell the user
  to set `runner.slurm.default_partition` (plus `account` / `qos` if the site
  needs them) in molagent.json and run `/molagent:doctor`.
- `MODE=local` → the container runs in the foreground on the current machine.
  Only continue if you are on a compute node or a personal workstation; on a
  login node STOP and ask the user to set `runner.mode` to `slurm`.
- `MODE=dry-run` → step 7 submits nothing and prints the job script; report that
  to the user and stop after step 7.

### 7. Submit the job

```bash
va && job-limits "$ACCOUNT"
```

Skip that line if `va` / `job-limits` are not installed.

```bash
bash "$SKILL_DIR/scripts/parameterize.sh" \
    --smiles "$USE_SMILES" \
    --molname "$MOLNAME" \
    --resname "$RESNAME" \
    --formats "$FORMATS" \
    --outdir "$OUTDIR" $EXTRA_ARGS 2>&1 | tee "$OUTDIR/.slurm/submit.txt"
JOBID=$(awk -F= '/^JOB_ID=/{print $2; exit}' "$OUTDIR/.slurm/submit.txt")
echo "JOBID=$JOBID"
```

Pass `--smiles "$USE_SMILES"` — the InChI-round-tripped SMILES from step 2.
Never pass the raw OpenBabel SMILES and never pass `--input <file>` unless the
user insists: LigParGen re-parses with RDKit, whose strict valence check rejects
explicit-H and bracketed aromatic forms, which is the standard failure on
conjugated / fused-ring molecules.

CHECK, by `MODE` from step 6:
- `slurm` → `JOBID=` is a non-empty number and `submit.txt` contains `SCRIPT=`.
- `local` → `submit.txt` ends with a line starting `DONE `.
- `dry-run` → `submit.txt` contains `DRY_RUN=1`; stop here and show the script.

ON FAIL: read the exact message in `submit.txt` and match it in Failure modes.
`Missing --<flag>` means a variable from steps 1-5 was empty — redo that step.
Do not edit `scripts/parameterize.sh`.

### 8. Wait, then verify the produced files

```bash
squeue -j "$JOBID"
```

Repeat until the job no longer appears (skip entirely when `MODE=local`), then:

```bash
ls -l "$OUTDIR"/*.lammps.lmp
grep -c "^WARN: no " "$OUTDIR/.slurm/${SAFE}_${JOBID}.log"
grep -n -iE "error|Traceback|not found" "$OUTDIR/.slurm/${SAFE}_${JOBID}.err" | head -20
```

Replace `*.lammps.lmp` with the globs of the formats actually requested
(`*.gmx.itp` + `*.gmx.gro`, `*.openmm.xml` + `*.openmm.pdb`, `*.charmm.prm` +
`*.charmm.rtf` + `*.charmm.pdb`, `*.tinker.xyz` + `*.tinker.key`, `*.q.prm` +
`*.q.lib` + `*.q.pdb`, `*.desmond.cms`, `*.xplor.top` + `*.xplor.param`,
`*.pqr`, `*.z` + `*.out`).

CHECK: every requested file is listed with a size greater than 0 bytes AND the
`grep -c "^WARN: no "` count is `0`.
ON FAIL:
- A file is missing or the `WARN: no <glob> produced` count is greater than 0,
  or a listed file is 0 bytes → treat this as the BOSS size limit: do NOT
  resubmit. Re-check `N_ATOMS` from step 3 and hand off to `opls-pipeline`.
- The `.err` grep shows an apptainer/singularity or bind error → report it
  verbatim and use the Failure modes table; do not retry blindly.

### 9. Report

Report to the user: the canonical SMILES and formula from step 2, `USE_CHARGE`,
`N_ATOMS`, the charge model and `-o` level used, the absolute path of every
produced file with its size, and the job log path.

## Defaults

| item | default | override |
|---|---|---|
| charge model | `CM1A-LBCC` (flag default inside `scripts/parameterize.sh`) | `--charge-model CM1A` |
| optimization level | `-o 0` — single point at the input geometry, no geometry optimization | `--opt` with `1`, `2` or `3` |
| output format | `lammps` | `--formats <csv of the 10 keys>` |
| SMILES handed to LigParGen | `USE_SMILES` (InChI round-trip, no explicit H, no valence brackets) | `--input <file>` (only on explicit user request) |
| resname | user's 3-character code, else the first 3 letters of `MOLNAME` uppercased, right-padded with `X` | `--resname` |
| job resources | 1 node, 1 task, 4 GB, 30 min | none — hardcoded in the generated job script |
| run mode | `runner.mode`, defaulting to `slurm` | edit molagent.json only |
| submitter | `runner.slurm.submitter`, defaulting to `sbatch` | edit molagent.json only |
| container bind list | top-level directory of each of `OUTDIR`, `boss_dir`, `src_dir`, `conda_python` | none |

## Limits

- **One molecule per run.** No boxes, no mixtures, no polymers.
- **≤ 200 atoms, hydrogens included.** Above that BOSS fails silently: it
  returns success and leaves 0-byte `out`, `.z` and `.pdb` files. The log shows
  "Running BOSS" then "Parsing BOSS molecule outputs", and the next stage
  crashes with nothing to parse. The failure is size-dependent rather than
  sharp, so treat the top of the range as works-but-may-fail; on a failure
  there do not retry, hand off to `opls-pipeline`.

  The count is on total atoms. Earlier versions of this file described the same
  limit as "heavy atoms" and quoted two measurements as heavy counts; both were
  total counts.
- **Net charge comes only from the SMILES.** No charge flag is passed to
  LigParGen; report `USE_CHARGE` to the user and confirm it matches the intended
  protonation state before trusting the parameters.
- **Bond orders decide everything.** `.xyz` and `.pdb` inputs carry no bond
  orders and are perceived by OpenBabel; prefer `smiles:` , `.mol2` or `.sdf`.
  Mislabeled orders (`am` written on conjugated bonds, Kekulé orders on `.ar`
  atoms, missing ring closures) are what make the two InChIs disagree.
- **Per-fragment charges are not whole-molecule charges.** If the molecule was
  too large and you handed off to `opls-pipeline`, CM1A-LBCC charges there are
  computed per fragment, so the charge distribution is not identical to a single
  whole-molecule LigParGen run.
- **Login-node policy** (`cluster.login_node_python_stdlib_only`): steps 1, 3-7
  and 8-9 are shell plus stdlib Python and are login-safe. Step 2 imports RDKit
  and runs OpenBabel; if the config sets that key to `true`, run step 2 from an
  interactive compute session, not the login node. The LigParGen/BOSS run itself
  must always go through the scheduler (`MODE=slurm`).
- **`parameterized.log` is not evidence.** The job script has no `set -e`, so the
  `ok` line is appended even when the container never ran.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `VERDICT: ... InChI MISMATCH — STOP, ask user to clarify` (exit 1) | ambiguous or wrong bond orders in the input | show both InChIs, ask the user for a corrected file or a SMILES; never auto-fix, never pick one |
| `RDKIT_ERR: failed to sanitize any representation` | valence-invalid structure, neither direct mol2 read nor the SDF detour sanitizes | ask the user for a SMILES string |
| `ERROR: obabel/RDKit not on PATH and ligpargen.conda_profile not set` (exit 3) | identity tools unavailable | set `ligpargen.conda_profile` + `ligpargen.conda_env`, run `/molagent:doctor` |
| `ERROR: input file not found` (exit 2) | wrong `$INPUT` | re-check the absolute path |
| `MOLAGENT_PKG_ROOT not set` / `MOLAGENT_EFFECTIVE_CONFIG not set` | not running inside the molagent extension | run `/molagent:init` then `/molagent:doctor` |
| `ERROR: Missing LigParGen config keys: ...` | one of `ligpargen.container` / `boss_dir` / `src_dir` / `conda_python` unset | add exactly the printed keys to molagent.json, run `/molagent:doctor` |
| `ERROR: runner.slurm.default_partition not set in molagent.json.` (exit 4) | `MODE=slurm` with no partition | set `runner.slurm.default_partition`; do not invent one and do not read live cluster load |
| `Missing --molname` / `--resname` / `--formats` / `--outdir` (exit 2) | a shell variable from steps 1-5 was empty | echo the variables, redo the step that sets the empty one |
| `Unknown format: <fmt>` (exit 2) | format key not in the 10-key list | fix `FORMATS`; ask the user which listed format they meant |
| `Unknown arg: --partition` (exit 2) | a partition was passed on the command line | remove it; the partition comes only from molagent.json |
| `--smiles and --input are mutually exclusive` (exit 2) | both passed | pass only `--smiles "$USE_SMILES"` |
| submitter rejects the partition, account or qos | config values not valid on this cluster | quote the rejection to the user and ask which partition/account to put in molagent.json; `fallback_partitions` is not wired into this skill |
| `ERROR: apptainer/singularity not found on node` in the `.log` | `binaries.apptainer` wrong and no runtime on `PATH` for that node | report the node and the configured path, ask the user for the correct runtime path; do not resubmit unchanged |
| container bind / permission error in the `.err` | `OUTDIR`, `boss_dir`, `src_dir` or `conda_python` lives under a top-level directory the runtime cannot bind | surface the error to the user; do not retry blindly |
| `WARN: no <glob> produced`, or a requested output is missing / 0 bytes | BOSS silently failed — almost always the ~200-atom limit | do not retry; re-check `N_ATOMS` and hand off to `opls-pipeline` |
| RDKit valence error inside the LigParGen traceback in the `.log` | an explicit-H or bracketed aromatic SMILES reached LigParGen | resubmit with `--smiles "$USE_SMILES"` from step 2 |
| job disappears from `squeue` with no `.log` file | job was cancelled or never started | check the submitter output in `.slurm/submit.txt`, then ask the user |
