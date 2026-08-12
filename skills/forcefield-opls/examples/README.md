# forcefield-opls examples

Three real runs, produced by exactly two commands each and nothing else:

```bash
S="$MOLAGENT_PKG_ROOT/skills/forcefield-opls/scripts/opls.sh"
I="$MOLAGENT_PKG_ROOT/skills/opls-pipeline/examples/inputs"

bash "$S" plan "$I/pm6.mol2"      <outdir>   &&  bash "$S" run <outdir>
bash "$S" plan "$I/IEICO-4F.mol2" <outdir>   &&  bash "$S" run <outdir>
bash "$S" plan "$I/bo.mol2"       <outdir>   &&  bash "$S" run <outdir>
```

No flags, no hand steps, no intervention between plan and the finished file.
That is the point of the test: a step you have to remember is a step the skill
failed to own.

Absolute paths in the shipped copies are rewritten to `<OUTDIR>`,
`$MOLAGENT_PKG_ROOT` and `$HOME`. Everything else is verbatim.

| dir | molecule | atoms | route | fragments | job time | verdict |
|---|---|---:|---|---:|---:|---|
| `outputs/pm6`   | PM6      | 158 | WHOLE      | 1 | 33 s | PASS |
| `outputs/ieico` | IEICO-4F | 244 | FRAGMENTED | 5 | 80 s | PASS |
| `outputs/bo`    | bo       | 208 | FRAGMENTED | 6 | 76 s | PASS |

Each directory holds `plan.json` (the frozen contract), `PLAN.txt` (what the
user was shown and confirmed), `REPORT.md`, `final.lmp`, `final.mol2` and the
two logs that matter: `logs/verify.log` and `logs/job.log`.

## Route

The route is decided by total atom count, hydrogens included, against
`WHOLE_ATTEMPT_MAX = 200` in `opls-pipeline/scripts/08_auto_design.py`.

Above that, BOSS does not fail — it produces 0-byte output and returns success,
which is why the limit is enforced before submission rather than discovered
afterwards.

Note that `ligpargen-from-mol/SKILL.md` describes the same limit as "200 **heavy**
atoms" and cites y6 at "187 heavy" and bo at "208 heavy". Both figures are total
atom counts: y6 is 187 total / 101 heavy, bo is 208 total / 109 heavy. Gating on
heavy atoms would route a 199-heavy, roughly 380-total molecule down the whole
path, straight into the silent failure.

## Agreement with the opls-pipeline reference outputs

Every one of these was compared against the reference `final.lmp` for the same
molecule in `opls-pipeline/examples/outputs/`, using that skill's own
instance-level comparator:

```bash
python3 ../../opls-pipeline/scripts/bench_whole_vs_fragmented.py \
    --whole      ../../opls-pipeline/examples/outputs/pm6/final.lmp \
    --fragmented outputs/pm6/final.lmp
```

| molecule | atoms | bonds | angles | dihedrals | impropers |
|---|---:|---:|---:|---:|---:|
| pm6      | 0/158 | 0/167 | 0/308 | 0/456 | see below |
| IEICO-4F | 0/244 | 0/258 | 0/466 | 0/700 | see below |
| bo       | 0/208 | 0/219 | 0/408 | 0/616 | see below |

Zero mismatches on every atom, bond, angle and dihedral instance.

**Impropers differ, and the difference is the style, not the topology.** The
improper *quadruplets* are identical — 36/36, 68/68 and 40/40 atom sets match
exactly, with `only_whole=0 only_frag=0`, so both files restrain the same atoms
about the same centres. Only the coefficients differ:

```
reference:   1 2.5 -1 2      <- improper_style cvff      (K, d, n)
new:         1 136.4 0       <- improper_style harmonic  (K, chi0)
```

`harmonic` is the default in `09b_finalize.sh` (`IMPROPER_STYLE="harmonic"`,
K = 86.6 / 136.4 per project convention) and is what `lammps_defaults.improper_style`
asks for. The shipped `opls-pipeline` reference outputs predate that default and
are the stale side of this comparison, not this one.

## Reading `verify.log`

```
VERDICT: PASS
  atom count              ok    158 in final.lmp, 158 in the structure
  sections                ok    all 11 present
  masses                  ok    no isotope-rounded values
  charge sum              ok    SUM_Q=+0.0000 over 158 atoms (tolerance +/-0.5)
  no missed instances     ok    no MISSES file
  improper centres        ok    all 36 have the central atom at position 1
  no duplicate impropers  ok    none
```

Any `FAIL` renames the deliverables to `*.QUARANTINE` and sets `STATE=FAILED`.

The two improper checks read `final.lmp` itself — every quadruplet's first atom
must be bonded to the other three, which is what `improper_style harmonic`
requires. An earlier version grepped `fix_imp.log` for a summary line instead;
that checks that a step ran, not that the file is right, so it quarantined good
files whose log was absent and would have passed a file whose fix silently did
nothing.

## Charge sums

`SUM_Q` is `+0.0000` for pm6 (whole route) and `+0.1228` / `-0.0504` for the two
fragmented ones. That is expected: on the fragmented route CM1A-LBCC charges are
computed per fragment, so the total need not land on an exact integer. For
production accuracy run the `dft-charges` skill on the `final.mol2` + `final.lmp`
pair.
