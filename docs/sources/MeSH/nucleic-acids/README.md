# MeSH nucleic acids

Babel types the RNAs and DNAs that MeSH names as `biolink:NucleicAcidEntity`, a subclass of
`biolink:ChemicalEntity`
([#1579](https://github.com/NCATSTranslator/Babel/issues/1579)). They go to
`compendia/NucleicAcidEntity.txt`.

## Which records

`_CHEMICALS` in [`tree_numbers.py`](../../../../src/datahandlers/mesh/tree_numbers.py) declares
them, with the reason for each part:

- **Descriptors** in the D13.444 "Nucleic Acids" tree, apart from the three catalytic ones that
  protein owns.
- **Supplementary records** (SCRs) whose descriptors are *all* in that tree. One that is also mapped
  to something else is often a complex or a formulation, such as "doxorubicin-DNA", so it stays
  `ChemicalEntity`.
- **The SCRs in `NUCLEIC_ACID_SCRS`**, which were judged one by one.

SCRs under "DNA Adducts" and "RNA Caps" are left out, because most of them are a single modified
nucleotide.

Oligonucleotides (D13.695.578.424) are filed with the nucleotides, outside D13.444, so they stay
`ChemicalEntity`. So do nucleic acids that only another source names: ChEBI, UNII and DrugBank don't
tell Babel which of their records are nucleic acids. The leftover UMLS compendium types its own
`NucleicAcidEntity` cliques, from UMLS semantic types, and those stay in `compendia/umls.txt`.

## How a clique gets the type

A MeSH nucleic acid counts as *evidence*, not only as a vote, in `create_typed_sets()`
([`chemicals.py`](../../../../src/createcompendia/chemicals.py)). The other sources type these
substances `ChemicalEntity` because they know nothing more specific, and they would outvote MeSH on
every well-covered drug, such as patisiran. The evidence is still ranked by
`config.yaml: chemical_type_order`, so a clique that PubChem types `SmallMolecule` from a structure
keeps that type.

## What it changes

[`2026jul22.md`](./2026jul22.md) re-types that build's cliques with the production code, and
[`2026jul22.csv`](./2026jul22.csv) has every clique. The docstring of
[`scripts/replay_nucleic_acid_types.py`](./scripts/replay_nucleic_acid_types.py) says how to run it
again.

The replay takes the build's cliques as they are, so it shows `PUBCHEM.COMPOUND:135534490` retyped
whole. That clique joined calf thymus DNA to an ion-exchange resin, DEAE-Sephadex A-25, through a
PubChem record with both materials' CAS numbers. `input_data/chemical_badxrefs.txt` now splits it,
so only the DNA gets the type
([#1594](https://github.com/NCATSTranslator/Babel/issues/1594)).

`biolink:NucleicAcidEntity` doesn't register `RXCUI`, `DRUGBANK` or `DrugCentral`, so
`config.yaml: chemical_extra_prefixes_by_biolink_class` keeps them until Biolink does
([#1593](https://github.com/NCATSTranslator/Babel/issues/1593)). An identifier kept that way
ranks after the registered ones, so a clique led by its DrugBank ID is led by its MeSH ID instead.
