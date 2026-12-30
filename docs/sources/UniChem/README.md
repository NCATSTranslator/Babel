# UniChem

[UniChem](https://www.ebi.ac.uk/unichem/) maps each source's compound IDs to structures. It is
where Babel gets the InChIKeys of most chemical sources, and so it decides most structure-based
merges in the chemical pipeline. PubChem and GtoPdb are the exceptions: their structures come from
their own files ([below](#two-sources-are-not-read-from-unichem-pubchem-and-gtopdb)).

## What Babel reads

- `reference.tsv.gz` and `structure.tsv.gz` from UniChem's
  [table dumps](https://ftp.ebi.ac.uk/pub/databases/chembl/UniChem/data/table_dumps/)
  (`download_unichem_reference()`, `download_unichem_structure()`).
- Only the sources in `data_sources` (`src/datahandlers/unichem.py`), mirrored by
  `config.yaml: unichem_datasources`. `filter_unichem()` keeps their current assignments, and
  `write_unichem_concords()` writes one `UNICHEM_<prefix>` concord per source. It replaces or leaves
  out ChEBI IDs that ChEBI has retired
  ([`CHEBI/README.md`](../CHEBI/README.md#retired-ids-that-other-sources-still-use)), then leaves
  out the ChEBI polymers whose UniChem InChIKey is another substance's, their repeat unit
  ([`CHEBI/README.md`](../CHEBI/README.md#polymers-drawn-as-another-substance-get-no-inchikey-or-pubchem-link)).
- `combine_unichem()` gloms those concords first, into `partials/UNICHEM`, the partial every
  chemical clique grows from. `INCHIKEY` is a unique prefix, so an identifier keeps the first key it
  is given: wherever UniChem and a source's own structure disagree, UniChem wins, unless the source
  is in `config.yaml: chemical_structure_concords` and UniChem's copy is left out (PubChem and
  GtoPdb).

## How UniChem gets its structures

From UniChem's documentation (<https://chembl.gitbook.io/unichem>, read 2026-11-23):

- It uses a source's own Standard InChIs when the source supplies them. Otherwise it computes
  them with RDKit, from the SMILES of a tabular file or the Molblock of an SDF. So a UniChem key
  can differ from the key the source itself publishes.
- An assignment is current (1) or obsolete (0), and an obsolete one is supposed to be kept, with
  the last source release in which it was current. `reference.tsv.gz` has both; Babel reads only
  current ones.
- There is no changelog. Changes reach the dumps unannounced: the reference file's `ASSIGNMENT`
  column became `ASSIGMENT` in 2026-06 (`UNICHEM_REFERENCE_TSV_HEADER`), and in the first half of
  2026 GtoPdb's structures lost their stereochemistry, apparently in a reload that kept no
  obsolete rows ([#1206](https://github.com/NCATSTranslator/Babel/issues/1206)).

So when a UniChem source's structures look wrong, compare them with the source's own where Babel can
read both, and compare each source's share of stereo-less keys with the previous build
([#1258](https://github.com/NCATSTranslator/Babel/issues/1258) proposes making that a build check).
`docs/sources/GTOPDB/unichem-stereo/` is a worked example.

## Two sources are not read from UniChem: PubChem and GtoPdb

Some time between the 2025dec11 and 2026jul22 builds, UniChem's structures for two of its sources
changed in the stereo layer. For GtoPdb the stereochemistry disappeared; that story is in
[`../GTOPDB/README.md`](../GTOPDB/README.md). For PubChem, UniChem's key stopped matching the one
PubChem publishes for 2.47 million CIDs:

| UniChem's key for a CID vs. PubChem's own | 2025sep1 and 2025dec11 | 2026jul22 |
|---|---|---|
| CIDs in UniChem | 116,164,164 | 123,860,440 |
| Same key | 114,302,709 | 121,376,193 |
| Same skeleton; PubChem stereo-less, UniChem specific | 46 | 1,454,223 |
| Same skeleton; two different stereo layers | 87 | 972,740 |
| Same skeleton; UniChem stereo-less, PubChem specific | 59 | 39,417 |
| Different skeleton | 606 | 958 |
| CID is not in PubChem's file | 1,860,657 | 16,923 |

(2025sep1 and 2025dec11 share a column because their `UNICHEM_PUBCHEM.COMPOUND` concords are
byte-identical. PubChem's side is its `CID-InChI-Key.gz` as downloaded on 2026-11-16 in every
column, so a CID "not in PubChem's file" is one PubChem has since withdrawn.)

Cliques form on an exact InChIKey, so a CID with the wrong key leaves its drug.
`PUBCHEM.COMPOUND:5284616`, sirolimus, got `QFJCIRLUMZQUOT-KADBNGAOSA-N` from UniChem in 2026jul22,
which is the key PubChem gives a different double-bond isomer (CID 21944094), while ChEBI, DrugBank
and PubChem itself all have `QFJCIRLUMZQUOT-HPLJOQBZSA-N`. Sirolimus's ChEBI clique ended up with no
PubChem CID at all (issues [#1165](https://github.com/NCATSTranslator/Babel/issues/1165) and
[#1207](https://github.com/NCATSTranslator/Babel/issues/1207)); temsirolimus split the same way.

UniChem's other sources did not move. Between 2025dec11 and 2026jul22 the key changed for 0.04% of
ChEBI identifiers, 0.06% of DrugBank, 0.6% of UNII and DrugCentral, none of HMDB and one ChEMBL
compound out of 2.47 million. So they are still read from UniChem.

### How PubChem's structures are read instead

`rule get_pubchem_structures` already downloaded PubChem's `CID-InChI-Key.gz`, and nothing read it.
`make_pubchem_inchikey_concord()` now streams it into `concords/PUBCHEM_INCHIKEY`, which is listed
in `config.yaml: chemical_structure_concords` and so glommed with the UniChem structures, in the
place `UNICHEM_PUBCHEM.COMPOUND` used to take. `PUBCHEM.COMPOUND` is gone from
`unichem.data_sources` and `unichem_datasources`.

Unlike GtoPdb's concord, this one is **not** in `chemical_concords`. It is about 125 million rows:
too large to read a second time, and too large for `write_concord_metadata()`, which counts
distinct CURIEs in memory. The `UNICHEM_*` concords have no metadata for the same reason
([#648](https://github.com/NCATSTranslator/Babel/issues/648)).

Compared with 2026jul22, the switch:

- gives a different key to the 2.47 million CIDs above;
- gives a key to about a million CIDs PubChem has and UniChem had not yet picked up.
  `ids/PUBCHEM.COMPOUND` comes from PubChem's own title file, so these were already identifiers in
  the build, without a structure;
- drops the roughly 17,000 CIDs that only UniChem still listed.

Compared with 2025sep1, when UniChem and PubChem agreed on all but about 800 CIDs, it changes
almost nothing, which is the point: it puts PubChem's structures back where they were.

### Re-checking

[`pubchem-inchikeys/`](pubchem-inchikeys/) holds the comparison:

- [`report-2026jul22.md`](pubchem-inchikeys/report-2026jul22.md) and
  [`report-2025dec11.md`](pubchem-inchikeys/report-2025dec11.md): the counts above, both keys for
  the reported drugs, and five examples of each kind of difference. The full list is millions of
  rows and is not committed; the script's DuckDB file (`--workdir`) holds it as the `compared`
  table.
- [`scripts/compare_pubchem_inchikeys.py`](pubchem-inchikeys/scripts/compare_pubchem_inchikeys.py)
  regenerates them from a build's `UNICHEM_PUBCHEM.COMPOUND` concord, or its `Concord.parquet`.

A build made after this change writes no `UNICHEM_PUBCHEM.COMPOUND`. To see whether UniChem has
caught up with PubChem again, put source `"22"` back into `unichem.data_sources` locally, run
`rule get_chemical_unichem_relationships`, and run the script over the result.
`test_unichem_is_not_a_source_of_pubchem_structures` fails if the source is re-added without that.

To check any other UniChem source against a previous build, compare its `UNICHEM_<prefix>` concord
in the two builds identifier by identifier; a jump in the share of keys that changed, or in the
share whose second block is `UHFFFAOYSA` (no stereo), is the signal that caught both of these.
