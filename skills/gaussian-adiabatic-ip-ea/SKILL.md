---
name: gaussian-adiabatic-ip-ea
description: Prepare and analyze adiabatic ionization potential / electron affinity Gaussian workflows. Builds cation/anion optimization inputs from an optimized neutral log while preserving method/basis/tuned-omega IOPs; analyzes completed neutral/cation/anion logs to report IP_ad and EA_ad.
---

# Skill: Gaussian adiabatic IP/EA

This skill prepares and analyzes final adiabatic IP/EA calculations. It does **not** submit jobs or monitor HPC queues.

Use it when the user asks for:

- adiabatic IP / ionization potential
- adiabatic EA / electron affinity
- cation and anion optimizations from a neutral optimized geometry
- final IP/EA after tuned omega or M06-2X calculations

## Active script

```bash
scripts/adiabatic_ip_ea.py
```

## Definitions

For optimized geometries at the same method/basis:

```text
IP_ad = E(cation optimized) - E(neutral optimized)
EA_ad = E(neutral optimized) - E(anion optimized)
```

Energies are reported in eV using 1 Hartree = 27.211386245988 eV.

## Important workflow rule

If the starting point is a constrained scan minimum, first make/run an unconstrained neutral reoptimization. Do not use the constrained scan point as the final neutral geometry. Use `gaussian-scan-analysis --extract-geometry min` or another scan-minimum extraction step first, then run the neutral reoptimization, then use this skill.

## Prepare cation/anion inputs

From an optimized neutral Gaussian log:

```bash
python scripts/adiabatic_ip_ea.py prepare \
  --neutral-log neutral_opt.log \
  --output-dir EP_EA \
  --prefix molecule
```

This writes:

```text
EP_EA/molecule_cation_opt.com
EP_EA/molecule_anion_opt.com
```

The route is copied from the neutral output/template and converted to an unconstrained optimization route. Tuned-omega IOPs such as `IOP(3/107=...)` and `IOP(3/108=...)` are preserved.

Optional template:

```bash
python scripts/adiabatic_ip_ea.py prepare \
  --neutral-log neutral_opt.log \
  --template-input neutral_opt.com \
  --output-dir EP_EA \
  --prefix molecule
```

Use a template when the route in the log is wrapped or when custom route details must be preserved.

## Analyze completed logs

After neutral/cation/anion optimizations finish:

```bash
python scripts/adiabatic_ip_ea.py analyze \
  --neutral-log neutral_opt.log \
  --cation-log molecule_cation_opt.log \
  --anion-log molecule_anion_opt.log \
  --output-prefix molecule
```

This writes:

```text
molecule_adiabatic_ip_ea_summary.tsv
molecule_adiabatic_ip_ea_summary.md
```

## Charge/multiplicity convention

Default prepare mode assumes a closed-shell neutral:

```text
neutral: charge 0, multiplicity 1
cation:  charge +1, multiplicity 2
anion:   charge -1, multiplicity 2
```

Override if needed with:

```bash
--neutral-charge N --neutral-multiplicity M --cation-multiplicity M --anion-multiplicity M
```

## Safety notes

- This skill does not invent tuned omega values. It preserves IOPs already present in the route/template.
- This skill does not submit jobs. Use site-specific HPC submission tools separately.
- Prepared cation/anion inputs are geometry optimizations, not single points.
