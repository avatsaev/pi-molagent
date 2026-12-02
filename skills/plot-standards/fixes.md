# Fixes: plot-standards

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-5cbf | 2026-12-02 | 20261202-ssaiev-45b3, 20261202-ssaiev-49d4, 20261202-ssaiev-c75c, 20261202-ssaiev-9f60, 20261202-ssaiev-ec07, 20261202-ssaiev-40dc, 20261202-ssaiev-51fa, 20261202-ssaiev-bc01, 20261202-ssaiev-e076, 20261202-ssaiev-8dae, 20261202-ssaiev-8b2f, 20261202-ssaiev-667d | line 1: : command not found; cp: cannot stat 'figures_standard/demo_bar/demo_bar.py': No such file or directory | SKILL.md to the standard; template, rebuild_all.py, info.txt layout, preview cell in references/ byte for byte except the template's label-coordinate lines (a coordinate left None keeps its default); commands run on their own (<python>, a subshell in step 6); step 5 counts 3; the text names the printed errors, fill-ins, LEGEND lines, notebook kernel, SLURM placeholders, ax_leg, real skills |
| F-20261202-7177 | 2026-12-02 | 20261202-ssaiev-f5f4 | ERROR: Binary 'python' not found. | lib/resolve_binary.sh looks up a command name in binaries.<name> (python3, g16) on PATH before <name> itself |
