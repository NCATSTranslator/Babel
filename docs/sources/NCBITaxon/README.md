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
IDs: 1,874 merged and 36 deleted IDs reached the compendium before this was handled, each as an
unlabeled NCBITaxon identifier.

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

Rows citing an obsolete or unknown ID get one of these outcomes, checked in this order:

- **Rows with deleted IDs are dropped.** There is no current taxon to point at.
- **Rows with unknown IDs are dropped.** An ID in neither `names.dmp` nor `merged.dmp`, or merged
  into one missing from `names.dmp`, would be an unlabeled identifier. None occur today; a typo in a
  MeSH txid would be one.
- **A merged ID the record already reaches directly is dropped.** It adds nothing. This is common
  for MeSH: 600 MeSH rows cite a merged ID while the record's UMLS CUI cites the current one.
- **A merged ID is dropped if the record already reaches a different taxon directly.** The direct
  link is the better evidence, and keeping both would leave the two taxa to compete for the record.
  Example: UMLS "Williopsis" cites merged `NCBITaxon:604195` → `NCBITaxon:3713381` "Petasospora",
  while its MeSH heading cites [`NCBITaxon:4962`](http://purl.obolibrary.org/obo/NCBITaxon_4962)
  "Williopsis".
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
  row order, and a full build lost 1,329 correct direct links.
- **Competing merged IDs are dropped unless one record is named after the taxon.** When several
  records of one prefix still reach a taxon only through merged IDs, the record named after the
  taxon keeps its link. If no single record is, none of them do. Most such taxa are several species
  or genera lumped into one (UMLS "Eucarida" and "Syncarida" into "Stomatocarida"), where no record
  is the whole taxon. A record whose merged IDs lead to two different taxa is linked to neither.
- **Otherwise, the merged ID is replaced** with the ID it was merged into
  (`ncbitaxon.read_obsolete_taxa()`, which fails if NCBI ever stops flattening merge chains).

## Conflicting current taxon IDs

Current IDs compete too, and since UMLS's NCBI atoms were first read, mostly in the UMLS concord.
UMLS gives 186 CUIs atoms for two or more current taxa: a genus and its type species, a species and
a synonym NCBI treats as distinct, or two homonyms. It gives 31 taxa to two or more CUIs. MeSH has
9 taxa cited by two records, usually a current record and an `[OBSOLETE]` one. Before the rows above
are decided:

- **A record linked to several taxa keeps the one it is named after.** UMLS "Tockus erythrorhynchus"
  cites both [`NCBITaxon:81911`](http://purl.obolibrary.org/obo/NCBITaxon_81911) "Tockus
  erythrorhynchus" and `NCBITaxon:458195` "Lophoceros camurus", and keeps the first. If it is named
  after none or several, all its links are dropped. UMLS "Acanthocephala" cites both
  [`NCBITaxon:10232`](http://purl.obolibrary.org/obo/NCBITaxon_10232) (thorny-headed worms) and
  `NCBITaxon:2316800` (a genus of true bugs), both called "Acanthocephala". It still reaches the
  worms through its MeSH heading.
- **Then, a taxon linked to several records of one prefix keeps the one named after it.**
  [`NCBITaxon:2697049`](http://purl.obolibrary.org/obo/NCBITaxon_2697049) "Severe acute respiratory
  syndrome coronavirus 2" keeps MeSH "SARS-CoV-2" (whose UMLS CUI has the scientific name as a
  synonym) over "[OBSOLETE] severe acute respiratory syndrome coronavirus 2".

Dropping every link when there is no single winner costs little in the UMLS concord: before UMLS's
NCBI atoms were read, none of these CUIs had an NCBITaxon link. In MeSH it can drop a link main
kept by row order: neither MeSH "Rhodococcus equi" nor "Rhodococcus hoagii" is named after
[`NCBITaxon:43767`](http://purl.obolibrary.org/obo/NCBITaxon_43767) "Rhodococcus (subgen.
Prescottella) equi", so both rows are dropped. The taxon is still reached by UMLS "Rhodococcus
hoagii", which cites it directly.

None of these outcomes depend on concord row order. Counts of each are recorded under
`ncbitaxon_links` in the concord metadata YAMLs. They are tabulated, with every row dropped for a
conflict, a broader taxon or a competing ID, in
[`obsolete-id-decisions.md`](./umls-and-obsolete-ids/obsolete-id-decisions.md). From the raw
concords built on 2026-11-30, the UMLS concord replaces 1,007 merged IDs and drops 979 superseded,
48 broader, 26 competing, 3 conflicting and 267 ambiguous current rows; the MeSH concord replaces 62
and drops 1,233 superseded, 600 already linked, 16 broader, 2 competing, 6 conflicting and 10
ambiguous current ones.

## Effect on the compendium

Measured by building `taxon` locally on main (`bb882867`) and on this change merged with it
(`37e01618`), before conflicting current IDs were resolved and merged IDs checked against other
direct links (about 290 more links dropped; see above), from the same downloads (UMLS 2026AA; MeSH
`mesh.nt` and the NCBI taxdump downloaded 2026-11-17) and the same upstream ids files, so the
comparison isolates this change. Artifacts are in
[`umls-and-obsolete-ids/`](./umls-and-obsolete-ids/).

- **Cliques:** 3,785,393 → 3,072,393 (`clique-diff.summary.json`). Almost all of the difference is
  UMLS-only cliques joining NCBITaxon cliques. UMLS-only cliques went from 745,560 to 33,189
  ([`clique-shapes.md`](./umls-and-obsolete-ids/clique-shapes.md)).
- **No clique holds two identifiers with the same prefix.** The largest clique is still three
  identifiers.
- **Dropped identifiers:** 1,947. These are the 1,910 merged and 36 deleted NCBITaxon IDs, plus
  `MESH:C000731772`, which is no longer in MeSH and only reached the build through UMLS: its CUI now
  joins [`NCBITaxon:1193015`](http://purl.obolibrary.org/obo/NCBITaxon_1193015) "Westerdykella
  aurantiaca" together with the current MeSH record for that species.
- **Partner changes** ([`partner-changes.md`](./umls-and-obsolete-ids/partner-changes.md)): 712,486
  UMLS identifiers gained an NCBITaxon partner, and 1,204 MeSH/UMLS identifiers had an obsolete
  partner replaced by the current one. 86 UMLS identifiers lost or swapped a current partner. Almost
  all of these are a second CUI for the same organism, reaching NCBITaxon only through its MeSH
  heading, giving way to the CUI that carries NCBI's own atom: a MeSH-spelled species name
  (`UMLS:C5434345` "Colletotrichum caudasporum" vs `UMLS:C3747940` "Colletotrichum caudisporum"),
  or an extract or food ("Garlic", "Betula alba extract") versus the organism itself.
- **Labels** ([`clique-shapes.md`](./umls-and-obsolete-ids/clique-shapes.md)): of the 780,474
  cliques holding both an NCBITaxon and a UMLS identifier, 721,650 have the same label on both. Of
  the other 58,824, 48,981 have the UMLS label among NCBITaxon's own synonyms (usually an older
  name). A sample of the rest is mostly UMLS formatting ("Genus Moschus", "Stevia <Eupatorieae>").

## Known remaining disagreements

47 UMLS CUIs reach one NCBITaxon directly and a different one through their MeSH heading
([`path-disagreements.md`](./umls-and-obsolete-ids/path-disagreements.md)). Only one link can win.
In the sample the direct link is more often right (`UMLS:C0993566` "Daboia" directly reaches the
genus, while MeSH's registry number points at the species *Daboia russelii*), but not always: MeSH
lists Oncothecales as an entry term of Magnoliopsida, and UMLS attached NCBI's Oncothecales atom to
its Magnoliopsida CUI. These are left to `glom()` and listed rather than handled by another rule.

Some separate-looking pairs are correct as they are. MeSH "Plants" (`MESH:D010944`) is linked by
UMLS to Viridiplantae, not to [`NCBITaxon:3193`](http://purl.obolibrary.org/obo/NCBITaxon_3193)
"Embryophyta". `UMLS:C0591833` "Murine" is the eye-drop brand, not
[`NCBITaxon:39107`](http://purl.obolibrary.org/obo/NCBITaxon_39107) "Murinae". Others, such as
`UMLS:C1704307` "Fly (organism)" (SNOMED CT only), have no source link to NCBI Taxonomy at all.

## Regenerating

Build both sides of the comparison, then run `partner_changes.py`, `path_disagreements.py` and
`clique_shapes.py` in [`umls-and-obsolete-ids/scripts/`](./umls-and-obsolete-ids/scripts/) (usage is
in each docstring) and `babel-clique-diff` (see
[`docs/tools/CliqueDiff.md`](../../tools/CliqueDiff.md)). `obsolete_id_decisions.py` needs only the
inputs of rule `taxon_update_obsolete_ncbitaxon_ids`. `tests/pipeline/test_taxon.py` checks four
invariants over a real build: the UMLS concord links to NCBITaxon, every NCBITaxon ID in the taxon
concords is current, no record or taxon is linked directly more than once, and neither "Crustacea"
is linked to Pancrustacea.
