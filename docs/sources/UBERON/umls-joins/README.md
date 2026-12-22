# Joining UBERON to UMLS

Many anatomical concepts used to ship as two anatomy cliques: one led by an UBERON term, and one
holding only UMLS (often a SNOMED CT "Entire X" concept, or a concept whose only anatomy source is
FMA). For example, [`UBERON:0000395`](http://purl.obolibrary.org/obo/UBERON_0000395) "cochlear
ganglion" and `UMLS:C1289388` "Entire spiral ganglion" were separate even though UBERON
cross-references that concept's SNOMED code. This page records how the anatomy pipeline joins them,
how the joins were reviewed, what that does to the compendia, and what was considered and rejected.

## What the pipeline does

### SNOMED CT: rename UBERON's SCTID xrefs

UBERON writes SNOMED CT xrefs as `SCTID:` (about 4,100 of them) while the UMLS concord writes
`SNOMEDCT:`, so none of UBERON's SNOMED xrefs could join a UMLS concept.
`config.yaml: anatomy_xref_prefixes` renames them, the same mechanism the disease pipeline uses
(see [`../../AGENTS.md`](../../AGENTS.md), "A missing prefix rename is the same bug, spelled
differently").

### FMA: use UBERON's FMA xrefs

`ANATOMY_OBO_IGNORE_LIST` drops FMA because CL uses FMA xrefs to mean "part of". CL terms are never
written from the UBERON root, though, and CL now comes from Wikidata, so `UBERON_OBO_IGNORE_LIST`
keeps UBERON's FMA xrefs (about 6,100). They are the only bridge to the many UMLS concepts whose
only anatomy source is FMA. GO and EMAPA keep the shared list; their FMA xrefs have not been
reviewed.

The anatomy UMLS concord maps a concept's FMA atoms but not its UWDA atoms
(`anatomy.ANATOMY_UMLS_SOURCES`), even though UWDA codes are FMA numbers, and skips obsolete atoms.
So a UMLS concept whose only FMA-numbered atom is from UWDA, or is obsolete, is not joined by
UBERON's FMA xref.

### FMA in gross anatomy needs Biolink 4.4.6

`write_compendium()` drops a CURIE whose prefix Biolink does not register for the clique's class,
and Biolink registered FMA for `biolink:AnatomicalEntity` but not `biolink:GrossAnatomicalStructure`
until v4.4.6 ([biolink/biolink-model#1827](https://github.com/biolink/biolink-model/issues/1827)).
Joining UBERON to UMLS moves thousands of UMLS+FMA cliques into UBERON gross anatomy cliques:
`GrossAnatomicalStructure.txt` now holds 5,047 FMA CURIEs, 5,004 of which anatomy ships without the
joins too, and an earlier `config.yaml: biolink_version` would drop all of them
([#1134](https://github.com/NCATSTranslator/Babel/issues/1134)). A network test in
`tests/createcompendia/test_anatomy.py` fails if the configured version stops registering it.

### Wrong xrefs dropped

`input_data/anatomy_badxrefs.txt` drops 141 pairs that this work exposed, each with its reason:

- five single wrong UBERON xrefs found in the clique diff:
  [`UBERON:0012456`](http://purl.obolibrary.org/obo/UBERON_0012456) "Merkel nerve ending" →
  `MESH:D018862` "Merkel Cells" (already merged the nerve ending with
  [`CL:0000242`](http://purl.obolibrary.org/obo/CL_0000242) "Merkel cell" on main),
  [`UBERON:0008883`](http://purl.obolibrary.org/obo/UBERON_0008883) "osteoid" →
  [`FMA:66830`](http://purl.obolibrary.org/obo/FMA_66830) "Bone matrix",
  [`UBERON:0003691`](http://purl.obolibrary.org/obo/UBERON_0003691) "epidural space" →
  [`FMA:71228`](http://purl.obolibrary.org/obo/FMA_71228) "Cranial epidural space",
  [`UBERON:0002464`](http://purl.obolibrary.org/obo/UBERON_0002464) "nerve trunk" →
  `SNOMEDCT:281248001` "Structure of nervous system of trunk", and
  [`UBERON:0018143`](http://purl.obolibrary.org/obo/UBERON_0018143) "transverse process of cervical
  vertebra" → [`FMA:9913`](http://purl.obolibrary.org/obo/FMA_9913) "Cervical rib", which is
  [`UBERON:0018144`](http://purl.obolibrary.org/obo/UBERON_0018144) "cervical rib";
- 134 found by reviewing the joins (next section);
- [`UBERON:0010168`](http://purl.obolibrary.org/obo/UBERON_0010168) "collection of eyelashes" →
  `MESH:D002923` "Cilia", the cell organelle (*cilia* is Latin for eyelashes). This predates the
  change: a main build from the same downloads already merges the eyelashes with MeSH "Cilia",
  `NCIT:C32318` "Cilium" and [`FMA:67181`](http://purl.obolibrary.org/obo/FMA_67181) "Cilium", and
  the review below surfaced it;
- [`UBERON:0006096`](http://purl.obolibrary.org/obo/UBERON_0006096) "posterior transverse temporal
  area 42" → `UMLS:C1272506` "Entire Brodmann area 43, subcentral", which also predates the change.
  [`UBERON:0013561`](http://purl.obolibrary.org/obo/UBERON_0013561) "Brodmann (1909) area 43" xrefs
  the same CUI, so `remove_overused_xrefs()` dropped it from both and area 43 had no UMLS concept.
  The review below doesn't check UBERON's direct UMLS xrefs.

### Reviewing the joins

An UBERON SNOMED or FMA xref joins the UBERON term to whichever UMLS concept holds that code. That
is right when the concept is the same thing. The five shapes that can be wrong are flagged by
`anatomy.find_uberon_umls_joins_to_review()`:

- **The UMLS concept has no name matching the UBERON term.** The xref points at a narrower, broader
  or different structure: [`UBERON:0008546`](http://purl.obolibrary.org/obo/UBERON_0008546)
  "iliocostalis cervicis muscle" xrefs "Entire splenius cervicis muscle", and the SNOMED codes of
  the metatarsal and metacarpal epiphyses are swapped. Often the term also has a correct xref,
  usually straight to a UMLS concept, so the wrong one adds a second concept to a clique that
  looks fine. About 1,600 SNOMED xrefs reach a different concept from the term's own UMLS xref, but
  nearly all of those are SNOMED's "Entire X" beside UMLS's "X", which is why the check compares
  names rather than counting concepts. It compares the UBERON label and exact synonyms with every
  UMLS name, ignoring word order, plurals and SNOMED's structure/entire wording
  (`anatomy.normalize_anatomy_name()`). It covers FMA xrefs as well as SNOMED ones.
- **Another UBERON term also reaches the UMLS concept** (both). A clique holds one UBERON term, so
  one of the two gets the concept and the other keeps its code without it; see "Two UBERON terms,
  one UMLS concept" below.
- **The UMLS concept's label names another UBERON term better** (both). The other term needs no xref
  of its own. This catches a concept that matches the term only through another of UMLS's names for
  it: [`UBERON:0008930`](http://purl.obolibrary.org/obo/UBERON_0008930) "somatosensory cortex"
  reached UMLS's "primary somatosensory cortex", which UMLS also calls "Somatosensory cortex",
  although [`UBERON:0008933`](http://purl.obolibrary.org/obo/UBERON_0008933) is the primary one.
- **The UMLS concept lumps several SNOMED codes** (SNOMED only). UMLS files "Structure of dentition"
  under its "Tooth" concept, so [`UBERON:0003672`](http://purl.obolibrary.org/obo/UBERON_0003672)
  "dentition" also reaches the concept that belongs to
  [`UBERON:0001091`](http://purl.obolibrary.org/obo/UBERON_0001091) "calcareous tooth". This is the
  shape that made SNOMED's structure/entire relationship unusable (below), and it can hit a direct
  xref just as well.
- **The UBERON term reaches several UMLS concepts through SNOMED** (SNOMED only). A term with more
  than one SNOMED xref (77 of them, listed in [`multi-snomed-xrefs.csv`](./multi-snomed-xrefs.csv)),
  merges every concept they reach. That is right for synonyms and for SNOMED's own structure/entire
  pairs, and wrong when one is narrower:
  [`UBERON:0011877`](http://purl.obolibrary.org/obo/UBERON_0011877) "margin of tongue" xrefs only
  the left and the right margin. A code that two UMLS concepts hold is flagged too, but joins
  neither of them: `remove_overused_xrefs()` drops it from the UMLS concord.

Every flagged xref was judged by comparing names and, where those left it open, UBERON's definition;
a curator has not yet confirmed the judgements. Where UMLS lumps the code, the pair dropped is the
UMLS one, so the code reaches only the UBERON term it names; 19 such pairs, among them "Structure of
lens vesicle" inside "Optic vesicle" (the optic vesicle is
[`UBERON:0004128`](http://purl.obolibrary.org/obo/UBERON_0004128)) and "Structure of basement
membrane" inside "Basal lamina". Where the UBERON term xrefs the wrong structure, the UBERON xref is
dropped; 110 such pairs. Most of these xrefs are wrong upstream too and are worth reporting to
UBERON. A few are only wrong for this purpose, such as
[`UBERON:0000082`](http://purl.obolibrary.org/obo/UBERON_0000082) "adult mammalian kidney" → FMA
"Kidney", since neither FMA nor UMLS has a separate adult kidney.

**Two UBERON terms, one UMLS concept.** Which term gets a contested concept depends on the order of
the concord rows, UBERON's before UMLS's, so each case was judged by asking whose structure the
concept and the code each name:

- Usually both xrefs are right and UMLS is coarser: it files "Set of regional muscles" codes with
  the muscle, or FMA's "Celiac trunk" with the celiac artery. The concept goes to one term and the
  code stays with the other, so the xref is kept, and its row says which clique the concept is in.
  150 of the kept rows are like this.
- In 43 of those 150, the other term holds the concept through its own direct UMLS xref, although
  the concept's label fits this row's term better (UMLS "Structure of left gastric vein" on
  [`UBERON:0004148`](http://purl.obolibrary.org/obo/UBERON_0004148) "cardiac vein"). Their notes
  cite [#1442](https://github.com/NCATSTranslator/Babel/issues/1442), which reviews the direct
  xrefs.
- FMA "Limb", "Upper limb" and "Lower limb" leave the UMLS concepts of the limbs for
  [`UBERON:0010707`](http://purl.obolibrary.org/obo/UBERON_0010707) "appendage girdle complex",
  [`UBERON:0010708`](http://purl.obolibrary.org/obo/UBERON_0010708) "pectoral complex" and
  [`UBERON:0010709`](http://purl.obolibrary.org/obo/UBERON_0010709) "pelvic complex". The names
  suggest a wrong xref, but FMA's limbs include the girdle, as MeSH's "Upper Extremity" does, and
  UBERON's limb terms xref FMA's "Free limb" terms
  ([`FMA:24875`](http://purl.obolibrary.org/obo/FMA_24875),
  [`FMA:24878`](http://purl.obolibrary.org/obo/FMA_24878),
  [`FMA:24879`](http://purl.obolibrary.org/obo/FMA_24879)).
- Where a term took a concept or a code that names the other term's structure, the pair was dropped.
- Where the joins moved a concept to the right term and its MeSH or NCIt code was held back by a
  wrong UBERON xref, that xref was dropped as well, so the two stay together: MeSH "Metatarsus" is
  the region of the foot, not [`UBERON:0010545`](http://purl.obolibrary.org/obo/UBERON_0010545)
  "metatarsus skeleton". There are five of these.

Dropping a wrong xref sometimes restores a right one: six layers of the fallopian tube wall xref the
FMA code of the whole isthmus, muscle layer or mucosa, and `remove_overused_xrefs()` then dropped
each code from the term it belongs to as well.

**A homonym hides a wrong xref from the name comparison.** UBERON gives "periorbita" as an exact
synonym of [`UBERON:0004090`](http://purl.obolibrary.org/obo/UBERON_0004090) "periorbital region",
so its xref to FMA's "Periorbita", the orbital fascia, matched. Ten of the dropped UBERON xrefs were
hidden this way (marked "homonym" in `anatomy_badxrefs.txt`) and were found by reading the roughly
650 joins that match only through a synonym unlike the label. The check would flag a new one only if
another UBERON term is named for the concept or reaches it.

The 713 flagged xrefs that remain were judged correct or not clearly wrong, and are listed in
[`umls-join-review.csv`](./umls-join-review.csv), with the names, competing UBERON terms and reasons
`scripts/umls_join_review.py` lists. Most are a UBERON name UMLS words differently ("manual digit 2"
and "Entire index finger"). The `note` column marks the ones open for a curator, because the two
concepts are distinct in some anatomies and synonyms in others, such as
[`UBERON:0001075`](http://purl.obolibrary.org/obo/UBERON_0001075) "bony vertebral centrum" (body vs.
centrum of vertebra) and [`UBERON:0002374`](http://purl.obolibrary.org/obo/UBERON_0002374)
"metacarpal bone" (also "metacarpal of finger"). One more is open but not flagged, because UBERON
lists the name as an exact synonym:
[`UBERON:0003719`](http://purl.obolibrary.org/obo/UBERON_0003719) "Pacinian corpuscle" xrefs the
Golgi-Mazzoni corpuscle, which some anatomies treat as distinct.

`tests/pipeline/test_uberon_umls_joins.py` fails on any flagged xref that is in neither
`anatomy_badxrefs.txt` nor the CSV, so one added by a new UBERON or UMLS release is reviewed rather
than shipped unseen. A row covers only the UMLS concepts, reasons and competing UBERON terms it
records: if a UMLS release moves the code to another concept, the xref needs reviewing again. It
does not check that a contested concept is still in the clique the note names. To clear a failure,
run `scripts/umls_join_review.py`, which writes only the flagged xrefs the CSV does not cover, with
names, to `data/uberon-umls-joins/joins-to-review.csv`. Judge each one, add the wrong ones to
`anatomy_badxrefs.txt`, and copy the kept rows into the CSV by hand. The script never writes the CSV
itself: the CSV records a judgement, and regenerating it from the flags would approve every new one
unread.

### Why the shape checks are SNOMED-only

Run on UBERON's FMA xrefs (`target_prefix=FMA`), the two shapes that count codes and concepts are
mostly noise and miss most of the real errors. [`fma-xref-shapes.txt`](./fma-xref-shapes.txt), from
`scripts/fma_xref_shapes.py`, has the figures:

- **They flag 903 FMA xrefs, 795 of them because the UMLS concept holds several FMA codes.** 392 of
  the 710 lumped concepts pair an FMA collective term with its member ("Coronary artery" with "Set
  of coronary arteries", "Vocal fold" with "Pair of vocal folds"). Most of the sampled rest are
  synonyms, spelling variants, or a structure beside its group ("Central axillary lymph node" with
  "Central axillary lymph node group").
- **They flag only 10 of the 53 wrong FMA xrefs in `anatomy_badxrefs.txt`.** The rest are a single
  xref to a single concept, wrong only because that concept is not the UBERON term, which is what
  comparing names is for.

The clique diff is not a substitute either: reading it found only three of the 53.

### UberGraph query filter

UberGraph infers every NCBITaxon class to be a subclass of
[`UBERON:0000465`](http://purl.obolibrary.org/obo/UBERON_0000465) "material anatomical entity", so
the unfiltered xref query from the UBERON root returned about 860,000 taxa and timed out.
`build_sets()` now filters descendents to the root's ontology in the query. This does not change
the concords; it only makes the anatomy build run.

## What it does to the compendia

Measured from one anatomy build's intermediates (UMLS 2026AA; UberGraph and Wikidata queried on
2026-11-18), replayed by `scripts/replay_stage.py` with and without the joins, so both sides share
their downloads and code (Biolink 4.6.0). Its `ids/UMLS` was rebuilt by the current
`write_umls_ids()`, which leaves out the 1,732 anatomy CUIs with no unsuppressed English atom
([#1504](https://github.com/NCATSTranslator/Babel/pull/1504)), so the counts are the ones a build
gives now. Those CUIs are single-identifier cliques on both sides. With an `ids/UMLS` that keeps
them, both replays have 1,335 more `AnatomicalEntity.txt` cliques, 6 more in `Cell.txt` and 391 more
in `CellularComponent.txt`, every other figure in this section is the same, and the replay without
the joins gives the same clique counts as a full build of main at 48070c75, which predates that
filter. A full anatomy build of this change on 2026-12-22, with UberGraph queried afresh, gives the
"with them" clique counts exactly, and the same 10,143 CUIs. The summaries are in
[`clique-diff/`](./clique-diff/): `main-vs-branch` is the whole change, `main-vs-sctid` isolates the
SNOMED rename, and `sctid-vs-branch` isolates UBERON's FMA xrefs; the other figures are from
`scripts/compare_builds.py`.

| | without the joins | with them |
|---|---|---|
| UMLS CUIs in UBERON cliques | 3,551 | 10,143 |
| `AnatomicalEntity.txt` cliques | 144,872 | 138,294 |
| `GrossAnatomicalStructure.txt` cliques | 12,693 | 12,693 |
| `Cell.txt` cliques | 9,186 | 9,183 |
| `CellularComponent.txt` cliques | 8,965 | 8,954 |
| CURIEs dropped from every anatomy compendium | | 6 |

- **Merges are small.** 4,219 cliques merge two earlier cliques, 1,248 merge three, and 11 merge
  four or five. Almost all of the larger ones are an UBERON term with several UMLS synonyms, e.g.
  [`UBERON:0005351`](http://purl.obolibrary.org/obo/UBERON_0005351) "paraflocculus" or
  [`UBERON:0016925`](http://purl.obolibrary.org/obo/UBERON_0016925) "juxtaductal region of aortic
  arch".
- **Retyping is expected.** 5,010 earlier cliques that hold a UMLS CUI but no UBERON term move from
  `AnatomicalEntity.txt` to `GrossAnatomicalStructure.txt` because they now carry UBERON's type. 16
  more move between anatomy and `Cell.txt`/`CellularComponent.txt`, mostly UMLS concepts that UMLS
  types as "Cell Component" (brain nuclei, nerve endings) joining their UBERON term.
- **Six CURIEs are dropped**, all because a correct change moved them into a clique whose type
  Biolink does not register their prefix for:
  [`FMA:62977`](http://purl.obolibrary.org/obo/FMA_62977) "Myelin" joins
  [`GO:0043209`](http://purl.obolibrary.org/obo/GO_0043209) "myelin sheath",
  [`FMA:67181`](http://purl.obolibrary.org/obo/FMA_67181) "Cilium" leaves the eyelash clique for the
  `CellularComponent.txt` clique of MeSH "Cilia" once the eyelash xref is dropped, and four
  `SNOMEDCT:` CURIEs leave `Cell.txt`/`CellularComponent.txt` as their UMLS concepts join UBERON
  structures.
- **12 UMLS CUIs move from one UBERON term to another**, often to a more specific one, e.g. "Medulla
  segment of fasciculus gracilis" to
  [`UBERON:0002653`](http://purl.obolibrary.org/obo/UBERON_0002653) "gracile fasciculus of medulla".
- **153 FMA, 8 NCIt and 3 MeSH codes leave a UMLS concept they shared a clique with**, which is what
  two UBERON terms claiming one concept looks like in the output. The FMA ones were covered by the
  review above, as a kept row, a dropped pair, or the other half of a split that was judged. The
  MeSH and NCIt ones have no row, since the check covers only SNOMED and FMA xrefs, so
  `scripts/compare_builds.py` lists them: read that list again after a UBERON or UMLS update. The 11
  on it now either name another structure than the concept they left (MeSH "Hepatic Artery" and
  UMLS's common hepatic artery) or sit on one of two near-duplicate UBERON terms ("internal naris"
  and "posterior nasal aperture").
- **No identifier lands in two compendia.** Of the CURIEs this change newly ships in anatomy (104
  FMA, 1 SNOMEDCT), none is in a non-anatomy compendium of the 2026jul22 release. 384 anatomy CURIEs
  are (167 MeSH, 126 UMLS, 84 NCIt and 7 SNOMEDCT), the same number with and without the joins, so
  they predate it.

### How many missed joins this fixes

`scripts/missed_umls_links.py` finds likely-missed joins lexically: a main clique holding a UMLS CUI
but no UBERON term, whose UMLS strings match exactly one UBERON label or exact synonym in a
different clique. It is a heuristic for measuring recall, not a mapping, and it misses many. A
candidate's bridge is counted only if the build can use it: codes are read with the build's own
source map and obsolete-atom filter. On main it finds 8,905 candidates:

| Bridge between the pair | Candidates | Joined by the SNOMED rename | Joined by this change |
|---|---|---|---|
| UBERON's SNOMED xref is the CUI's SNOMED code | 2,731 | 2,727 | 2,727 |
| UBERON's FMA xref is the CUI's FMA code | 2,959 | 0 | 2,942 |
| both | 251 | 251 | 251 |
| neither (joined by the area 42 drop) | 2,964 | 1 | 1 |
| **total** | **8,905** | **2,979** | **5,921** |

[`missed-umls-links-sample.csv`](./missed-umls-links-sample.csv) is a sample spread across these
groups. The full per-candidate list is regenerated to `data/uberon-umls/missed-umls-links.csv`.

The 21 bridged candidates that do not join are blocked on purpose: 11 bridges are pairs dropped in
`anatomy_badxrefs.txt`, most of them the homonyms described above; in 9 the FMA code is shared by
several UMLS concepts, so `remove_overused_xrefs()` drops it; and in one the UMLS concept joins a
different UBERON term and anatomy keeps one UBERON term per clique.

Of the 2,964 with neither bridge, 2,138 are SNOMED CUIs where UBERON has no SNOMED xref, points at
the other half of SNOMED's structure/entire pair (below), or matches only an obsolete atom; 223 are
FMA concepts UBERON does not xref; 2 have only a UWDA atom; 185 come only from sources such as
LOINC, ICF or the veterinary SNOMED edition; and 416 are other UMLS-only concepts.

### Rejected: linking SNOMED "structure" and "entire" concepts

SNOMED CT models anatomy as Structure/Entire/Part triples: "X structure" means X *or any part of X*,
"Entire X" means the whole. UMLS keeps them as separate CUIs, and SNOMED links them with
`has_entire_anatomy_structure`. Using that relationship as an equivalence would join many more
pairs, and was tried and rejected:

- UBERON intends its SNOMED xrefs to point at the Entire concept, because the UBERON class is the
  entity and only Entire concepts can be made equivalent without incoherence
  ([obophenotype/uberon#3287](https://github.com/obophenotype/uberon/issues/3287)). Treating
  Structure as equivalent to Entire contradicts that.
- In a full build it produced wrong merges where a Structure atom sits in a broader UMLS CUI: UMLS
  files "Bone structure of knee joint region" under its general "Knee" CUI, so "Entire bone of knee
  joint region" joined [`UBERON:0001465`](http://purl.obolibrary.org/obo/UBERON_0001465) "knee".

Of UBERON's 4,118 SNOMED xrefs, 3,064 point at an Entire concept and 690 at a Structure concept.
[`sctid-structure-entire.csv`](./sctid-structure-entire.csv), from
`scripts/sctid_structure_entire.py`, says what UBERON should do with each of the 690: replace 664
with the Entire partner, remove 6 because the term already xrefs the Entire concept, and leave 2 to
a curator. The other 18 are marked "wrong", with no replacement to make: `anatomy_badxrefs.txt`
drops them because they name a different structure, so their Entire partner is the whole of the
wrong one. "Renal vein" may be the exception: it xrefs SNOMED's venous drainage of the kidney, but
the partner is "Entire vein of kidney".

An earlier version of the list is filed upstream as
[obophenotype/uberon#3786](https://github.com/obophenotype/uberon/issues/3786). It proposes
replacing 11 of those 18 and leaves the other 7 to a curator; the correction to send is in
[#1252](https://github.com/NCATSTranslator/Babel/issues/1252).

When UBERON applies the list, the SNOMED rename joins the new codes, but the judgements here name
the old ones. Before building with that UBERON release:

- For each of the 18 whose code changed, move its line in `anatomy_badxrefs.txt` to the new code if
  the xref is still wrong. The review can't be relied on to catch a missed one, because a homonym
  passes its name check: "conjunctival space" has "subconjunctival space" as an exact synonym.
- Run `scripts/umls_join_review.py` and judge what it lists. 98 rows of `umls-join-review.csv` are
  for an xref to a Structure concept, and no longer cover it once its code changes.

Following the 690 Structure xrefs directly does not reopen the rejected equivalence. Each joins one
UBERON term to the concept holding that one code, not every Entire concept to its Structure partner,
and a Structure code's UMLS concept is usually UMLS's main concept for the thing. Of the 671 (UBERON
term, UMLS concept) pairs those xrefs join after the drops above, 523 are a concept that also
carries an FMA, MeSH or NCIt code, and 481 are joined anyway by another of the same term's xrefs.
The broader-CUI failure needs a lumped concept, which the review above flags; the lumps it found,
such as dentition in "Tooth", are dropped.

### Also rejected: Wikidata UBERON↔UMLS mappings

Wikidata pairs UBERON IDs (P1554) with UMLS CUIs (P2892), the same source the pipeline uses for CL.
Filtered to one-to-one pairs it would add about 2,600 joins against the 2026jul22 release, but
nearly all of them are pairs the FMA xrefs already join; it added almost nothing for the pairs with
no bridge.

### Regenerating

From the repository root, after `uv run snakemake anatomy`, with a published build's `duckdb/`
export in `<release duckdb>` for the cross-compendium check. `<badxrefs before>` is
`input_data/anatomy_badxrefs.txt` as it was before the joins, from
`git show 9c36eac8:input_data/anatomy_badxrefs.txt`:

```bash
scripts=docs/sources/UBERON/umls-joins/scripts
replays=data/uberon-umls-joins
files="AnatomicalEntity.txt GrossAnatomicalStructure.txt Cell.txt CellularComponent.txt"
uv run python $scripts/sctid_structure_entire.py
uv run python $scripts/umls_join_review.py
uv run python $scripts/fma_xref_shapes.py > docs/sources/UBERON/umls-joins/fma-xref-shapes.txt
uv run python $scripts/replay_stage.py --stage unjoined --badxrefs <badxrefs before> --out $replays/unjoined
uv run python $scripts/replay_stage.py --stage sctid --out $replays/sctid
uv run python $scripts/replay_stage.py --stage joined --out $replays/joined
uv run python $scripts/missed_umls_links.py --before $replays/unjoined/compendia --after $replays/joined/compendia
uv run python $scripts/compare_builds.py --before $replays/unjoined/compendia --after $replays/joined/compendia --release-duckdb <release duckdb>
uv run babel-clique-diff --before $replays/unjoined/compendia --after $replays/joined/compendia --files $files --before-label "replay without the joins (--stage unjoined)" --after-label "replay with the SCTID rename and UBERON's FMA xrefs (--stage joined)" --note "the whole change" --out-json main-vs-branch.summary.json --out-csv main-vs-branch.csv
uv run babel-clique-diff --before $replays/unjoined/compendia --after $replays/sctid/compendia --files $files --before-label "replay without the joins (--stage unjoined)" --after-label "replay with the SCTID rename only (--stage sctid)" --note "isolates the SCTID to SNOMEDCT rename" --out-json main-vs-sctid.summary.json --out-csv main-vs-sctid.csv
uv run babel-clique-diff --before $replays/sctid/compendia --after $replays/joined/compendia --files $files --before-label "replay with the SCTID rename only (--stage sctid)" --after-label "replay with the SCTID rename and UBERON's FMA xrefs (--stage joined)" --note "isolates UBERON's FMA xrefs" --out-json sctid-vs-branch.summary.json --out-csv sctid-vs-branch.csv
```

`umls_join_review.py` does not regenerate `umls-join-review.csv`; it lists the flagged xrefs the CSV
does not cover, to be judged (see "Reviewing the joins"). The per-row clique-diff CSVs
(2–3 MB each) are not committed; regenerate them with the `babel-clique-diff` commands. Run the
block in bash: zsh does not split `$files` into four file names.

To replay over an older build's intermediates rather than a fresh `uv run snakemake anatomy`, first
rebuild any ids file whose selection has changed since that build, or the counts are that build's
rather than the current code's. `ids/UMLS` is the one that has: rebuild it from the same build's
UMLS downloads with the current `write_umls_ids()`. If the intermediates are linked in from another
checkout, replace the link with a file first, so the other checkout's copy is left alone:

```bash
uv run python -c 'from src.createcompendia import anatomy; anatomy.write_umls_ids(
    "babel_downloads/UMLS/MRSTY.RRF", "babel_outputs/intermediate/anatomy/ids/UMLS",
    umls_labels="babel_downloads/UMLS/labels",
    mesh_ownership="babel_outputs/intermediate/umls/mesh_ownership.tsv")'
```
