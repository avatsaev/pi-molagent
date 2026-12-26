# solvent-pack examples

| YAML                       | Use case                                                  |
|----------------------------|-----------------------------------------------------------|
| `solvent_box_dme.yaml`     | 500 DME at 0.87 g/cm^3 cubic, randomize OFF (single box). |
| `pure_polymer_bulk.yaml`   | 100 polymer chains in a 200^3 box (loose, for NPT-comp).  |
| `blend.yaml`               | A polymer and a small molecule, 80:20 by volume, loose.   |

Run with:

```
cd <where your molecule.data lives>
python3 $MOLAGENT_SKILLS/solvent-pack/scripts/pack.py --config <one_of_the_yamls>
```

A solute put into a finished solvent box: the `merge-data` skill (see the parent SKILL.md).
