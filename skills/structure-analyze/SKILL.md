---
name: structure-analyze
description: Structural assay of one organic molecule from a `.mol2` or LAMMPS `.data`/`.lmp` file - rings (aromatic vs non-aromatic, by size), fused ring systems, inter-ring backbone bonds, sp3 junction atoms where side chains attach, sidechain arm lengths, ring-free heavy-atom backbone dihedrals, and polymerization head/tail sites. Use when the user says "analyze this structure", "what does this molecule look like", "how many rings", "which rings are aromatic", "find the side chains", "sidechain length", "junction atoms", "backbone bonds", "inter-ring bonds", "head and tail atoms", "polymerization sites", "topology of this mol2", or asks for the atom count before parameterizing.
---

# structure-analyze

Runs one script over a single-molecule `.mol2` / `.data` / `.lmp` file and produces
a text report (`structure_report.txt`) plus an optional machine-readable
`structure.json`: ring counts and sizes, fused ring systems, backbone bonds and
dihedrals, junction atoms, sidechain arm lengths, and HEAD/TAIL polymerization
atom IDs.

## When to use

- The user wants a structural summary / topology audit of one molecule.
- Another skill needs the atom count, ring systems, sidechain lengths or
  HEAD/TAIL IDs as its first step (`opls-pipeline`, `polymer-builder`,
  `polymer-csp`, `dihedral-fit-pipeline`).
- Do NOT use to build a force field -> `opls-pipeline` (> 200 atoms) or
  `ligpargen-from-mol` (<= 200 atoms).
- Do NOT use to build or extend a chain -> `polymer-builder`.
- Do NOT use to fit torsions or run Gaussian scans -> `dihedral-fit-pipeline`.
- Do NOT use to check a Gaussian output geometry -> `gaussian-structure-check`.
- Do NOT use on a packed box / multi-molecule data file (see Limits).

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| Python 3 **with numpy importable** | - | No script reads any config. `scripts/auto_detect.py` has a module-level `import numpy as np` (numpy is never actually called), so the import must succeed or every run aborts. Nothing selects a python: plain `python3` from `PATH` is used, and `describe_molecule.py` also spawns `detect_head_tail.py` with a hardcoded `python3`. |
| login-node execution decision | `cluster.login_node_python_stdlib_only`, `cluster.login_node_compute_policy` | NOT read by any script - you read it yourself in step 2 and decide where to run |

No VMD, no LigParGen, no scheduler, no `molagent.json` parsing inside the scripts.

## Inputs / outputs

| direction | item | detail |
|---|---|---|
| in | molecule file | exactly one `.mol2` (must carry its own `@<TRIPOS>BOND` block) **or** `.data` / `.lmp` (LAMMPS `atom_style full`, must carry a `Masses` section) |
| in | `--max-ring-size <N>` | largest ring the cycle search will find; default `7` |
| in | `--json` | emit the report as JSON instead of text |
| in | `--raw` | append `auto_detect`'s full per-ring / per-arm dump to the text report |
| out | `$OUTDIR/structure_report.txt` | text report (step 4) |
| out | `$OUTDIR/structure.json` | machine-readable report for a downstream skill (step 8) |
| out | `$OUTDIR/structure_report_ring<N>.txt` | only when the ring cap is raised (step 6) |
| out | `$OUTDIR/auto_detect_pbc.txt` | only for a periodic `.data`/`.lmp` chain (step 7) |

Nothing is modified in place; the input file is only read.

## Procedure

Set these once. All commands use absolute paths and may be run from any cwd;
every output lands in `$OUTDIR`.

```bash
SKILL_DIR="$MOLAGENT_PKG_ROOT/skills/structure-analyze"
MOL=<absolute path to the .mol2 / .data / .lmp file>
OUTDIR=<absolute path to an existing writable output directory>
```

### 1. Verify the scripts and the input file

```bash
ls -l "$SKILL_DIR/scripts/describe_molecule.py" \
      "$SKILL_DIR/scripts/auto_detect.py" \
      "$SKILL_DIR/scripts/detect_head_tail.py" "$MOL" "$OUTDIR"
EXT="${MOL##*.}"; echo "EXT=$EXT"
```

CHECK: all three scripts, the molecule file and `$OUTDIR` are listed, AND `EXT`
is exactly `mol2`, `data` or `lmp` (lowercase).
ON FAIL: if `$SKILL_DIR` does not exist, set `SKILL_DIR` to the directory that
contains this SKILL.md and repeat. If `EXT` is anything else (`.pdb`, `.xyz`,
`.sdf`, `.MOL2`), STOP and ask the user for a `.mol2`/`.data`/`.lmp` file - the
script raises `ValueError: Unsupported extension` and no other format is
supported. Do not convert the file yourself.

### 2. Decide where to run

```bash
python3 -c "import json,os;c=json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG']));cl=c.get('cluster') or {};print('stdlib_only=',cl.get('login_node_python_stdlib_only',False),'policy=',cl.get('login_node_compute_policy','off'))"
```

CHECK: the line prints `stdlib_only= False`.
ON FAIL: `stdlib_only= True`, or the command raises `KeyError` /
`FileNotFoundError` -> ask the user verbatim: "Config marks this login node as
stdlib-Python-only, and `auto_detect.py` imports numpy. May I run this analysis
here (single-threaded, sub-second), or should I run it inside a compute
allocation?" Allowed answers: `here` / `allocation`. On `allocation`, run steps
4-8 inside an existing interactive allocation; this skill ships no job script, so
never write one and never submit a batch job.

### 3. Preflight the input

For `EXT=mol2`:

```bash
grep -c "^@<TRIPOS>ATOM" "$MOL"; grep -c "^@<TRIPOS>BOND" "$MOL"
awk '/^@<TRIPOS>ATOM/{f=1;next} /^@<TRIPOS>/{f=0} f&&NF>=6&&$1+0>0{n++} END{print "file_atoms="n+0}' "$MOL"
awk '/^@<TRIPOS>BOND/{f=1;next} /^@<TRIPOS>/{f=0} f&&NF>=4&&$1+0>0{b++; if($4=="ar"||$4=="Ar"||$4=="2") a++} END{print "file_bonds="b+0"  ar_or_double="a+0}' "$MOL"
```

CHECK: both `grep -c` print `1`, `file_atoms` > 0, AND `file_bonds` > 0.
ON FAIL: if there is no `@<TRIPOS>BOND` section or `file_bonds=0`, STOP and ask
the user for a mol2 that carries its own bond block. **Never generate the bonds
with VMD** (`topo retypebonds`, `mol new` distance-based bond guessing) or any
other geometric bond guesser: guessed bonds add spurious connections that break
the valence-based sp2 / aromaticity tests this skill depends on. Bonds must come
from the file.

Second CHECK: `ar_or_double` >= 1.
ON FAIL (`ar_or_double=0`): continue, but tell the user that HEAD/TAIL will be
reported as none - head/tail candidates are drawn only from atoms carrying an
`ar`, `Ar` or `2` bond order. Ring, junction and sidechain output is unaffected.

For `EXT=data` or `EXT=lmp`:

```bash
awk 'NF==2&&$2=="atoms"{print "file_atoms="$1; exit}' "$MOL"
sed -n '/^Masses/,/^Atoms/p' "$MOL"
```

CHECK: `file_atoms` > 0, a `Masses` section is printed, and every listed mass is
within 0.5 amu of a standard element mass (H 1.008, C 12.011, N 14.007, O 15.999,
F 18.998, S 32.06, Cl 35.45, Br 79.904, I 126.904) with every hydrogen mass
< 1.1.
ON FAIL: STOP and have the user fix the `Masses` block. Elements are assigned
purely from mass with a silent fallback of `12.0` for any type missing from
`Masses`, so a missing or wrong mass turns that atom into carbon and every
aromaticity, hydrogen and junction test on it is then wrong. A hydrogen listed at
>= 1.1 amu (e.g. deuterium 2.014) is not typed as H.

### 4. Run the analysis

```bash
python3 "$SKILL_DIR/scripts/describe_molecule.py" "$MOL" 2>&1 | tee "$OUTDIR/structure_report.txt"
```

Add `--raw` to the same command if the user asked for the per-ring atom lists,
per-arm atom sequences or explicit backbone-bond pairs.

CHECK: `$OUTDIR/structure_report.txt` contains a `# atoms=<N>  bonds=<M>` line
with `<N>` equal to `file_atoms` from step 3, AND all of these lines are present:
`Total rings:`, `Ring sizes:` (absent only when there are zero rings),
`Ring systems (fused clusters):`, `Junction atoms (sp3 C: ring -> sidechain):`,
`Sidechain arms:`, `Backbone bonds (inter-ring-system):`, `Backbone dihedrals:`,
and either `Polymerization HEAD atom:` or
`No polymerization head/tail detected`.
ON FAIL: match the exact error text against the Failure modes table and take the
listed action. If `# atoms=` disagrees with `file_atoms`, STOP and report the two
numbers - the parse dropped atom lines and every downstream count is unreliable.

### 5. Read the warning lines

```bash
grep -n "WARNING\|INFO:" "$OUTDIR/structure_report.txt"
```

CHECK: every line printed is expected for this molecule according to the table
below (an empty result is also a pass).

| line | meaning | action |
|---|---|---|
| `WARNING: No rings detected in the molecule.` | zero rings found | expected for alkanes / ethers / DME-like molecules; confirm with the user that the molecule really has no ring, otherwise treat as a bad `Masses` block or missing bonds and return to step 3 |
| `INFO: detected <k> heavy-atom backbone dihedral(s) (ring-free fallback).` | ring-free fallback ran | expected; these quartets are the ones a torsion fit uses |
| `WARNING: No aromatic rings detected.` | rings exist, none passed the valence test | expected for a purely aliphatic ring (cyclohexane, dioxolane); if the molecule IS aromatic, an sp3-looking valence is the cause - check for missing bonds/H in the input and return to step 3 |
| `WARNING: No junction atoms (sp3 C linking ring to sidechain) found.` | no 4-bonded C outside the rings touches a ring | expected for an unsubstituted core, and also expected when the side chain hangs off N or O (see Limits); report it, do not retry |
| `WARNING: No sidechain arms found.` | follows from zero junctions | same as above |
| `WARNING: Only 1 ring found -- no backbone bonds possible.` | single ring | expected for a monocyclic molecule; `Backbone bonds` must then be 0 |

ON FAIL (a warning that contradicts what the user says the molecule is): report
the warning verbatim, return to step 3, and do not "fix" the numbers by hand.

### 6. Ring-size cap decision

Ask the user verbatim: "Does this molecule contain any ring LARGER than 7 atoms
(for example an ethylenedioxy strap, a crown-ether ring, an 8-membered lactam)?
Answer yes or no."
Allowed answers: `yes` / `no`.

- `no` -> keep the default cap and go to step 7.
- `yes` -> the default `--max-ring-size 7` under-counts those rings; re-run once
  with a raised cap and compare:

```bash
python3 "$SKILL_DIR/scripts/describe_molecule.py" "$MOL" --max-ring-size 10 2>&1 \
  | tee "$OUTDIR/structure_report_ring10.txt"
diff "$OUTDIR/structure_report.txt" "$OUTDIR/structure_report_ring10.txt"
```

CHECK: the `Total rings:` count in the ring-10 report exceeds the default report
by exactly the number of large rings the user named, AND the
`Ring systems (fused clusters):` count is identical in both reports.
ON FAIL: discard `structure_report_ring10.txt` and keep `structure_report.txt`.
The ring filter is not a true SSSR, so a raised cap also surfaces spurious
fused-perimeter rings on multi-ring cores (the outer envelope of two fused
thiophenes is counted as another ring). Report both `Total rings:` numbers to the
user and state which report you are using downstream.

### 7. Periodic chain only: count the PBC backbone dihedral

Run this step only when BOTH hold: `EXT` is `data` or `lmp`, AND the user
confirms the chain is bonded to its own periodic image across the box edge.
Otherwise skip to step 8.

```bash
ANCHOR_A=<atom id at one end of the PBC bond>
ANCHOR_B=<atom id at the other end of the PBC bond>
python3 "$SKILL_DIR/scripts/auto_detect.py" "$MOL" "$ANCHOR_A" "$ANCHOR_B" 2>&1 \
  | tee "$OUTDIR/auto_detect_pbc.txt"
grep "Anchor atoms\|Backbone dihedrals" "$OUTDIR/auto_detect_pbc.txt"
```

CHECK: the output contains `Anchor atoms: <ANCHOR_A>, <ANCHOR_B>` AND its
`Backbone dihedrals:` value is either 1 greater than in `structure_report.txt`
(the PBC bond adds a torsion) or equal to it (the PBC bond was already listed as
a backbone bond).
ON FAIL: `No anchor atoms specified (PBC bond not accounted for).` means fewer
than two IDs reached the script - both are required and a single ID is silently
ignored; re-run with both. If the count grew by more than 1, the anchors are not
the PBC bond endpoints; ask the user for the correct pair.

### 8. Machine-readable output for a downstream skill

```bash
python3 "$SKILL_DIR/scripts/describe_molecule.py" "$MOL" --json 2>/dev/null \
  | sed -n '/^{/,$p' > "$OUTDIR/structure.json"
python3 -c "import json;d=json.load(open('$OUTDIR/structure.json'));s=d['structure'];p=d.get('polymer_sites') or {};print('n_atoms=',s['n_atoms'],'rings_total=',s['rings_total'],'ring_systems=',s['ring_systems'],'arms=',s['sidechain_arm_sizes'],'head=',p.get('head_atom'),'tail=',p.get('tail_atom'),'ringfree_dih=',s['n_heavy_atom_backbone_dihedrals'])"
```

The `sed -n '/^{/,$p'` filter is required: the warning and info lines of step 5
are printed to stdout ahead of the JSON, so raw `--json` stdout is not parseable
JSON whenever any warning fires.

CHECK: the second command prints values and `n_atoms=` equals the step 4 atom
count.
ON FAIL: `json.decoder.JSONDecodeError` -> re-run the two commands exactly as
written. If it fails again, print the first 5 lines of the raw `--json` stdout,
report them, and stop; never hand-edit `structure.json`.

### 9. Report and hand off

Report to the user: atom and bond count, total rings with the aromatic /
non-aromatic split, ring sizes, ring-system sizes, junction count, the list of
sidechain arm lengths, backbone bond and dihedral counts, and HEAD/TAIL with
their graph distance. Then route by these hard conditions:

| condition (from step 8 output) | hand off to |
|---|---|
| `n_atoms` <= 200 and the user wants a force field | `ligpargen-from-mol` |
| `n_atoms` > 200 and the user wants a force field | `opls-pipeline` (fragmented path) |
| `head` and `tail` are both non-null and the user wants a chain | `polymer-builder`, quoting both IDs |
| `head` or `tail` is null and the user wants a chain | ask the user for the two polymerization atom IDs; do not guess them |
| `rings_total` == 0 and the user wants a torsion fit | `dihedral-fit-pipeline`, using the `ringfree_dih` quartets |
| `rings_total` > 0 and the user wants a torsion fit | `dihedral-fit-pipeline`, but the quartets must come from the backbone bonds or from the user - `heavy_atom_backbone_dihedrals` is empty by design |

CHECK: the numbers you report are copied from `structure_report.txt` /
`structure.json`.
ON FAIL: never state a count you did not read out of those two files.

## Defaults

| item | default | override |
|---|---|---|
| ring-search size window | 3 to 7 atoms | `--max-ring-size <N>` (step 6) |
| output format | text report on stdout | `--json` |
| per-ring / per-arm detail | off | `--raw` |
| PBC anchor atoms | none, so the PBC bond adds no dihedral | two positional IDs to `auto_detect.py` (step 7) |
| head/tail detection | on for `.mol2`, skipped for `.data`/`.lmp` | none |
| head/tail pair choice | the candidate pair at maximum bond-graph distance | none |
| aromaticity test | valence only: C exactly 3 bonds, S exactly 2, N 2 or 3, ring O exactly 2 with sp2 ring neighbours (furan) | none |
| junction-atom test | C with exactly 4 bonds, outside every ring, >= 1 ring neighbour and >= 1 non-ring neighbour | none |
| ring-system grouping | rings sharing >= 1 atom (fused or spiro) form one system | none |
| element source | mol2: SYBYL type, else atom name, else `C`; data/lmp: mass bins, missing mass -> `12.0` | none |

## Limits

- **Single molecule only.** A packed box or multi-chain data file is analysed as
  one bond graph, so ring, junction and arm counts are summed over all molecules
  and HEAD/TAIL is meaningless. Split the system first with `extract-molecules`.
- **mol2 bond orders do not affect rings.** All mol2 bonds are loaded as one bond
  type; aromaticity comes from the valence test in Defaults. Kekulé vs aromatic
  ordering therefore changes nothing for rings, but strained or non-Kekulized
  systems can still be misclassified between 5- and 6-membered aromatics. Bond
  orders matter only for HEAD/TAIL (step 3).
- **Only sp3 carbon counts as a junction.** A side chain attached through N
  (N-alkyl carbazole) or O (alkoxy ether) produces no junction atom and its arm
  is never traced, so `Sidechain arms: 0` can be correct output for a
  side-chain-bearing molecule.
- **Branched arms share their prefix.** At a branch point each branch is emitted
  as a separate arm that repeats the common prefix atoms, so summing
  `sidechain_arm_sizes` over-counts heavy atoms. Use the individual lengths.
- **Backbone bonds are inter-ring-system only.** Both atoms must be ring atoms in
  different ring systems and the bond must lie outside every ring; a
  ring-to-sidechain bond, a sidechain-to-sidechain bond, and any bond inside a
  spiro/fused pair are never reported as backbone bonds.
- **Ring-free heavy-atom dihedrals are emitted only when `rings_total` == 0** (for
  DME: exactly 3 quartets, each canonicalized to the lexicographic minimum of the
  forward and reversed 4-tuple). Ring-bearing molecules always get an empty list.
- **Non-standard SYBYL types** (e.g. `PM6_C1` instead of `C.ar`) fall through to
  first-letter element inference and, if that also fails, to carbon. Check the
  reported atom/bond counts and element behaviour before trusting such a file.
- **numpy must be importable** even though the analysis is pure Python
  (see Dependencies).

## Failure modes

| symptom | cause | action |
|---|---|---|
| `ValueError: Unsupported extension: .<ext>` | input is not `.mol2`/`.data`/`.lmp` | return to step 1 and ask the user for a supported file |
| `ModuleNotFoundError: No module named 'numpy'` | the `python3` on `PATH` has no numpy | STOP and ask the user which python or module provides numpy; never install anything |
| `FileNotFoundError` naming the molecule | wrong `$MOL` path | re-check the absolute path in step 1 |
| `# atoms=0  bonds=0` on a mol2 | `@<TRIPOS>ATOM` lines have < 6 columns or their first field is not an integer | STOP; the mol2 is malformed - ask the user to regenerate it, do not add columns |
| `# atoms=<N>  bonds=0` on a mol2 | bond block missing or unparsable | step 3 ON FAIL applies: get a mol2 with a real `@<TRIPOS>BOND` block; never guess bonds with VMD |
| `# atoms=0` on a `.data`/`.lmp` | no `Atoms` section, or not `atom_style full` | convert to `atom_style full` upstream and re-run |
| every ring reported non-aromatic on a known aromatic molecule | `Masses` missing or wrong, so atoms defaulted to carbon at the wrong valence | fix `Masses` (step 3) and re-run |
| `Total rings:` far higher than chemically expected | the ring cap was raised and fused-perimeter envelopes were counted | use the default-cap report; see step 6 ON FAIL |
| `No polymerization head/tail detected` on a real monomer | input was `.data`/`.lmp`, or the mol2 has no `ar`/`Ar`/`2` bond orders, or fewer than 2 candidate atoms exist | supply the mol2 with aromatic/double bond orders; otherwise ask the user for the two site IDs |
| `IndexError` / `KeyError` inside `parse_data_file` | truncated or hand-edited LAMMPS data file | STOP and report the failing section; do not patch the data file blindly |
| `structure.json` empty or `JSONDecodeError` | the `sed -n '/^{/,$p'` filter was dropped from the pipeline | re-run step 8 exactly as written |
