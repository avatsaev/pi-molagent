# forcefield-opls examples

Twelve real runs. Every one was produced by these commands and nothing else:

```bash
S="$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh"
bash "$S" prep <input> <outdir>                                  # non-mol2 only
bash "$S" plan <input> <outdir> --improper-style harmonic
bash "$S" run  <outdir>
```

No hand steps and no intervention between the plan and the finished file. A step
you have to remember is a step the skill failed to own.

Absolute paths in the shipped copies are rewritten to `<OUTDIR>`,
`$MOLAGENT_PKG_ROOT` and `$HOME`. Everything else is verbatim.

---

## `whole_vs_fragmented/` — the same molecule down both routes

The strongest test of the fragmented path: take one molecule small enough for
the whole route, then force it through fragmentation and compare.

```bash
bash "$S" plan mol.mol2 whole/      --improper-style harmonic
bash "$S" plan mol.mol2 fragmented/ --improper-style harmonic \
     --force-fragment --max-fragment-atoms 120
```

| | atom | bond | angle | dihedral | improper | fragments |
|---|---:|---:|---:|---:|---:|---:|
| `whole/` | 24 | 41 | 82 | 141 | 22 | 1 |
| `fragmented/` | 24 | 41 | 82 | 141 | 22 | 4 (9 / 66 / 87 / 110 atoms) |

Every type count identical. Every distinct parameter value identical. And at the
instance level, using `opls-pipeline/scripts/bench_whole_vs_fragmented.py`:

```
ATOM_MISMATCH:      0/158
BOND_MISMATCH:      0/167   only_whole=0  only_frag=0
ANGLE_MISMATCH:     0/308   only_whole=0  only_frag=0
DIHEDRAL_MISMATCH:  0/456   only_whole=0  only_frag=0
IMPROPER_MISMATCH:  0/36    only_whole=0  only_frag=0
TOTAL_INSTANCE_MISMATCHES = 0
```

**The two routes are interchangeable.** Impropers included — see "Improper types"
below for why that is not automatic.

## `chain_scaling/` — the same chemistry at four chain lengths

A monomer grown to 1, 2, 3 and 5 repeat units. The first stays under the size
limit and goes whole; the rest cross it and fragment. If the pipeline is sound,
growing the chain must not change the force field.

| | atoms | route | fragments | atom | bond | angle | dihedral | improper |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| `n1` | 158 | whole | 1 | 24 | 41 | 82 | 141 | 22 |
| `n2` | 314 | fragmented | 3 | 24 | 41 | 82 | 141 | 22 |
| `n3` | 470 | fragmented | 5 | 24 | 41 | 82 | 141 | 22 |
| `n5` | 782 | fragmented | 9 | 24 | 41 | 82 | 141 | 22 |

Identical throughout, and every adjacent pair compares as `ALL PARAMETER SETS
IDENTICAL`. A five-fold change in size and a change of route move nothing.

## `improper_styles/` — the choice the skill refuses to make for you

Same molecule, same route, both answers to `--improper-style`:

```
cvff/      1  10.5 -1 2  # ..._O1        harmonic/  1  136.4 0  # ..._O1
           2   2.5 -1 2  # ..._S1                   2   86.6 0  # ..._S1
```

`cvff` is what LigParGen produces (K, d, n). `harmonic` is the OPLS production
override applied by `18_apply_harmonic_impropers.py`: K = 86.6, or 136.4 when any
of the four atoms is oxygen, chi0 = 0. Both give 22 improper types here, and in
both the oxygen-bearing type is the stiffer one.

`plan` will not run without the flag. These are different functional forms with
different constants, so the answer changes the physics of every out-of-plane
term. (`nharmonic` is a **dihedral** style; there is no `improper_style nharmonic`.)

## `input_formats/` — the same molecule read two different ways

`from_mol2/` reads a Tripos mol2, whose bond orders come out of the file.
`from_pdb/` starts from `inputs/pm6_derived.pdb`, a PDB written from that same
mol2. PDB carries **no bond orders at all**, so OpenBabel had to infer them from
the geometry — and `plan` refused to continue until that was confirmed.

| | bond orders | atom | bond | angle | dihedral | improper |
|---|---|---:|---:|---:|---:|---:|
| `from_mol2/` | read | 24 | 41 | 82 | 141 | 22 |
| `from_pdb/` | **perceived** | 24 | 41 | 82 | 141 | 22 |

`TOTAL_INSTANCE_MISMATCHES = 0`. The perceived orders were right here, and the
force field is bit-identical.

**That is not a licence to skip the confirmation.** It shows perception worked on
*this* molecule. The gate exists because RDKit and OpenBabel can infer the same
wrong orders from the same coordinates, and nothing downstream would catch it —
the run would succeed and the numbers would be wrong. `from_pdb/prep.json`
records `"bond_orders": "perceived"` so the provenance survives into `REPORT.md`.

## `above_the_limit/` — molecules that fragment on their own

Two molecules past the designer's size limit, taking the fragmented route with no
flags: 208 atoms into 6 fragments, 244 atoms into 5.

---

## Improper types

Improper *types* are only coefficient containers — the atoms and their order live
per instance. `23_dedupe_impropers.py` merges types that share both a coefficient
and an atom-type signature, and it runs on both routes deliberately so the two
converge on the same minimal set. The tables above show that working: 22 types on
both routes, at every chain length.

## Bridge radius

`chain_scaling/` and the rest all used the default bridge radius. Some
topologies cannot: where two ring systems are joined by a single bond, the
bridge around that cut grows to span both of them and overshoots the size cap.

`plan` then steps the radius down (8, 6, 5, 4, 3) and takes the first design
that passes preflight. That is safe because preflight checks **coverage**
independently of size — on one real molecule radius 3 covered only 418 of 420
angles and was rejected, while radius 4 covered 420/420 and passed. A radius
that passes is a complete design, not a cheaper one.

Verified on a molecule outside this tree: reading it as a native mol2 (radius 8)
and as a converted V2000 `.mol` with a different atom ordering (radius 4)
produced the same 21/32/62/102/20 type counts and identical pair, bond, angle
and dihedral parameter sets.

When no radius works the plan refuses and lists all five with their reasons.
One 505-atom molecule needed 211-atom bridges at every radius; BOSS fails above
roughly 200, so that molecule is simply out of reach of the fragmenter, and
saying so is the correct outcome.

## Two bugs these runs exposed

Both were pre-existing, both silent, both found by the verification gate.

**Impropers kept the wrong central atom on larger molecules.**
`17_fix_improper_centers.py` matched atoms between the mol2 and the LAMMPS file by
exact rounded coordinate, which fails on a rounding boundary: a mol2 value of
`21.6725` rounds to `21.672`, while the same atom round-tripped through VMD comes
back as `21.672501` and rounds to `21.673`. The atoms are 0.000001 Å apart. Every
unmatched atom left its impropers with whatever VMD had guessed — position 4 for
some fused-ring sp2 centres, which is wrong under `improper_style harmonic`. It
grew with size: 0 bad on 158 atoms, 2 of 108 on 470 atoms, 10 of 180 on 782. The
lookup now falls back to the neighbouring cells and takes the nearest atom within
0.01 Å; bonded atoms are never closer than about 0.9 Å, so it cannot mis-match.

**The box did not contain the molecule.** VMD was handed a fixed 70 Å cell
regardless of molecule size, so a 99.8 Å chain wrote 216 atoms outside its own
box and LAMMPS would refuse to read the file. The box is now sized from the
molecule's extent plus a margin, with 70 Å kept as a floor so everything that
already fitted is unchanged. The gate now also checks it.

## Reading `verify.log`

```
VERDICT: PASS
  atom count              ok    158 in final.lmp, 158 in the structure
  sections                ok    all 11 present
  masses                  ok    no isotope-rounded values
  charge sum              ok    SUM_Q=+0.0000 over 158 atoms (tolerance +/-0.5)
  no missed instances     ok    no MISSES file
  box contains atoms      ok    all atoms inside the declared box
  improper centres        ok    all 36 have the central atom at position 1
  no duplicate impropers  ok    none
```

Any `FAIL` renames the deliverables to `*.QUARANTINE` and sets `STATE=FAILED`.

Both improper checks read `final.lmp` itself — every quadruplet's first atom must
be bonded to the other three. An earlier version grepped `fix_imp.log` for a
summary line instead; that checks that a step ran, not that the file is right, so
it quarantined good files whose log was missing and would have passed a file
whose fix silently did nothing.

## Charge sums

`SUM_Q` is `+0.0000` on the whole route and small but non-zero on the fragmented
one. That is expected: there CM1A-LBCC charges are computed per fragment, so the
total need not land on an exact integer. It is also the one term that differs
between the two routes — the bonded and van der Waals terms are bit-identical.
For production accuracy run the `dft-charges` skill on the `final.mol2` +
`final.lmp` pair.
