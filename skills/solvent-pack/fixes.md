# Fixes: solvent-pack

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-68e6 | 2026-12-01 | 20261201-ssaiev-4f37, 20261201-ssaiev-5828, 20261201-ssaiev-6705, 20261201-ssaiev-5b78, 20261201-ssaiev-b6a5, 20261201-ssaiev-ff09, 20261201-ssaiev-2528, 20261201-ssaiev-b215, 20261201-ssaiev-b600, 20261201-ssaiev-4e1e, 20261201-ssaiev-3966, 20261201-ssaiev-d9ad |  | Files read and written through molio (pack_io.py): mol2 elements from atom names, pdb read by fields, image flags applied, unknown sections and several molecules stop, format by file name, exact charges, complete dump frames, dangling bonds left out; batch job through lib/molagent_config and molagent_runner with --allow-dense and --min-h-charge; binaries.lammps; 4 scripts; SKILL.md to the standard |
| F-20261201-a82f | 2026-12-01 | 20261201-ssaiev-ff9a |  | A molecule within 0.001 e of a whole number is packed from a copy in details/ with its leftover spread evenly over its atoms (lib/spread_charge.py), so the packed box adds up to a whole number for any count; the input file stays as it was |
