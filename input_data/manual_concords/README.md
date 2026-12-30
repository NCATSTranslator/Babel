# Manual concords

The files here hand Babel links that no source it ingests supplies. Each is read by different code,
and they do different things, so check which one you are editing:

| File               | Read by                                                       | Effect                                                                  |
| ------------------ | ------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `drugchemical.tsv` | `build_conflation()` in `src/createcompendia/drugchemical.py` | Puts two chemical cliques in one DrugChemical conflation; no clique changes |
| `disease.txt`      | `rule disease_manual_concord` in `src/snakefiles/diseasephenotype.snakefile` | A concord that `glom()` applies like any other: it merges disease cliques |
| `chemical_role.txt` | `rule chemical_role_manual_concord` in `src/snakefiles/chemical_role.snakefile` | The same for chemical roles: it merges cliques of `ChemicalRole.txt` |

## Before adding a row to any of these files

- **Look up each CURIE's clique in a finished build first** — the DuckDB `Edge` table, or Node
  Normalization with conflation off — never in the concords (root `AGENTS.md`, "Debugging"). A row
  acts on whole cliques, so what else those cliques hold is what you are really adding.
- **Compare how each vocabulary uses the two terms, not only how it defines them.** Definitions are
  often copied from one vocabulary to another, so matching text can hide a difference, and a term
  can be used more broadly than its definition says. For a class, check what each vocabulary puts in
  it. ChEBI's and MeSH's definitions of NSAIDs both name cyclooxygenase, but what showed that the
  two match is that both also include drugs that don't inhibit it
  ([#1618](https://github.com/NCATSTranslator/Babel/issues/1618)).
- **Record why the row exists, where it was reported, and what would make it redundant.** A manual
  row stands in for a link a source should supply, so say what would supply it. Each file has its
  own place for this; see its section below.
- **Name issues and PRs unambiguously.** Rows here come from both the `TranslatorSRI` and
  `NCATSTranslator` organizations, so a bare `#N` is ambiguous: in a `disease.txt` or
  `chemical_role.txt` comment or a `drugchemical.tsv` note write `owner/repo#N` or the full URL, and
  in `drugchemical.tsv`'s `url` column always the full URL. The exception is a report in
  Translator's private Feedback tracker: write "Translator Feedback report N", without the tracker's
  address ([`docs/FeedbackTriage.md`](../../docs/FeedbackTriage.md), "Rules that come with the
  reports").

## `drugchemical.tsv`

`build_conflation()` reads it with `csv.DictReader` (`csv.excel_tab`: tab-separated, with a header
row) and groups by `subject` and `object` alone. The columns are `subject`, `predicate`, `object`,
`notes` and `url`.

- **Each row joins two whole cliques, not two CURIEs.** Both CURIEs are normalized to their clique
  leaders first, so every other member of either clique joins the conflation too.
- **A row can be skipped, and only the warning says so.** It is counted in the conflation
  metadata's `count_concords_skipped` and logged on every build when:
  - either CURIE is in no chemical compendium (it may have been retyped, say as a protein): the
    whole row is skipped, not just that CURIE;
  - both CURIEs are already in the same clique, so the row normalizes to a self-pair.
- **A row can also lose to another concord without any warning.** `build_conflation()` hands
  `glom()` the RxNorm and UMLS pairs first, then the manual rows, then the PubChem–RxNorm pairs,
  restricted by `drugchemical_unique_prefixes` in `config.yaml` (`INCHIKEY`). A pair whose merge
  would put two different `INCHIKEY` clique leaders in one conflation is dropped, so a manual row
  loses to an RxNorm or UMLS pair that got there first, and wins over a PubChem one.
- **A row doesn't choose which clique leads the conflation, so check that the right one will.** The
  leader gives the group its identifier and, in name lookup, its preferred name.
  `build_conflation()` picks it by the prefix of each clique's preferred CURIE, in the Biolink
  Model's prefix order for `ChemicalEntity` (`CHEBI` comes before `UNII`), then by lowest
  information content, then by largest clique. Which side of the row is the subject makes no
  difference. So a drug whose clique has no `CHEBI` CURIE loses to a vaguer record that has one.
  That is why cyclosporin D has no row: it would put the stereo-unspecified `CHEBI:201420` ahead of
  the drug, `UNII:8ZD3I5M2HF` ([#1232](https://github.com/NCATSTranslator/Babel/issues/1232)).
  Between two `CHEBI` cliques the information content decides, and it can be close: the conjugate
  base N-acetyl-L-cysteinate (`CHEBI:78236`) is a little more general than the drug,
  N-acetyl-L-cysteine (`CHEBI:28939`), in 2026jul22's `icRDF.tsv`, so a row joining them would serve
  the drug as its anion, and there is none
  ([#1186](https://github.com/NCATSTranslator/Babel/issues/1186)).
- **To see what a row does before a build**, replay `build_conflation()` over a finished one with
  [`docs/conflation/manual-rows/`](../../docs/conflation/manual-rows/README.md). It says which rows
  are skipped and why, and which clique leads each group.
- **Pin each identifier you need with its own row**, paired with a CURIE from the *other* clique.
  One that reaches the conflation only through a clique it happens to share today drops out when
  that clique is fixed. A row that repeats an existing cross-clique pair after normalization
  changes no grouping, so that kind of pin costs nothing; a row pairing two members of the same
  clique is a self-pair, skipped with a warning until the clique splits.
- **The predicate doesn't affect grouping**, but it is counted into the conflation metadata. Use
  `skos:exactMatch` only for the same substance, and `skos:closeMatch` or `skos:relatedMatch` for
  similar ones (a hydrate and its parent, an animal insulin and human insulin). Use
  `skos:narrowMatch` when the object is a more specific form of the subject (human insulin and one
  branded insulin glargine product), and `skos:broadMatch` the other way round.
- **`notes` says why the row exists; `url` links where it was reported.** Separate several links
  with `||`, as existing rows do.
- **Keep tabs and line breaks out of a note**: either one splits the row unless the note is
  quoted, and a split row loses its `url` without any error. Quote a note containing `"` with
  straight quotes doubled (`"Insulin and ""Insulin aspart"""`); a curly quote is not a CSV quote
  and needs no escaping.
- **Keep the file's CRLF line endings**, so an edit doesn't rewrite every line.

## `disease.txt`

`rule disease_manual_concord` drops blank lines and lines starting with `#`, checks every other line
with `parse_concord_line()` (three tab-separated, non-empty, unpadded columns), and writes it to the
`disease/concords/Manual` concord. `build_compendium()` in `src/createcompendia/diseasephenotype.py`
then reads it like every other disease concord.

- **The reason goes in a `#` comment above the row.** There are no notes column and no trailing
  comments; group related rows under a heading comment, as the file already does.
- **The predicate is ignored.** Every row is an equivalence to `glom()`, so `oio:closeMatch` merges
  two cliques exactly as `xref` does.
- **Merges are transitive.** A row joins the two cliques its CURIEs are in, and everything already
  in them.
- **A row that would put two CURIEs of a restricted prefix in one clique is silently skipped.**
  `disease_unique_prefixes` in `config.yaml` restricts `MONDO`, `HP` and `MP`, and `glom()` drops
  any pair whose merge would hold two of the same one. You can't merge two MONDO terms here; if two
  cliques that each hold one should be one, that is a MONDO issue.
- **Concord order decides which pair wins.** `glom()` applies the concords in `disease_concords`
  order, and `Manual` comes after `HP`, `MP`, `MONDO`, `MONDO_GARD`, `UMLS`, `DOID` and `EFO` but
  before the two label-match concords, `EFO_label` and `GARD_label`. So a manual row loses to an
  earlier source that already put a different MONDO, HP or MP term in either clique, and once
  applied it can block a later label-match pair that would bring in a second one. Neither shows up
  as a warning. A manual row naming an EFO disease class also keeps `EFO_label` from matching it.
- **A CURIE whose prefix Biolink doesn't register for the clique's class is dropped from the
  output**, but only by `write_compendium()`, after it has already merged cliques in `glom()`. So
  the row's merge happens and the CURIE itself is missing from `Disease.txt` or
  `PhenotypicFeature.txt`, unless its prefix is in `disease_extra_prefixes_by_biolink_class` in
  `config.yaml`. Check with `get_biolink_model_toolkit(version).get_element(<class>).id_prefixes`
  (root `AGENTS.md`, "Biolink Model Usage").
- **A clique needs a typed member to be written at all.** `classify_disease_clique()` types a
  clique from its MONDO, then HP, then MP term, and otherwise by a vote over the members that
  appear in a disease ids file. A clique with none of those is dropped with a warning, so a row
  pairing two CURIEs that no ids file lists, and that join no typed clique, does nothing.
- **A pair naming a UMLS CUI that another pipeline owns is dropped** (root `AGENTS.md`, "A UMLS CUI
  follows its MeSH descriptor"). Check the build's `intermediate/umls/mesh_ownership.tsv` before
  pairing a CUI.
- **HP and MP never share a clique.** `split_mutually_exclusive_cliques()` runs once all concords
  are applied and peels MP out of any clique that also holds HP.
- To see what a row does before a build, replay `build_compendium()` over a finished build's
  `intermediate/` (`docs/sources/AGENTS.md`, "Replaying a pipeline function beats rebuilding").

## `chemical_role.txt`

It has the format of `disease.txt`: three tab-separated columns, with the reason in a `#` comment
above the row. `build_manual_relationships()` in `src/createcompendia/chemical_role.py` writes it to
the `chemical_role/concords/Manual` concord. Merges are transitive and the predicate is ignored, as
for disease, but two things differ:

- **Both CURIEs must be chemical roles**, that is, in one of chemical role's ids files (`CHEBI`,
  `MESH` or `UMLS`), or one of the MeSH descriptors in `chemical_role.MESH_ROLES_OUTSIDE_D27`, which
  are in no ids file. The build fails on any other, because the row would put a chemical in
  `ChemicalRole.txt` as well as its own compendium.
- **A row here wins over the sources.** `chemical_role_unique_prefixes` in `config.yaml` allows one
  ChEBI, one MeSH and one UMLS identifier per clique, and `Manual` comes first in
  `chemical_role_concords`. So if Wikidata pairs the same MeSH descriptor with another ChEBI role,
  the row decides which one it joins. It also means a row can't add a second UMLS concept to a role
  that has one ([#1573](https://github.com/NCATSTranslator/Babel/issues/1573)): the row would take
  the place of the concept that is there.

A build doesn't say when Wikidata changes under a row. If Wikidata links the same two identifiers
again, the row changes nothing and can be deleted. If it links either one to something else, the row
still wins and Wikidata's pair is dropped without a warning, even when Wikidata is right. So the
network test `test_manual_rows_are_still_needed` (`tests/createcompendia/test_chemical_role.py`),
which runs weekly, compares every row with Wikidata and fails in both cases. If you review a pair
and the row is still right, add the pair to `OVERRULED_WIKIDATA_PAIRS` there and say why.
