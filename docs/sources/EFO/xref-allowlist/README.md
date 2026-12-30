# EFO's xrefs are kept only to vocabularies of traits

EFO writes three different things as `oboInOwl:hasDbXref`, all in the same shape: a mapping to the
same concept in another vocabulary, the thing a class measures, and where the class came from.
EFO 3.95.0 has, for example:

| EFO class | Xref | What it is |
|---|---|---|
| [`EFO:0600060`](http://www.ebi.ac.uk/efo/EFO_0600060) "blood group A" | [`HP:0032370`](http://purl.obolibrary.org/obo/HP_0032370) "Blood group A" | the same trait |
| [`EFO:0021878`](http://www.ebi.ac.uk/efo/EFO_0021878) "r-spondin-3 measurement" | `uniprot:Q9BXY4` | the protein it measures |
| [`EFO:0010972`](http://www.ebi.ac.uk/efo/EFO_0010972) "blood phosphate measurement" | `ORCID:0000-0001-8222-008X` | a person |

Babel reads a concord row as an equivalence, so only the first kind belongs in `concords/EFO`.

## What Babel does

`efo.make_concords()` keeps a `hasDbXref` only if its target's prefix is in
`diseasephenotype.EFO_ALLOWED_XREF_PREFIXES`: vocabularies of diseases, phenotypes, findings and
measurements, whose terms can be the same thing as an EFO phenotype or measurement class.
`exactMatch` rows are not restricted, since there EFO says that the two are equivalent. The
publications and MP terms in `EFO_EXCLUDED_XREF_PREFIXES` are dropped as well, from both
([`../pmid-xrefs/README.md`](../pmid-xrefs/README.md)).

It is an allowlist, as MP's is ([`../../MP/mappings.md`](../../MP/mappings.md)), because three
quarters of the rows it applies to were in namespaces that are never equivalent, and a list of those
would let the next one through. If EFO starts using another vocabulary, its xrefs are left out until
someone adds the prefix. `xrefs_not_allowed_by_prefix` in the concord's metadata
(`intermediate/disease/concords/metadata-EFO.yaml`) counts what was dropped, so a prefix that isn't
in the table below is a decision to make.

## What it drops

[`replay_xref_allowlist.txt`](replay_xref_allowlist.txt) counts every prefix in EFO 3.95.0. Of 3,664
rows left once publications and MP terms are gone, 2,765 are dropped:

| Prefixes | Rows | What they name |
|---|---|---|
| `uniprot`, `HMDB`, `PubChem`, `CAS`, `T3DB`, `CHEBI`, `PR`, `GO` | 2,706 | the protein, metabolite, chemical or activity measured |
| `https`, `http`, `Wikipedia` | 53 | a web page: UK Biobank fields, ORCID profiles, Wikipedia articles |
| `ORCID` | 5 | the curator |
| `EFO` | 1 | the class itself (`EFO:0005128`) |

Some of the Wikipedia articles are about the EFO class ("carbuncle"), and others are about what it
measures ("calcitriol measurement" → `Wikipedia:Calcitriol`). No class registers the prefix, and no
other disease concord names an article, so nothing is lost by dropping them all.

**No clique changes**, out of 444,790, replaying the production clique building over a disease build
of 2026-12-02 brought up to date with EFO 3.95.0. The dropped targets did reach `glom()`, but each
joined only the EFO class that names it, and `write_compendium()` leaves out prefixes that no
disease, phenotype or finding class registers. They would have done harm the first time two
measurements of one protein, or a measurement and another source's term, named the same target.

## What it can't catch

An xref to the thing measured passes if its prefix is allowed. Each of those needs a row in
`input_data/efo_badxrefs.txt` ([`../README.md`](../README.md#xrefs-to-what-a-class-measures)).

Three rows spell SNOMED CT `SCTID` and one spells MedGen `MEDGEN`. They are kept, but join nothing,
because `config.yaml: disease_xref_prefixes` has no entry for EFO that renames them.

## Re-running

The replay needs a `concords/EFO` that still has every xref, which no build with the allowlist does.
The first command makes one from any finished disease build and the `babel_downloads/` it read:

```bash
uv run python docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py \
  babel_outputs/intermediate babel_downloads data/efo-xref-allowlist/current
uv run python docs/sources/EFO/xref-allowlist/scripts/replay_xref_allowlist.py \
  data/efo-xref-allowlist/current --dropped data/efo-xref-allowlist/dropped_rows.tsv \
  > docs/sources/EFO/xref-allowlist/replay_xref_allowlist.txt
```

`--dropped` writes all the dropped rows, with EFO's labels.
