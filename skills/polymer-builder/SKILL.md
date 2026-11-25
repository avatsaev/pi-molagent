---
name: polymer-builder
description: >-
  Build an N-monomer, M-chain linear polymer (oligomer) structure from one monomer file (mol2 or LAMMPS data) plus user-supplied HEAD and TAIL atom IDs. Controls regiochemistry (ht regioregular / alt TT-HH / random regiorandom), tacticity (iso/syn/atac), the junction dihedral, the junction bond length and the inter-chain spacing; checks atom/bond counts and atom overlaps. Outputs polymer.mol2 + polymer.data (geometry and connectivity only, NO force field). This is the default for building a chain: "create a tetramer", "build a 5-mer", "make a polymer from this monomer", "just the structure", "coordinates only". Only when the SAME request also asks for a force field or a LAMMPS data file — "ready to simulate", "ready for LAMMPS", "with a force field", "parameterize it" — use forcefield-opls instead, which builds the chain and parameterizes it in one command so neither runs twice.
---

# polymer-builder

Takes one monomer (`.mol2`, `.data` or `.lmp`) and two atom IDs (HEAD, TAIL) and writes `<prefix>.mol2` + `<prefix>.data`: an N-repeat-unit linear chain, replicated into M parallel chains. Geometry is constructed, not minimized, and carries no force-field coefficients.

## When to use

- User asks to build/polymerize/extend a monomer into an N-mer, oligomer, or multi-chain bundle.
**Wanted it ready to simulate?** Then this is the wrong skill on its own: geometry
without a force field cannot be run. `forcefield-opls` builds the chain *and*
parameterizes it from the same monomer and the same two ids, in one command —

    opls.sh plan <monomer> <outdir> --head H --tail T --n-monomers N

Use `polymer-builder` alone only when the geometry is all that is wanted.

- User asks for regioregular (HT), regiorandom, alternating TT-HH, isotactic / syndiotactic / atactic chains, or a specific inter-ring junction dihedral.
- Do NOT use to obtain force-field parameters — that is `forcefield-opls`, and it builds the chain itself.
- Do NOT use to find rings or side chains — use `structure-analyze` for those.
- HEAD/TAIL atom IDs are **not** found by any skill. Ask the user (step 2).
- Do NOT use for crystal packing / polymorph search — use `polymer-csp`.
- Do NOT use to fill a simulation box with many chains or add solvent — use `solvent-pack` and `merge-data` after parameterization.

## Dependencies

Reads no config, submits no jobs, needs no network. `build_polymer.py` is pure Python stdlib and runs anywhere, including a login node.

One optional sibling: step 3b calls `structure-analyze` for side-chain arm lengths, and only when `M` > 1. If it is unavailable, skip 3b — step 6 reaches the same spacing by measurement instead.

`scripts/build_polymer.py` is Python 3 standard library only (no numpy, no RDKit, no VMD, no scheduler). Single-threaded and safe to run directly (see Limits for the atom-count ceiling).

## Inputs / outputs

| direction | item | detail |
|---|---|---|
| in | monomer geometry | `.mol2` (SYBYL types, `@<TRIPOS>ATOM` + `@<TRIPOS>BOND`) **or** `.data` / `.lmp` (LAMMPS `atom_style full`; element read from the `Masses` comment, else inferred from mass within 0.1 amu) |
| in | `--head <id>` | 1-based atom ID: either the dangling terminal H at one polymerization site, or its heavy parent |
| in | `--tail <id>` | 1-based atom ID at the other polymerization site, same rule |
| out | `<prefix>.mol2` | atoms renumbered 1..N; `resid` = monomer index, `resname` = `M001`, `M002`, …; SYBYL types and charges copied verbatim from the monomer |
| out | `<prefix>.data` | LAMMPS `atom_style full`, atoms + bonds only, one atom type per element, one bond type per element pair, box = bounding box + 20 Å padding, **no Pair/Bond/Angle/Dihedral Coeffs** |
| out | `<prefix>`'s log | whatever you `tee` the stdout into (step 4 writes `build.log`) |

## Procedure

Set these once. All commands use absolute paths and may be run from any cwd; the
script creates `OUT` itself.

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/polymer-builder"
OUT=<absolute output directory>
```

### 1. Validate the script and the input file

```bash
MONOMER=<absolute path to monomer file>
ls -l "$SKILL_DIR/scripts/build_polymer.py" "$MONOMER"
```

CHECK: both paths are listed, and the monomer's extension is exactly `.mol2`, `.data`, or `.lmp` (lowercase).
ON FAIL: if `$SKILL_DIR` does not exist, `MOLAGENT_PKG_ROOT` is unset — STOP and tell the user to run `/molagent:init --global` then `/molagent:doctor`. If the monomer path is wrong, stop and ask the user for a `.mol2`/`.data`/`.lmp` monomer path. Do not convert the file format yourself.

Then screen for unsupported elements before building:

```bash
# mol2 input:
awk '/@<TRIPOS>ATOM/{f=1;next} /^@<TRIPOS>/{f=0} f && NF>=6 {split($6,s,"."); print s[1]}' "$MONOMER" | sort -u
# .data / .lmp input:
sed -n '/^Masses/,/^Atoms/p' "$MONOMER"
```

CHECK: every symbol printed is one of H, C, N, O, F, P, S, Cl, Br, I, Si, B (for `.data`, every mass is within 0.1 amu of one of those twelve elements).
ON FAIL: stop and report the offending symbol/mass. Do not build: an unsupported bare symbol is silently truncated to its first letter (`Zn` → `Z` with mass 12.0; `Fe` → `F`, taking fluorine's 18.998) and only an unresolvable element becomes `X`.

### 2. Get HEAD and TAIL atom IDs FROM THE USER

**HEAD and TAIL come from the user. Always. There is no other source.**

If the user has already stated both IDs in this conversation, use those. Otherwise ask, and wait:

> "I need the two polymerization sites as 1-based atom IDs from `<MONOMER>`. Give HEAD and TAIL as two integers. Each may be the dangling terminal H at the site, or the heavy atom it is bonded to."

Allowed answer: two integers.

Do NOT derive, suggest, guess or "detect" them. Not from charges, not from atom
ordering, not from bond orders, not from symmetry, not from a structural
analysis, not from a polymer you recognise, not from the file name. There is no
tool in this package that determines them and none will be added. A wrong pair
builds cleanly, reports the expected atom and bond counts, passes the overlap
check, and is caught by nothing.

CHECK: HEAD ≠ TAIL, both are ≥ 1 and ≤ the atom count of the monomer, and they do not resolve to the same heavy atom (the script exits with `ERROR: head and tail resolve to the same heavy atom` if they do).
ON FAIL: stop and ask the user again.

### 3. Fix the build options

Everything a rule does not set keeps its default from the Defaults table.

**3a — set from what the user said.** Decide all of these now; they need nothing from the molecule.

These are the shell variables step 4 uses; set them by name.

| condition | set |
|---|---|
| user named a chain length | `N=<their number>` (required, no default) |
| user did not name one | ask: "How many repeat units (integer N ≥ 1)?" |
| user named a number of chains | `M=<their number>`, else `M=1` |
| user said "regioregular", "head-to-tail", "rr-", or said nothing about regio | `REGIO=ht` |
| user said "alternating TT/HH" | `REGIO=alt` |
| user said "regiorandom" / "random regio" / "synthetic defects" | `REGIO=random` |
| user said "isotactic" or said nothing about tacticity | `TACT=iso` |
| user said "syndiotactic" | `TACT=syn` |
| user said "atactic" | `TACT=atac` |
| user named a junction dihedral | `DIH=<their value>` |
| user did not name one | `DIH=0` |

**3b — set from the molecule, when `M` > 1.** Skip this entirely when `M` is 1: with a single chain there is nothing to space apart. Otherwise get the side-chain arm lengths from `structure-analyze`, which is the skill that measures them:

```bash
python3 "$MOLAGENT_PKG_ROOT/skills/structure-analyze/scripts/describe_molecule.py" \
    "$MONOMER" --json > "$OUT/monomer_structure.json"
python3 -c "
import json; a = json.load(open('$OUT/monomer_structure.json'))['structure']['sidechain_arm_sizes'] or [0]
print('arms =', a, ' longest =', max(a))"
```

On PM6 that prints `arms = [5, 3, 5, 3, 5, 3, 5, 3]  longest = 5`.

If the longest arm is ≥ 5 heavy atoms, set `SPACING=35`. If the command fails, or reports no arms, leave `SPACING` at its default and move on — the overlap gate in step 6 detects inter-chain clashes directly and raises the spacing itself. This step saves one build; it is never required for correctness.

**3c — set from the first build.** These two conditions read `$OUT/build.log`, which does not exist until step 4 has run. **Run step 4 first with the values from 3a/3b, then come back here.** If either row fires, change the variable and run step 4 again.

| condition | action |
|---|---|
| `build.log` contains `# polymer type: CONJUGATED` **and** the user did not name a junction dihedral | keep `DIH=0`. Do not ask, do not rebuild. |
| the two atoms on the `# junction atoms:` line are not both C | ask the user: "What junction bond length in Å should I use for a `<el1>`–`<el2>` bond?"; set `BL=<answer>`; re-run step 4. Do not guess. |

For a conjugated monomer, say this once in the step-7 report and move on:

> Junction dihedral 0 deg (default).

Hard rule: `--regio alt` and `--regio random` only differ from `ht` for a monomer whose HEAD and TAIL sites are chemically different. If HEAD and TAIL are chemically equivalent, use `--regio ht`.

### 4. Build

Set every variable before running. `--head`, `--tail`, `--n-monomers` and `--output-prefix` have no defaults — if any of the four is missing the script blocks on an interactive stdin prompt. If a variable is left unset the shell passes an empty string and the script aborts with `invalid int value: ''`.

```bash
OUT=<absolute output directory>
HEAD=<HEAD atom id from step 2>
TAIL=<TAIL atom id from step 2>
N=<number of repeat units>
M=1                 # or the number of chains the user asked for
REGIO=ht            # ht | alt | random, per step 3
TACT=iso            # iso | syn | atac, per step 3
DIH=0               # junction dihedral in degrees, per step 3
BL=1.54             # junction bond length in Å, per step 3
SPACING=12.0        # inter-chain spacing in Å, per step 3
SEED=42             # RNG seed; only affects --tacticity atac
mkdir -p "$OUT"
python3 "$SKILL_DIR/scripts/build_polymer.py" "$MONOMER" \
    --head "$HEAD" --tail "$TAIL" \
    --n-monomers "$N" --n-chains "$M" \
    --regio "$REGIO" --tacticity "$TACT" \
    --junction-dihedral "$DIH" \
    --bond-length "$BL" \
    --inter-chain-spacing "$SPACING" \
    --overlap-threshold 0.9 \
    --seed "$SEED" \
    --output-prefix "$OUT/polymer" 2>&1 | tee "$OUT/build.log"
```

`--output-prefix` is a stem WITHOUT extension: `$OUT/polymer` writes `$OUT/polymer.mol2` and `$OUT/polymer.data`.

CHECK: the command exits without a traceback and `$OUT/polymer.mol2` and `$OUT/polymer.data` both exist.
ON FAIL: read `$OUT/build.log`, match the message against the Failure modes table, and take the listed action.

### 5. Gate on the count sanity report

```bash
grep -E "^# (input|sanity|monomer|junction atoms|polymer type|tacticity requested):|^# regio=" "$OUT/build.log"
grep -E "ok=(True|False)|both files agree|inconsistency" "$OUT/build.log"
```

CHECK: `build.log` contains `ok=True` **and** `#   OK: both files agree and match the expected topology.`
ON FAIL (`ok=False`, or `WARNING: atom or bond count mismatch`, or `WARNING: inconsistency — inspect the output files`): stop. Do not pass the files downstream. Report the actual vs expected atom/bond counts and the disconnected-component count from the log to the user. A component count different from `--n-chains` means a junction bond is missing.

Expected values the log prints and checks for you:
- atoms per chain = `A_monomer × N − 2 × (N − 1)`, total = that × M
- bonds per chain = `B_monomer × N − 2 × (N − 1) + (N − 1)`, total = that × M
- disconnected components = M, each of size `A_monomer × N − 2 × (N − 1)`

### 6. Gate on the overlap report

```bash
grep -E "overlap check|atom pair\(s\) within" "$OUT/build.log"
```

Clean (`# overlap check: no atoms closer than 0.9 Å`) — go to step 7.

Overlapping (`# WARNING: <n> atom pair(s) within 0.9 Å`) — report the count and
this line, and stop:

> `<n>` overlapping pairs. Relax before use:
> `lammps.sh plan <OUT>/polymer.mol2 <dir> --mode relax --cpus N`, then
> `lammps.sh run <dir>`.

Do not rebuild with a different dihedral, spacing or seed to chase the number
down. The geometry here is constructed and unminimized, so the answer is
relaxation, not another build — and twisting the backbone routinely makes it
worse: on one monomer, dihedral 0 gave 14 pairs and dihedral 35 gave 31.


### 7. Hand off

Report the two output paths and the overlap verdict. Nothing else.


Do not run the downstream skill unless the user asks.

## Defaults

| option | default | override flag |
|---|---|---|
| regiochemistry | `ht` (all head-to-tail, regioregular) | `--regio {ht,alt,random}` |
| tacticity | `iso` | `--tacticity {iso,syn,atac}` |
| junction dihedral | `0.0` ° (coplanar) | `--junction-dihedral <deg>` |
| junction bond length | `1.54` Å (C–C single) | `--bond-length <Å>` |
| inter-chain spacing | `12.0` Å along +x | `--inter-chain-spacing <Å>` |
| overlap threshold | `0.9` Å | `--overlap-threshold <Å>` |
| RNG seed (drives `atac` rotations and `regio random` flips) | `42` | `--seed <int>` |
| number of chains | `1` | `--n-chains <M>` |
| number of monomers | none — required | `--n-monomers <N>` |
| output stem | none — required (prompts if absent) | `--output-prefix <path/stem>` |
| box padding in `.data` | 20 Å each side | no flag |
| chain axis | monomer centered, head→tail rotated onto +z | no flag |
| chain replication axis | +x, offset `c × spacing` for chain `c` | no flag |

Behaviour of the three regio modes (the script prints the junction tally per chain):
- `ht` — `→ → → → →`, every junction HT; N−1 HT junctions.
- `alt` — every other monomer flipped, `→ ← → ← →`, junctions alternate TT and HH. Pure HH or pure TT is impossible: the free ends left after one junction fix what the next junction can be.
- `random` — each monomer independently flipped with 50 % probability; mix of HT/TT/HH.

Behaviour of the three tacticity modes (rigid-body rotation of monomer k about the junction bond axis):
- `iso` — every junction dihedral set to `--junction-dihedral`.
- `syn` — alternates `--junction-dihedral` and `--junction-dihedral + 180°`.
- `atac` — uniform random on [0, 360°); `--junction-dihedral` has no effect.

With `--n-chains > 1` and `atac` or `regio random`, the chains are NOT identical — the RNG continues across chains. With `iso` + `ht` all M chains are identical copies offset along +x.

## Limits

- **No force field, ever.** `<prefix>.data` has masses and bond topology but zero coefficients. Do not submit it to LAMMPS as-is; hand off per step 7.
- **No minimization.** Output is purely constructive geometry. Always relax with MD before production.
- **Charges are copied verbatim** from the monomer to every repeat unit, and the junction hydrogens removed at each of the N−1 junctions take their charge with them, so the total charge of the chain is not an integer. Do not use these charges for production — regenerate them downstream.
- **Single monomer species only.** Block copolymers, alternating A/B copolymers, branched or cross-linked networks, end-capping with a different group: refuse and tell the user this skill builds a homopolymer from one repeat unit.
- **Overlap scan is O(total_atoms²).** Above 10000 total atoms (= `(A_monomer × N − 2(N−1)) × M`) the run becomes slow; reduce N or M, or run it as a batch job. Compute the number before launching.
- **Supported elements**: H, C, N, O, F, P, S, Cl, Br, I, Si, B. Anything else is mis-typed with no warning: a `.data` mass matching none of them within 0.1 amu becomes type `X` (mass 12.0), while a mol2 SYBYL symbol outside the list is truncated to its first letter (`Zn` → `Z`, mass 12.0; `Fe` → `F`, mass 18.998). Screen the input per step 1 and never hand such a file downstream.
- **Chain replication is 1-D along +x only.** For 2-D/3-D packing, build with `--n-chains 1`, parameterize, then use `solvent-pack` / `merge-data`.
- **Not periodic.** The chain has real terminal hydrogens at both ends; the skill cannot build an infinite chain bonded through the box boundary.
- **Rigid-body tacticity.** For bulky side chains (e.g. C10 alkyls on conjugated backbones) `syn` and `atac` can swing arms into the previous monomer. The script warns and writes the file; it never repairs the conformation. Rigid-body rotation reproduces classical tacticity only at sp3–sp3 (vinyl) junctions; at sp2–sp2 junctions there is no stereocenter, so `iso`/`syn`/`atac` are conformers, not stereoisomers.

## Failure modes

| symptom | cause | action |
|---|---|---|
| command hangs printing `HEAD atom id (1-based) ?` (or `TAIL`, `number of monomers`, `output path`) | one of `--head/--tail/--n-monomers/--output-prefix` was omitted; the script prompts on stdin | kill it, re-run step 4 with all four flags set |
| `Unknown extension: <ext>. Use .mol2 or .data/.lmp` | input is not mol2/data/lmp | stop, ask the user for a supported file |
| `ERROR: head and tail resolve to the same heavy atom` | both IDs are hydrogens on the same heavy atom | return to step 2, ask for the two distinct polymerization sites |
| `RuntimeError: atom <id> has no bonded H` | the heavy atom given has no dangling hydrogen to remove — the monomer is not capped at that site, or the ID is wrong | return to step 2; ask the user to supply the capped monomer or the correct site |
| `RuntimeError: atom <id> is H but has no heavy neighbor` | the bond section does not connect that H | stop, report the broken bond record; do not patch the file |
| `RuntimeError: HEAD and TAIL parents coincide — cannot build` | zero-length head→tail vector | return to step 2 |
| `RuntimeError: no reference neighbor found` | a junction heavy atom has no neighbor besides its dangling H | unsupported monomer, stop and report |
| `KeyError: <id>` from `resolve_junction` | HEAD or TAIL ID is not present in the file | re-check the atom count of the monomer, return to step 2 |
| `# WARNING: atom or bond count mismatch — check logic` | duplicate bonds or extra hydrogens in the monomer | stop at step 5, report counts, do not use the output |
| `#   WARNING: inconsistency — inspect the output files` | component count ≠ M or the two files disagree | stop at step 5, report; a junction bond is missing |
| `# WARNING: <n> atom pair(s) within <t> Å` | constructed geometry clash | apply the step 6 classification, in order |
| `.data` `Masses` comment is `# X`, or any symbol outside H C N O F P S Cl Br I Si B | unresolvable element (a `.data` mass matching nothing within 0.1 amu), or an unsupported symbol truncated to its first letter | stop, report the atom type; do not send downstream |
| output written as `<name>.mol2.mol2` | `--output-prefix` was given with an extension | re-run with a bare stem |
