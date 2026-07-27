# The Polymer CSP Skill — How It Works, End to End

A plain-language walkthrough of every stage, from the monomer you hand it to the
final GIWAXS patterns. Written from a code audit (file:line verified), not memory.
Honest caveats and code-vs-doc discrepancies are collected at the end — read them.

---

## 0. What you provide (the only inputs)

One folder with two files:

- `input/polymer.mol2` — the monomer, with explicit hydrogens.
- `input/config.json` — declares, at minimum:
  - `head_atom_id`, `tail_atom_id` — the two atoms that become the polymerization
    points. **You may give the capping hydrogens** (e.g. 86, 87); the skill walks
    each H to its heavy parent automatically.
  - `polymer_name`, `mol2_path`, plus informational fields
    (`head_ring_label`, `tail_ring_label`, `charge_model`, `sidechain_method`).

That is the whole contract. You run:
```
bash PIPELINE/RUN_PIPELINE.sh <workdir> --confirm-ht [--exp-image <experimental_giwaxs.png>]
```
(`--exp-image` is optional — GIWAXS always simulates patterns; it only scores them
against a measured image if you pass one.) Everything below happens automatically,
stopping at four safety gates.

---

## The funnel in one sentence

Make a good force field → generate thousands of trial crystal packings cheaply →
rank them by a cheap energy → keep the distinct ones → confirm the best with DFT
(twice, coarse then fine) → prove you didn't throw away a real winner → simulate
the X-ray pattern of the survivors.

---

## Stage 00 — Confirm Head/Tail (blocking gate)

The whole pipeline is built on the two atoms you named, so it stops and shows you
what they resolve to: e.g. "HEAD id 86 → parent atom 5 (carbon, sp2); TAIL id 87 →
parent atom 57 (carbon, sp2); polymer type CONJUGATED." Nothing proceeds until you
pass `--confirm-ht`. A typo here would waste the entire run, so this gate is real,
not cosmetic.

---

## Stage 01 — Force field (the clever part)

**The key idea: parameterize a *dimer*, not the monomer.** OPLS atom types are
decided by each atom's local neighborhood (1–2 bonds out, plus aromaticity). In a
real crystal the backbone bond that crosses from one monomer to the next only
*exists inside a dimer*. If you parameterize a lone monomer, the tool sees terminal
hydrogens on the connecting carbons and types them as chain *ends* — wrong for the
polymer interior. The dimer's central bond **is** that periodic bond, so its middle
atoms get the correct "interior" types. (Mandatory for donor–acceptor polymers,
cheap insurance for symmetric ones.)

**What actually happens:**
1. Build a 2-monomer chain with the `polymer-builder` skill (regio head-to-tail,
   coplanar junction). For pro_e_oeg: 87 + 87 − 2 (the two junction hydrogens
   removed) = **172 atoms**.
2. Run **LigParGen** on the whole dimer (charges = CM1A-LBCC), on SLURM. 172 atoms
   is under the 200-atom limit, so it goes whole (no fragmenting).
3. **Extract the polymer force field:** for each monomer atom, find its two copies
   in the dimer and keep the one *deepest* from any chain-end hydrogen (the most
   "polymer-interior" copy); take that copy's atom type and charge. Trim the
   coefficient tables down to only the types actually used — this drops the
   terminal-only parameters.
4. **Crystal-align:** strip the Head/Tail atoms, add the periodic bond between their
   neighbors, orient the chain along X, and make an orthorhombic box.
5. **Apply the force field** onto that geometry → `final/polymer.data`: a single
   periodic monomer repeat unit with real masses, charges, and all bonded/nonbonded
   terms.
6. **Verify (6 checks):** all files present · net charge ≈ 0 · periodic bond
   1.55 ± 0.05 Å · no atom overlaps · a LAMMPS single-point actually runs with no
   missing coefficients · all energies finite.

Runs on the login node except LigParGen and the verify single-point (SLURM).

---

## Stage 02 — Backbone packings (where "18 cells" comes from)

**K = number of aromatic ring-systems in one monomer.** pro_e_oeg has two (PRO and
E), so K = 2. (K is *not* "polymers per cell" — that's a separate thing.)

The skill enumerates trial packings by turning three physical knobs:
- **Backbone twist:** the one inter-ring dihedral is set to either 0° ("A") or
  180° ("B"). → 2 options per chain.
- **Monomer vs dimer cell:** `M_` = one chain in the box; `D_` = two chains
  π-stacked. The dimer adds two more knobs: whether the second chain is flipped
  upside-down (`F`), and whether it's slipped half a repeat along the backbone
  (`off0`/`off1`).

Counting: 2 monomer cells + (2 × 2 twists × 2 flip × 2 slip) = 2 + 16 = **18 cells**.

Reading a name like `D_AB_AAF_off1`: dimer; chain-1 twist 180°; chain-2 twist 0°,
flipped, slipped. The starting box is orthorhombic; the chain-axis length comes from
the real backbone geometry, the lateral size from the molecule's extent plus a
buffer, and the stacking distance from a fixed rule. **These are just starting
boxes** — the true cell shape is found later by LAMMPS.

---

## Stage 03 — Sidechains

For each of the 18 cells, generate **50 conformers** by "Method A" — a seeded
random walk that grows each sidechain atom-by-atom, biased outward, avoiding clashes
with the rings. 18 × 50 = **900 structures per protocol**.

A conformer is **kept** if it passes the *hard* check (right atom count, stays in
the box). A separate *quality* check (strict close-contacts, bond lengths) is
tracked but **not** used to reject — the random walk knowingly leaves tight H–H
contacts that LAMMPS repairs in the next stage. (This is why you see "hard 900/900,
quality 0/900" — that's expected, not a failure.)

---

## Stage 04 — LAMMPS relaxation + cheap ranking (gate: crash > 20%)

1. **Merge FF onto each conformer** — the stage-03 files have geometry only; this
   step stamps the stage-01 force field onto every structure by matching atom types
   through a rebuilt atom map, and re-derives all angles/dihedrals/impropers from the
   bond graph.
2. **Submit LAMMPS**, one SLURM job per (protocol × cell), each running its ~50
   conformers in sequence (16 cores, high_priority). Each run does: energy
   minimize → **hot anneal (NVT)** → **300 K NVT** → **cold densify (NPT, full
   triclinic box relaxation to zero pressure)** → final minimize. The NPT stage is
   what lets the cell shape and volume find the real packing.
3. **Protocols** differ in *how hot the anneal is* (500 K vs 1000 K) and *how cold the
   final densification is* (70 K vs 150 K). Five `.in` files ship (F, H03, H04, H07,
   H10) but only ~3 are thermally distinct (F≡H07, H03≡H04; only H10 differs) — see
   Known limitations. The default run uses F, H04, H07, H10.
4. **Harvest:** each finished run prints `CRYSTAL_PREDICT_FINAL_PE = …` (also the
   success marker); the harvester greps energy, volume, density.
5. **Rank (`e_at = PE / atom count`).** Dividing by atom count makes a 1-chain cell
   and a 2-chain cell directly comparable (energy is otherwise proportional to
   size). Output: a leaderboard sorted best-first, and `topN.csv` (the top 60 by
   default) handed to dedupe.

Gate: if more than 20% of LAMMPS runs crashed, STOP.

---

## Stage 06 — Deduplicate to distinct basins (SLURM, pymatgen)

Many of the top-60 are the same crystal reached from different starting points.
Walking the leaderboard best-first, each structure is compared to the ones already
kept using pymatgen's `StructureMatcher` (tolerances ltol 0.2, stol 0.3, angle 5°,
compared on the primitive cell). A match → it's a duplicate (its "basin" grows); no
match → it's a new distinct basin, and because we go best-first, the lowest-energy
member is the one kept. Output `distinct.csv` — one row per basin — is what DFT
relaxes, so VASP never wastes time on duplicates.

(A structure-file detail: LAMMPS files have no element names, only masses, so a
small mass→element table infers them. For anything VASP-facing, the atom order in
the structure file is locked to the pseudopotential order — this "C2 lock" prevents
a silent element-mismatch that would give confidently-wrong energies for polymers
containing N/F/Cl.)

---

## Stage 07 — VASP loose screen (gate: convergence < 80%)

DFT-relax every distinct basin, coarsely. Each structure gets a POSCAR (from the
LAMMPS geometry), a POTCAR (pseudopotentials concatenated in the locked order), a
Γ-centered k-mesh (`N = round(30/length)` per axis — never a global 1×1×1, which
would ruin ranking), and the tier-A INCAR. Settings: **PBE + D3-BJ dispersion**
(mandatory for π-stacking), ENCUT 520, full cell+atom relaxation, forces converged
to **0.03 eV/Å** — deliberately loose and cheap (64 cores, 12 h) so many candidates
can be screened. Gate: if fewer than 80% converge, STOP.

---

## Stage 08 — VASP tight final

Take the **12 lowest-energy converged** loose structures and re-relax them tightly:
same level of theory, but forces to **0.01 eV/Å** with a bigger budget (90 cores,
48 h). These are the near-publication-quality geometries and energies that produce
the final ranking and feed GIWAXS. (Loose and tight differ *only* in force
tolerance and iteration budget — same physics.)

---

## Stage 09 — Recall gate (the falsifier, blocking)

Asks the uncomfortable question: **did the cheap OPLS screen throw away a real
winner?** It can't re-check everything, so it picks an *adversarial* sample of the
rejected structures — the near-misses just below the cut, the densest and sparsest
in each energy band (OPLS's known weak spot is packing density), plus the single
worst structure as a broken-pipeline tripwire — DFT-relaxes them, and checks whether
any lands below the winners' energy **and** is a genuinely different structure. If
one does, the funnel missed something and the run STOPS before GIWAXS. Energies are
compared on the same (loose) footing so the test is apples-to-apples. On this run:
**PASS** (16 rejects checked, none was a missed winner).

**Scope — what this gate does and does NOT re-check (by design):** the gate guards the
ONE boundary where the ranking *method changes* — cheap OPLS force field → real DFT —
because that switch of tools is the only place there is genuine reason to doubt the cheap
proxy tracked the truth. It deliberately does NOT re-litigate the loose→tight VASP cut:
that is DFT→DFT (same method, tighter convergence, correlation ~0.905), and a funnel that
re-checks "what if rank 13 would have won at tight?" would, by the same logic, have to
re-check rank 4000 at every stage — i.e. never filter at all. Trusting a same-method cut
is the funnel working as intended, not a gap. The one genuine (small) limitation: a
candidate silently removed by the pre-VASP dedupe merge is not in the reject pool, so if
StructureMatcher over-merged two packings that DFT would separate, the gate won't see the
lost one. In practice the merge tolerance rarely collapses truly-distinct packings.

---

## Stage 10 — GIWAXS (simulate the X-ray pattern)

For each converged tight structure: convert to CIF, then run **your validated GIWAXS
simulator** (`scripts/step08_giwaxs/giwaxs_reference.py`, a byte-identical copy of your
`simulate_giwaxs.py`) — full polycrystalline, an **orientation mix (default 35% edge-on
+ 65% face-on**, set with `--edge-frac`), with the physics corrections built in:
missing-wedge mask, Yoneda enhancement, mosaic spread (arcs), polarization,
Debye-Waller, peak broadening. Output per structure: a 3-panel (edge/face/mixed)
`pattern.png` + the mixed `pattern.npy`. **Experiment comparison is OPTIONAL**: patterns
are always produced; only if you pass `--exp-image` does it also score each (L2 + cosine)
and write a ranked `REPORT.md`. Runs on SLURM (base conda env has pygidsim/pymatgen).

---

## The four blocking gates (where it will stop on its own)

| Gate | Condition | Why |
|---|---|---|
| 00 Head/Tail | until you `--confirm-ht` | everything is built on these atoms |
| 04 LAMMPS crash | > 20% crashed | force field or setup is wrong |
| 07 loose converge | < 80% converged | can't rank on mostly-failed DFT |
| 09 recall gate | a real winner was discarded | the funnel is missing structures |

---

## Known limitations (current shipped behaviour)

Real properties of the code as shipped (not hidden bugs). Fuller history/benchmarks: `notes/HISTORY.md`.

1. **Protocols share schedules but are NOT redundant.** 5 `.in` files ship (F, H03, H04,
   H07, H10) spanning **3 thermal schedules**: **F / H07** (500→300→NPT 70 K) and **H03 /
   H04** (1000→300→NPT 70 K) run byte-identical LAMMPS commands and differ ONLY by the
   `velocity create` seed; only **H10** (NPT 150 K) is a distinct schedule. (The "Lz" once
   shown in their titles is never applied — cosmetic.) BUT the seed pairs are NOT
   interchangeable: in the validated foundation the top-100 most-stable OPLS structures
   split H03 38 / H04 26 / F 14 / H10 13 / H07 9 — all 100 came from these 5, and each
   seed finds different basins. Do NOT drop a "replica" to save compute; you lose real
   winners (dropping H03 alone would have cost 38 of the top 100). The 6th original
   protocol H02 WAS safely cullable (0 of the top-100). Default = all 5.
2. **Per-structure seed is inert.** The launcher computes a per-struct seed but the
   `.in` files hardcode one numeric seed, so every struct in a protocol reuses it.
3. **Charge model.** Charges are CM1A-LBCC; the `config.json` `charge_model` field is
   informational (no stage reads it). Neutralization is a uniform residual spread.
4. **No auto-restart on the VASP NSW cap** — a relaxation that hits the ionic-step cap
   is not auto-continued.
5. **Stages 01–03 run on the login node** (structure-analyze / polymer-builder). The
   heavy stages (LAMMPS, dedupe, VASP, GIWAXS) go to SLURM.
6. **Universality — all atom roles derived per-molecule; validated on pro_e_oeg (K=2)
   and Polypro_e_amth (K=5, 2 junctions, branched sidechains).** H/T anchors, backbone
   atoms + ordering, junctions, and sidechain arms are DERIVED from your mol2 + config
   H/T (`step02/01_derive_backbone_roles.py`, `step03/01_derive_sidechain_roles.py`), not
   hardcoded. step02 handles any K via a general ring-system path walk; a length filter
   drops physically-impossible dimer cells (different-length chains can't share one Lx).
   step03 places any number of junctions × arms, branched, via tree-aware placement.
   Both were verified byte-identical to the validated pro_e_oeg output. **Scope limits:**
   K (ring-systems/monomer) ∈ {1..6} (K≥7 exceeds the job budget); sidechains must be
   acyclic trees — no ring-containing sidechains, and no sidechain bridging two junctions
   (both rejected with a clear error); conjugated backbone (each ring system has an
   aromatic ring). A full end-to-end K=5 funnel run (through VASP/GIWAXS) is still
   pending.

---

## Analysis discipline — π-stacking (READ before concluding)

A real mistake was made and corrected; this rule exists so it does not recur.

**The mistake:** π-stacking was judged by fitting **one plane to a whole polymer
backbone** and taking the angle between two chains' planes (~79° → "not π-stacked").
WRONG: conjugated backbones twist (inter-ring dihedral, e.g. AB = 180°), so a single
"chain plane" is a meaningless average. Measured ring-by-ring, the structure is stacked.

**The rule — always measure π-stacking RING-BY-RING with the validated tool:**
```
python3 PIPELINE/lib/analyze_stacking.py <CONTCAR|POSCAR|cif>     # run on SLURM
```
It splits chains, detects individual rings, classifies aromatic (thiophene, has S) vs
dioxy (non-aromatic, ≥2 O), and reports inter-chain ring-pair interplanar distance /
slip / tilt + a verdict. Cofacial aromatic π-stack ≈ 3.3–4.0 Å, near-parallel (<~15°).
Do NOT hand-reason a chain-level plane angle.

**General guardrail (every structural/energetic conclusion):**
1. Don't conclude from ONE computed number without checking the method's assumptions
   hold for this system (a "chain plane" is meaningless for a twisted backbone).
2. Cross-check an INDEPENDENT signal first — the GIWAXS peak (a ~3.6 Å stack → q ≈ 1.7
   Å⁻¹) and a VESTA view. If two signals disagree with your metric, the metric is wrong.
3. Prefer a tested script over ad-hoc geometry; if none exists, write and validate one.

(Per-structure π-stacking results for pro_e_oeg, e.g. 026 vs 036, are in `notes/HISTORY.md`.)

---

## Provenance, benchmarks, history

Why the funnel is OPLS→VASP (what cheap rankers were evaluated and dropped), the VASP
parameter provenance (measured vs. convention), the LAMMPS protocol selection, and the
dimer-FF rationale all live in ONE place: **`notes/HISTORY.md`**. None of it is duplicated here.

## Where the validated example lives

`.../crystal_v2/pipeline_smoke/full_e2e/` (first full run, H10-only) and
`.../crystal_v2/top10_winners/` (top-10 by VASP energy with GIWAXS + π-stacking column).
