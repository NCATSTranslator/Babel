# Data formats

There are three custom formats used within Babel outputs.

## Compendia files

Compendia files are JSON Lines (JSONL) files in the `compendia/` directory. Each line consists of a
single "clique" -- a set of identifiers that Babel believes represents the same concept. Cliques are
written in the order of each clique's smallest CURIE (compared as strings), so their order doesn't
vary between runs over the same inputs; `Publication.txt` instead keeps the order of the PubMed
export it streams, shard by shard. That orders the lines only: within a line, the identifiers are in
the order of the Biolink Model's `id_prefixes` for the clique's type, so the first identifier (the
clique's preferred identifier) is often not its smallest CURIE. Here is an example from
`compendia/Gene.txt` for the
[glucose-6-phosphatase catalytic subunit 1 (G6PC1)](https://www.ncbi.nlm.nih.gov/gene/2538) gene.

```json
{
  "ic": "100",
  "identifiers": [
    {
      "i": "NCBIGene:2538",
      "l": "G6PC1",
      "d": [],
      "t": [
        "NCBITaxon:9606"
      ]
    },
    {
      "i": "ENSEMBL:ENSG00000131482",
      "l": "G6PC1 (Hsap)",
      "d": [],
      "t": []
    },
    {
      "i": "HGNC:4056",
      "l": "G6PC1",
      "d": [],
      "t": []
    },
    {
      "i": "OMIM:613742",
      "d": [],
      "t": []
    },
    {
      "i": "UMLS:C1414892",
      "l": "G6PC1 gene",
      "d": [],
      "t": []
    }
  ],
  "preferred_name": "G6PC1",
  "taxa": [
    "NCBITaxon:9606"
  ],
  "type": "biolink:Gene"
}
```

This entry consists of the following fields:

| Field            | Value                                                       | Meaning                                                                                                                                                                                                                                                               |
|------------------|-------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| ic               | 100                                                         | Information content value (see [Understanding.md](./Understanding.md#what-are-information-content-values)). They are decimal values that range from 0.0 (high-level broad term with many subclasses) to 100.0 (very specific term with no subclasses).                 |
| identifiers      | _See below_                                                 | A list of identifiers for this clique. This is arranged in the same order as the valid ID prefixes for this type in the Biolink Model, e.g. [starting with NCBIGene and ENSEMBL for `biolink:Gene`](https://biolink.github.io/biolink-model/Gene/#valid-id-prefixes). |
| identifiers[0].i | NCBIGene:2538                                               | A CURIE representing this identifier. You can use the [Biolink Model prefixmap](https://github.com/biolink/biolink-model/tree/master/project/prefixmap) to expand this into a full concept IRI.                                                                       |
| identifiers[0].l | G6PC1                                                       | A label for this identifier. This will almost always be from the source of the CURIE (in this case, the label is from the NCBI Gene database).                                                                                                                        |
| identifiers[0].d | (blank in this example, but usually 1-3 sentences)          | A description of this identifier or concept from this source.                                                                                                                                                                                                         |
| identifiers[0].t | ["NCBITaxon:9606"]                                          | A list of taxa that this concept is found in as NCBITaxon CURIEs. NCBITaxon:9606 refers to the species _Homo sapiens_.                                                                                                                                                |
| preferred_name   | G6PC1                                                       | The preferred name for this clique. NodeNorm returns this as the `label` of the normalized clique. Note that it is not necessarily the label of the clique leader — see below.                                                                                        |
| taxa             | ["NCBITaxon:9606"]                                          | A list of taxa that this concept is found in as NCBITaxon CURIEs. This is combined from all the individual taxa from each identifier.                                                                                                                                 |
| type             | biolink:Gene                                                | The Biolink type of this concept. Must be a class from the [Biolink model](https://biolink.github.io/biolink-model/) with a `biolink:` prefix.                                                                                                                        |

The first identifier in the `identifiers` list is considered the "clique leader" or "preferred ID"
for the clique. When normalizing an identifier, that identifier is used to represent the entire
clique. The preferred name is not necessarily the label for the clique leader -- another name may be
chosen to clarify the meaning of the clique or to provide a better label for displaying in the
Translator UI.

## Synonym files

Synonym files are JSONL files, where each entry is a JSON document describing a concept and all its
synonyms. Entries are in the same order as the compendium's cliques.

```json
{
  "clique_identifier_count": 5,
  "curie": "NCBIGene:2538",
  "curie_suffix": 2538,
  "names": [
    "GSD1",
    "G6PC",
    "G6PT",
    "GSD1a",
    "G6PC1",
    "G6Pase",
    "G-6-Pase",
    "G6PC gene",
    "G6PC1 gene",
    "G6Pase-alpha",
    "G6PC1 (Hsap)",
    "G6PT, FORMERLY",
    "glucose-6-phosphatase alpha",
    "GLUCOSE-6-PHOSPHATASE, CATALYTIC",
    "GLUCOSE-6-PHOSPHATASE, CATALYTIC, 1",
    "glucose-6-phosphatase catalytic subunit",
    "glucose-6-phosphatase catalytic subunit 1",
    "glycogen storage disease type I, von Gierke disease",
    "glucose-6-phosphatase, catalytic (glycogen storage disease type I, von Gierke disease)"
  ],
  "preferred_name": "G6PC1",
  "shortest_name_length": 4,
  "taxa": [
    "NCBITaxon:9606"
  ],
  "types": [
    "Gene",
    "GeneOrGeneProduct",
    "GenomicEntity",
    "ChemicalEntityOrGeneOrGeneProduct",
    "PhysicalEssence",
    "BiologicalEntity",
    "ThingWithTaxon",
    "NamedThing",
    "Entity",
    "PhysicalEssenceOrOccurrent",
    "MacromolecularMachineMixin"
  ]
}
```

This entry consists of the following fields:

| Field                   | Value                              | Meaning                                                                                                                                                                                                                                     |
|-------------------------|------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| clique_identifier_count | 5                                  | The number of identifiers in the corresponding clique (i.e. for `NCBIGene:2538`).                                                                                                                                                           |
| curie                   | NCBIGene:2538                      | The CURIE for this entry. Note that the equivalent identifiers are not included.                                                                                                                                                            |
| curie_suffix            | 2538                               | If the CURIE suffix is completely numerical, it will be stored in this field as a number. This is used to sort search results, with lower CURIE suffixes appearing first.                                                                   |
| names                   | [ "GD1", "G6PC", ... ]"            | A list of synonyms for this concept. It is usually arranged from shortest to longest, synonyms of equal length in string order, except for conflated cliques, which has all the synonyms for the first identifier, followed by all the synonyms for the second identifier, and so on. |
| preferred_name          | G6PC1                              | The preferred name for this clique.                                                                                                                                                                                                         |
| shortest_name_length    | 4                                  | The length of the shortest synonym in the `names` list, in order to sort results for the shortest name.                                                                                                                                     |
| taxa                    | ["NCBITaxon:9606"]                 | The list of taxa that this concept is found in. This should be identical to the entry in the corresponding Compendia file.                                                                                                                  |
| taxon_specific          | true or false                      | True if this concept is associated with one or more specific taxa; false if it is not taxon-specific.                                                                                                                                       |
| types                   | ["Gene", "GeneOrGeneProduct", ...] | A list of Biolink types (without the `biolink:` prefix) for this concept: its own type first, then its ancestors in the order provided by the Biolink Model Toolkit. `OntologyClass` is left out unless it is the concept's own type (see [below](#types-in-synonym-files)). |

### Types in synonym files

A synonym record's `types` is decided in one place, `synonym_record_types()` in
`src/synonyms/record_types.py`, which `write_compendium()` calls for every record. It lists the
clique's own type and then its ancestors, leaving out `OntologyClass`: a mixin that most Biolink
classes inherit, so it says nothing about what a concept is. A clique typed `OntologyClass`
itself keeps it, so the list is never empty and its first entry is always the clique's own type. A
conflated record lists the union of its cliques' types, in conflation order.
[`synonyms/ontology-class/`](synonyms/ontology-class/README.md) counts the records this changed
(195.5 million of 2026jul22's 331.5 million). `NamedThing` and
`Entity` are still listed; what every Babel output should do with them is
[#1178](https://github.com/NCATSTranslator/Babel/issues/1178). NodeNorm's responses are unaffected,
because it computes a clique's ancestors itself, so they still include `biolink:OntologyClass`.

Note that the per-type synonym files are generated with DrugChemical conflation turned on, but
GeneProtein conflation turned off. A separate `synonyms/GeneProteinConflated.txt.gz` is also
produced, containing the same concepts with GeneProtein conflation applied, so that NameRes can be
loaded with that conflation turned on. Likewise `synonyms/DrugChemicalParentConflated.txt.gz` holds
the chemical synonyms with both DrugChemical and ChemicalParent conflation applied, for a NameRes
index loaded with it in place of `DrugChemicalConflated.txt.gz` (see
[Conflation.md](Conflation.md#overlap-with-drugchemical)).

## Conflation files

There are three conflation files: `GeneProtein.txt`, `DrugChemical.txt` and `ChemicalParent.txt`,
corresponding to the three currently supported conflation methods. All have the same format: a JSONL
file where each entry is a list of clique leaders (i.e. the first identifier for a clique in the
[Compendia files](#compendia-files)) that should be combined under that conflation. For example, the
following entry indicates that if either `NCBIGene:2538` or `UniProtKB:P35575` is queried with
GeneProtein conflation turned on, then a combined clique of both identifiers should be returned.

```json
["NCBIGene:2538", "UniProtKB:P35575"]
```

Here is the response when normalizing `UniProtKB:P35575` from NodeNorm when both GeneProtein
conflation and individual types are turned on:

```json
{
  "UniProtKB:P35575": {
    "id": {
      "identifier": "NCBIGene:2538",
      "label": "G6PC1"
    },
    "equivalent_identifiers": [
      {
        "identifier": "NCBIGene:2538",
        "label": "G6PC1",
        "type": "biolink:Gene"
      },
      {
        "identifier": "ENSEMBL:ENSG00000131482",
        "label": "G6PC1 (Hsap)",
        "type": "biolink:Gene"
      },
      {
        "identifier": "HGNC:4056",
        "label": "G6PC1",
        "type": "biolink:Gene"
      },
      {
        "identifier": "OMIM:613742",
        "type": "biolink:Gene"
      },
      {
        "identifier": "UMLS:C1414892",
        "label": "G6PC1 gene",
        "type": "biolink:Gene"
      },
      {
        "identifier": "UniProtKB:P35575",
        "label": "G6PC1_HUMAN Glucose-6-phosphatase catalytic subunit 1 (sprot)",
        "type": "biolink:Protein"
      },
      {
        "identifier": "PR:P35575",
        "label": "glucose-6-phosphatase catalytic subunit 1 (human)",
        "type": "biolink:Protein"
      },
      {
        "identifier": "UMLS:C4549614",
        "label": "G6PC1 protein, human",
        "type": "biolink:Protein"
      }
    ],
    "type": [
      "biolink:Gene",
      "biolink:GeneOrGeneProduct",
      "biolink:GenomicEntity",
      "biolink:ChemicalEntityOrGeneOrGeneProduct",
      "biolink:PhysicalEssence",
      "biolink:OntologyClass",
      "biolink:BiologicalEntity",
      "biolink:ThingWithTaxon",
      "biolink:NamedThing",
      "biolink:PhysicalEssenceOrOccurrent",
      "biolink:MacromolecularMachineMixin",
      "biolink:Protein",
      "biolink:GeneProductMixin",
      "biolink:Polypeptide",
      "biolink:ChemicalEntityOrProteinOrPolypeptide"
    ],
    "information_content": 88.2
  }
}
```

Note that this includes both biolink:Gene identifiers (such as
[HGNC:4056](https://alliancegenome.org/gene/HGNC:4056)) and biolink:Protein identifiers (such as
[UniProtKB:P35575](http://www.uniprot.org/uniprot/P35575)).

## SAPBERT training data

The `sapbert-training-data/` directory holds pairs of names for training the
[Babel-SAPBERT](https://github.com/RENCI-NER/sapbert) model. `src/exporters/sapbert.py` writes one
file per synonym file, each row being two names of one synonym record:

```text
biolink:Gene||NCBIGene:10554||AGPAT1||1-acylglycerol-3-phosphate o-acyltransferase 1||lysophosphatidic acid acyltransferase, alpha
```

| Column | Example           | Meaning                                                                                  |
|--------|-------------------|------------------------------------------------------------------------------------------|
| 1      | `biolink:Gene`    | The record's first (narrowest) Biolink type, or `biolink:NamedThing` if it has none.     |
| 2      | `NCBIGene:10554`  | The record's `curie`. The Babel-SAPBERT training code uses this as the pair's label.     |
| 3      | `AGPAT1`          | The record's `preferred_name`, in its original case.                                     |
| 4, 5   | two names         | Two different entries of the record's `names`, cleaned as below and lower-cased.         |

The columns are separated by `||`, so every name, the preferred name included, is cleaned so it
cannot be mistaken for the delimiter: a run of two or more `|` is written as one, and whitespace and
`|` are stripped from both ends. A name left empty is dropped.

How the pairs are chosen:

- Names are counted after cleaning and lower-casing, so `Foo` and `foo` are one name.
- A record with two or more distinct names yields pairs of those names, at most 50 per record
  (`MAX_SYNONYM_PAIRS`). A record with more than 50 possible pairs gets a random 50.
- The preferred name is paired with a name only when the record has a single distinct name that
  differs from it. A record with no names, or whose only name is its preferred name, yields nothing.
- The random draw is not seeded, so two exports of one build differ, and each file draws its own
  50 pairs for a record. Subtracting one file's rows from another's therefore leaves some pairs
  that both files could have drawn. To find the pairs only one file can contain, compare the names
  in the synonym files, as
  [`docs/conflation/geneprotein-sapbert-pairs/`](conflation/geneprotein-sapbert-pairs/README.md)
  does.
- Within one file, a pair of names is written once per Biolink type, whichever name comes first.
  Nothing is deduplicated between files.

Which files are written, and how they overlap:

- One file for each synonym file except the individual chemical types, `Publication` and
  `GeneProteinConflated`. `DrugChemicalConflated.txt.gz` stands in for the chemical types.
- Genes and proteins are written unconflated, as `Gene.txt.gz` and `Protein.txt.gz`.
  `config.yaml`'s `sapbert_excluded_synonym_outputs` leaves `GeneProteinConflated` out, because
  nearly every pair it adds contains a UniProtKB entry label
  ([measurements](conflation/geneprotein-sapbert-pairs/README.md)).
- Builds made before that setting, 2026jul22 among them, also have
  `GeneProteinConflated.txt.gz`. It is built from `synonyms/GeneProteinConflated.txt.gz`, which
  holds every gene and protein record: one merged record for each gene with the proteins it
  encodes, and every other record unchanged. So it repeats the unconflated records of the other
  two: train on `Gene` and `Protein`, or on `GeneProteinConflated`, never on all three. A merged
  record is written with the gene's CURIE, preferred name and `biolink:Gene`, and its 50 pairs are
  drawn from the gene's and the proteins' names together.

## DuckDB and Parquet exports

The `babel_outputs/duckdb/` directory contains the same information as the JSONL files above,
reformatted for analytical queries. The intended use case is index-wide queries that would be
impractical against the raw JSONL — for example, finding synonyms shared across multiple cliques,
computing synonym-length distributions, or checking prefix coverage across semantic types. There
are no fixed downstream consumers yet; the schema is evolving.

The export is produced by `src/snakefiles/duckdb.snakefile` via
`src/exporters/duckdb_exporters.py`. Each semantic type gets a subdirectory under
`babel_outputs/duckdb/parquet/filename={Type}/` containing one or more Parquet files. A
transient DuckDB database (`.duckdb`) is written alongside each set of Parquet files during
export and can be used directly for interactive querying, but the Parquet files are the
durable output.

### Querying a published build without downloading it

A published build's exports are served from `https://stars.renci.org/var/babel/<build>/duckdb/`,
with `latest/` holding the most recent build, and DuckDB's `httpfs` extension reads them in place
with HTTP range requests. It fetches only the columns and row groups a query needs:

```sql
INSTALL httpfs; LOAD httpfs;
SELECT filename, subj, obj
FROM 'https://stars.renci.org/var/babel/latest/duckdb/Concord.parquet'
WHERE obj LIKE 'UniProtKB:%|%';
-- A per-compendium DuckDB can be attached read-only, too:
ATTACH 'https://stars.renci.org/var/babel/latest/duckdb/duckdbs/filename=Protein/compendium.duckdb'
  AS p (READ_ONLY);
```

The newest public build, 2025dec11, has no `Concord.parquet` or `Identifier.parquet`, so the first
query needs a later one ([#1609](https://github.com/NCATSTranslator/Babel/issues/1609)).

HTTP has no directory globbing, so list the files you want before passing them to
`read_parquet([...])`: fetch the directory index with `curl`, and skip the conflation directories
(`DrugChemical`, `GeneProtein`), which have no `Edge.parquet`. The index lists each partition
percent-encoded, as `filename%3DCell/`: write `filename=Cell/` in the URLs you pass. With the
encoded form, `hive_partitioning = true` sets `filename` to the whole URL, without an error.
`crawl_directory_listing()` in `src/utils/directory_listing.py` lists a build's files, and
`babel-duckdb-checks` ([`tools/DuckDBChecks.md`](tools/DuckDBChecks.md)) does both steps for the
build's checks. Timings on 2026jul22: a filtered scan
of `Concord.parquet` or `Identifier.parquet` takes 10–30 seconds. A scan of every compendium's
`Edge.parquet` takes about 4 minutes (a lookup of one CURIE is much faster in a later build: see
"Looking up CURIEs quickly" below), as does a join against the attached 20 GB Protein
`compendium.duckdb`. This is how the [#1109](https://github.com/NCATSTranslator/Babel/issues/1109)
malformed-CURIE survey was measured.

### Looking up CURIEs quickly

`Edge.parquet` and `Node.parquet` are sorted by `curie`, and `Clique.parquet` by `clique_leader`, so
DuckDB can skip every row group whose range of CURIEs can't hold the one you ask for. Builds up to
2026jul22 are not sorted, and a lookup in one reads most of the file.

**Query them with DuckDB 2.0 or later if you can.** Any way of asking for a few CURIEs is then fast,
`curie IN (...)` included, and that holds for files an older DuckDB wrote.

**Before DuckDB 2.0, look up each CURIE with its own `=`**, and join the lookups with `UNION ALL`:

```sql
SELECT clique_leader, curie, biolink_type FROM 'Edge.parquet' WHERE curie = 'PUBCHEM.COMPOUND:5957'
UNION ALL
SELECT clique_leader, curie, biolink_type FROM 'Edge.parquet' WHERE curie = 'PUBCHEM.COMPOUND:2244';
```

In those versions `curie IN (...)`, `curie = ... OR curie = ...` and a join against a list of CURIEs
give the same answer, but use only the first 8 characters to skip row groups. That is enough for
`CHEBI:28939`, but not to tell one `PUBCHEM.COMPOUND:`, `INCHIKEY:`, `UniProtKB:` or `NCBIGene:`
CURIE from another, so DuckDB reads much more of that prefix than it needs. For two
`PUBCHEM.COMPOUND:` CURIEs in SmallMolecule's `Edge.parquet`, `IN` reads 1 GB in 22,000 reads with
DuckDB 1.5.6, and 4 MB in 4 reads with 2.0.1.
[`parquet-sort-order/`](parquet-sort-order/README.md) has the measurements.

Listing a clique's identifiers means looking up its leader in `Edge.parquet`'s `clique_leader`
column. That column isn't sorted, so the query reads much of the file (1.6 GB for a SmallMolecule
clique). For more than a few, download the file first.

Sorting loses the order of the compendium file. The `Edge` table in each `compendium.duckdb` keeps
it: there, `ORDER BY rowid` lists a clique's identifiers in the order of the compendium file, most
preferred first.

### Compendium tables (`filename={Type}/Node.parquet`, `Clique.parquet`, `Edge.parquet`)

These three tables are derived from the compendia JSONL for each semantic type.

`Node.parquet` — one row per identifier across all cliques, sorted by `curie`:

| Column       | Type            | Meaning                                          |
|--------------|-----------------|--------------------------------------------------|
| curie        | STRING          | The identifier CURIE, e.g. `NCBIGene:2538`       |
| curie_prefix | STRING          | The prefix portion of the CURIE, e.g. `NCBIGene` |
| label        | STRING          | The label for this identifier, if any            |
| label_lc     | STRING          | Lower-cased label (for case-insensitive search)  |
| description  | STRING[]        | Description text(s) for this identifier          |
| taxa         | STRING[]        | Taxa CURIEs associated with this identifier      |

`Clique.parquet` — one row per clique, sorted by `clique_leader`:

| Column                  | Type     | Meaning                                                 |
|-------------------------|----------|---------------------------------------------------------|
| clique_leader           | STRING   | CURIE of the preferred identifier for the clique        |
| preferred_name          | STRING   | Preferred display name for the clique                   |
| clique_identifier_count | INT      | Number of identifiers in the clique                     |
| biolink_type            | STRING   | Biolink type, e.g. `biolink:Gene`                       |
| information_content     | FLOAT    | Information content value (0–100)                       |
| taxa                    | STRING[] | The clique's taxa: the union of its identifiers' `taxa` |

We get information content values as the [`normalizedInformationContent` from Ubergraph].

`Edge.parquet` — one row per (clique, identifier) pair, sorted by `curie`; the primary way to look
up which clique contains a given CURIE:

| Column               | Type   | Meaning                                                                    |
|----------------------|--------|----------------------------------------------------------------------------|
| clique_leader        | STRING | CURIE of the clique's preferred identifier                                 |
| curie                | STRING | An identifier that belongs to this clique                                  |
| conflation           | STRING | Conflation type if applicable, otherwise `'None'`                          |
| clique_leader_prefix | STRING | Prefix of the clique leader CURIE                                          |
| curie_prefix         | STRING | Prefix of the member CURIE                                                 |
| biolink_type         | STRING | Biolink type of the owning clique (denormalized to avoid Edge→Clique join) |

### Synonym table (`filename={Type}/Synonyms.parquet`)

Derived from the synonym JSONL files. One row per (clique, synonym) pair — i.e., the `names`
array from the synonym file is unnested so each individual synonym gets its own row. This makes
synonym-frequency queries straightforward at the cost of a large row count for types with many
synonyms per concept (notably `Protein` and `GeneProteinConflated`, which have hundreds of
UniProt synonyms per entry).

| Column           | Type   | Meaning                                            |
|------------------|--------|----------------------------------------------------|
| clique_leader    | STRING | CURIE of the clique's preferred identifier         |
| preferred_name   | STRING | Preferred display name for the clique              |
| preferred_name_lc| STRING | Lower-cased preferred name                         |
| biolink_type     | STRING | Biolink type, e.g. `biolink:Gene`                  |
| label            | STRING | One synonym from the `names` list                  |
| label_lc         | STRING | Lower-cased synonym                                |

Synonym tables are exported for every synonym file NameRes loads, which for chemicals is
`DrugChemicalConflated`, so a glob over `**/Synonyms.parquet` counts each synonym once. The
pre-conflation chemical files (`config.yaml: chemical_outputs`) are exported only for the
shared-synonym audit below, as temporary files under `duckdb/audit_parquet/` that are deleted once
the audit has read them.

### Conflation table (`filename={ConflationName}/Conflation.parquet`)

Derived from the conflation JSONL files (`GeneProtein.txt`, `DrugChemical.txt`,
`ChemicalParent.txt`). One row per
(conflation group, member CURIE):

| Column             | Type   | Meaning                                              |
|--------------------|--------|------------------------------------------------------|
| conflation_type    | STRING | Conflation name, e.g. `GeneProtein`                  |
| conflation_leader  | STRING | CURIE of the conflation group's lead identifier      |
| curie              | STRING | A member CURIE of the conflation group               |
| curie_prefix       | STRING | Prefix of the member CURIE                           |

### Intermediate tables (`Concord.parquet`, `Identifier.parquet`, `Metadata.parquet`)

Unlike the tables above, these three are not per-semantic-type; they sweep the whole
`babel_outputs/intermediate/` tree into three flat Parquet files written directly under
`babel_outputs/duckdb/` (not under `parquet/filename={Type}/`). They are produced by
`export_intermediates_to_parquet()` (rule `export_intermediate_files_to_duckdb`) and make the raw
build inputs — the cross-reference concords and per-source identifier lists — queryable without
downloading the many original TSV files. The `filename` column on every row is the absolute path of
the source file, so you can tell which semantic type and which source a row came from.

`Concord.parquet` — one row per cross-reference edge, from every non-empty concord file (including
the extension-less DrugChemical conflation concords at
`intermediate/drugchemical/concords/{RXNORM,UMLS,PUBCHEM_RXNORM}`). A concord line with too few or
too many columns fails the export rather than being skipped; builds up to and including 2026jul22
skipped such lines, so their `Concord.parquet` may be missing rows that were in the files.

The export's check is looser than the build's concord parser (`parse_concord_line()` in
`src/model/intermediates.py`), so `Concord.parquet` can hold rows the build would reject. DuckDB's
`read_csv` accepts a line ending in a tab, loading its first three columns, and it doesn't reject an
empty column or one with whitespace around it. Every concord a compendium reads has already passed
the parser, but not every file the export loads is one a compendium reads. To check a build's
concords against the parser itself, run [`babel-check-concords`](tools/CheckConcords.md).

Its columns:

| Column   | Type   | Meaning                                                          |
|----------|--------|------------------------------------------------------------------|
| filename | STRING | Absolute path of the concord file this edge came from            |
| subj     | STRING | Subject CURIE of the cross-reference, e.g. `RXCUI:203437`        |
| pred     | STRING | Relation/predicate, e.g. `eq` or `linked`                        |
| obj      | STRING | Object CURIE of the cross-reference, e.g. `PUBCHEM.COMPOUND:146037278` |

Finding every raw concord edge that touches a CURIE — the first question a conflation-regression
triage asks (see Babel [#754](https://github.com/NCATSTranslator/Babel/issues/754)) — is a
one-liner:

```sql
SELECT * FROM read_parquet('babel_outputs/duckdb/Concord.parquet')
WHERE subj = 'CHEBI:3395' OR obj = 'CHEBI:3395';
```

If the edge you expected is absent, the link was never generated upstream (a compendium-build /
RxCUI-typing problem); if it is present but the CURIEs still aren't conflated, the pair was dropped
by a conflation filter — look up the reason in the paired per-run exclusion report
`babel_outputs/reports/drugchemical/excluded_pairs.tsv.gz` (its `reason` column names the filter).
The DrugChemical concords link RxCUIs, so search both for the conflation's RxCUIs too, not only a
CHEBI or PubChem CURIE;
[`docs/conflation/drugchemical-exclusions/`](conflation/drugchemical-exclusions/) says how.

`Identifier.parquet` — one row per identifier extracted into an `ids/` file:

| Column       | Type   | Meaning                                                            |
|--------------|--------|--------------------------------------------------------------------|
| filename     | STRING | Absolute path of the ids file this CURIE came from                 |
| curie        | STRING | The identifier CURIE                                               |
| biolink_type | STRING | The Biolink type from the ids file's second column, or NULL if the file has only a CURIE column |

#### Querying a published build in place

DuckDB's `httpfs` extension reads Parquet over HTTPS with range requests, so a lookup by CURIE in a
build served over HTTPS needs no download at all — useful on a machine with no local build, and the
way to answer "which ids file claimed this CURIE, and which concord edges touch it" for a build
whose `intermediate/` tree was not published. A public release's exports are under
`https://stars.renci.org/var/babel/<build>/duckdb/` ([Downloads](Downloads.md)). A Translator-only
release, such as 2026jul22, isn't published there: ask the maintainer for a copy, which the same
queries read by its path. Against exports the size of 2026jul22's a lookup of a few thousand CURIEs
takes about 6 s in `Identifier.parquet` (2.3 GB) and about 100 s in `Concord.parquet` (4.6 GB); the
big per-type `Edge.parquet` files (3–5 GB) answer clique membership the same way.

```sql
INSTALL httpfs; LOAD httpfs;
SELECT filename, curie, biolink_type
FROM read_parquet('https://stars.renci.org/var/babel/<build>/duckdb/Identifier.parquet')
WHERE curie IN ('UMLS:C0000578', 'MESH:D006916');
```

`src/reports/duplicate_curie_routes.py` is a worked example: it joins a build's duplicate-CURIE
reports to these two files to say how each duplicated identifier reached each compendium
([`docs/sources/UMLS/ProteinChemicalDuplicates.md`](sources/UMLS/ProteinChemicalDuplicates.md)).

`Metadata.parquet` — one row per metadata YAML _inside a `concords/` or `ids/` directory_
(`metadata-<subject>.yaml` sidecars describing a sibling file, and bare `metadata.yaml` files
describing their directory). Metadata YAMLs elsewhere in the intermediate tree — e.g.
`intermediate/chemicals/partials/metadata-untyped_compendium.yaml` — are not exported, since this
table exists to describe the concord and identifier files above:

| Column            | Type   | Meaning                                                              |
|-------------------|--------|----------------------------------------------------------------------|
| filename          | STRING | Absolute path of the metadata YAML file                              |
| subject_filename  | STRING | The file the metadata describes (the `<subject>` of a sidecar, or the metadata file's own name for a bare `metadata.yaml`) |
| subject_file_path | STRING | Absolute path of the described file (or its directory, for a bare `metadata.yaml`) |
| metadata_json     | STRING | The metadata YAML contents                                          |

Labels are intentionally not exported here: `ids/` files carry only `CURIE\tbiolink:Type`, and the
label for any identifier that landed in a clique is already available in `Node.parquet` (join
`Identifier.curie` to `Node.curie`).

## DuckDB checks (`reports/duckdb/checks/`)

One `<check>.tsv` per check in `src/reports/duckdb_checks/` (the query's full result, tab-separated
with a header), and a `summary.json` holding each check's `description`, `issue`, `expect`,
`row_count`, `passed` and the first 20 rows as `sample`. A check that misses its `expect` fails the
build through `rule assert_duckdb_checks_pass`. [`DuckDBChecks.md`](DuckDBChecks.md) explains how to
write one.

## Shared-synonym audit (`reports/duckdb/shared_synonyms/`)

A name lookup returns every clique that carries the string it matches, so a synonym attached to the
wrong clique becomes wrong edges for whoever resolves it
([#638](https://github.com/NCATSTranslator/Babel/issues/638)). `rule check_for_shared_synonyms`
reports every string carried by more than one clique within an audit group. The groups are set in
`config.yaml: shared_synonym_audit_groups`: `disease` (Disease + PhenotypicFeature), `chemical`
(the pre-conflation chemical files) and `drugchemicalconflated`. It only reports; nothing fails the
build.

A clique's strings are its `names` plus its preferred name, compared lowercased. A clique is
identified by its leader _and_ its file, so a leader duplicated across two files of a group counts
as two cliques. Each shared string falls in one of three categories, by how many of its cliques use
it as their preferred name:

- `preferred_by_one`: the string most likely belongs to the clique it names. Its rows with
  `is_preferred_name = false` are the likeliest wrong synonyms.
- `preferred_by_none`: a synonym-only collision, with nothing in the data saying which clique (if
  any) it belongs to.
- `preferred_by_several`: identically labelled cliques
  ([#338](https://github.com/NCATSTranslator/Babel/issues/338)).

`{group}.tsv.gz` has one row per (shared string, clique) and is **unsorted**, because sorting a
chemical group's rows is too expensive. Every row carries its string's counts, so group or sort it
with DuckDB:

| Column            | Meaning                                                              |
|-------------------|----------------------------------------------------------------------|
| synonym           | The shared string, lowercased                                        |
| category          | `preferred_by_one`, `preferred_by_none` or `preferred_by_several`    |
| clique_count      | How many cliques in the group carry the string                       |
| preferred_count   | How many of them use it as their preferred name                      |
| clique_leader     | One of those cliques                                                 |
| is_preferred_name | Whether the string is this clique's preferred name                   |
| preferred_name    | This clique's preferred name                                         |
| biolink_type      | This clique's Biolink type                                           |
| filename          | The synonym file this clique came from                               |

`{group}.json` summarizes the group:

- `by_category`: shared strings, (string, clique) pairs, and pairs where the string is not the
  clique's preferred name, per category.
- `by_biolink_types`: shared strings per category, keyed by the set of Biolink types that share
  them. A key is that set's types sorted and joined with `||` (e.g.
  `biolink:Disease||biolink:PhenotypicFeature`), with `(no biolink_type)` standing in for a clique
  that has no type. Within a category the counts add up to `by_category`'s `synonyms`.
- `largest`: the 50 most widely shared strings per category, with ties at the cut-off broken by the
  string, each with up to 10 of its cliques (`clique_leader`, `filename`, `is_preferred_name`,
  `preferred_name`, `biolink_type`), preferred-name cliques first.

[`normalizedInformationContent` from Ubergraph]: https://github.com/INCATools/ubergraph/#graph-organization
