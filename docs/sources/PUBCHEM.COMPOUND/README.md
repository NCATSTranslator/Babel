# PubChem Compound

PubChem's structures and InChIKeys are covered in [UniChem/README.md](../UniChem/README.md), which
says why they are read from PubChem itself. This page covers how a clique's leading PubChem CID is
chosen, and how a CID can join unrelated substances.

## Which CID leads a clique

Many chemical cliques hold several PubChem CIDs, because PubChem gives separate CIDs to records that
share an InChIKey. When PubChem is also the clique's highest-ranked prefix, one of those CIDs
becomes the clique's preferred identifier, which Node Normalization returns. `pubchemsort()` in
`src/node.py` picks it from the labels:

1. The CID whose label matches the most labels of the clique's other identifiers, ignoring case.
   Water is the reason for this rule: one CID is "water", as in ChEBI and MeSH, and another is
   "hydron;hydroxide".
2. If none matches, the CID with the shortest label that doesn't start with "CID".
3. If every label starts with "CID", or there are no labels, the CURIE that sorts first as text.

**When several CIDs share a label, the lowest CID stands for it.** The labels can't separate those
CIDs, so the choice is arbitrary, but it has to be the same in every build. CIDs are compared as
numbers, since `PUBCHEM.COMPOUND:1000` sorts before `PUBCHEM.COMPOUND:99` as text.

A tie between *different* labels, such as two of the same length, is broken by comparing CURIEs as
text instead: the last one under rule 1 and the first under rule 2. That gives the same answer in
every build too, so it has been left alone rather than change more preferred identifiers.

## Checking that leaders are stable

[`replay_leader_choice.py`](./leader-ties/scripts/replay_leader_choice.py) runs `pubchemsort()` over
a finished build's cliques with their members in two opposite orders, and compares the result with
the leader the build wrote:

```bash
uv run python docs/sources/PUBCHEM.COMPOUND/leader-ties/scripts/replay_leader_choice.py <build>
```

`<build>` is a build directory on disk that holds `duckdb/parquet/`. "Order-dependent" should always
be 0. "Differs from build" should be 0 for a build made with the same `pubchemsort()`.

[`leader-ties/2026jul22.md`](./leader-ties/2026jul22.md) has the results for 2026jul22, which was
built before ties went to the lowest CID
([#1027](https://github.com/NCATSTranslator/Babel/issues/1027)).

## A CID can carry another substance's CAS number

PubChem files what its depositors send under a structure, including products that have none, such as
enzymes and resins. Their names and CAS numbers then become the CID's, and
`concords/PUBCHEM_CAS` maps the CID to every one. CID 135534490 has the structure of an azo dye, but
it carried the CAS numbers of a lipase, calf thymus DNA and an ion-exchange resin, so Babel joined
the MeSH records for the last two
([#1594](https://github.com/NCATSTranslator/Babel/issues/1594)).

When a chemical clique joins unrelated substances and holds a PubChem CID with several CAS numbers,
check those first, and list the wrong pairs in `input_data/chemical_badxrefs.txt`. This query, run
in a build directory, lists the CIDs whose CAS numbers belong to two or more MeSH records. There are
162 in 2026jul22. They need reviewing one by one, since MeSH also has several records for some
substances:

```sql
SELECT p.subj AS cid, list(DISTINCT m.subj) AS mesh
FROM 'duckdb/Concord.parquet' p JOIN 'duckdb/Concord.parquet' m ON p.obj = m.obj
WHERE p.filename LIKE '%/PUBCHEM_CAS' AND m.filename LIKE '%/mesh_cas'
GROUP BY cid HAVING count(DISTINCT m.subj) > 1;
```
