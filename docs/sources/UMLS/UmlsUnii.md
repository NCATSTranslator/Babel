# Linking a UMLS CUI to its UNII

A UNII with no structure (a biologic, polymer, oligonucleotide or mixture) had no link to its UMLS
CUI. UniChem matches on structure only, and the chemical UMLS concord reads MeSH, DrugBank and
RxNorm atoms. So the CUI and the UNII sat in separate cliques under the same name:
[`UMLS:C0070203`](https://uts.nlm.nih.gov/uts/umls/concept/C0070203) "pectin" and
`UNII:89NA02M4RX` "PECTIN". A UNII that has a structure was no better off when its CUI had none of
those mappings: `UMLS:C0282378` "warfarin potassium" was apart from `UNII:I47IU4FOCO`
([#466](https://github.com/NCATSTranslator/Babel/issues/466)).

`chemicals.build_umls_unii_relationships()` (`rule get_chemical_umls_unii_relationships`) writes
`chemicals/concords/UMLS_UNII` from two links that UMLS and FDA assert themselves:

- **SPL substance atoms.** An `SAB=MTHSPL`, `TTY=SU` atom's code is the substance's UNII.
- **NCIt.** An `SAB=NCI`, `TTY=PT` atom's code is an NCIt concept, and the FDA UNII record
  (`Latest_UNII_Records.txt`, column `NCIT`) names the NCIt concept of the same substance.

## Which atoms, and why

Tabulated over all of UMLS 2026AA (English atoms):

| MTHSPL term type | code | atoms | usable |
|---|---|---:|---|
| `DP`, `MTH_RXN_DP` (drug product) | SPL set id | 189,854 | no: a product, not a substance |
| `SU` (substance) | a UNII | 23,452 | yes |
| `SU` | `NOCODE` | 518 | no |
| `SU` | anything else | 20 | no: not in the UNII records |

For NCIt, only the preferred term is usable. Every NCIt code has exactly one `PT` atom (200,820
codes, 200,820 atoms), but `SY` and `BN` atoms put one code on many CUIs: NCIt `C422`
"Dexamethasone" reaches 62 CUIs through brand names such as "Decadron" and "Baycadron", which UMLS
keeps as separate concepts. Joining on every NCI atom linked `UNII:7S5I7G3JQL` to all 62.

## The guards

A concord pair is an equivalence, and glom() is transitive, so each of these exists to stop a pair
joining cliques that should stay apart:

1. **One-to-one over both routes together.** A pair is written only when the CUI reaches exactly one
   UNII and the UNII is reached by exactly one CUI. `UMLS:C0972333` "vardenafil hydrochloride"
   reaches the trihydrate's UNII through SPL and the anhydrous UNII through NCIt; writing both would
   join the two forms through the CUI. The count is taken before the ids-file filters, so an
   ambiguity involving a CUI or UNII outside chemicals still counts.
2. **Only CUIs in `chemicals/ids/UMLS` and UNIIs in `chemicals/ids/UNII`.** `write_unii_ids()`
   leaves out whole organisms, and a concord alone can put a CURIE into a compendium.
3. **Last in `chemical_concords`.** glom() applies concords in order, so every older link is made
   first and a `UMLS_UNII` pair can only join what they left apart.
4. **No join of two UNII-holding cliques.** Guard 1 sees only the two new routes, not a UNII the
   CUI's clique already holds through an older concord (a MeSH descriptor's or DrugBank record's
   UNII). `build_untyped_compendia()` therefore applies this file through
   `chemicals.glom_without_joining_two()`, one pair at a time, refusing a pair whose two cliques
   both already hold a UNII. Only the cliques glom() has built can answer that, since it is
   transitive. A CUI whose clique holds no UNII may still join a clique an older concord gave two;
   refusing those too (adding UNII to `unique_prefixes` for this file) would undo links the concord
   exists to make.
5. **glom()'s INCHIKEY guard**, unchanged: a pair between two cliques that each carry a structure is
   refused.

## Measured against 2026jul22

[`umls-unii/2026jul22.md`](umls-unii/2026jul22.md), from `umls-unii/scripts/replay_umls_unii.py`,
runs the production function and judges each pair against the build's finished cliques, applying
the pairs in order as the build does. Of 32,733 candidate pairs, 20,453 are written; guard 1 drops
1,976 and guard 2 drops 10,304.

| effect of a written pair | pairs |
|---|---:|
| already in one clique | 9,615 |
| merges cliques | 10,314 |
| refused: both cliques already hold a UNII (guard 4) | 231 |
| refused by the INCHIKEY guard | 293 |

This counts 363 merges too many. 2026jul22 was built before CUIs followed their MeSH descriptors, so
403 of the pairs have a CUI that no chemical clique held, and the replay takes each for a merge. In
340 of them the CUI's own MeSH and DrugBank links already lead to the UNII's clique, as for
`UMLS:C2716826` "taspoglutide", and a guard refuses 23. So the concord itself makes 9,951 merges
([`2026jul22-neighbourhoods.md`](umls-unii/2026jul22-neighbourhoods.md), "CUIs new to chemicals").

Guard 4 refuses 189 pairs the INCHIKEY guard would have refused anyway, and 42 that would have
merged two FDA substances: an unspecified form and a specific one (`UNII:F94OW58Y8V` "AZITHROMYCIN,
UNSPECIFIED FORM" into the clique of `UNII:J2KLZ20U1M` "AZITHROMYCIN ANHYDROUS"), a salt and its
base ("SERACTIDE ACETATE" and "SERACTIDE"), a racemate and one enantiomer ("ARABINOSE, DL-" and
"ARABINOSE, L-").

The 10,314 merging pairs form 10,312 groups: 10,310 join two cliques and 2 join three. The largest
resulting clique has 130 identifiers. 2,515 groups have no structure on either side, and 7,797
attach a structureless clique to one with a structure. 9,173 of the merging pairs have the same name
once case and punctuation are removed.

[`umls-unii/2026jul22-merges-top-200.csv`](umls-unii/2026jul22-merges-top-200.csv) lists the pairs
most likely to be wrong, ranked: the three-clique groups, then pairs whose names differ. What that
review shows:

- Each of the two three-clique groups joins two CUIs that hold no UNII to one clique that already
  holds two forms of a substance: "DEFIBROTIDE (BOVINE)" and "DEFIBROTIDE SODIUM" share a clique in
  the build, as do the unspecified and anhydrous forms of dexamethasone acetate. The concord extends
  an existing blur; it does not start one.
- Guard 4 stops a blur from spreading. The clique of
  [`CHEBI:27594`](http://purl.obolibrary.org/obo/CHEBI_27594) "carbon atom" already holds the CUIs
  for diamond and graphite; the diamond pair joins `UNII:6GRV67N0U2` "DIAMOND" to it, and the
  graphite pair is then refused, because the clique now holds a UNII. Which of the two joins depends
  on concord order, which is sorted. `UMLS:C0675992` "ginsenoside compound K" sits in the clique of
  `UNII:A9RLM212CY` "CHLORDANE" in the build, an error that predates the concord; its pair is
  refused for the same reason. [#1369](https://github.com/NCATSTranslator/Babel/pull/1369) has since
  removed that error, so builds after 2026jul22 should join the pair.
- Many name differences are unspecified against specific forms ("zinc sulfate" and "ZINC SULFATE,
  UNSPECIFIED FORM") or UMLS groupings looser than FDA's ("cellulose" and ".ALPHA.-CELLULOSE").

The replay judges each pair against cliques built without the concord, and `Drug.txt` and
`Food.txt` carry no INCHIKEY, so their cliques count as structureless. Confirm with
`babel-clique-diff` after the first build.

## What the replay over finished cliques can't show

[`umls-unii/2026jul22-neighbourhoods.md`](umls-unii/2026jul22-neighbourhoods.md), from
`umls-unii/scripts/replay_neighbourhoods.py`, reruns the pipeline's own glom and typing around the
pairs where something is out of the first replay's sight. Besides the 403 CUIs above:

- **A UNII can end in a `biolink:Polypeptide` clique.** A CUI's MeSH descriptor can make the clique
  a Polypeptide, the one chemical output class Biolink doesn't register UNII for, so
  `write_compendium()` would drop the UNII. The concord moves five UNIIs there that normalize alone
  without it, such as `UNII:5Y9QQM372Q` "MENOTROPINS". `config.yaml:
  chemical_extra_prefixes_by_biolink_class` keeps UNII for that class for this reason.
- **ChEBI polymers no longer carry their repeat unit's structure**
  ([#1395](https://github.com/NCATSTranslator/Babel/pull/1395)), which 2026jul22's cliques still
  do. That changes the outcome of two pairs, both from refused to merged:
  `UNII:I355QGZ19A` ".ALPHA.-CELLULOSE" and `UNII:532B59J990` "POLYVINYL ALCOHOL, UNSPECIFIED" join
  the CUIs for cellulose and polyvinyl alcohol.

The concord's writer raises if the UNII records have no `NCIT` column, or if either source links no
CUI to a UNII. Without one route, guard 1 can't see that route's ambiguities, so the other route
would write pairs it should refuse.

## What it does not link

- A CUI another pipeline claims. 5,901 candidate pairs have a CUI outside `chemicals/ids/UMLS`,
  mostly T116 "Amino Acid, Peptide, or Protein" CUIs in protein.
- An organism UNII (4,403 pairs).
- ChEMBL and GtoPdb records of the same biologics, which neither UMLS nor the UNII records name.
