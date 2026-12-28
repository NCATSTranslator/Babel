# NCBITaxon

NCBI Taxonomy is the backbone of the `OrganismTaxon` compendium (`src/createcompendia/taxon.py`).
Its identifiers come from the `names.dmp` in `taxdump.tar` (`src/datahandlers/ncbitaxon.py`), and
two other sources link to it:

- **MeSH**, through registry numbers of the form `txid<N>` (the `NCBI_MESH` concord).
- **UMLS**, through NCBI atoms in MRCONSO (the `UMLS` concord, which also links UMLS to MeSH).

NCBITaxon, MESH and UMLS are all unique prefixes in `glom()`, so a taxon clique holds at most one of
each. A bad link therefore never grows a large clique. It shows up instead as an identifier that
loses, or swaps, its NCBITaxon partner. That is what the checks in
[`umls-and-obsolete-ids/`](./umls-and-obsolete-ids/) measure.

## UMLS calls NCBI Taxonomy "NCBI"

`umls.build_sets()` matches on the MRCONSO source abbreviation (SAB). For NCBI Taxonomy that is
`NCBI`, and the CODE column is the bare taxon ID. Until this was fixed, the taxon pipeline asked for
`NCBITaxon`, which matched nothing. The UMLS concord held only UMLS → MeSH links, and roughly
745,000 UMLS taxa shipped as single-identifier cliques beside their NCBITaxon twins. For example,
[`NCBITaxon:3704`](http://purl.obolibrary.org/obo/NCBITaxon_3704) "Armoracia rusticana" and
`UMLS:C1110641` "Armoracia rusticana" were separate cliques.

## Merged, deleted and unknown taxon IDs

NCBI regularly merges taxa (often two species names found to be one species) and deletes others,
recording these in `merged.dmp` and `delnodes.dmp`. MeSH and UMLS lag behind and still cite the old
IDs: in a build of main at `6a2286c0`, 1,318 merged and 3 deleted IDs reached the compendium, each
as an unlabeled NCBITaxon identifier.

`get_taxon_umls_relationships` and `get_taxon_relationships` write the concords as their sources
have them, into `taxon/raw_concords/`. Rule `taxon_update_obsolete_ncbitaxon_ids` then runs
`taxon.update_obsolete_ncbitaxon_ids()` over both at once. They have to be finished together,
because a MeSH record can reach a taxon through its UMLS CUI and the other way around.

Several rules below ask whether a record is **named after** a taxon. A record is, if its own label
is the taxon's scientific name or an `equivalent name` (an alternative form of it: "Ebolavirus" for
[`NCBITaxon:3044781`](http://purl.obolibrary.org/obo/NCBITaxon_3044781) "Orthoebolavirus"). Failing
that for every competitor, it is if any of its names is. A record's names are its label and
synonyms together with those of its partner in the other concord. MeSH synonyms are not downloaded,
so a MeSH record's entry terms come from its UMLS CUI.

Among competitors, the best kind of match any of them has decides, and a tie on it isn't broken by a
weaker kind:

- **A scientific name comes before an `equivalent name`.** `UMLS:C5703429` "Gammapolyomavirus avis"
  and `UMLS:C0999839` "Budgerigar fledgling disease polyomavirus" both cite
  [`NCBITaxon:1891747`](http://purl.obolibrary.org/obo/NCBITaxon_1891747) "Gammapolyomavirus avis",
  which lists the other name as an equivalent, so the first keeps it.
- **A label as it stands comes before the same label without its decoration.** UMLS labels some taxa
  with a rank ("Genus Eptesicus"), SNOMED CT's tag ("Molossus rufus (organism)") or the "<...>" NCBI
  adds to tell homonyms apart ("Lotus \<Loteae\>"), and `undecorated_label()` removes all three. It
  keeps "Subgenus" and "\<subgenus\>", since a subgenus can share its genus's name. Two homonyms
  still tie: `UMLS:C0999736` "Ctenophora \<Eumetazoa\>" has atoms for the comb jellies and for a
  genus of diatoms, loses both, and reaches the comb jellies through its MeSH heading. Matching
  NCBI's current unique names instead wouldn't help, as UMLS often keeps an older one.
  [`label-decorations.md`](./umls-and-obsolete-ids/label-decorations.md) counts every decoration in
  the concords' labels.

Rows citing an obsolete or unknown ID get one of these outcomes, checked in this order:

- **Rows with deleted IDs are dropped.** There is no current taxon to point at.
- **Rows with unknown IDs are dropped.** An ID in neither `names.dmp` nor `merged.dmp`, or merged
  into one missing from `names.dmp`, would be an unlabeled identifier. None occur today; a typo in a
  MeSH txid would be one.
- **A merged ID the record already reaches directly is dropped.** It adds nothing. This is common
  for MeSH: 562 MeSH rows cite a merged ID while the record's UMLS CUI cites the current one.
- **A merged ID is dropped if the record already reaches a different taxon directly.** The direct
  link is the better evidence, and keeping both would leave the two taxa to compete for the record.
  Example: UMLS "Williopsis" cites merged `NCBITaxon:604195` → `NCBITaxon:3713381` "Petasospora",
  while its MeSH heading cites [`NCBITaxon:4962`](http://purl.obolibrary.org/obo/NCBITaxon_4962)
  "Williopsis". This also holds when the record's direct links were all dropped as ambiguous (see
  below): a merged ID would otherwise place a record the direct links couldn't, with no name check.
  And it holds when only the record's partner reaches a different taxon, as a MeSH heading shared
  with a second CUI could, though no heading has two CUIs in the 2026-12-19 concords.
- **A merge into a broader taxon is not followed.** NCBI's `names.dmp` gives every name a class, and
  when it merges a taxon into a broader one it usually keeps the old name under the new taxon as
  `includes` (or `in-part`). If any of the record's names has one of those classes under the merge
  target, the row is dropped. Example: UMLS and MeSH "Crustacea" cite `NCBITaxon:6657`, which NCBI
  merged into [`NCBITaxon:197562`](http://purl.obolibrary.org/obo/NCBITaxon_197562) "Pancrustacea".
  That taxon also contains the insects, and it lists "Crustacea" as a name it includes. Most of the
  others are subspecies merged into their species, or sections and subgenera merged into their
  genus. A record is dropped even if another of its names is a synonym of the target. UMLS "Emex" is
  also called "Rumex subgen. Emex", and NCBI lists "Emex" as a synonym of
  [`NCBITaxon:3618`](http://purl.obolibrary.org/obo/NCBITaxon_3618) "Rumex" only because the genus
  was sunk into it. The exception is a record whose own label is the target's scientific or
  equivalent name. MeSH "Ebolavirus" follows its merge into "Orthoebolavirus" although UMLS also
  calls it "Ebola-like viruses", which NCBI files under `includes`.
- **A merged ID loses to a direct link.** When NCBI merges two names, MeSH and UMLS usually keep a
  record for each, so after remapping both records point at the same taxon and only one can join it.
  If another record of the same prefix already reaches that taxon directly, the remapped row is
  dropped. "Reaches" includes going through its partner in the other concord. Example: MeSH registry
  `MESH:C000668355` "Collybia dryophila" → merged `NCBITaxon:71877` →
  [`NCBITaxon:206318`](http://purl.obolibrary.org/obo/NCBITaxon_206318) "Gymnopus dryophilus", which
  `MESH:C000672803` "Gymnopus dryophilus" links to directly. Without this rule the choice fell to
  row order, and a full build in November 2026 lost 1,329 correct direct links. The remapped row is
  also dropped when records of that prefix did link to the taxon directly, but were all dropped as
  ambiguous: a merged ID can't settle what the direct links couldn't.
- **Competing merged IDs are dropped unless one record is named after the taxon.** When several
  records of one prefix still reach a taxon only through merged IDs, the record named after the
  taxon keeps its link. If no single record is, none of them do. NCBI lists them all as synonyms of
  the taxon, but a clique holds only one CUI. Some are species it now treats as one (UMLS "Thomomys
  nigricans" and "Thomomys anitae", both now "Megascapheus nigricans"), others older names for one
  species ("Ernoporus caucasicus" and "Ernoporicus caucasicus", now "Eidophelus caucasicus"). A
  record whose merged IDs lead to two different taxa is linked to neither.
  [#1569](https://github.com/NCATSTranslator/Babel/issues/1569) asks whether to choose one, and
  whether to follow more merges that NCBI files under `includes`.
  [`dropped-merged-links.md`](./umls-and-obsolete-ids/dropped-merged-links.md) counts what each
  choice could restore, and what becomes of every clique an obsolete ID used to lead.
- **Otherwise, the merged ID is replaced** with the ID it was merged into
  (`ncbitaxon.read_obsolete_taxa()`, which fails if NCBI ever stops flattening merge chains).

## Conflicting current taxon IDs

Current IDs compete too, and since UMLS's NCBI atoms were first read, mostly in the UMLS concord.
UMLS gives 186 CUIs atoms for two or more current taxa: a genus and its type species, a species and
a synonym NCBI treats as distinct, or two homonyms. It gives 31 taxa to two or more CUIs. MeSH has 3
taxa cited by two records. Before the rows above are decided:

- **A record linked to several taxa keeps the one it is named after.** UMLS "Tockus erythrorhynchus"
  cites both [`NCBITaxon:81911`](http://purl.obolibrary.org/obo/NCBITaxon_81911) "Tockus
  erythrorhynchus" and `NCBITaxon:458195` "Lophoceros camurus", and keeps the first. If it is named
  after none or several, all its links are dropped. UMLS "Acanthocephala" cites both
  [`NCBITaxon:10232`](http://purl.obolibrary.org/obo/NCBITaxon_10232) (thorny-headed worms) and
  `NCBITaxon:2316800` (a genus of true bugs), both called "Acanthocephala". It still reaches the
  worms through its MeSH heading.
- **Then, a taxon linked to several records of one prefix keeps the one named after it.**
  [`NCBITaxon:29385`](http://purl.obolibrary.org/obo/NCBITaxon_29385) "Staphylococcus
  saprophyticus" keeps MeSH "Staphylococcus saprophyticus" over "Staphylococcus saprophyticus
  subsp. bovis", whose registry number also points at the species. The unit tests use an earlier
  MeSH case, where only the UMLS partner's synonyms named the taxon: "SARS-CoV-2" against
  "[OBSOLETE] severe acute respiratory syndrome coronavirus 2" for
  [`NCBITaxon:2697049`](http://purl.obolibrary.org/obo/NCBITaxon_2697049).

Dropping every link when there is no single winner costs little in the UMLS concord: before UMLS's
NCBI atoms were read, none of these CUIs had an NCBITaxon link. In MeSH it can drop a link main
kept by row order: neither MeSH "Rhodococcus equi" nor "Rhodococcus hoagii" is named after
[`NCBITaxon:43767`](http://purl.obolibrary.org/obo/NCBITaxon_43767) "Rhodococcus (subgen.
Prescottella) equi", so both rows are dropped, and no MeSH record can join it through a merged ID
either. The taxon still gets one: UMLS
[`C5201000`](https://uts.nlm.nih.gov/uts/umls/concept/C5201000) "Rhodococcus hoagii" cites it
directly and brings its MeSH record, "Rhodococcus hoagii", with it. "Rhodococcus equi" stays with
its own CUI, [`C0010152`](https://uts.nlm.nih.gov/uts/umls/concept/C0010152), in a clique of
their own.

This errs toward splitting on purpose. NCBI lists both names as synonyms of 43767, but MeSH keeps
two records, and a clique holds at most one MeSH identifier, so one of them has to stay out. With no
name to choose by, either choice would be row order's. More generally, records of one source that
compete for a taxon may be synonyms, or may be taxa whose relationship is still unsettled. Joining
them would lump what a source keeps apart, and a downstream consumer can't split a clique. A split
costs less: a knowledge graph can still say that one is a synonym of the other.

Preferring a MeSH descriptor over a supplementary record (here, the descriptor "Rhodococcus equi"
over "Rhodococcus hoagii", which MeSH maps to it) would look like a better tie-break, but in this
case it isn't. "Rhodococcus equi" would then win 43767 in step 3d too, against the supplementary
record reaching it through its CUI. That would cut both CUIs from their own MeSH records, leaving a
clique of 43767, "Rhodococcus equi" and UMLS "Rhodococcus hoagii", and two singletons.

### Conflicts across a partner row

`glom()` follows a UMLS → MeSH row like any other, so two records that each link to one taxon can
still put two taxa in one clique, or two CUIs in one. Once each record's own links are settled, what
is left is settled by cutting the links of the record where the conflict is, never its partner's.
In the raw concords, 46 CUIs reach a current taxon directly and a different one through their MeSH
heading ([`path-disagreements.md`](./umls-and-obsolete-ids/path-disagreements.md) says where each
ended up):

- **A record named after its partner's taxon loses its own link.** `UMLS:C0993566` "Daboia" has
  NCBI's atom for [`NCBITaxon:42188`](http://purl.obolibrary.org/obo/NCBITaxon_42188) "Daboia",
  while its MeSH heading's txid points at the species
  [`NCBITaxon:8707`](http://purl.obolibrary.org/obo/NCBITaxon_8707) "Daboia russelii". MeSH "Daboia"
  is named after the genus too, so its txid is dropped and both records join the genus. Most
  disagreements end this way (26 with the CUI's taxon, 8 with MeSH's). A record that gives up its
  link like this was never a rival for that taxon, so if another record of its prefix links to the
  same one, the choice between them is made again without it. Otherwise the taxon could lose both.
  No taxon needs this in the 2026-12-19 concords.
- **Otherwise each record keeps its own link, and the row between them is dropped.** UMLS
  "Lentinus" has NCBI's atom for [`NCBITaxon:5357`](http://purl.obolibrary.org/obo/NCBITaxon_5357)
  "Lentinus", while UMLS put MeSH "Lentinula" on the same CUI, and its txid points at
  [`NCBITaxon:5352`](http://purl.obolibrary.org/obo/NCBITaxon_5352) "Lentinula" (10 CUIs).
- **When CUIs compete for a taxon, the one with NCBI's atom for it wins, and the others lose the
  row to their MeSH heading.** `UMLS:C5580414` "Mesomycoplasma molare" has the atom for
  [`NCBITaxon:171288`](http://purl.obolibrary.org/obo/NCBITaxon_171288); `UMLS:C0317859`
  "Mycoplasma molare" reaches it only through MeSH "Mycoplasma molare". The MeSH txid stays, since
  that link is right; dropping it, as treating the partner's link as the record's own would, loses
  hundreds of MeSH records' taxa to a UMLS duplicate. Names decide only among records that
  all reach the taxon through partners, because a name can't outweigh a source's own link: UMLS
  "Pupa" (the insect stage) carries NCBI's atom for the gastropod genus
  [`NCBITaxon:96459`](http://purl.obolibrary.org/obo/NCBITaxon_96459) "Pupa", and its MeSH heading
  "Pupa", though named after the genus, would otherwise beat MeSH "Pupa, gastropods", whose txid
  points there.

A name check is only as good as the names. UMLS gives `UMLS:C1084975` "Geastrum hansagiensis" the
genus names "Geastrum" and "Radiigera" as synonyms, beside NCBI's atom for the genus, so by its
names it is the genus, and its MeSH heading's txid for the species
[`NCBITaxon:2654643`](http://purl.obolibrary.org/obo/NCBITaxon_2654643) "Geastrum hansagiense" is
dropped.

### Counts

None of these outcomes depend on concord row order: following every row of the final concords, no
component holds two CURIEs of one prefix (`test_taxon_concords_leave_glom_no_choice()` in
`tests/pipeline/test_taxon.py`). Counts of each outcome are recorded under `ncbitaxon_links` in the
concord metadata YAMLs. They are tabulated, with every row dropped for a conflict, a broader taxon
or a competing ID, in
[`obsolete-id-decisions.md`](./umls-and-obsolete-ids/obsolete-id-decisions.md), from raw concords
built locally on 2026-12-19 (UMLS 2026AA; the MeSH 2026 registry; the NCBI taxdump of 2026-12-19).
There, the UMLS concord replaces 1,034 merged IDs and drops 997 superseded, 48 broader, 25
competing, 3 conflicting and 263 ambiguous current rows, plus 285 rows to a partner; the MeSH
concord replaces 54 and drops 683 superseded, 562 already linked, 16 broader, 6 conflicting and 33
ambiguous current ones.

## Effect on the compendium

Measured by building `taxon` locally on main (`6a2286c0`) and on this change merged with it
(`1449bfb9`), from the same downloads (UMLS 2026AA; the MeSH 2026 XML and RDF; the NCBI taxdump
downloaded 2026-11-30) and byte-identical upstream ids files and MeSH ownership, so the comparison
isolates this change. Artifacts are in [`umls-and-obsolete-ids/`](./umls-and-obsolete-ids/).
This comparison predates the rules for conflicts across a partner row; their effect is measured
separately [below](#conflicts-across-a-partner-row-replayed).

- **Cliques:** 3,792,746 → 3,079,762 (`clique-diff.summary.json`). Almost all of the difference is
  UMLS-only cliques joining NCBITaxon cliques. UMLS-only cliques went from 745,560 to 33,234
  ([`clique-shapes.md`](./umls-and-obsolete-ids/clique-shapes.md)).
- **No clique holds two identifiers with the same prefix.** The largest clique is still three
  identifiers.
- **Dropped identifiers:** 1,321, all of them obsolete NCBITaxon IDs (1,318 merged, 3 deleted). No
  current identifier is lost.
- **Partner changes** ([`partner-changes.md`](./umls-and-obsolete-ids/partner-changes.md)): 712,422
  UMLS identifiers gained an NCBITaxon partner, and 1,256 MeSH/UMLS identifiers had an obsolete
  partner replaced by the current one. 83 UMLS identifiers lost or swapped a current partner. Almost
  all of these are a second CUI for the same organism, reaching NCBITaxon only through its MeSH
  heading, giving way to the CUI that carries NCBI's own atom: a MeSH-spelled species name
  (`UMLS:C5434345` "Colletotrichum caudasporum" vs `UMLS:C3747940` "Colletotrichum caudisporum"),
  or an extract or food ("Garlic", "Betula alba extract") versus the organism itself. The 2 MeSH
  ones are subspecies records giving way to their species' own heading (above).
- **Labels** ([`clique-shapes.md`](./umls-and-obsolete-ids/clique-shapes.md)): of the 780,446
  cliques holding both an NCBITaxon and a UMLS identifier, 721,601 have the same label on both. Of
  the other 58,845, 49,022 have the UMLS label among NCBITaxon's own synonyms (usually an older
  name). A sample of the rest is mostly UMLS formatting ("Genus Moschus", "Stevia <Eupatorieae>").

### Conflicts across a partner row, replayed

[`glom-replay.md`](./umls-and-obsolete-ids/glom-replay.md) replays `glom()` over the final concords
before and after those rules, from the same raw concords as `obsolete-id-decisions.md`. Before, 264
concord components held two UMLS CUIs, 42 two MeSH records and 50 two NCBITaxon IDs, each left to
row order; after, none do. Against what `glom()` made of the earlier concords, 1 MeSH record loses
its taxon, 2 gain one and 28 change it. Most of those 28 move to the taxon their own label names,
away from a strain or a synonym NCBI treats as distinct (MeSH "Sphingomonas agrestis" from
"Sphingomonas sp. HV3" to [`NCBITaxon:3080540`](http://purl.obolibrary.org/obo/NCBITaxon_3080540)
"Sphingomonas agrestis"). A few follow their CUI's NCBI atom and UMLS synonyms to a narrower taxon
than their txid ("Ducks" from Anatinae to *Anas*, "Wasps" from Vespidae to *Vespa*), like "Geastrum
hansagiensis" above. UMLS CUIs gain 201 taxa and lose 181, almost all a second CUI for one organism,
reaching it through its MeSH heading, giving way to the CUI with NCBI's atom where row order used to
decide. Twelve of the gains are CUIs whose link depends on ranking scientific names first or on
removing a decoration from a label.

## Separate-looking pairs

Some separate-looking pairs are correct as they are. MeSH "Plants" (`MESH:D010944`) is linked by
UMLS to Viridiplantae, not to [`NCBITaxon:3193`](http://purl.obolibrary.org/obo/NCBITaxon_3193)
"Embryophyta". `UMLS:C0591833` "Murine" is the eye-drop brand, not
[`NCBITaxon:39107`](http://purl.obolibrary.org/obo/NCBITaxon_39107) "Murinae". Others, such as
`UMLS:C1704307` "Fly (organism)" (SNOMED CT only), have no source link to NCBI Taxonomy at all.

## Regenerating

Build both sides of the comparison, then run `partner_changes.py` and `clique_shapes.py` in
[`umls-and-obsolete-ids/scripts/`](./umls-and-obsolete-ids/scripts/) (usage is in each docstring)
and `babel-clique-diff` (see [`docs/tools/CliqueDiff.md`](../../tools/CliqueDiff.md)).
`obsolete_id_decisions.py` needs only the inputs of rule `taxon_update_obsolete_ncbitaxon_ids`,
`path_disagreements.py` those and its outputs, and `glom_replay.py` the same raw concords resolved
by each version of `update_obsolete_ncbitaxon_ids()` to compare, which it can do itself.
`label_decorations.py` needs only the raw concords and the MeSH and UMLS labels.
`dropped_merged_links.py` needs the same inputs as `obsolete_id_decisions.py`.

The raw concords behind `obsolete-id-decisions.md`, `path-disagreements.md`, `label-decorations.md`,
`dropped-merged-links.md` and `glom-replay.md` select UMLS CUIs without MeSH ownership, so they need
no other pipeline's `ids/MESH`. With UMLS, MeSH and the taxdump downloaded
(`uv run snakemake --cores 1 babel_downloads/NCBITaxon/taxdump.tar` and the UMLS and MeSH download
rules), this writes them to `RAW`; a later taxdump or UMLS release moves the counts:

```python
import src.createcompendia.taxon as t
t.write_umls_ids("babel_downloads/UMLS/MRSTY.RRF", "RAW/ids_UMLS", umls_labels="babel_downloads/UMLS/labels")
t.build_taxon_umls_relationships("babel_downloads/UMLS/MRCONSO.RRF", "RAW/ids_UMLS", "RAW/UMLS")
t.build_relationships("RAW/NCBI_MESH", mesh_registry="babel_downloads/MESH/registry.tsv")
```

`tests/pipeline/test_taxon.py` checks five invariants over a real build: the UMLS concord links to
NCBITaxon, every NCBITaxon ID in the taxon concords is current, no record or taxon is linked
directly more than once, no concord component holds two CURIEs of one prefix, and neither
"Crustacea" is linked to Pancrustacea. It can also check a replay: have `glom_replay.py resolve`
write to `babel_outputs/intermediate/taxon/concords`, and build the ids file it reads with
`uv run snakemake --cores 1 babel_outputs/intermediate/taxon/ids/NCBITaxon`. The unit test
`test_resolve_obsolete_ncbitaxon_ids_never_leaves_a_choice_to_row_order()` checks the rules
themselves on random records, links and names.
