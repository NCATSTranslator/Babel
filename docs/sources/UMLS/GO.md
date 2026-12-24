# GO atoms in UMLS

GO has no UMLS cross-references of its own: none in `go.obo`, no `umls2go` in external2go, none in
Biomappings. So the GO atoms that UMLS keeps in `MRCONSO.RRF` are Babel's only source of UMLS-GO
mappings, and they also become UMLS labels and synonyms. This page starts with a summary of where
GO atoms go, and then records what each choice in `src/datahandlers/umls.py` does to a real build.

[`GO/scripts/go_atoms_report.py`](GO/scripts/go_atoms_report.py) regenerates every number below from
MRCONSO and a finished build's `intermediate/` directory. It writes
[`GO/go_atoms_report.json`](GO/go_atoms_report.json) and
[`GO/fallback_joins.tsv`](GO/fallback_joins.tsv) from the 2026AA MRCONSO, the 2026jul22
intermediates, and GO labels and UberGraph synonyms downloaded on 2026-11-18. The synonym counts
depend on those GO names; the clique counts don't. The full command is in the script's docstring.

Those GO names include deprecated terms', as 2026jul22's did. The labels and synonyms downloads now
leave them out ([`UberGraph/README.md`](../UberGraph/README.md)), so a rerun gives slightly
different synonym counts: a string that only a deprecated GO term has counts as "not a current GO
name". With the terms deprecated on 2026-12-22 taken out of the same files (`--deprecated
babel_downloads/common/ubergraph/deprecated`), the shipped rule still
drops 168 and 18 strings, but it keeps 31 wrong-term strings rather than 43, and dropping every GO
atom would remove 3,420 strings that are no longer GO names rather than 2,860.

## Summary

A GO atom is one GO name that UMLS files under a CUI, with the GO code of the term it came from and
a term type: `PT` for GO's preferred term, `MTH_PT` where NLM changed that name, and `SY`, `ET` and
others for synonyms and entry terms. Babel uses GO atoms in two separate ways: as mappings that can
put a CUI in a GO term's clique, and as names for the CUI.

### As mappings: two pipelines

Only the process/activity and anatomy pipelines turn GO atoms into UMLS-GO concord pairs, each with
its own `umls.build_sets()` call. No other pipeline reads them.

| | Process/activity | Anatomy |
| --- | --- | --- |
| CUIs it pairs | its `ids/UMLS`: Molecular Function, and Physiologic, Organism, Organ or Tissue, Cell and Genetic Function | its `ids/UMLS`: the anatomy semantic types, including Cell Component |
| GO atoms it takes | `PT` and `MTH_PT` only (`GO_PREFERRED_TTYS`) | every GO atom |
| GO terms it can join | its `ids/GO`: descendants of [`GO:0007165`](http://purl.obolibrary.org/obo/GO_0007165) "signal transduction", [`GO:0008150`](http://purl.obolibrary.org/obo/GO_0008150) "biological_process" and [`GO:0003674`](http://purl.obolibrary.org/obo/GO_0003674) "molecular_function" | its `ids/GO`: descendants of [`GO:0005575`](http://purl.obolibrary.org/obo/GO_0005575) "cellular_component" |
| Biolink type of a joined CUI | the GO term's: `Pathway` (under signal transduction), else `BiologicalProcess` or `MolecularActivity` | `CellularComponent` |
| Output | `Pathway.txt`, `BiologicalProcess.txt`, `MolecularActivity.txt` | `CellularComponent.txt` |

A GO atom becomes a pair, and the pair a join, only if it gets past each of these steps in turn:

1. **The CUI is in the pipeline's `ids/UMLS`.** `build_sets()` writes no pair for any other CUI.
2. **The term type is acceptable.** Process takes only `PT` and `MTH_PT`; anatomy takes every term
   type ([below](#which-go-atoms-map-a-cui-to-a-go-term)).
3. **Both CURIEs are already in a clique.** Each pipeline's concord pair filter drops a UMLS-GO pair
   unless its CUI and GO term are already in the clique state, from an ids file or an earlier
   concord. This rejects obsolete GO terms, which UMLS still carries, and GO terms from the other
   pipeline's branch of GO. Anatomy's filter also drops a pair that names a CUI another pipeline
   owns through MeSH (see `docs/sources/UMLS/CuiFollowsMesh.md`), or that is listed in
   `input_data/anatomy_badxrefs.txt`.
4. **The pair survives the overused-xref filter**, which runs over each concord file after step 3
   ([duplicates, below](#how-duplicates-are-handled)).
5. **The merge doesn't put a second GO term in the clique.** GO is in both `process_unique_prefixes`
   and `anatomy_unique_prefixes`, so `glom()` refuses such a merge.

A CUI that joins a GO term takes the GO term's Biolink type, because both pipelines type a clique by
its GO term before anything else. For `Pathway` that needs an exemption, since Biolink does not
register `UMLS` for that class ([below](#cuis-in-pathway-cliques)). A CUI that joins no GO term
keeps the type of its semantic type: in process it is a clique of its own; in anatomy it may still
join other identifiers through MeSH, SNOMED CT, NCIT or FMA. A CUI outside both pipelines'
`ids/UMLS` reaches no GO clique, whatever GO atoms it has: another pipeline claims it, or leftover
UMLS writes it to `compendia/umls.txt` (`docs/sources/UMLS/Leftover.md`).

### As names: every CUI

`pull_umls()` reads every GO atom of every CUI, whichever pipeline claims the CUI (if any), and
writes UMLS labels and synonyms that go with the CUI into whatever clique it ends up in:

- **Label:** the highest-ranked atom in `input_data/umls_precedence.txt`, which ranks GO's `PT`
  above every other GO term type.
- **Synonyms:** every atom, except a GO atom whose GO code is not one of the CUI's own `PT`/`MTH_PT`
  codes (`umls.is_other_go_term_atom()`). Those are another GO term's names
  ([below](#which-go-atoms-become-umls-synonyms)).

### How duplicates are handled

- **One GO term in several CUIs.** UMLS often files a GO term's entry terms in CUIs of their own, so
  taking every atom maps one GO term to several CUIs. Process takes only preferred terms, which
  avoids most of these. When a GO term still has pairs to more than one CUI, the overused-xref
  filter drops all of them in both pipelines, so none of those CUIs joins that GO term.
- **One CUI with several GO terms.** Process runs the overused-xref filter both ways
  (`bothways=True`), so it also drops every pair of a CUI that pairs with more than one GO term.
  Anatomy doesn't, so there the unique-prefix rule lets the CUI join whichever GO term `glom()`
  reaches first, and refuses the rest. That depends on concord order: see the Golgi example
  [below](#not-changed-anatomy).
- **One string from both GO and UMLS.** A CUI in a GO clique often carries the GO term's own names,
  which GO's synonyms (from UberGraph) also supply. `write_compendium()` deduplicates each clique's
  synonyms by exact string, so these appear once. A GO atom that names a different GO term isn't
  a duplicate but a wrong name, and `is_other_go_term_atom()` keeps it out.

### At a glance (2026AA MRCONSO, 2026jul22)

- 59,071 CUIs have at least one GO atom.
- 35,846 of them end up in a clique with a GO term, in process or anatomy. If process took every GO
  atom, 26,407 would.
- Process's UMLS-GO concord has 34,987 pairs (53,274 if it took every GO atom).
- 540 of the CUIs that process joins are in a `Pathway` clique (379 if it took every GO atom).
- The synonym rule drops 168 strings from CUIs that join a GO clique and 18 from CUIs that don't.

## Which GO atoms map a CUI to a GO term

UMLS keeps each GO synonym atom under the GO code of the term it came from, but often files it in a
different CUI from the GO term's `PT`. For example, the `PT` of
[`GO:0045943`](http://purl.obolibrary.org/obo/GO_0045943) "positive regulation of transcription by
RNA polymerase I" is in `C1158785`, while its entry term "activation of transcription from RNA
polymerase I promoter" is a CUI of its own, `C2249862`. Taking every atom maps one GO term to
several CUIs, and the process/activity pipeline's overused-xref filter then drops every pair for
that GO term.

So the process/activity concord (`build_process_umls_relationships()`) passes
`acceptable_ttys={**DEFAULT_ACCEPTABLE_TTYS, "GO": GO_PREFERRED_TTYS}` to `umls.build_sets()`, which
keeps only the GO `PT` and `MTH_PT` atoms. Replayed over 2026jul22, this raises the number of CUIs
with GO atoms that end up in a clique with a GO term from 26,407 to 35,846. Both counts include
anatomy's GO cliques, which this change leaves as they were.

### Considered and rejected: falling back to synonym atoms

Restricting to preferred terms loses the GO terms whose `PT` is in a CUI outside the process
semantic types, but which also have a `SY` or `ET` atom in a process CUI. Falling back to those
atoms would add 172 pairs, and 61 of them would put the CUI in a process clique with that GO term;
[`GO/fallback_joins.tsv`](GO/fallback_joins.tsv) lists all 61. About a dozen are close synonyms
("maintenance of nucleus localization" for
[`GO:0051658`](http://purl.obolibrary.org/obo/GO_0051658) "maintenance of nucleus location"). Most
are narrower entry terms, and some are wrong:

- `C3272179` "inhibition of synapse assembly" →
  [`GO:0051964`](http://purl.obolibrary.org/obo/GO_0051964) "negative regulation of synapse
  assembly"
- `C2611850` "regulation of circadian rhythm phase" →
  [`GO:0009649`](http://purl.obolibrary.org/obo/GO_0009649) "entrainment of circadian clock"
- `C3820501` "growth cone collapse" → [`GO:0070571`](http://purl.obolibrary.org/obo/GO_0070571)
  "negative regulation of neuron projection regeneration"
- `C3155173` "phase II metabolism" → [`GO:0051923`](http://purl.obolibrary.org/obo/GO_0051923)
  "sulfation"
- `C1149576` "Gram-negative antibacterial peptide activity", a molecular function →
  [`GO:0050829`](http://purl.obolibrary.org/obo/GO_0050829) "defense response to Gram-negative
  bacterium"

A fallback by term type can't tell the close synonyms from the wrong ones, so these CUIs stay as
UMLS cliques of their own. Keeping the good ones would take a reviewed list of pairs.

### Not changed: anatomy

Anatomy (cellular component) uses the same `build_sets()` with the default `acceptable_ttys`, so it
still takes every GO atom. There, CUIs also link to MESH, SNOMEDCT, NCIT and FMA, so restricting GO
would add mappings that join existing cliques, and the ones reviewed so far need work first:

- [`GO:0005634`](http://purl.obolibrary.org/obo/GO_0005634) "nucleus" would join a clique that
  already wrongly merges [`UBERON:0000125`](http://purl.obolibrary.org/obo/UBERON_0000125) "neural
  nucleus".
- One CUI holds the `PT`s of both Golgi stack and Golgi cisterna, so which one merges depends on
  order.
- Cell projection membrane maps to the MeSH term for cell surface extensions.

Switching anatomy over is tracked in
[#1137](https://github.com/NCATSTranslator/Babel/issues/1137), which lists every join it would make
and the CUIs that carry more than one GO preferred term.

### CUIs in Pathway cliques

Process types a GO term under [`GO:0007165`](http://purl.obolibrary.org/obo/GO_0007165) "signal
transduction" as `biolink:Pathway`, and a CUI that joins one takes that type. Biolink 4.4.3
registers `UMLS` for `biolink:BiologicalProcess` and `biolink:MolecularActivity` but not for
`biolink:Pathway`, and `write_compendium()` drops a prefix that the clique's class doesn't register.
So `config.yaml: process_extra_prefixes_by_biolink_class` allows `UMLS` for `Pathway` only, and
`build_compendia()` passes it to `Pathway.txt` alone.

Before that entry these CUIs left the process compendia after the join had been made. In 2026jul22,
379 CUIs were dropped from `Pathway.txt` and written by leftover UMLS to `compendia/umls.txt` as
cliques of their own, apart from their GO terms: `UMLS:C0600431` "Calcium Signaling" was a
`biolink:PhysiologicalProcess` clique, and
[`GO:0019722`](http://purl.obolibrary.org/obo/GO_0019722) "calcium-mediated signaling" a `Pathway`
clique with no other member. Those 379 were everything in that build's
`reports/process_completeness.txt`. Taking only preferred terms raises the number of CUIs in
`Pathway` cliques to 540, so without the entry 161 more would have left
([#1285](https://github.com/NCATSTranslator/Babel/issues/1285)). The report gives both counts under
"CUIs in a process clique with GO, by the clique's Biolink type".

The entry is temporary. [#1286](https://github.com/NCATSTranslator/Babel/issues/1286) asks the
Biolink Model to register `UMLS` for `biolink:Pathway`, and a `network`-marked test in
`tests/createcompendia/test_processactivitypathway.py` fails once it does.

## Which GO atoms become UMLS synonyms

`pull_umls()` still uses GO atoms for labels, because many process CUIs have no other source. For
synonyms, it skips a GO atom whose GO code is not one of the CUI's own preferred-term
(`PT`/`MTH_PT`) codes. UMLS often files another GO term's entry terms under a CUI, and they would
become synonyms of the wrong clique: `C1152464` "cardiolipin synthase activity"
([`GO:0008808`](http://purl.obolibrary.org/obo/GO_0008808)) carries "cardiolipin synthase" from both
[`GO:0043337`](http://purl.obolibrary.org/obo/GO_0043337) "cardiolipin synthase (CMP-forming)
activity" and [`GO:0090483`](http://purl.obolibrary.org/obo/GO_0090483)
"phosphatidylglycerol-phosphatidylethanolamine phosphatidyltransferase activity". A CUI with no GO
preferred term, like `C2249862`, keeps all its GO atoms, since those are its own names. The rule is
`umls.is_other_go_term_atom()`, which the report script imports.

### What the rule drops

Against 2026jul22, the rule drops 168 strings from CUIs that join a GO clique, and 18 from CUIs that
don't. Of the 168:

- 163 are names of a different GO term.
- 4 already name the clique's own GO term. They are on CUIs that did join their own GO term, but
  UMLS files those strings under another GO code as well. The report lists them.
- 1 is no GO term's name any more: `C1622121` joins
  [`GO:0071685`](http://purl.obolibrary.org/obo/GO_0071685) "NADH dehydrogenase complex
  (plastoquinone)" and loses the `MTH_ET` "NADH:plastoquinone reductase complex location", which
  UMLS files under [`GO:0030964`](http://purl.obolibrary.org/obo/GO_0030964) "NADH dehydrogenase
  complex".

### What the rule keeps

CUIs that join a GO clique carry 206 strings that name a different GO term. The rule drops 163 of
them and keeps the other 43, because MRCONSO alone can't identify them:

- 21 are on CUIs with more than one GO preferred term. All of those terms count as the CUI's own,
  but it can join only one of them. For example, `C0021721` "Intercellular Junctions" joins
  [`GO:0030054`](http://purl.obolibrary.org/obo/GO_0030054) "cell junction" and keeps "cell-cell
  junction". Most of these CUIs are in anatomy, where
  [#1137](https://github.com/NCATSTranslator/Babel/issues/1137) covers them.
- 22 are filed under the CUI's own GO code, but current GO gives that name only to another term.
  Catching them would need GO's current names in `pull_umls()`, which reads only MRCONSO.

### What the rule assumes

The rule assumes that a CUI joins a GO term it has a preferred-term atom for. The process concord
guarantees this, but anatomy's concord still takes every GO atom, so an anatomy CUI could join a GO
term through an entry term alone. It would then lose that term's names and keep the names of its own
preferred term. No CUI does this in 2026jul22: the report lists any under "CUIs in a GO clique with
none of their GO preferred terms", and that list is empty. Rerun the report before switching anatomy
over ([#1137](https://github.com/NCATSTranslator/Babel/issues/1137)).

Labels need no such check. `input_data/umls_precedence.txt` ranks GO's `PT` above every other GO
term type, so a CUI with a GO preferred term never takes its label from an atom this rule skips. The
report confirms this: 0 such CUIs.

### Considered and rejected: dropping every GO atom

GO's own synonyms reach a clique from UberGraph (`common/ubergraph/synonyms.jsonl`), so dropping
every GO atom from UMLS synonyms looks harmless. It only is for CUIs that end up in a GO clique, and
`pull_umls()` runs long before anyone knows which those are. Against 2026jul22, dropping every GO
atom removes 40,399 strings from CUIs that never join a GO clique: leftover CUIs, CUIs whose GO term
is obsolete, CUIs whose pair the overuse filter dropped. For many of those CUIs, those strings are
their only names. On CUIs that do join, it removes only 206 wrong-term strings and 2,860 strings
that are no longer GO names; the other 102,642 were already names of that GO term.
