---
name: Installs and login-node — past incidents
description: War stories behind CLAUDE.md RULE #0 and RULE #1. Rules themselves stay in CLAUDE.md.
type: lesson
refers_to: CLAUDE.md RULE #0 (login node), RULE #1 (installs)
---

## RULE #1 incidents (no unauthorized installs)

- **2026-04-29** — `module load lammps/22Jul2025` failed (transitive `python/3.8` removed). I submitted `conda create -n lmpcf -c conda-forge lammps` as workaround. The user already had `module load lammps/7Feb2024` working in `/xdisk/ssaiev/ssaiev1/ONR_2026/processing_clone/claude_work/.../submit.slurm`. Should have grepped first. Cost ~30 min. → After one failed module-load, ASK; do not workaround.

## RULE #0 incidents (no heavy login-node Python)

- **2026-04-09** — 55 Python analysis processes launched in a forked loop on junonia. Login node hung for hours for dozens of users.
- **2026-04-21** — `python -c "import DECIMER; print(dir(DECIMER))"` via Bash with `run_in_background=true`. User had to order cancellation. → `run_in_background` does NOT make a forbidden command allowed.

## SLURM template for quick Python introspection (replaces "one-liner on login")

```bash
cat > /tmp/inspect.slurm <<'EOF'
#!/bin/bash
#SBATCH --ntasks=1 --mem=4gb --time=0:05:00
#SBATCH --account=jlbredas --partition=high_priority --qos=user_qos_jlbredas
#SBATCH --output=/tmp/inspect_%j.log
source ~/miniconda3/etc/profile.d/conda.sh
conda activate i2s
export LD_LIBRARY_PATH="$CONDA_PREFIX/lib:${LD_LIBRARY_PATH:-}"
python -c "import DECIMER; print(dir(DECIMER))"
EOF
sbatch /tmp/inspect.slurm
```

## Narrow matplotlib exception (authorized 2026-04-22)

Single plotting script on login is OK iff ALL hold:
1. Library scope: matplotlib + small pandas only. No torch/rdkit/openbabel/scipy/DECIMER/ML/OCR.
2. Wall < 60 s, single-threaded, serial.
3. Gate before running: `pgrep -u $USER python` returns ≤1.
4. Never two concurrent; re-run gate between plots.

## If I realize mid-stride I launched something forbidden

1. `pkill -u ssaiev -f <matching-cmd>`
2. `ps -u ssaiev -o pid,etime,cmd | grep -i <term>` to verify nothing alive
3. Tell user what ran and for how many seconds
