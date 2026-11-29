#!/bin/bash
# 09_run_pipeline.sh — end-to-end orchestrator for one molecule.
#
# Steps:
#   0a. sanitize mol2 (CRLF→LF, O.co2 → O.2/O.3)
#   0b. polymer auto-detect: if filename matches `_H=N_T=M.mol2`,
#       build an N-mer (default 3) via polymer-builder. If polymer-builder
#       produces overlapping geometry, retry with alternate tacticity / seed.
#       Final fallback: RDKit-based embedding on a SLURM node.
#   1.  structure-analyze → auto-design → preflight
#   2.  carve each fragment via 03_fragment_v2.py
#   3.  submit a LigParGen SLURM job per fragment (mol2 input, CM1A-LBCC)
#   4.  emit submission manifest with job IDs for the post-processor
#
# Step 5+ (validate → compress → stitch) runs AFTER SLURM completes via
# finalize.py (separate script so user can inspect intermediate state).
#
# Usage:
#   09_run_pipeline.sh <input.mol2> <workdir> \
#       [--resname-prefix FRG] [--no-polymer-auto] [--n-monomers N]
#
# Scheduler settings (partition / account / qos / submitter) and the LigParGen
# container come from molagent.json — see SKILL.md "Dependencies".
#
# Polymer auto-detect rules:
#   * Filename regex: <basename>_H=([0-9]+)_T=([0-9]+)\.mol2  (anchored to end)
#   * Match → build N-mer (default 3) via polymer-builder. Subsequent steps
#     run on the N-mer, not the original monomer.
#   * No match → treat as a single small molecule (Y6 / NFA / etc.); proceed
#     unchanged.
#   * --no-polymer-auto → force monomer-direct path (escape hatch).
#   * --n-monomers N → request a 5-mer / 8-mer instead of the default 3-mer.
#
# Outputs in <workdir>:
#   <basename>.sanitized.mol2   — Step 0a output
#   <basename>_<N>mer.mol2      — Step 0b output, only if polymer auto-detect fired
#   design.json                 — from 08_auto_design.py
#   preflight.log               — from 04_preflight_cuts.py (must PASS)
#   <frag>.mol2                 — carved fragment mol2s
#   <frag>.info.json            — carve metadata (for stitch)
#   <frag>/.slurm/<frag>.slurm  — SLURM script
#   jobs.manifest               — <frag>\t<jobid>\t<status>

set -e

# Environment facts (container, conda python, account/partition/qos, submitter)
# come from molagent.json — resolved below via lib/. Nothing here is hardcoded.
# Both env vars are set by the molagent pi extension at session start. Checked
# explicitly rather than with ${VAR:?msg}, whose output bash mangles into
# "script.sh: line 12: MOLAGENT_PKG_ROOT: MOLAGENT_PKG_ROOT not set - ...".
if [ -z "${MOLAGENT_PKG_ROOT:-}" ] || [ -z "${MOLAGENT_EFFECTIVE_CONFIG:-}" ]; then
    {
        echo "ERROR: this script reads its paths and scheduler settings from molagent.json,"
        echo "       and needs the molagent extension to tell it where that is."
        echo ""
        [ -z "${MOLAGENT_PKG_ROOT:-}" ]         && echo "       MOLAGENT_PKG_ROOT        is not set"
        [ -z "${MOLAGENT_EFFECTIVE_CONFIG:-}" ] && echo "       MOLAGENT_EFFECTIVE_CONFIG is not set"
        echo ""
        echo "       Run this from inside pi, where both are set automatically."
        echo "       If molagent has never been configured:  /molagent:init --global"
        echo "       To check what is configured:             /molagent:doctor"
        echo ""
        echo "       To run standalone, export both by hand:"
        echo "         export MOLAGENT_PKG_ROOT=<the molagent package directory>"
        echo "         export MOLAGENT_EFFECTIVE_CONFIG=<path to a molagent.json>"
    } >&2
    exit 1
fi

INPUT=""
WORKDIR=""
RESPREFIX="FRG"
NO_POLYMER_AUTO=0
N_MONOMERS=3
FORCE_FRAGMENT=0

while [ $# -gt 0 ]; do
    case "$1" in
        --partition) echo "NOTE: --partition is ignored; partition/account/qos come from molagent.json (runner.slurm)." >&2; shift 2;;
        --resname-prefix) RESPREFIX=$2; shift 2;;
        --no-polymer-auto) NO_POLYMER_AUTO=1; shift;;
        --n-monomers) N_MONOMERS=$2; shift 2;;
        --force-fragment) FORCE_FRAGMENT=1; shift;;
        *) if [ -z "$INPUT" ]; then INPUT=$1; elif [ -z "$WORKDIR" ]; then WORKDIR=$1; fi; shift;;
    esac
done

if [ -z "$INPUT" ] || [ -z "$WORKDIR" ]; then
    echo "Usage: $0 <input.mol2> <workdir> [--resname-prefix FRG] [--no-polymer-auto] [--n-monomers N]" >&2
    exit 2
fi

# Resolve skill paths relative to this script's location inside the molagent
# package: skills/forcefield-opls/scripts/09_run_pipeline.sh
#   SCRIPTS       -> .
#   SKILLS_ROOT   -> ../..  (the skills/ directory)
SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKILLS_ROOT="$(cd "$SCRIPTS/../.." && pwd)"
LIGPAR_SKILL="$SCRIPTS"
POLY_BUILDER="$SKILLS_ROOT/polymer-builder/scripts/build_polymer.py"

mkdir -p "$WORKDIR"
INPUT_RAW=$(realpath "$INPUT")

# 0a. Sanitize mol2 (CRLF→LF, fix O.co2 → O.2/O.3 ester oxygens)
# Materials Studio writes O.co2 (deprotonated carboxylate) on ester oxygens,
# which crashes RDKit's MolFromMol2File inside LigParGen.  Pre-process here
# so the whole downstream pipeline (LigParGen + VMD + the improper-centre step of finalize.py)
# sees the same, RDKit-loadable mol2.  Stdlib-only; login-node safe.
INPUT_SAN="$WORKDIR/$(basename "$INPUT_RAW" .mol2).sanitized.mol2"
python3 "$SCRIPTS/ff_design.py" 00_sanitize_sybyl.py "$INPUT_RAW" "$INPUT_SAN" \
    2> "$WORKDIR/sanitize.log"
echo "[0a/4] sanitize:"
sed 's/^/      /' "$WORKDIR/sanitize.log"

# 0b. Polymer auto-detect: parse filename for the polymer convention.
# The regex is anchored to the end of the filename: only the LAST occurrence
# of `_H=N_T=M` immediately before `.mol2` triggers the auto-build.
INPUT_BASENAME=$(basename "$INPUT_RAW")
HEAD_ID=""
TAIL_ID=""
if [ "$NO_POLYMER_AUTO" -ne 1 ]; then
    # Bash regex: anchor to end with `\.mol2$` so internal `_H=` substrings in
    # an arbitrary basename do not match. Capture HEAD and TAIL ids.
    if [[ "$INPUT_BASENAME" =~ _H=([0-9]+)_T=([0-9]+)\.mol2$ ]]; then
        HEAD_ID="${BASH_REMATCH[1]}"
        TAIL_ID="${BASH_REMATCH[2]}"
    fi
fi

INPUT_ABS="$INPUT_SAN"  # default: subsequent steps use the sanitized monomer

if [ -n "$HEAD_ID" ] && [ -n "$TAIL_ID" ]; then
    echo "[0b/4] polymer monomer detected (H=$HEAD_ID, T=$TAIL_ID) → building ${N_MONOMERS}-mer via polymer-builder"
    BASESTEM="$(basename "$INPUT_RAW" .mol2)"
    TRIMER_MOL2="$WORKDIR/${BASESTEM}_${N_MONOMERS}mer.mol2"
    TRIMER_LOG="$WORKDIR/polymer_build.log"
    : > "$TRIMER_LOG"

    # Strategy: try polymer-builder with the standard defaults. If overlaps,
    # cycle through alternate tacticity / seed combos. Final fallback:
    # RDKit-based embedding via SLURM job.
    #
    # Each attempt writes to a temp output prefix; we promote the first
    # overlap-free result to $TRIMER_MOL2.
    SUCCESS=0
    ATTEMPT=0
    # Order: (1) iso/30  default → typical conjugated polymer (planar).
    #        (2) iso/60       → puckered backbone, fixes PTB7-Th-style sidechain
    #                           interlock at the junction.
    #        (3) syn/180      → flips alternating monomers, good for mild overlap.
    #        (4) atac/30 seed=7  → random rotation around junction.
    #        (5) atac/60 seed=7  → random rotation, puckered backbone.
    #        (6) atac/30 seed=17 → second random seed.
    for spec in "iso 30 42" "iso 60 42" "syn 180 42" "atac 30 7" "atac 60 7" "atac 30 17"; do
        ATTEMPT=$((ATTEMPT + 1))
        read TAC JD SEED <<< "$spec"
        TMPDIR="$WORKDIR/.polymer_attempt_${ATTEMPT}"
        mkdir -p "$TMPDIR"
        TMP_PREFIX="$TMPDIR/trimer"
        echo "  attempt $ATTEMPT: tacticity=$TAC junction-dihedral=${JD}° seed=$SEED" | tee -a "$TRIMER_LOG"
        # polymer-builder is stdlib-only — login-node safe.
        python3 "$POLY_BUILDER" "$INPUT_SAN" \
            --head "$HEAD_ID" --tail "$TAIL_ID" \
            --n-monomers "$N_MONOMERS" \
            --regio ht --tacticity "$TAC" \
            --junction-dihedral "$JD" \
            --bond-length 1.54 \
            --seed "$SEED" \
            --output-prefix "$TMP_PREFIX" \
            >> "$TRIMER_LOG" 2>&1 || {
                echo "    polymer-builder FAILED (see $TRIMER_LOG)" | tee -a "$TRIMER_LOG"
                continue
            }
        # Check overlap report from the build log: WARNING means overlapping.
        if grep -q "^# WARNING:" "$TRIMER_LOG.attempt_$ATTEMPT" 2>/dev/null; then :; fi
        # Re-extract just THIS attempt's overlap status by checking the trimer
        # mol2 against the threshold using stdlib geometry.
        OVERLAP_COUNT=$(python3 - "$TMP_PREFIX.mol2" 0.9 <<'PYEOF'
import sys, math
mol2_path = sys.argv[1]
threshold = float(sys.argv[2])
atoms = []
mode = None
for line in open(mol2_path):
    s = line.strip()
    if s.startswith('@<TRIPOS>ATOM'):
        mode = 'a'; continue
    if s.startswith('@<TRIPOS>BOND'):
        mode = 'b'; break
    if s.startswith('@<TRIPOS>'):
        mode = None; continue
    if mode == 'a' and s and s.split()[0].isdigit():
        p = s.split()
        atoms.append((float(p[2]), float(p[3]), float(p[4])))
n = len(atoms)
th2 = threshold * threshold
count = 0
for i in range(n):
    xi, yi, zi = atoms[i]
    for j in range(i + 1, n):
        xj, yj, zj = atoms[j]
        dx = xi - xj; dy = yi - yj; dz = zi - zj
        if dx*dx + dy*dy + dz*dz < th2:
            count += 1
print(count)
PYEOF
)
        echo "    overlap count: $OVERLAP_COUNT atom pair(s) < 0.9 Å" | tee -a "$TRIMER_LOG"
        if [ "$OVERLAP_COUNT" -eq 0 ]; then
            cp "$TMP_PREFIX.mol2" "$TRIMER_MOL2"
            echo "    SUCCESS: clean trimer mol2 written → $TRIMER_MOL2" | tee -a "$TRIMER_LOG"
            SUCCESS=1
            break
        fi
    done

    # If polymer-builder exhausted, fall back to RDKit embedding via SLURM.
    if [ "$SUCCESS" -ne 1 ]; then
        echo "  all $ATTEMPT polymer-builder attempts produced overlaps" | tee -a "$TRIMER_LOG"
        echo "  → RDKit embedding fallback (SLURM job)" | tee -a "$TRIMER_LOG"
        SMI_JOB_DIR="$WORKDIR/.smiles_embed"
        mkdir -p "$SMI_JOB_DIR/.slurm"

        # Write SLURM script that runs 09c_smiles_trimer_embed.py inside the
        # LigParGen/BOSS container, using the conda python that provides RDKit.
        # Both resolved from molagent.json via lib/resolve_ligpargen.sh.
        eval "$(python3 - "$MOLAGENT_EFFECTIVE_CONFIG" <<'PY'
import json, sys
cfg = json.load(open(sys.argv[1]))
s = (cfg.get("runner") or {}).get("slurm") or {}
b = cfg.get("binaries") or {}
def q(v): return "'" + str(v if v is not None else "").replace("'", "'\\''") + "'"
print("SLURM_ACCOUNT="   + q(s.get("account", "")))
print("SLURM_PARTITION=" + q(s.get("default_partition", "")))
print("SLURM_QOS="       + q(s.get("qos", "")))
print("SLURM_SUBMITTER=" + q(s.get("submitter", "sbatch")))
print("CFG_APPTAINER="   + q(b.get("apptainer", "")))
PY
)"
        if [ -z "$SLURM_PARTITION" ]; then
            echo "ERROR: runner.slurm.default_partition not set in molagent.json." >&2
            echo "       Set it (+ account/qos if your site needs them), run /molagent:doctor." >&2
            exit 2
        fi
        # account/qos emitted only when set — an unset key omits the line entirely
        SLURM_DIRECTIVES="#SBATCH --partition=$SLURM_PARTITION"
        [ -n "$SLURM_ACCOUNT" ] && SLURM_DIRECTIVES+=$'\n'"#SBATCH --account=$SLURM_ACCOUNT"
        [ -n "$SLURM_QOS" ]     && SLURM_DIRECTIVES+=$'\n'"#SBATCH --qos=$SLURM_QOS"

        EMBED_SCRIPT="$SMI_JOB_DIR/.slurm/embed_trimer.slurm"
        EMBED_LOG="$SMI_JOB_DIR/.slurm/embed_trimer.log"
        # Container + LigParGen locations from molagent.json (ligpargen.*)
        eval "$("$MOLAGENT_PKG_ROOT/lib/resolve_ligpargen.sh")"   # -> BOSS_SIF CONDA_PY CONDA_BIN_DIR ...
        LIGPARGEN_PY="$CONDA_PY"
        LIGPARGEN_BIN="$CONDA_BIN_DIR"
        # Bind the top-level dirs the job actually touches (generic form of /home,/xdisk)
        _topdir() { printf '/%s' "$(realpath -m "$1" | cut -d/ -f2)"; }
        EMBED_BIND=$(printf '%s\n' "$(_topdir "$INPUT_SAN")" "$(_topdir "$TRIMER_MOL2")" \
                                   "$(_topdir "$BOSS_SIF")"  "$(_topdir "$LIGPARGEN_PY")" \
                                   "$(_topdir "$SCRIPTS")" | sort -u | paste -sd, -)
        cat > "$EMBED_SCRIPT" <<EOF
#!/bin/bash
#SBATCH --job-name=embed_trimer_${BASESTEM}
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --mem=4gb
#SBATCH --time=00:15:00
$SLURM_DIRECTIVES
#SBATCH --output=$EMBED_LOG
#SBATCH --error=$EMBED_LOG.err

APPTAINER="$CFG_APPTAINER"
[ -x "\$APPTAINER" ] || APPTAINER=\$(command -v apptainer || command -v singularity || true)
if [ -z "\$APPTAINER" ]; then echo "ERROR: apptainer/singularity not found on node" >&2; exit 2; fi
"\$APPTAINER" exec \\
    --bind $EMBED_BIND \\
    --env PATH=$LIGPARGEN_BIN:/usr/bin:/bin \\
    $BOSS_SIF \\
    $LIGPARGEN_PY \\
    "$SCRIPTS/09c_smiles_trimer_embed.py" \\
    "$INPUT_SAN" --head $HEAD_ID --tail $TAIL_ID \\
    --n-monomers $N_MONOMERS --output "$TRIMER_MOL2"
echo "DONE \$SLURM_JOB_ID"
EOF
        chmod +x "$EMBED_SCRIPT"
        echo "  submitting RDKit-embedding SLURM job (waiting for completion)" | tee -a "$TRIMER_LOG"
        # `|| true` is load-bearing: sbatch --wait exits with the JOB's status, so
        # a failed embedding job would trip set -e right here and kill the script
        # before the diagnostic below could print. The user would get a bare exit
        # code instead of being told what failed and what to do about it. The
        # real check is the file test on the next line.
        "$SLURM_SUBMITTER" --wait "$EMBED_SCRIPT" >> "$TRIMER_LOG" 2>&1 || true
        if [ ! -f "$TRIMER_MOL2" ]; then
            echo "  ERROR: SMILES/RDKit embedding fallback also failed."
            echo "    See $EMBED_LOG"
            echo "    Recommend: pre-build trimer mol2 manually and re-run with --no-polymer-auto"
            exit 4
        fi
        echo "  RDKit fallback succeeded → $TRIMER_MOL2" | tee -a "$TRIMER_LOG"
        SUCCESS=1
    fi

    # Promote the trimer mol2 as INPUT_ABS for downstream pipeline steps.
    INPUT_ABS="$TRIMER_MOL2"
    echo "      → using trimer mol2: $TRIMER_MOL2 (subsequent steps run on the ${N_MONOMERS}-mer)"
else
    if [ "$NO_POLYMER_AUTO" -eq 1 ]; then
        echo "[0b/4] polymer auto-detect disabled (--no-polymer-auto)"
    else
        echo "[0b/4] no polymer-monomer filename pattern → treating as small molecule"
    fi
fi

# 1. Design + preflight
echo "[1/4] auto-design + preflight"
if ! python3 "$SCRIPTS/ff_design.py" 08_auto_design.py "$INPUT_ABS" "$WORKDIR/design.json" \
    $([ "$FORCE_FRAGMENT" -eq 1 ] && echo --force-fragment) \
    > "$WORKDIR/design.log" 2>&1; then
    echo "DESIGN FAILED — see $WORKDIR/design.log" >&2
    exit 3
fi
python3 "$SCRIPTS/ff_design.py" 04_preflight_cuts.py "$WORKDIR/design.json" \
    > "$WORKDIR/preflight.log" 2>&1 || true
if ! grep -q '^PREFLIGHT: PASS' "$WORKDIR/preflight.log"; then
    echo "PREFLIGHT FAILED — see $WORKDIR/preflight.log" >&2
    exit 3
fi
echo "    preflight PASS"

# 2. Carve fragments (handles both whole-molecule and fragmented designs)
echo "[2/4] carving fragments"
python3 <<PYEOF
import json, subprocess, os, shutil
design = json.load(open("$WORKDIR/design.json"))
inp = design["input_mol2"]
for f in design["fragments"]:
    name = f["name"]
    cuts = f["cuts"]
    if not cuts:
        # whole molecule — just copy the input mol2
        shutil.copy(inp, os.path.join("$WORKDIR", f"{name}.mol2"))
        print(f"    {name}: whole-molecule (copied)")
        continue
    args = ["python3", "$SCRIPTS/ff_design.py", "03_fragment_v2.py", inp, "$WORKDIR",
            "--name", name]
    for c in cuts:
        args += ["--cut", str(c["a"]), str(c["b"]),
                 "--keep-side", c["keep"]]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        print("CARVE FAIL", name); print(r.stdout); print(r.stderr); raise SystemExit(1)
    print(f"    {name}: carved ({len(cuts)} cuts)")
PYEOF

# 3. Submit LigParGen SLURM per fragment
echo "[3/4] submitting LigParGen SLURM jobs"
> "$WORKDIR/jobs.manifest"
INPUT_ABS_STEM=$(basename "$INPUT_ABS" .mol2)
SANITIZED_STEM=$(basename "$INPUT_SAN" .mol2)
for m in "$WORKDIR"/*.mol2; do
    name=$(basename "$m" .mol2)
    [ "$name" = "$(basename "$INPUT" .mol2)" ] && continue  # skip original if present
    [ "$name" = "$SANITIZED_STEM" ] && continue              # skip the sanitized monomer copy
    [ "$name" = "$INPUT_ABS_STEM" ] && continue              # skip the trimer mol2 itself
    rn="${RESPREFIX:0:1}$(printf '%02d' $RANDOM | head -c2)"
    out=$(bash "$LIGPAR_SKILL/parameterize.sh" \
            --input "$m" --molname "$name" --resname "$rn" \
            --formats lammps,boss --outdir "$WORKDIR" 2>&1) || {
        rc=$?; echo "$out" >&2; echo "SUBMIT FAILED: $name (parameterize.sh exit $rc)" >&2; exit "$rc"; }
    jobid=$(echo "$out" | awk -F= '/^JOB_ID=/{print $2}')
    echo -e "${name}\t${jobid}\tSUBMITTED" >> "$WORKDIR/jobs.manifest"
    echo "    $name → job $jobid"
done

# 3b. Whole-first validation + automatic fragmentation fallback.
#     If the design is the single whole molecule, wait for its LigParGen job,
#     validate the output, and if BOSS failed (missing / truncated .lmp) remove
#     the stale whole artifacts, re-design with --force-fragment, and resubmit
#     fragment jobs. Deterministic — the caller makes no runtime decision.
IS_WHOLE=$(python3 -c "import json; d=json.load(open('$WORKDIR/design.json')); print('yes' if [f['name'] for f in d['fragments']]==['whole'] else 'no')")
if [ "$IS_WHOLE" = "yes" ] && [ "$FORCE_FRAGMENT" -ne 1 ]; then
    # -F'\t' matters: a manifest line with an empty job id is "whole\t\tSUBMITTED",
    # and awk's default whitespace FS collapses the empty field, making $2 the
    # literal string "SUBMITTED" — which is then fed to squeue as a job id.
    # Reproduced: runner.mode=dry-run wrote exactly that, squeue returned empty,
    # and the run deleted whole.* and silently refragmented while reporting success.
    WJOB=$(awk -F'\t' '$1=="whole"{print $2; exit}' "$WORKDIR/jobs.manifest")

    RUNNER_MODE=$(python3 -c "import json,os;print((json.load(open(os.environ['MOLAGENT_EFFECTIVE_CONFIG'])).get('runner') or {}).get('mode','slurm'))" 2>/dev/null || echo slurm)

    # Completion is judged from what the JOB LEFT BEHIND, not from whether we
    # managed to catch it in the queue.
    #
    # The old loop treated "squeue printed nothing" as "finished". That is also
    # what you get from a still-running job queried against the wrong cluster, a
    # job already purged from the controller, squeue missing, or an empty job id
    # -- and each of those went straight into the branch below, which deletes
    # whole.*, truncates the manifest and refragments, reported as "BOSS failed".
    #
    # Polling is a race regardless: y6 finishes in ~34 s against a 5 s poll, so a
    # fast job can start and finish between two samples and never be seen at all.
    #
    # The job script's final line is `echo "DONE $SLURM_JOB_ID"`, so its log ends
    # with a DONE marker if and only if the script ran to the end. That survives
    # the race, a wrong cluster, and a purged job id.
    #
    # It also separates the two failure kinds cleanly, because the generated job
    # script carries no `set -e`: a BOSS crash still falls through to the DONE
    # line and exits 0. So
    #     DONE present + .lmp valid    -> whole route          (a)
    #     DONE present + .lmp missing  -> real BOSS failure    (b) refragment
    #     DONE absent                  -> outcome unknown      (c) stop, touch nothing
    WOUTCOME=unknown
    WLOG="$WORKDIR/.slurm/whole_${WJOB}.log"
    if [ "$RUNNER_MODE" = "local" ] || [ "$RUNNER_MODE" = "dry-run" ]; then
        WOUTCOME=$([ "$RUNNER_MODE" = "local" ] && echo finished || echo skip)
        echo "[3b/4] runner.mode=$RUNNER_MODE — no scheduler job to wait for"
    elif [ -z "$WJOB" ]; then
        echo "[3b/4] whole-molecule attempt: NO job id was recorded"
    else
        echo "[3b/4] whole-molecule attempt: waiting for LigParGen job $WJOB ..."
        tries=0; gone_since=-1
        while [ "$tries" -lt 480 ]; do
            if [ -s "$WLOG" ] && grep -q '^DONE ' "$WLOG" 2>/dev/null; then
                WOUTCOME=finished; break
            fi
            inq=no
            if command -v squeue >/dev/null 2>&1; then
                [ -n "$(squeue -h -j "$WJOB" -o %T 2>/dev/null)" ] && inq=yes
            fi
            if [ "$inq" = "no" ]; then
                # Not visible in the queue. That is not a verdict on its own --
                # give the shared filesystem 60 s to show the log before giving
                # up, and keep re-checking for DONE throughout.
                [ "$gone_since" -lt 0 ] && gone_since=$tries
                [ $((tries - gone_since)) -ge 12 ] && break
            else
                gone_since=-1
            fi
            sleep 5
            tries=$((tries + 1))
        done
        if [ "$WOUTCOME" = finished ]; then
            echo "    job $WJOB completed (DONE marker in $(basename "$WLOG"))"
        else
            echo "    no DONE marker from job $WJOB after $((tries * 5))s"
        fi
    fi

    if [ "$WOUTCOME" = "skip" ]; then
        echo "    dry-run — whole-molecule validation skipped, nothing touched"
        WSKIP=1
    elif [ "$WOUTCOME" != "finished" ]; then
        {
            echo ""
            echo "ERROR [3b/4]: could not establish that the whole-molecule job finished."
            echo "  job id : ${WJOB:-<none recorded>}"
            echo "  log    : ${WLOG:-<none>}  (a completed job leaves a DONE line here)"
            echo "  This is NOT being treated as a BOSS failure, because it has not been"
            echo "  shown to be one. whole.*, design.json and jobs.manifest are untouched."
            echo ""
            echo "  Check it yourself:  squeue -u \"\$USER\" -n lpg_whole"
            echo "  If the scheduler being queried is not the one the job was submitted to,"
            echo "  that is the usual cause."
            echo ""
            echo "  Then either:"
            echo "    * the job did finish and $WORKDIR/whole.lammps.lmp is good"
            echo "        -> python3 $SCRIPTS/finalize.py $WORKDIR"
            echo "    * you want the fragmented route"
            echo "        -> empty $WORKDIR and re-run with --force-fragment"
        } >&2
        exit 7
    fi
    if [ "${WSKIP:-0}" -eq 1 ]; then
        :   # dry-run: nothing was submitted, so there is nothing to validate
            # and nothing may be deleted. Falling through to the check below
            # would find no whole.lammps.lmp, call it a BOSS failure, and
            # refragment — which is exactly the silent destruction this guard
            # exists to prevent.
    else
    NEXP=$(awk '/@<TRIPOS>MOLECULE/{getline; getline; print $1; exit}' "$INPUT_ABS")
    WVALID=$(python3 - "$WORKDIR/whole.lammps.lmp" "$NEXP" <<'PYCHK'
import sys, re
p, nexp = sys.argv[1], int(sys.argv[2])
try:
    txt = open(p).read()
except FileNotFoundError:
    print("MISSING"); raise SystemExit
m = re.search(r'^\s*(\d+)\s+atoms', txt, re.M)
n = int(m.group(1)) if m else -1
have = all(s in txt for s in ("Masses", "Atoms", "Bonds"))
print("OK" if (n == nexp and have) else "BAD(atoms=%d,exp=%d,sections=%s)" % (n, nexp, have))
PYCHK
)
    if [ "$WVALID" = "OK" ]; then
        echo "    whole attempt OK ($NEXP atoms) — proceeding as whole molecule"
    else
        echo "    whole attempt FAILED: $WVALID — falling back to fragmentation"
        rm -f "$WORKDIR"/whole.mol2 "$WORKDIR"/whole.lammps.lmp "$WORKDIR"/whole.*.lmp
        if ! python3 "$SCRIPTS/ff_design.py" 08_auto_design.py "$INPUT_ABS" "$WORKDIR/design.json" \
            --force-fragment > "$WORKDIR/design.log" 2>&1; then
            echo "DESIGN FAILED (fallback) — see $WORKDIR/design.log" >&2; exit 3
        fi
        python3 "$SCRIPTS/ff_design.py" 04_preflight_cuts.py "$WORKDIR/design.json" \
            > "$WORKDIR/preflight.log" 2>&1 || true
        if ! grep -q '^PREFLIGHT: PASS' "$WORKDIR/preflight.log"; then
            echo "PREFLIGHT FAILED (fallback) — see $WORKDIR/preflight.log" >&2; exit 3
        fi
        python3 <<PYCARVE
import json, subprocess, os, shutil
design = json.load(open("$WORKDIR/design.json"))
inp = design["input_mol2"]
for f in design["fragments"]:
    name = f["name"]; cuts = f["cuts"]
    if not cuts:
        shutil.copy(inp, os.path.join("$WORKDIR", f"{name}.mol2")); continue
    args = ["python3", "$SCRIPTS/ff_design.py", "03_fragment_v2.py", inp, "$WORKDIR", "--name", name]
    for c in cuts:
        args += ["--cut", str(c["a"]), str(c["b"]), "--keep-side", c["keep"]]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        print("CARVE FAIL", name); print(r.stdout); print(r.stderr); raise SystemExit(1)
    print(f"    (fallback) carved {name} ({len(cuts)} cuts)")
PYCARVE
        > "$WORKDIR/jobs.manifest"
        for m in "$WORKDIR"/*.mol2; do
            name=$(basename "$m" .mol2)
            [ "$name" = "$(basename "$INPUT" .mol2)" ] && continue
            [ "$name" = "$SANITIZED_STEM" ] && continue
            [ "$name" = "$INPUT_ABS_STEM" ] && continue
            rn="${RESPREFIX:0:1}$(printf '%02d' $RANDOM | head -c2)"
            out=$(bash "$LIGPAR_SKILL/parameterize.sh" \
                    --input "$m" --molname "$name" --resname "$rn" \
                    --formats lammps,boss --outdir "$WORKDIR" 2>&1) || {
                rc=$?; echo "$out" >&2; echo "SUBMIT FAILED: $name (parameterize.sh exit $rc)" >&2; exit "$rc"; }
            jobid=$(echo "$out" | awk -F= '/^JOB_ID=/{print $2}')
            echo -e "${name}\t${jobid}\tSUBMITTED" >> "$WORKDIR/jobs.manifest"
            echo "    (fallback) $name → job $jobid"
        done
    fi
    fi
fi

# 4. Done — leave manifest for finalizer
echo "[4/4] submissions complete"
echo "    jobs.manifest:"
cat "$WORKDIR/jobs.manifest" | sed 's/^/      /'
echo
echo "Next: wait for jobs to finish, then run: python3 $SCRIPTS/finalize.py $WORKDIR"
