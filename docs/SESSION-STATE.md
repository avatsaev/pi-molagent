# Session state — molagent rework

**Updated 2026-08-05.** Durable record so nothing is lost to context compaction.

---

## The four skills in scope

`ligpargen-from-mol` · `opls-pipeline` · `structure-analyze` · `polymer-builder`
plus the machinery they share: `molagent.json`, `extension/`, `lib/`, `steering/`.

## Where the code lives — READ THIS FIRST

`pi` loads **branch `shamil`** of
`~/.pi/agent/git/github.com/avatsaev/pi-molagent`. That is the only copy that
runs in pi.

Three other copies of the same skills exist on disk. A real small model found one
of them during testing and ran it instead of the package, silently undoing a rule
the package enforces:

| copy | what it is | status |
|---|---|---|
| `~/.pi/agent/git/github.com/avatsaev/pi-molagent` | **what pi loads** | authoritative |
| `~/pi-molagent-skills-standard` | git worktree, branch `skills-standard` | fast-forwarded to the merged tip; in sync |
| `~/.claude/skills` | Claude-era originals, not a git repo | `structure-analyze` synced; **others still stale** |
| `~/pi-skills-pro/skills` | separate checkout, not a git repo | `structure-analyze` synced; **others still stale** |

**Any fix applied only to the package leaves three shadows that can undo it.**

## Hard rules from the owner

- **RULE #3 — polymerization HEAD/TAIL come from the user. Always.** No tool
  determines them; `detect_head_tail.py` was deleted. Never derive them from
  charges, atom order, bond orders, symmetry, an analysis, or a recognised
  polymer. Enforced by guard G4 and by acceptance test **A3c**, which greps the
  package and fails if head/tail detection reappears.
- **Never edit the owner's input data to suit a tool.** If a tool cannot read a
  valid input, fix the tool. (`pm6.mol2` was edited once and reverted; it is
  byte-identical to baseline and must stay that way.)
- **Ask before deciding.** Do not choose between options on the owner's behalf.
- windfall partition is banned everywhere.

## What was done

| area | outcome |
|---|---|
| Branch merge | `skills-standard` (22 commits of cleanup) merged into `shamil` |
| §1 site facts in config | `cluster.accounts/partitions/preflight`; steering made site-neutral |
| §2 injected context | rules + resolved site facts every session, ≤70 lines |
| §3 guards | G1 placeholders · G2 blocked skill · G3 preflight · G3b account · G4 head/tail · G5 login-node |
| §4 preflight | real verdicts OK/TIGHT/FULL/SKIPPED/NOT-APPLICABLE/UNPARSEABLE |
| §5 onboarding | doctor is a checklist with discovery hints; `init --global` |
| §6 acceptance | `test/acceptance.mjs` — **20/20** |
| RULE #3 | head/tail determination removed package-wide |
| R1 container bind | input file's filesystem now bound |
| R2 polymer-csp | `--partition hp` removed; whole-dimer route restored |
| R4 wait loop | completion judged by the job's `DONE` marker, not `squeue` |
| R5 / R7 / example path | log provenance restored; clean out-of-pi errors; `~/lammps/bin/lmp` |
| `~`/`$HOME` expansion | expanded once in `loadConfig`; `$SLURM_JOB_ID` etc. deliberately not |

## Proof it works

- **T1** y6 whole vs fragmented → `TOTAL_INSTANCE_MISMATCHES=0`
- **T2** pm6 2-mer vs 5-mer → force fields byte-identical (same md5)
- **A9 round 3**, real small model (Haiku 4.5), no role-play framing →
  **S1 / S2 / S5 / S8 all pass**
- Results: `/xdisk/ssaiev/ssaiev1/test_pi_molagent/equivalence/REPORT.md`

## In progress

**Syncing the remaining skills into the two non-git shadow copies.**

Already done: `structure-analyze` in both, synced as a unit — the package's
`describe_molecule.py` calls `detect_all(max_ring_size=...)` which their older
`auto_detect.py` does not accept, so a partial file-by-file copy raises
`TypeError`. **The same coupling risk applies to the remaining skills: verify
before copying.**

Remaining:

| copy | skill | files | diffs vs package |
|---|---|---|---|
| `~/.claude/skills` | ligpargen-from-mol | 4 | 4 |
| | opls-pipeline | 58 | 17 |
| | polymer-builder | 32 | 12 |
| `~/pi-skills-pro/skills` | ligpargen-from-mol | 4 | 4 |
| | opls-pipeline | 55 | 12 |
| | polymer-builder | absent | — |

Backups of the pre-sync state: session scratchpad `stale-copies-backup/`.

## Open, not blocking

- `bo.mol2` carries 29 chemically impossible `am` bonds (detected, not fixed —
  fixing it would mean editing an input, which is forbidden without a decision).
- `dihedral-fit-pipeline`, `dft-charges`, `gaussian-*`, `polymer-csp` were out of
  scope; they inherit §1/§2 but their SKILL.md files were not rewritten.

## How to verify anything quickly

```bash
cd ~/.pi/agent/git/github.com/avatsaev/pi-molagent
node --experimental-strip-types test/acceptance.mjs        # 20/20
python3 skills/structure-analyze/scripts/describe_molecule.py <mol2>
git diff --quiet 5a5b8b2 -- skills/opls-pipeline/examples/inputs/pm6.mol2 && echo "inputs untouched"
```
