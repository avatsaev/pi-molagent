---
name: wrap-unwrap
description: Wrap or unwrap molecular structures under orthorhombic PBC across LAMMPS data, mol2, xyz, pdb formats. Unwrap keeps molecules whole (no bond crosses PBC). Triclinic is hard-rejected. Use when the user says "wrap", "unwrap", "make molecules whole", "fold into box", "remove PBC jumps", or "prepare for visualization / COM analysis" on a single structure file. Pure script-driven — no per-invocation thinking required.
---

# wrap-unwrap

Wraps atoms into the simulation box or unwraps molecules across periodic boundaries, producing a new structure file in the same format as the input. Unwrapping makes each molecule contiguous by removing PBC image jumps; wrapping folds all atoms back into the box and updates image flags. Format-agnostic (auto-detected from the INPUT file's extension). Orthorhombic boxes only.

## When to use

- User says "wrap", "unwrap", "make molecules whole", "fold into box", "remove PBC jumps", or "prepare for visualization / COM analysis" on a single structure file.

Do NOT use when:
- The box is triclinic (xy xz yz nonzero, or alpha beta gamma not 90 degrees) — this skill hard-rejects triclinic.
- The task is per-frame trajectory streaming (`.lammpstrj` with many frames) — use `rg-trajectory` or `interring-dihedrals` instead.

## Dependencies

None — pure local analysis; reads no config.

## Inputs / outputs

**Inputs:**
- Structure file: LAMMPS `.data` / `.lmp` / `.lammps`, `.xyz`, `.mol2`, or `.pdb` (format auto-detected from extension).
- Box dimensions: read from the file if present (LAMMPS header, xyz `Lattice="..."`, PDB `CRYST1`), else supplied via `--box` or `--box-lo`/`--box-hi`. For LAMMPS input, the box always comes from the file header — see step 2a for the CLI-flag precedence rule.
- Bonds: LAMMPS `Bonds` section, mol2 `@<TRIPOS>BOND`, PDB `CONECT` if present, else auto-detected via covalent radii × 1.2 (O(N) cell-list, min-image distance). See step 2b for exactly which format uses which source and when `--bonds` actually takes effect.

**Outputs:**
- Wrapped file: every atom satisfies `box_lo[d] <= x[d] < box_hi[d]` for each dimension. LAMMPS image flags accumulate (input flags + n shifts). Non-LAMMPS formats have no image flags.
- Unwrapped file: each molecule is contiguous — no bond crosses a periodic boundary (enforced by `|r_i[d] - r_j[d]| < L[d]/2` unless `--no-strict`). LAMMPS image flags zeroed; real coordinates absorb all PBC history. Non-LAMMPS formats write the unwrapped real coordinates directly.
- Both representations describe the same physical system: a LAMMPS single-point energy computed on the wrapped file and on the unwrapped file agrees to machine precision. Wrapping and unwrapping never change energies or forces.

The output file always contains data in the INPUT's detected format, regardless of the extension given to `-o`. There is no format conversion — if the input is `.data`, writing `-o result.xyz` still produces LAMMPS-format text inside `result.xyz`. Always give `-o` an extension from the same format family as the input.

## Procedure

Run every command below from inside this skill's directory (`skills/wrap-unwrap/`) so the relative `scripts/*.py` paths resolve.

### 1. Validate the box (mandatory first step)

```bash
python3 scripts/validate_box.py <input_file>
```

**CHECK:**
- Exit code 0, stdout starts with `OK` → box is orthorhombic or absent. Proceed to step 2.

**ON FAIL (nonzero exit):**
- Stderr contains `TRICLINIC` → exit code 1. Stop. Report to the user: the box is triclinic and this skill does not support it. Do not attempt wrap or unwrap.
- Stderr contains `ERROR: unknown file extension` → exit code 1. Verify the file path and that its extension is one of `.data`/`.lmp`/`.lammps`/`.xyz`/`.mol2`/`.pdb`.
- Stderr contains `ERROR: empty xyz` → exit code 1. The xyz file has fewer than 2 lines; verify the file is not truncated.
- Stderr contains `WARN: could not parse tilt factors` → exit code 1. The LAMMPS header's `xy xz yz` line is malformed; report to user.
- Exit code 2, stderr shows a `usage:` line → the script was called with the wrong number of arguments (not exactly one file path). Re-run with exactly one argument.
- Any other traceback → read stderr verbatim and report the exact error; do not guess.

### 2. Decide wrap vs unwrap

Apply the first matching rule:
- User's request contains "unwrap", "make whole", "make contiguous", "remove PBC jumps", or "for COM analysis" → go to step 2b (unwrap).
- User's request contains "wrap" or "fold into box" and does not also ask to make molecules whole → go to step 2a (wrap).

**CHECK:**
- Exactly one of the two rules above matched → proceed to that subsection.

**ON FAIL:**
- Neither rule matched, or both matched (contradictory request) → stop and ask the user to state explicitly whether they want "wrap" or "unwrap" before running any script.

#### 2a. Wrap (fold all atoms into the box)

```bash
python3 scripts/wrap.py <input> -o <output> \
    [--box Lx,Ly,Lz | --box-lo ax,ay,az --box-hi bx,by,bz]
```

- `--box Lx,Ly,Lz`: box dimensions assuming `box_lo = (0, 0, 0)`.
- `--box-lo ax,ay,az --box-hi bx,by,bz`: explicit box bounds.
- `wrap.py` has no `--bonds` flag. Do not pass one — argparse will reject it with `unrecognized arguments`.
- **Omit box flags when:** LAMMPS data (box always taken from the header, CLI flags ignored even if given), xyz with `Lattice="..."`, or PDB with `CRYST1` (both take the file's box over any CLI flag whenever the file has one).
- **Required when:** mol2 (no box info, ever), xyz without `Lattice`, or PDB without `CRYST1`.

**CHECK:**
- Exit code 0 and stdout contains `WRAP done: <input> -> <output>` → success.
- Output file exists and is nonzero size → success.

**ON FAIL:**
- Stderr contains `box required for` → supply `--box` or `--box-lo`/`--box-hi`.
- Stderr contains `triclinic` or `NotImplementedError: triclinic` → report to user; this skill does not support triclinic boxes.
- Other error → read stderr and report the failure reason.

#### 2b. Unwrap (make molecules whole)

```bash
python3 scripts/unwrap.py <input> -o <output> \
    [--box Lx,Ly,Lz | --box-lo ax,ay,az --box-hi bx,by,bz] \
    [--bonds <file>] [--no-strict]
```

- Box flags: same rules as wrap — omit if the file carries its own box, required otherwise, always ignored for LAMMPS input.
- `--bonds <file>`: text file with 0-based atom pairs `i j` per line, one pair per line. The indices are positions in the atom list AS ORDERED IN THE INPUT FILE (0 = first atom read), NOT the LAMMPS atom `id`, mol2 atom `id`, or PDB `serial` field.
- `--no-strict`: disable the I2 validation check (`|bond_vector[d]| < L[d]/2` for every bond in each dimension). Use for crystalline polymers or infinite chains where a bond intentionally spans more than half the box (chain wraps around the PBC and bonds to its own periodic image). Without this flag such a bond raises `ValueError`.
- `--bond-cutoff <float>` is accepted by the parser but is dead code — it is parsed and then never read anywhere in the script. Do NOT pass it expecting a different autodetection radius; it has zero effect on any format. If a different auto-detect sensitivity is genuinely needed, use `--bonds <file>` with an explicit bond list instead.

**Where each format's bonds actually come from — `--bonds` is NOT honored uniformly:**

| format | default bond source | does `--bonds <file>` override it? |
|---|---|---|
| LAMMPS | `Bonds` section of the data file | **No — ignored unconditionally.** `--bonds` has no effect on LAMMPS input; bonds always come from the file. |
| mol2 | `@<TRIPOS>BOND` section | Yes — always replaces the mol2 bonds entirely when `--bonds` is given. |
| xyz | auto-detected (covalent-radius cell list) | Yes — replaces auto-detection when `--bonds` is given. |
| pdb | `CONECT` records if present, else auto-detected | Only when the PDB has NO `CONECT` records. If `CONECT` records exist, `--bonds` is silently ignored and `CONECT` wins. |

**CHECK:**
- Exit code 0 and stdout contains `UNWRAP done: <input> -> <output>` → success. The trailing parenthesis differs by format: LAMMPS prints `(LAMMPS, <N> bonds, <M> bonded atoms)`; xyz / mol2 / pdb print `(<fmt>, <N> bonds)`. Match on the literal `UNWRAP done:` only — never grep for `bonds)`, which never appears in LAMMPS output.
- Output file exists and is nonzero size → success.

**ON FAIL:**
- Stderr contains `box required for` → supply `--box` or `--box-lo`/`--box-hi`.
- Stderr contains `unwrap I2 violation: bond (<i>,<j>) dim=<d> |diff|=<value> > L/2=<half_L>` → bond longer than half the box. If the molecule is a periodic polymer or crystalline chain, re-run with `--no-strict`. Otherwise, the structure is invalid (bond topology does not match the box size or coordinates are corrupted).
- Stderr contains `triclinic` or `NotImplementedError: triclinic` → report to user.
- Stderr contains `atom_style` error → LAMMPS data file must use `atom_style full` (id mol type q x y z [ix iy iz]). Convert the file or report to the user.
- Stderr contains `Bond references atom ID not in Atoms section` → LAMMPS data file has a mismatch between Atoms and Bonds sections (likely a `reset_atoms id` error). Report to user; file needs regeneration without `reset_atoms id`.
- Stderr shows `non-numeric serial in PDB: ...` or a ValueError on a PDB serial → PDB serial field uses HYBRID36 (serial ≥ 100000, which no longer fits the 5-character serial column as a plain integer). Not supported. Renumber PDB serials below 100000 or report to user.
- Other error → read stderr and report the failure reason.

## Defaults

| item | default | override |
|---|---|---|
| Bond auto-detection slack | 1.2 × (R_i + R_j), Pyykkö covalent radii; unknown elements default to 0.8 Å. Heavy-atom bonds (C-C, C-N, C-O, etc.) reliably detected; very weak bonds (H-H, long-range) may be missed. Only ever runs for xyz and for pdb when `CONECT` is absent | `--bonds <file>` where the step-2b table says it is honored |
| Strict mode (I2 check) | enabled — every bond must satisfy `|r_i[d] - r_j[d]| < L[d]/2` in each dimension after unwrapping | `--no-strict` (crystalline / infinite polymers only) |
| LAMMPS image flags | wrap accumulates them (`new_flag = input_flag + n_shifts`); unwrap zeros them (all PBC history absorbed into real coordinates) | none — fixed behavior per operation |
| Format detection | INPUT file's extension only (`.data`/`.lmp`/`.lammps` → LAMMPS; `.xyz` → xyz; `.mol2` → mol2; `.pdb` → pdb). The `-o` output filename's extension is never inspected | none |

## Limits

- **Orthorhombic boxes only.** Triclinic (xy xz yz nonzero, or angles not 90 degrees) hard-rejected.
- **LAMMPS atom_style full only** (id mol type q x y z [ix iy iz]). `atom_style atomic`, `molecular`, `charge` are not supported.
- **PDB serials < 100000** (HYBRID36 not supported). Renumber if needed.
- **mol2 bond records are never validated:** a `@<TRIPOS>BOND` line whose endpoint atom id does not appear in `@<TRIPOS>ATOM`, or any malformed ATOM/BOND line, is skipped silently with no error (LAMMPS input raises `ValueError` for the same defect; mol2 does not). Section order in the file does not matter. After unwrap, compare the `<N> bonds` printed on stdout against the bond count in the input's `@<TRIPOS>MOLECULE` header; if they differ, bonds were dropped — fix the mol2 or supply `--bonds <file>`.
- **Auto-bond detection:** O(N) cell-list with covalent radii; only used for xyz and CONECT-less pdb (see step 2b table). Reliable for normal covalent bonds; may miss H-H or very weak bonds.
- **`--bonds` is per-format, not universal** — see the bonds-source table in step 2b before assuming it took effect.
- **`--bond-cutoff` has no effect on any format** (parsed, never used in the script). Do not rely on it.
- **Box CLI flags are ignored for LAMMPS input** — see step 2a.

## Failure modes

| symptom | cause | action |
|---------|-------|--------|
| Exit 1, stderr `TRICLINIC: xy=... xz=... yz=...` (LAMMPS) or `TRICLINIC: alpha=... beta=... gamma=...` (pdb) or `TRICLINIC: Lattice off-diagonals = [...]` (xyz) | Box is triclinic (not orthorhombic) | Report to user: this skill does not support triclinic boxes. Stop. |
| `NotImplementedError: triclinic box not supported` | Triclinic tilt factors or angles detected | Report to user: orthorhombic boxes only. Stop. |
| `box required for xyz` or `box required for mol2` or `box required for pdb` | File has no embedded box info | Supply `--box Lx,Ly,Lz` or `--box-lo`/`--box-hi` at step 2. |
| `unwrap I2 violation: bond (...) dim=... \|diff\|=... > L/2=...` | Bond longer than half the box in at least one dimension | If crystalline / infinite polymer: re-run with `--no-strict`. Otherwise: structure is invalid (bond topology or coordinates corrupted). Report to user. |
| `NotImplementedError: Only atom_style full is supported` | LAMMPS data file uses `atom_style atomic`, `molecular`, or other (not `full`) | Convert the file to `atom_style full` (id mol type q x y z [ix iy iz]) or report to user. |
| `Bond references atom ID not in Atoms section` | LAMMPS Bonds section references atom IDs not present in Atoms section (likely `reset_atoms id` mismatch) | Report to user: regenerate the data file without `reset_atoms id`. |
| `non-numeric serial in PDB: ...` or ValueError on PDB serial | PDB serial ≥ 100000 (HYBRID36) or non-integer serial | HYBRID36 not supported. Renumber PDB serials below 100000 or report to user. |
| unwrap stdout reports `0 bonds` | No bonds resolved: mol2 BOND endpoints reference atom ids absent from `@<TRIPOS>ATOM`; a LAMMPS file with no `Bonds` section; an xyz / CONECT-less pdb structure too sparse for auto-detection; or a genuinely bond-free single-atom input | For mol2/LAMMPS: verify the input actually has bond records. For xyz / CONECT-less pdb: supply explicit bonds via `--bonds <file>` (only honored per the step-2b table). Otherwise confirm the structure has connectivity. |
| `--bonds <file>` given but the bond count in the output is unchanged from a run without it | Wrong format for this flag: LAMMPS ignores `--bonds` always; PDB ignores it whenever `CONECT` records are present | Re-check the step-2b bonds-source table; for LAMMPS there is no override mechanism — edit the `Bonds` section of the data file directly instead. |
| Changing `--bond-cutoff` produces an identical bond count/list | `--bond-cutoff` is parsed but never used in the script (dead parameter) | Do not rely on it. Use `--bonds <file>` with an explicit bond list to change detected connectivity. |
| `unrecognized arguments: --bonds` when calling `wrap.py` | `wrap.py` has no `--bonds` flag (only `unwrap.py` does) | Remove `--bonds` from the wrap command; wrap never needs bond information. |
| Other Python exception | Script error, file corruption, or unsupported format variant | Read stderr, report the exact error message, and verify the input file is valid. |
