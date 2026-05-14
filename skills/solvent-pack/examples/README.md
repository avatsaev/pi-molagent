# solvent-pack examples

| YAML                       | Use case                                                  |
|----------------------------|-----------------------------------------------------------|
| `solvent_box_dme.yaml`     | 500 DME at 0.87 g/cm^3 cubic, randomize OFF (single box). |
| `pure_polymer_bulk.yaml`   | 100 polymer chains in a 200^3 box (loose, for NPT-comp).  |

Run with:

```
cd <where your molecule.data lives>
python3 ~/.claude/skills/solvent-pack/scripts/pack.py --config <one_of_the_yamls>
```

For mixed (polymer + solvent) boxes: run this skill once per species, then
chain through the `merge-data` skill (see the parent SKILL.md).
