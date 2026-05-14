"""
solvent-pack: SLURM dispatch.

Renders the SLURM template and (optionally) sbatch-submits.  Before
submission, runs a `va` + `job-limits` preflight per the user's UArizona
HPC rules (~/.claude/CLAUDE.md).  Per RULE-#1 we DO NOT install / swap
modules: the template loads `lammps/7Feb2024` (and only that) as the
user's verified working invocation.
"""
import os
import shlex
import subprocess
import sys


HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, 'pack_submit.slurm.tmpl')


# Default partition / QoS / account for jlbredas.
DEFAULT_PARTITION = 'high_priority'
DEFAULT_QOS       = 'user_qos_jlbredas'
DEFAULT_ACCOUNT   = 'jlbredas'


def render_slurm(workdir,
                 job_name,
                 input_yaml,
                 ntasks=8,
                 mem='8gb',
                 walltime='20:00:00',
                 partition=DEFAULT_PARTITION,
                 qos=DEFAULT_QOS,
                 account=DEFAULT_ACCOUNT,
                 nodes=1,
                 extra_env=None,
                 outfile=None):
    """Render the SLURM template to a script in workdir.
    Returns the absolute path to the rendered script.
    """
    with open(TEMPLATE, 'r') as fh:
        tmpl = fh.read()

    # Pure str.format won't help here because the template has many
    # literal $-vars from SLURM.  Use sentinel ${NAME} markers.
    fields = {
        'JOB_NAME':   job_name,
        'NODES':      str(nodes),
        'NTASKS':     str(ntasks),
        'MEM':        mem,
        'WALLTIME':   walltime,
        'PARTITION':  partition,
        'QOS':        qos,
        'ACCOUNT':    account,
        'INPUT_YAML': input_yaml,
        'WORKDIR':    workdir,
        'PACK_PY':    os.path.join(HERE, 'pack.py'),
        'EXTRA_ENV':  (extra_env or ''),
    }

    out = tmpl
    for k, v in fields.items():
        out = out.replace(f'@@{k}@@', v)

    if outfile is None:
        outfile = os.path.join(workdir, f'submit_{job_name}.slurm')
    with open(outfile, 'w') as fh:
        fh.write(out)
    os.chmod(outfile, 0o755)
    return outfile


def preflight_va_joblimits(account=DEFAULT_ACCOUNT, verbose=True):
    """Run `va` and `job-limits <account>` and print results.
    Both must report SOME headroom.  We do not block on the output --
    parsing those tools is brittle; we just print them so the user sees
    the same numbers they would see manually.
    """
    if verbose:
        print(f"\n  HPC preflight:")
    for cmd in (['va'], ['job-limits', account]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=30)
            if verbose:
                print(f"  $ {' '.join(cmd)}")
                for line in (r.stdout or '').splitlines():
                    print(f"    {line}")
                if r.returncode != 0 and r.stderr:
                    print(f"    [stderr] {r.stderr.strip()}")
        except FileNotFoundError:
            if verbose:
                print(f"  $ {' '.join(cmd)}  -- not found in PATH")
        except subprocess.TimeoutExpired:
            if verbose:
                print(f"  $ {' '.join(cmd)}  -- timed out")


def sbatch_submit(slurm_script, cwd=None):
    """Submit via sbatch.  Returns (rc, stdout, stderr)."""
    r = subprocess.run(['sbatch', slurm_script], cwd=cwd,
                       capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()
