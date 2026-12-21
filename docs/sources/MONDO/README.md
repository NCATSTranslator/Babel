# MONDO — the Mondo Disease Ontology as a disease source

MONDO is the backbone of Babel's `disease` pipeline: it supplies identifiers, labels and synonyms,
it is first in the type-precedence order used by `create_typed_sets`, and it is one of the three
prefixes in `disease_unique_prefixes` (`config.yaml`), so a clique may hold at most one MONDO
identifier.

This page is about the part that is easy to get wrong: **which of MONDO's mappings Babel reads.**

## Babel reads MONDO's exact and close matches, not its `hasDbXref`s

`build_disease_obo_relationships()` in `src/createcompendia/diseasephenotype.py` builds MONDO's
concords from UberGraph with `build_sets(..., set_type="exact")` and `set_type="close"` — that is,
`skos:exactMatch` and `skos:closeMatch` — walking down from
[`MONDO:0000001`](http://purl.obolibrary.org/obo/MONDO_0000001) "disease" and
[`MONDO:0042489`](http://purl.obolibrary.org/obo/MONDO_0042489) "susceptibility to disease":

| concord | predicate | rows | fed to `glom()` as |
| --- | --- | --- | --- |
| `MONDO` | `skos:exactMatch` | 108,230 | equivalence pairs |
| `MONDO_close` | `skos:closeMatch` | 1,478 | `close={MONDO: ...}` |
| `MONDO_GARD` | `oboInOwl:hasDbXref`, GARD only | 16,212 | equivalence pairs |

MONDO also carries **145,433 `hasDbXref` rows across 39 namespaces** on its non-deprecated terms,
and with one exception Babel reads none of them. That is deliberate: an OBO `hasDbXref` often means
"this term is *about* that thing" rather than "this term *is* that thing" (see
[`docs/sources/AGENTS.md`](../AGENTS.md), "An OBO `hasDbXref` is not an equivalence"). Ingesting
them wholesale would merge on ICD family codes exactly the way DOID's did before
[#1031](https://github.com/NCATSTranslator/Babel/issues/1031).

## The exception: `MONDO_GARD`

GARD is the one namespace that is mapped at scale, has a Babel prefix, is perfectly 1:1, and has
**no exactMatch route at all** (MedDRA nearly qualifies — see below — but is not 1:1).
All 15,930 of MONDO's GARD mappings are `hasDbXref`; not one is a `skos:exactMatch` or `closeMatch`
(confirmed both against UberGraph and against the `mondo.json` release). GARD itself is a registry
and asserts no mappings, and DOID's xrefs reach only 2,195 of its 16,214 terms — so without this
concord 98% of the registry lands in single-identifier cliques duplicating concepts MONDO already
names. See [`docs/AddingNewSources.md`](../../AddingNewSources.md) ("Prefer joining an existing
clique") for why that outcome is worse than either alternative.

Three things scope the exception:

1. **A separate concord file.** `MONDO_GARD` is listed in `config.yaml: disease_concords` alongside
   `MONDO`, so the exception is visible where the pipeline's inputs are declared, and it can be
   filtered, overuse-scoped or dropped without touching MONDO's exact matches. It carries its own
   `metadata-MONDO_GARD.yaml` recording how the rows were selected.
2. **A fail-closed allowlist of exactly one prefix.** `allowed_prefixes={GARD}` means a namespace
   MONDO newly starts emitting is dropped rather than silently trusted.
3. **The 1:1 property, enforced at build time.** The 15,936 pairs are one-to-one in both
   directions today — no GARD id claimed by two MONDO terms, no MONDO term claiming two GARD ids —
   and `tests/pipeline/test_mondo_gard.py` pins that against the real built concord. But MONDO is
   a unique prefix, so a future release mapping one GARD id to two MONDO terms would make `glom()`
   hand it to whichever row sorts first, silently. `OVERUSE_FILTERED_CONCORDS["MONDO_GARD"] =
   [GARD]` turns that into "neither claims it" instead. (Like MONDO's other two concords, the file
   is deduplicated when written: a term under both MONDO roots would otherwise be a doubled row,
   which the row-counting filter would read as a double claim. What that did to the exactMatch
   concord ([#1054](https://github.com/NCATSTranslator/Babel/issues/1054)), and every identifier
   that changed clique when it was fixed, is in [`duplicate-rows/`](duplicate-rows/summary.txt).)
4. **Glommed before DOID.** 148 of DOID's GARD xref rows disagree with MONDO about which MONDO
   clique a GARD id belongs to (`docs/sources/GARD/scripts/count_doid_mondo_gard_disagreements.py`);
   listing `MONDO_GARD` before `DOID` in `disease_concords` is what makes MONDO the authority. A
   unit test pins the order.

MONDO writes GARD in the registry's zero-padded form (`GARD:0022702`); the `GARD: GARD` entry of
`disease_xref_prefixes[MONDO]` in `config.yaml` resolves to `gard.normalize_gard_curie` via
`LOCAL_ID_DEPENDENT_RENAMES` and strips it. Without that these rows would join neither GARD's own
ids file nor DOID's unpadded xrefs. See [`docs/sources/GARD/README.md`](../GARD/README.md).

## The `hasDbXref` namespaces Babel does not read

Recorded here so that "MONDO has more mappings than we use" stays a known fact rather than a
rediscovery, and so that a future decision to ingest one of them starts from evidence. Regenerate
with:

```bash
curl -sL -o data/mondo.json http://purl.obolibrary.org/obo/mondo.json
uv run python docs/sources/MONDO/scripts/analyze_xref_namespaces.py --mondo-json data/mondo.json
```

which writes the full 39-namespace table to [`xref-namespaces.csv`](xref-namespaces.csv). The
`exactMatch` column counts rows in the built `MONDO` concord; where MONDO spells a vocabulary
differently in its xrefs than in its exact matches, the concord's spelling is in brackets.
**Worst fan-out** is the largest number of MONDO terms claiming one target — the number that decides
whether a namespace could be glommed unfiltered. Counts are from the MONDO release of 2026-08-19.

| namespace | `hasDbXref` | distinct targets | targets claimed 2+ | worst fan-out | `exactMatch` | status |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| MEDGEN | 21,658 | 21,658 | 0 | 1 | 21,738 | covered by exactMatch |
| UMLS | 21,658 | 21,658 | 0 | 1 | 21,738 | covered by exactMatch |
| GARD | 15,930 | 15,930 | 0 | 1 | 0 | **ingested as `MONDO_GARD`** |
| DOID | 11,944 | 11,944 | 0 | 1 | 11,921 | covered by exactMatch |
| OMIM | 9,904 | 9,904 | 0 | 1 | 9,960 | covered by exactMatch |
| Orphanet | 9,163 | 9,163 | 0 | 1 | 8,551 | covered by exactMatch |
| SCTID (`SNOMEDCT`) | 9,013 | 9,011 | 2 | 2 | 9,025 | covered by exactMatch |
| MESH | 8,091 | 8,088 | 3 | 2 | 8,121 | covered by exactMatch |
| NCIT | 7,378 | 7,378 | 0 | 1 | 7,329 | covered by exactMatch |
| ICD9 | 5,554 | 3,908 | 419 | 167 | 0 | not read |
| VeNom | 5,193 | 5,193 | 0 | 1 | 0 | not read |
| icd11.foundation | 4,569 | 4,568 | 1 | 2 | 0 | not read |
| OMIA | 3,196 | 3,183 | 6 | 4 | 0 | not read |
| EFO | 2,387 | 2,387 | 0 | 1 | 2,379 | covered by exactMatch |
| NANDO | 2,244 | 2,087 | 143 | 3 | 0 | not read |
| ICD10CM | 2,114 | 2,086 | 20 | 5 | 2,030 | covered by exactMatch |
| MedDRA (`MEDDRA`) | 1,471 | 1,443 | 26 | 3 | 3 | not read |
| NORD | 908 | 907 | 1 | 2 | 0 | not read |
| ICDO (`ICD0`) | 768 | 731 | 28 | 6 | 0 | not read |
| OMIMPS (`OMIM.PS`) | 614 | 614 | 0 | 1 | 624 | covered by exactMatch |
| HP | 557 | 555 | 2 | 2 | 0 | not read |
| ONCOTREE | 555 | 555 | 0 | 1 | 0 | not read |
| 17 more, ≤206 rows each | 564 | | | | 0 | not read |

Reading that table: **every namespace MONDO maps at scale is already covered by an exactMatch,
except GARD.** What is left unread is either not a Babel prefix, or is a namespace we would decline
on purpose — but two of them are worth revisiting rather than assuming:

- **The ICD family** (ICD9, ICDO, ICD10WHO, icd11.foundation) — the table shows exactly why an ICD
  code is not an equivalence: `ICD9:759.89` is claimed by **167** different MONDO terms, and 419 of
  ICD9's 3,908 targets are claimed more than once. This is the failure
  [`docs/sources/DOID/mappings.md`](../DOID/mappings.md) documents at length. If these are ever
  ingested they need `remove_overused_xrefs` scoping from the start, not an allowlist entry.
  `icd11.foundation` is the interesting outlier — 4,568 targets with a single 2-way collision — so
  its poor reputation may be inherited from its siblings rather than earned.
- **MedDRA** (1,471 rows) — nearly the GARD case, and currently invisible: MONDO's exact matches
  reach only 3 MEDDRA rows, so these mappings are effectively absent from Babel. 26 of 1,443 targets
  are claimed twice or three times, so it is not the clean 1:1 that made GARD safe to take
  unfiltered — but a scoped overuse filter would likely make it usable, and MEDDRA is already a
  registered `biolink:Disease` prefix.
- **HP** (557 rows) — crosses the disease/phenotype boundary the pipeline deliberately keeps
  disjoint (`MUTUALLY_EXCLUSIVE_PREFIX_GROUPS`, `docs/sources/MP/disjointness.md`). Not a candidate.
- **Registries with no Babel prefix** (VeNom, OMIA, NANDO, NORD, ONCOTREE, GTR, DECIPHER) — these
  need a prefix in `src/prefixes.py` and Biolink registration before they could be emitted at all.
  NANDO (Japanese) and NORD are rare-disease registries in the same family as GARD; NANDO's 143
  multiply-claimed targets suggest it is less cleanly curated than GARD.
- **Non-vocabularies** (Wikipedia, PMID) — citations, not equivalences.

What to check on each MONDO release: whether any "not read" namespace has gained a Babel prefix,
and whether GARD has gained exactMatch mappings — in which case `MONDO_GARD` becomes redundant and
should be removed rather than left to duplicate them.

## Taxa

MONDO's identifiers carry taxa (the compendium's per-identifier `t` field) read from MONDO's own
[`RO:0002162`](http://purl.obolibrary.org/obo/RO_0002162) "in taxon" assertions.
`diseasephenotype.write_mondo_taxa()` (rule `disease_mondo_taxa`, listed in
`config.yaml: disease_asserted_taxa`) writes them to `babel_downloads/MONDO/taxa`. Unlike HP and MP,
which get one fixed taxon each (`disease_phenotype_taxa`), MONDO's taxa vary by term:

- everything under [`MONDO:0700096`](http://purl.obolibrary.org/obo/MONDO_0700096) "human disease"
  is [`NCBITaxon:9606`](http://purl.obolibrary.org/obo/NCBITaxon_9606) "Homo sapiens";
- the species-specific terms under
  [`MONDO:0005583`](http://purl.obolibrary.org/obo/MONDO_0005583) "non-human animal disease" get
  their species ([`MONDO:1011000`](http://purl.obolibrary.org/obo/MONDO_1011000) "syringomyelia,
  horse" is [`NCBITaxon:9796`](http://purl.obolibrary.org/obo/NCBITaxon_9796) "Equus caballus");
- terms MONDO assigns no taxon get no row. These are the roots and cross-species grouping classes;
  most species' own grouping classes, such as
  [`MONDO:0024919`](http://purl.obolibrary.org/obo/MONDO_0024919) "dog disease" and
  [`MONDO:0024950`](http://purl.obolibrary.org/obo/MONDO_0024950) "horse disease";
  the generic "<disorder>, non-human animal" terms, which name no species; and the
  [`MONDO:0042489`](http://purl.obolibrary.org/obo/MONDO_0042489) "disease susceptibility" branch,
  which MONDO does not place under "human disease". Babel adds no taxon that MONDO doesn't state.

Each term inherits the taxa of its superclasses: UberGraph's redundant graph gives a term every
`in_taxon` of every superclass. It also closes the taxon side, so a horse disease comes back
`in_taxon` every ancestor of horse up to [`NCBITaxon:1`](http://purl.obolibrary.org/obo/NCBITaxon_1)
"root", plus BFO/CARO classes and `NCBITaxon_Union_*` groupings that are reasoner by-products, not
taxa. `UberGraph.get_subclasses_and_taxa()` keeps numeric NCBITaxon objects only (about 820,000
rows, fetched in pages), and `most_specific_taxa()` drops every taxon that is an ancestor of another
taxon of the same term.

A term that states a taxon itself gets that taxon and nothing it inherits (`pick_mondo_taxa()`).
This corrects a MONDO curation error:
[`MONDO:7770508`](http://purl.obolibrary.org/obo/MONDO_7770508) "Arnold-Chiari malformation, zebu
cattle" and [`MONDO:7770519`](http://purl.obolibrary.org/obo/MONDO_7770519) "Arnold-Chiari
malformation, domestic cat" are both `is_a`
[`MONDO:1012741`](http://purl.obolibrary.org/obo/MONDO_1012741) "Chiari-like malformation, dog", so
each would otherwise be tagged [`NCBITaxon:9615`](http://purl.obolibrary.org/obo/NCBITaxon_9615)
"Canis lupus familiaris" as well as its own species
([`NCBITaxon:9915`](http://purl.obolibrary.org/obo/NCBITaxon_9915) "Bos indicus" and
[`NCBITaxon:9685`](http://purl.obolibrary.org/obo/NCBITaxon_9685) "Felis catus").
Reported upstream as
[monarch-initiative/mondo#10939](https://github.com/monarch-initiative/mondo/issues/10939);
the override stays useful once that is fixed, since it catches the next error of the same kind.

`write_mondo_taxa()` fails the rule, rather than writing a wrong or short file, if UberGraph's
answer looks incomplete: fewer rows than its own count, no asserted taxa, no inherited ones, missing
taxon ancestry, or "human disease" not coming out as 9606. Its docstring says how each is
recognized.

`docs/sources/MONDO/scripts/analyze_taxa.py` regenerates the counts below into
[`taxa-counts.json`](taxa-counts.json) by running the same functions. Against UberGraph on
2026-11-30, 26,007 of 32,050 MONDO ids got a taxon: 23,238 `NCBITaxon:9606` and 2,769 non-human
(dog 782, cattle 329, cat 298, horse 194, pig 189, sheep 144, ...). No term under "non-human animal
disease" gets 9606, no term is left with two taxa, and the override changes only the two Chiari
terms. On each MONDO release, rerun it and read `own_taxon_overrides` and `ids_with_several_taxa`:
a new cross-species `is_a` shows up in one of them.

A clique's `taxa` are the union of its members' `t`, so a MONDO human disease glommed with an MP
term carries both `NCBITaxon:9606` and
[`NCBITaxon:40674`](http://purl.obolibrary.org/obo/NCBITaxon_40674) "Mammalia".

In NameRes, a tagged clique becomes `taxon_specific: true`, which narrows what an `only_taxa` filter
returns. That filter keeps every clique with `taxon_specific: false` as well as those naming a
requested taxon, so an untaxed disease matches whatever taxon is asked for. Tagging MONDO's terms
therefore drops animal diseases from a search limited to `NCBITaxon:9606`, and drops human diseases
from one limited to any other taxon, such as mouse
([`NCBITaxon:10090`](http://purl.obolibrary.org/obo/NCBITaxon_10090) "Mus musculus"). NameRes
compares taxon CURIEs literally, so a clique tagged human and Mammalia doesn't match a mouse filter
either. HP's and MP's cliques already behave this way; a caller who wants human diseases alongside
mouse results asks for both taxa.

Three DuckDB checks ([`docs/DuckDBChecks.md`](../../DuckDBChecks.md)) watch this in every build.
`mixed_taxa_cliques` counts cliques whose identifiers carry more than one taxon, by compendium
and set of taxa. `disease_cliques_have_one_taxon` fails the build if any `Disease` or
`PhenotypicFeature` clique does, and `mondo_ids_have_taxa` fails it if fewer than 20,000 MONDO
identifiers carry a taxon.

## Non-human animal diseases

`docs/sources/MONDO/scripts/analyze_non_human_diseases.py` regenerates these counts from
`mondo.json` into [`non-human-diseases.json`](non-human-diseases.json); the figures here are from
the 2026-11-03 release.

The 8,318 terms under "non-human animal disease" are ingested like any other MONDO term: the ids
walk from `MONDO:0000001` excludes nothing, and none of them also sits under "human disease". They
are almost all single-identifier cliques. 8,146 have no `skos:exactMatch` at all; the other 172
match MeSH, NCIT, EFO, SNOMED CT, DOID or ICD-11, mostly veterinary headings such as MeSH "Cattle
Diseases", and no other MONDO term claims any of those targets, so they cannot merge a human clique.
Their other mappings are `hasDbXref`s to VeNom (5,193) and OMIA (3,196). Neither namespace is a
Biolink `Disease` prefix, so Babel could not emit them even if it read them (see the table above).
47 of their names (46 terms) match a human MONDO term's label or synonym, case-insensitively, mostly
abbreviations kept as exact synonyms ("ARDS", "CLN8"); NameRes ranked the human term first for the
ones spot-checked.

## Measuring a row of `mondo_badxrefs.txt`

`input_data/mondo_badxrefs.txt` drops individual MONDO exact matches that would merge two
different things. Before adding a row, measure what it does to a finished build's cliques:

```bash
uv run python docs/sources/MONDO/scripts/replay_bad_xref.py <build>/intermediate \
    MONDO MONDO:0003280 SNOMEDCT:61960001 \
    --output docs/sources/MONDO/bad-xref-replays/MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv
```

It replays the production disease clique building with and without the row, and writes every member
of every clique that differs, one per row, with its label from Node Normalization (`--no-labels` to
skip the lookup). Only `intermediate/disease/` (and `intermediate/umls/mesh_ownership.tsv`, if the
build has one) is needed, from `https://stars.renci.org/var/babel/<build>/intermediate/`. Only
public releases are there ([Downloads](../../Downloads.md)), and 2026jul22 is not one of them, so
replay over a public build where you can: anyone can then rerun it. A public build can be too old
to say what the next one will do, though. If another source has since dropped a second bridge
between the same identifiers, the row seems to change nothing there. Then replay over a newer local
build as well and commit that replay, with `-local` after the build's date in its file name, and
say in the row's comment why the public build was not used. The same script works for a row of the
EFO, HP, MP or UMLS bad-xref files, and `--also` replays rows that only work together as one. Its
docstring lists how the replay brings an older build's concords up to what the next build will read.

**Check that the source's current release still has the xref.** A row can also do less in the next
build than in an older one. HP's 2026-09-01 release dropped nearly all its UMLS and SNOMED xrefs
([#1203](https://github.com/NCATSTranslator/Babel/issues/1203)), so over 2026jul22 the rows for
[#1384](https://github.com/NCATSTranslator/Babel/issues/1384) (asthma merged with reactive airway
disease) turn two cliques into three. Over a local 2026-12-02 build, which reads
that release, the three cliques are already apart, and only the MONDO row moves anything: one SNOMED
code out of the asthma clique. Commit both replays, and say in the row's comment which of them the
next build will resemble.

For [`MONDO:0003280`](http://purl.obolibrary.org/obo/MONDO_0003280) "swayback"
([monarch-initiative/mondo#10945](https://github.com/monarch-initiative/mondo/issues/10945)), the
[replay over 2026jul22](https://github.com/NCATSTranslator/Babel/blob/04b91593/docs/sources/MONDO/bad-xref-replays/MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv)
shows the row splitting one 15-member clique into swayback's five identifiers and the ten of
[`HP:0003307`](http://purl.obolibrary.org/obo/HP_0003307) "Hyperlordosis", and changing no other
clique.

Nine rows were added with the fix for
[#1054](https://github.com/NCATSTranslator/Babel/issues/1054), because it gave MONDO terms back
mappings that would have made a bad merge. Their replays, marked `2026dec02`, are over a local
disease build of 2026-12-02, brought up to the code of that fix by
`docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py`. `replay_bad_xref.py` then drops
the rows that build repeated in MONDO's concords, as the fix writes them, so the same two commands
measure these rows again over any disease build made before the fix that has a `MONDO_GARD` concord,
which the assembler copies (2026jul22 has none). Each row, or set of rows, splits one clique or
moves identifiers between two, and changes no other:

- [`MONDO:0008283`](http://purl.obolibrary.org/obo/MONDO_0008283) "Cronkhite-Canada syndrome"
  ([#1467](https://github.com/NCATSTranslator/Babel/issues/1467)): `MESH:D044483` "Intestinal
  Polyposis" goes to [`MONDO:0024292`](http://purl.obolibrary.org/obo/MONDO_0024292)
  "gastrointestinal polyp".
- `UMLS:C1621958` "Glioblastoma Multiforme", in `umls_badxrefs.txt`: it and
  [`HP:0012174`](http://purl.obolibrary.org/obo/HP_0012174) "Glioblastoma multiforme" go from
  [`MONDO:0024498`](http://purl.obolibrary.org/obo/MONDO_0024498) "glioma susceptibility 1" to
  [`MONDO:0018177`](http://purl.obolibrary.org/obo/MONDO_0018177) "glioblastoma".
- [`MONDO:0007681`](http://purl.obolibrary.org/obo/MONDO_0007681) "goiter, multinodular 1, with or
  without Sertoli-Leydig cell tumors" (MNG1), with two rows in `umls_badxrefs.txt` that cut
  `UMLS:C0302859` "Euthyroid Goiter" from `OMIM:138800` and `MESH:C562732`, MNG1's OMIM and MeSH
  records. The CUI, [`HP:0009798`](http://purl.obolibrary.org/obo/HP_0009798) "Euthyroid goiter"
  and two MedDRA codes of that name leave MNG1's clique as a clique of their own. Each of the three
  links joins them on its own, so the replay takes all three out at once.
- MNG1 again, for its mapping to `SNOMEDCT:267369002` "Simple goiter"
  ([#1527](https://github.com/NCATSTranslator/Babel/issues/1527)): the SNOMED CT code stays in
  [`MONDO:0006742`](http://purl.obolibrary.org/obo/MONDO_0006742) "endemic goiter", with
  `UMLS:C0018022` "Endemic goiter", which holds its preferred term.
- Three rows in `umls_badxrefs.txt`
  ([#1507](https://github.com/NCATSTranslator/Babel/issues/1507)), each of which keeps an HP
  phenotype out of a disease's clique. UMLS files the HP code under a CUI that MONDO maps the
  disease to, and nothing else links the two. Each HP term leaves the clique, with any CUI of its
  own:
  - [`HP:0007437`](http://purl.obolibrary.org/obo/HP_0007437) "Multiple cutaneous leiomyomas",
    from [`MONDO:0007888`](http://purl.obolibrary.org/obo/MONDO_0007888) "hereditary
    leiomyomatosis and renal cell cancer";
  - [`HP:0007524`](http://purl.obolibrary.org/obo/HP_0007524) "Atypical neurofibromatosis", from
    [`MONDO:0008081`](http://purl.obolibrary.org/obo/MONDO_0008081) "neurofibromatosis, type IV,
    of Riccardi";
  - [`HP:0032222`](http://purl.obolibrary.org/obo/HP_0032222) "Serrated intestinal polyps", with
    `UMLS:C5139207` "Serrated intestinal polyps", from
    [`MONDO:0015524`](http://purl.obolibrary.org/obo/MONDO_0015524) "hyperplastic polyposis
    syndrome".

### How long a replay stays, and what lasts instead

**A replay is evidence for the pull request that adds the row, and stays only until a build has
the row.** Commit the replays a reviewer needs to judge the row in
[`bad-xref-replays/`](bad-xref-replays/), named `<row>.<build>.tsv`. Measuring the same row over a
newer build replaces its older replay, unless the difference between the two is the argument, as
for [#1384](https://github.com/NCATSTranslator/Babel/issues/1384)'s rows above. The release built
from the first build that has the row deletes its replays: the release-note draft adds every replay
committed at the build's tag to its `git rm` ([releases/README.md](../../../releases/README.md)). By
then the build's own output shows what the row does, and the pull request's diff still has the
replay. So the row's comment names the pull request that replayed it (`Replayed over 2026jul22 in
#1385.`), not this directory, which won't hold the file for long.

**What the row does for good is stated as BabelTests:** `DoesNotResolveWith` for the pair it keeps
apart, and `ResolvesWith` guards, chosen from the replay's `with_row` cliques, that each side stays
whole. They go on the Babel issue about the wrong clique, which the pull request closes, so that
babel-validation runs them against every deployment from then on
([PullRequests.md](../../PullRequests.md)). Report the upstream error in an issue of its own, on the
`Upstream` milestone, with no BabelTests: they pass as soon as Babel's row ships, so they would make
the report look ready to close while upstream still has the error. #1384 and its report,
[#1386](https://github.com/NCATSTranslator/Babel/issues/1386), are split this way. Only when the
upstream report is the row's one issue do the BabelTests go in a `long-term` file in
[`tests/babel_tests/`](../../../tests/babel_tests/), as
[`1427.yaml`](../../../tests/babel_tests/1427.yaml) does, and each release's draft then has that
file checked against the build. When upstream fixes the error and the row comes out, move the
file's BabelTests onto the issue and close it.
