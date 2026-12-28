# CAS numbers that join unrelated substances to a PubChem compound

PubChem files each listing its depositors send under a chemical structure. A listing with the wrong
structure gives that compound the listing's names and CAS number, and `concords/PUBCHEM_CAS` maps
the compound to every CAS number it has. MeSH gives the same number to the substance itself
(`concords/mesh_cas`), so the two join. Hydrochloric acid's clique held a seaweed polysaccharide and
a viper toxin this way ([#1601](https://github.com/NCATSTranslator/Babel/issues/1601)).

The CAS numbers are valid ones that belong to something else, so a checksum doesn't catch them. The
InChIKey guard doesn't either, because most of these substances have no structure in Babel.

## What to look for

Most of the wrong joins found so far involve a substance with no single structure to file it under:

- **a polymer filed as its building block**: "polyalanine" with alanine, "Rubber" with isoprene;
- **a mixture filed as one component**: "aroclor 1260" with one PCB, "Propolis" with guaiacol;
- **a protein, extract or product filed under an unrelated compound**: "funoran" with hydrochloric
  acid.

A few have a structure of their own, but were filed under a compound with a similar name ("colanic
acid" with cholanic acid) or a related one.

They also have a pattern that a script can find. PubChem links a compound to at most one MeSH
record, in `concords/PUBCHEM_MESH`. A wrong CAS number therefore usually shows up as a second MeSH
record that reaches the compound by the number alone.

## Finding them in a build

[`find_cas_joined_mesh.py`](./scripts/find_cas_joined_mesh.py) lists every PubChem compound whose
clique holds two or more MeSH records that reach it directly, at least one of them only by a CAS
number. Run it on each new build:

```bash
uv run python docs/sources/PUBCHEM.COMPOUND/cas-joins/scripts/find_cas_joined_mesh.py \
  <build> docs/sources/PUBCHEM.COMPOUND/cas-joins/<build name>.csv
```

`<build>` is a build directory on disk that holds `duckdb/`. The script's docstring defines the
columns. [`2026jul22.csv`](./2026jul22.csv) is its output for 2026jul22: 441 compounds, with 469
MeSH records joined to them by a CAS number alone.

**It is a list to review, not a filter.** Most of the 469 are right: MeSH has two records for one
substance, such as "geranyl pyrophosphate" and "geranyl diphosphate". In a random sample of 60,
going by the names, about ten were clearly different substances. Dropping every one would split the
rest from their compounds.

**It misses a compound that only one MeSH record reaches**, since nothing in the clique disagrees
with it. A random sample of 60 of those joins had none that were clearly wrong by name.

For a wrong join, find out which side is wrong before listing the pair in
`input_data/chemical_badxrefs.txt`. [`look_up_cas_deposits.py`](./scripts/look_up_cas_deposits.py)
prints every PubChem deposit with a CAS number and the compound it is filed under. The names that
ChemIDplus and DSSTox give it say which substance the number belongs to. It is
usually PubChem's side, but not always: MeSH gives "Zinc Phosphate Cement" the number of zinc
phosphate itself, and there the MeSH pair would be the one to drop. Leave out a join on which the
registries disagree. Where PubChem also links the compound to the wrong MeSH record, that pair needs
a row too.
[#1598](https://github.com/NCATSTranslator/Babel/issues/1598) tracks the review.

## Checking the rows

[`replay_bad_xrefs.py`](./scripts/replay_bad_xrefs.py) runs the real clique-building code over a
finished build's concord rows, with and without the rows for a compound. It reports each clique that
splits off, any identifier lost and any row that matches nothing. Run it on a build made before the
rows were added:

```bash
uv run python docs/sources/PUBCHEM.COMPOUND/cas-joins/scripts/look_up_cas_deposits.py <CAS number> ...
uv run python docs/sources/PUBCHEM.COMPOUND/cas-joins/scripts/replay_bad_xrefs.py <build> [<CID> ...]
```
