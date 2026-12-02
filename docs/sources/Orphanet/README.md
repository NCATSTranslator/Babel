# Orphanet

Orphanet is a rare-disease nomenclature. Babel ingests its terms as `biolink:Disease` identifiers
(`src/datahandlers/orphanet.py`, rules `get_orphanet_labels_and_synonyms` and
`disease_orphanet_ids`), and MONDO, HP and DOID cross-reference it, which is how its identifiers
join disease cliques.

## CURIE form: `ORDO:Orphanet_<n>`

Babel writes an Orphanet term the way the Biolink Model does:
[`ORDO:Orphanet_558`](http://www.orpha.net/ORDO/Orphanet_558) "Marfan syndrome". Biolink Model
v4.4.5 changed this from `orphanet:558` ([biolink/biolink-model#1809][bl1809]): the prefix became
`ORDO`, expanding to `http://www.orpha.net/ORDO/`, so the IRI's `Orphanet_` moved into the local
id. Babel followed when `config.yaml: biolink_version` moved to 4.4.6, because `write_compendium()`
drops a prefix Biolink does not register for the clique's class, and 4.4.6 registers `ORDO`, not
`orphanet`, for `biolink:Disease`
([#1185](https://github.com/NCATSTranslator/Babel/issues/1185)).

[bl1809]: https://github.com/biolink/biolink-model/pull/1809

Every source spells Orphanet differently, so every Orphanet CURIE passes through
`orphanet.normalize_orphanet_curie()`:

| Source | Spelling | How it reaches `ORDO:Orphanet_558` |
|---|---|---|
| Orphanet ingest | the bare code, `558` | built with `normalize_orphanet_curie()` |
| MONDO, HP (UberGraph) | `Orphanet:558` | `disease_xref_prefixes` `ORPHANET: ORDO` |
| DOID | `ORDO:558` | `disease_xref_prefixes` `ORDO: ORDO` |
| UMLS (`SAB=ORPHANET`) | `CODE` `558` | not concorded; `model/concords.py` labels the audit |

The `config.yaml` entries name `ORDO`, and `diseasephenotype.LOCAL_ID_DEPENDENT_RENAMES` swaps that
for `normalize_orphanet_curie()`, because a plain prefix rename would leave `ORDO:558`, which
matches nothing the ingest writes. A new source that cross-references Orphanet needs the same
entry, or its xrefs reach `glom()` as a separate namespace and join nothing.

EFO's and CLO's Orphanet xrefs are dropped (`efo.py`, `clo.py`), in every spelling, through
`orphanet.is_orphanet_curie()`; a check against `prefixes.ORPHANET` alone would stop matching
UberGraph's `Orphanet:558` once the constant became `ORDO`.

## Disorder status: which codes Babel ingests

Every disorder in the nomenclature XML has a `<Totalstatus>`, and `orphanet.py` decides from it,
never from the name, which disorders reach the labels, synonyms and ids files. Babel ingests only
the two `Active` statuses. The 2026 pack holds, with how the 2026jul22 build (which ingested every
status) shipped each:

| `Totalstatus` | Disorders | Name | 2026jul22 singletons | Babel |
|---|---|---|---|---|
| Active | 9,757 | plain | 1,358 | ingested |
| Active: Historical Entity | 344 | plain | 2 | ingested |
| Inactive: Obsolete | 1,058 | starts `OBSOLETE:` | 1,005 | left out |
| Inactive: Deprecated | 337 | plain; each "Moved to" another code | 322 | left out |
| Inactive: Non rare disease in Europe | 149 | starts `NON RARE IN EUROPE:` | 145 | left out |

Regenerate the table's counts with the command below; the script's docstring says where each input
comes from.

```bash
uv run python docs/sources/Orphanet/scripts/count_statuses.py \
    babel_downloads/ORDO/Orphanet_Nomenclature_Pack_EN.zip \
    --compendium-duckdb <build>/duckdb/duckdbs/filename=Disease/compendium.duckdb \
    --compendium-duckdb <build>/duckdb/duckdbs/filename=PhenotypicFeature/compendium.duckdb
```

- **The three `Inactive` statuses are left out** (`RETIRED_STATUSES`), because ingested, most of
  their codes became singleton cliques that should not exist. Obsolete codes were named "OBSOLETE:
  …" ([#1039](https://github.com/NCATSTranslator/Babel/issues/1039)). Each deprecated code was a
  second clique beside the code it moved to:
  [`ORDO:Orphanet_166068`](http://www.orpha.net/ORDO/Orphanet_166068) "Pontocerebellar hypoplasia
  type 5" moved to [`ORDO:Orphanet_166063`](http://www.orpha.net/ORDO/Orphanet_166063)
  "Pontocerebellar hypoplasia type 4". Non-rare codes are real diseases outside Orphanet's scope,
  such as [`ORDO:Orphanet_206`](http://www.orpha.net/ORDO/Orphanet_206) "NON RARE IN EUROPE: Crohn
  disease"; MONDO does not cross-reference them, so each duplicated MONDO's clique for the same
  disease.
- **A cross-reference can still bring a retired code in.** `ids/ORDO` is a copy of the labels file,
  so a code left out of the labels is left out of the ids too, but a MONDO, HP or DOID
  cross-reference still puts it in that clique, unlabelled (about 65 codes in 2026jul22). Keeping
  retired codes as secondary identifiers of their replacements is
  [#913](https://github.com/NCATSTranslator/Babel/issues/913).
- **A new status stops the build**: `pull_orphanet_labels_and_synonyms()` raises on one missing
  from `KNOWN_STATUSES`, so someone decides whether it is retired.
- **Filter on the status, not the name.** A name containing "obsolete" can be a real one: NCIT's
  "Germ Cell Tumor by Obsolete Classification", or Orphanet's own "Non rare thrombophilia".

## What changes for users

Every Orphanet identifier Babel ships changes from `orphanet:<n>` to `ORDO:Orphanet_<n>`. Babel does
not also ship the old form, so whether NodeNorm still resolves `orphanet:<n>`, which Translator
clients send today, is decided downstream
([#1185](https://github.com/NCATSTranslator/Babel/issues/1185)).

## Download directory: `ORDO/`

The Orphanet download, labels and synonyms live in `babel_downloads/ORDO/`, and its ids file is
`intermediate/disease/ids/ORDO`. `NodeFactory` reads a CURIE's labels from
`<download_directory>/<prefix>/labels` using the prefix exactly as written, so the directory must be
spelled as the prefix. Under the name `Orphanet/` it held the labels for the prefix `orphanet`: a
macOS build, whose filesystem ignores case, found them, while the cluster's Linux builds shipped
every Orphanet identifier unlabelled (2026jul22's `orphanet:558` has no label in NodeNorm).
`test_labels_directories_are_spelled_as_prefixes` in `tests/test_snakefile_util.py` holds every
pipeline's labels directories to this.

A local checkout's old `babel_downloads/Orphanet/` is no longer read; the disease build downloads
the Orphanet pack again into `ORDO/`, or you can move the zip there first.
