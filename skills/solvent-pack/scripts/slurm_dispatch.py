"""
solvent-pack: SLURM dispatch.

Renders the SLURM template and (optionally) sbatch-submits, running an
allocation preflight first where the site provides one. Scheduler settings and
the module list come from molagent.json (runner.slurm.*, cluster.extra_modules,
binaries.lammps_module); modules are never installed or swapped.
"""
import os
import shlex
import subprocess
import sys


HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, 'pack_submit.slurm.tmpl')


def _config():
    """Load the effective molagent config. Returns {} when it is unavailable."""
    import json
    path = os.environ.get('MOLAGENT_EFFECTIVE_CONFIG')
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _slurm_cfg(key, default=''):
    """runner.slurm.<key> from the config, else default."""
    cfg = _config()
    return ((cfg.get('runner') or {}).get('slurm') or {}).get(key, default) or default


# Scheduler settings come from molagent.json (runner.slurm.*). An empty value
# means "omit that directive", which is valid on sites without accounting.
DEFAULT_PARTITION = _slurm_cfg('default_partition')
DEFAULT_QOS       = _slurm_cfg('qos')
DEFAULT_ACCOUNT   = _slurm_cfg('account')


def module_block():
    """`module load` lines for the generated job, from the config.

    cluster.extra_modules are loaded first (site prerequisites such as compilers),
    then binaries.lammps_module. When no LAMMPS module is configured, emit a
    commented probe hint instead of guessing a module name: the job then relies on
    lammps already being on PATH, and the hint tells the user what to configure.
    """
    cfg = _config()
    cluster = cfg.get('cluster') or {}
    binaries = cfg.get('binaries') or {}
    load = cluster.get('module_load_cmd') or 'module load'
    lines = []
    for mod in (cluster.get('extra_modules') or []):
        lines.append(f'{load} {mod}')
    lammps_mod = binaries.get('lammps_module')
    if lammps_mod:
        lines.append(f'{load} {lammps_mod}')
    else:
        lines.append(
            '# No binaries.lammps_module configured: relying on lammps being on '
            'PATH.\n# To pin one, run `module avail lammps` and set '
            'binaries.lammps_module in molagent.json.')
    return '\n'.join(lines)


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
    # Allocation directives: emit a line only when the value is non-empty, so a
    # site without accounting does not get a broken `#SBATCH --account=`.
    alloc = []
    if partition:
        alloc.append(f'#SBATCH --partition={partition}')
    else:
        raise SystemExit(
            'ERROR: no SLURM partition. Set runner.slurm.default_partition in '
            'molagent.json (then run /molagent:doctor), or pass partition=.')
    if account:
        alloc.append(f'#SBATCH --account={account}')
    if qos:
        alloc.append(f'#SBATCH --qos={qos}')

    fields = {
        'JOB_NAME':     job_name,
        'NODES':        str(nodes),
        'NTASKS':       str(ntasks),
        'MEM':          mem,
        'WALLTIME':     walltime,
        'SBATCH_ALLOC': '\n'.join(alloc),
        'MODULE_BLOCK': module_block(),
        'INPUT_YAML':   input_yaml,
        'WORKDIR':      workdir,
        'PACK_PY':      os.path.join(HERE, 'pack.py'),
        'EXTRA_ENV':    (extra_env or ''),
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
    probes = [['va']]
    if account:
        probes.append(['job-limits', account])
    for cmd in probes:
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
