# UberGraph

[UberGraph](https://github.com/INCATools/ubergraph) is a triplestore of OBO ontologies with their
inferred relations. Babel reads from it, at `https://ubergraph.apps.renci.org/sparql`
(`src/ubergraph.py`), the subclass walks that build many ontologies' ids files
(`obo.write_obo_ids()`), their cross-references, and the labels, synonyms and descriptions of every
ontology term it holds (`obo.pull_uber_labels()` and its siblings, rules `get_obo_labels`,
`get_obo_synonyms` and `get_obo_descriptions`).

## Deprecated terms supply no labels

Ontologies keep a retired term, marked `owl:deprecated true` and usually renamed to say so:
[`HP:0007757`](http://purl.obolibrary.org/obo/HP_0007757) "obsolete Hypoplasia of choroid". Such a
term can still reach a clique through another source's cross-reference, and there its name shipped
as the member's label ([#1039](https://github.com/NCATSTranslator/Babel/issues/1039)). So rule
`get_ubergraph_deprecated` writes every CURIE UberGraph flags to
`babel_downloads/common/ubergraph/deprecated` (about 61,000, a third of them ChEBI), and the labels,
synonyms and descriptions rules leave those CURIEs out. The member stays in its clique, unlabelled.

- **The flag, not the text.** A name containing "obsolete" can be real, such as NCIT's "Germ Cell
  Tumor by Obsolete Classification", and some deprecated terms have ordinary names. Most ontologies
  write the flag as an `xsd:boolean`, but a few, CLAO among them, write the string "true" or
  "TRUE", so `UberGraph.get_deprecated_curies()` compares it case-insensitively.
- **The list is not only retired terms.** It also holds the alternate IDs of terms merged into
  another one, which have no label: 3,646 of GO's 13,894
  ([`GO/coverage/README.md`](../GO/coverage/README.md) has the query). The file doesn't tell the two
  apart, so a count of "obsolete terms" taken from it is too high.
- **A short list fails the download.** If the query stops matching how ontologies write the flag,
  an empty deprecated file would filter nothing and the "obsolete …" names would ship with no error.
  So `pull_uber_deprecated()` raises when UberGraph returns fewer than `MIN_DEPRECATED_CURIES`
  (`src/datahandlers/obo.py`), and the labels, synonyms and descriptions rules refuse an empty file.
- **So does an incomplete one.** `get_deprecated_curies()` compares the rows it fetched with
  UberGraph's own count and raises on a mismatch, since each missing term would keep its "obsolete
  …" name.
- **A clique left with no name also leaves NameRes.** `write_compendium()` writes no synonym record
  for a clique without a preferred name, so one whose only label came from a deprecated term still
  normalizes but can't be found by name. This is accepted: the name it had is one its ontology has
  withdrawn. A live member with a label of its own keeps its clique findable.
- **Ids files are not filtered.** A subclass walk rarely reaches a deprecated term, because
  ontologies remove a retired term's `rdfs:subClassOf` axioms. Builds from current downloads have
  one, [`CL:4023083`](http://purl.obolibrary.org/obo/CL_4023083) "chandelier cell", which UberGraph
  also labels "obsolete chandelier cell". It becomes a clique with no label, the only one in local
  builds of the anatomy and disease compendia.
- **Both labels files at once.** `NodeFactory` falls back from `<PREFIX>/labels` to
  `common/ubergraph/labels`, and `pull_uber_labels()` writes both from the same filtered list, so
  the fallback can't bring a dropped label back.
- **At download, not when compendia are written.** Some rules read the labels files directly, never
  going through `write_compendium()`: rule `disease_gard_label_concord` matches GARD names against
  `<PREFIX>/labels` (`config.yaml: disease_gard_label_match_prefixes`), and `NodeFactory` reads
  `common/ubergraph/labels`. A deprecation flag checked only by `write_compendium()` would leave
  "obsolete …" names in both. Recording retirement as a property that later steps can read
  ([#913](https://github.com/NCATSTranslator/Babel/issues/913)) would add to this filter, not
  replace it.

`scripts/count_deprecated_labels.py` measures what this does to a build: how many members lose a
label, and which cliques' preferred names change. Run it against a build whose ids came from the
same UberGraph release as the deprecated file, since an older build's ids include terms UberGraph
has deprecated since. The build also needs its other labels: in one made without
`babel_downloads/UMLS/labels`, a UMLS member has no name to fall back on, and its clique is wrongly
counted as left with none.
