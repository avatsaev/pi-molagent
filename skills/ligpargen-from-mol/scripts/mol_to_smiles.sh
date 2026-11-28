#!/bin/bash
# Dual-tool molecular-identity check + LigParGen-safe SMILES generator.
#
# Does THREE things:
#   1. Parses the input with OpenBabel (Path A) → SMILES + InChI
#   2. Parses the input with RDKit (Path B, via SDF) → SMILES + InChI
#   3. Round-trips the InChI back to SMILES via RDKit to produce a
#      "CLEAN" canonical SMILES with no explicit [H] brackets, no [C]
#      valence-forcing brackets, and no stereo annotations beyond what
#      the InChI preserves. This is what we hand to LigParGen, because
#      passing an explicit-H SMILES causes RDKit-inside-LigParGen to
#      fail valence checks on conjugated atoms.
#
# Exit codes:
#   0 — InChIs from Path A and Path B agree → USE_SMILES is trustworthy
#   1 — InChIs disagree, or the input could not be read → STOP, do not parameterize
#   2 — usage error, or the input file is not found
#   3 — obabel/RDKit not on PATH and ligpargen.conda_profile not set
#
# Usage:
#   mol_to_smiles.sh <input.{xyz,pdb,mol,mol2,sdf}>
#   mol_to_smiles.sh smiles:<SMILES>
set -e

if [ $# -ne 1 ]; then
    echo "Usage: $0 <input-file | smiles:STR>" >&2
    exit 2
fi
INPUT=$1

if ! command -v obabel >/dev/null 2>&1 || ! python3 -c "import rdkit" 2>/dev/null; then
    # obabel/RDKit not on PATH — activate the conda env declared in molagent.json
    # (ligpargen.conda_profile / ligpargen.conda_env). No hardcoded paths.
    if [ -n "${MOLAGENT_EFFECTIVE_CONFIG:-}" ] && [ -f "$MOLAGENT_EFFECTIVE_CONFIG" ]; then
        eval "$(python3 - "$MOLAGENT_EFFECTIVE_CONFIG" <<'PY'
import json, sys
lg = (json.load(open(sys.argv[1])).get("ligpargen") or {})
def q(v): return "'" + str(v or "").replace("'", "'\\''") + "'"
print("CONDA_PROFILE=" + q(lg.get("conda_profile")))
print("CONDA_ENV="     + q(lg.get("conda_env", "ligpargen")))
PY
)"
    fi
    if [ -n "${CONDA_PROFILE:-}" ]; then
        # shellcheck disable=SC1090
        source "$CONDA_PROFILE" && conda activate "${CONDA_ENV:-ligpargen}"
    else
        echo "ERROR: obabel/RDKit not on PATH and ligpargen.conda_profile not set in molagent.json." >&2
        echo "       Set ligpargen.conda_profile + conda_env, then run /molagent:doctor." >&2
        exit 3
    fi
fi

# Deliberately NOT named TMPDIR: assigning that would inherit the export
# attribute wherever the caller already exports it (SLURM does), redirecting
# obabel's and RDKit's own temp files into a directory this trap then deletes.
WORKTMP=$(mktemp -d -t mol2smi-XXXXXX)
trap 'rm -rf "$WORKTMP"' EXIT

# Normalize input
if [[ "$INPUT" == smiles:* ]]; then
    SMI=${INPUT#smiles:}
    echo "$SMI" > "$WORKTMP/in.smi"
    SRC="$WORKTMP/in.smi"
    EXT="smi"
else
    if [ ! -f "$INPUT" ]; then
        echo "ERROR: input file not found: $INPUT" >&2
        exit 2
    fi
    SRC="$INPUT"
    EXT="${INPUT##*.}"
fi

# --- Path A: OpenBabel direct ---
OB_SMI=$(obabel -i"$EXT" "$SRC" -osmi 2>/dev/null | awk 'NF{print $1; exit}')
OB_INCHI=$(obabel -i"$EXT" "$SRC" -oinchi 2>/dev/null | awk 'NF{print; exit}')

# --- Path B: OpenBabel -> SDF -> RDKit  +  InChI roundtrip for a CLEAN SMILES ---
SDF="$WORKTMP/conv.sdf"
obabel -i"$EXT" "$SRC" -osdf -O "$SDF" > "$WORKTMP/ob.log" 2>&1 || true

RD_OUT=$(python3 - "$SDF" "$EXT" "$SRC" <<'PY'
import sys
from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

sdf_path = sys.argv[1]
ext      = sys.argv[2]
src      = sys.argv[3]

mol = None

# If input is a mol2, prefer reading it directly with RDKit so we keep
# accurate bond orders (the SDF detour sometimes loses information).
if ext.lower() == 'mol2':
    try:
        m = Chem.MolFromMol2File(src, sanitize=False, removeHs=False)
        if m is not None:
            Chem.SanitizeMol(m)
            mol = m
    except Exception:
        mol = None

if mol is None:
    suppl = Chem.SDMolSupplier(sdf_path, removeHs=False, sanitize=True)
    mol = next((m for m in suppl if m is not None), None)

if mol is None:
    print("RDKIT_ERR: failed to sanitize any representation")
    sys.exit(0)

sdf_smi  = Chem.MolToSmiles(mol, canonical=True)
inchi    = Chem.MolToInchi(mol)
formula  = rdMolDescriptors.CalcMolFormula(mol)
charge   = Chem.GetFormalCharge(mol)
nat      = Chem.AddHs(mol).GetNumAtoms()   # with the H LigParGen adds to a SMILES or an H-less file

# --- Roundtrip through InChI to produce a clean, LigParGen-safe SMILES ---
clean_smi = ""
m2 = Chem.MolFromInchi(inchi) if inchi else None
if m2 is not None:
    clean_smi = Chem.MolToSmiles(m2, canonical=True)

print(f"RD_SMI {sdf_smi}")
print(f"RD_INCHI {inchi}")
print(f"RD_FORMULA {formula}")
print(f"RD_CHARGE {charge}")
print(f"RD_NATOMS {nat}")
print(f"RD_CLEAN {clean_smi}")
PY
)

RD_SMI=$(echo   "$RD_OUT" | awk '/^RD_SMI /     {sub(/^RD_SMI /,"");     print; exit}')
RD_INCHI=$(echo "$RD_OUT" | awk '/^RD_INCHI /   {sub(/^RD_INCHI /,"");   print; exit}')
RD_FORMULA=$(echo "$RD_OUT" | awk '/^RD_FORMULA / {sub(/^RD_FORMULA /,""); print; exit}')
RD_CHARGE=$(echo "$RD_OUT" | awk '/^RD_CHARGE / {sub(/^RD_CHARGE /,""); print; exit}')
RD_NATOMS=$(echo "$RD_OUT" | awk '/^RD_NATOMS / {sub(/^RD_NATOMS /,""); print; exit}')
RD_CLEAN=$(echo "$RD_OUT" | awk '/^RD_CLEAN /   {sub(/^RD_CLEAN /,"");   print; exit}')

# --- Verdict ---
echo "=== Dual-tool molecular identity check ==="
echo "Input:           $INPUT"
echo ""
echo "PATH A — OpenBabel direct:"
echo "  SMILES:        $OB_SMI"
echo "  InChI:         $OB_INCHI"
echo ""
echo "PATH B — RDKit (direct mol2 read where possible, else via OB→SDF):"
echo "  SMILES:        $RD_SMI"
echo "  InChI:         $RD_INCHI"
echo "  Formula:       $RD_FORMULA"
echo "  Formal charge: $RD_CHARGE"
echo "  Atoms (incl H): $RD_NATOMS"
echo ""
echo "CLEAN SMILES (InChI roundtrip, safe to feed LigParGen):"
echo "  $RD_CLEAN"
echo ""

if [ "$OB_INCHI" = "$RD_INCHI" ] && [ -n "$OB_INCHI" ] && [ -n "$RD_CLEAN" ]; then
    echo "VERDICT: ✅ InChI MATCH — molecule unambiguously identified"
    echo "USE_SMILES: $RD_CLEAN"
    echo "USE_FORMULA: $RD_FORMULA"
    echo "USE_CHARGE: $RD_CHARGE"
    exit 0
else
    echo "VERDICT: ⚠ InChI MISMATCH — STOP, ask user to clarify"
    echo "  OB:  $OB_INCHI"
    echo "  RD:  $RD_INCHI"
    exit 1
fi
