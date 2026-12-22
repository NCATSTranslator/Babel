# Babel Conflation

Babel is designed to produce cliques of *identical* identifiers, but our users would sometimes like
to combine identifiers that are similar in some other way. Babel generates "conflations" to support
this.

For "these identifiers used to be conflated and now aren't" in the DrugChemical conflation, see
[`docs/conflation/drugchemical-exclusions/`](conflation/drugchemical-exclusions/), which also
describes the exclusion report (`reports/drugchemical/excluded_pairs.tsv.gz`) that records why
each pair of identifiers was dropped.

Babel currently generates three conflations:

1. GeneProtein conflates gene with the protein transcribed from it.
   The gene identifier will always be returned. A protein that UniProtKB maps to more than one
   gene is left out; see [GeneProtein](#geneprotein) below.
2. DrugChemical conflates drugs with their active ingredients as a chemical. For each conflation,
   the identifiers are arranged in order of (1) preferred prefix order for the
   [ChemicalEntity Biolink type](https://biolink.github.io/biolink-model/ChemicalEntity/#valid-id-prefixes),
   followed by (2) within each prefix group: lower information content first, larger cliques first,
   and finally from the numerically smallest suffix to the numerically largest suffix.
   `input_data/manual_concords/drugchemical.tsv` adds pairs no source links; how to write a row is
   in [`input_data/manual_concords/README.md`](../input_data/manual_concords/README.md).
3. ChemicalParent conflates chemicals that are one parent compound in different forms: charge
   (protonation) states, such as valproic acid and valproate, and salts and hydrates, such as
   fluoxetine hydrochloride. See [ChemicalParent](#chemicalparent) below.

## GeneProtein

GeneProtein joins an `NCBIGene:` gene clique to the `UniProtKB:` protein cliques that UniProtKB
says it encodes. The pairs come from the `GeneID` rows of UniProtKB's `idmapping.dat`
(`build_uniprotkb_ncbigene_relationships()` in `src/createcompendia/geneprotein.py`). Each
conflation is one gene and any number of proteins: a gene with a Swiss-Prot entry often has several
TrEMBL entries as well, and all of them join it. The gene's preferred identifier leads the
conflation, which is why the gene identifier is always the one returned.

A protein that UniProtKB maps to more than one gene is not conflated with any of them. Its genes
still conflate with the proteins that map to them alone. UniProtKB can describe identical or
near-identical products of several genes in one entry
([UniProt: Redundancy](https://www.uniprot.org/help/redundancy)), which breaks Babel's model of one
gene to many proteins. There were three ways to handle that:

1. Conflate the protein with every gene it maps to. That would also merge those genes, and their
   other proteins, into one conflation, which made large and confusing gene–protein groups.
2. Leave the protein out, which is what Babel does.
3. Work out which gene is the right match. No rule for that is in place yet;
   [#1532](https://github.com/NCATSTranslator/Babel/issues/1532) proposes using HGNC's UniProt
   mappings to choose one for human genes.

[`UniProtKB:P13236`](http://purl.uniprot.org/uniprot/P13236) "C-C motif chemokine 4" is an
example. UniProtKB maps it to both [`NCBIGene:6351`](https://bioregistry.io/ncbigene:6351) "CCL4"
and [`NCBIGene:388372`](https://bioregistry.io/ncbigene:388372) "CCL4L1". So it is left out, and
normalizing `NCBIGene:6351` with GeneProtein conflation on doesn't return it. The reasoning comes
from [#514](https://github.com/NCATSTranslator/Babel/issues/514), where that case was reported.

## ChemicalParent

ChemicalParent groups chemical cliques by a *parent key* read off their `INCHIKEY:` members. Code:
`src/createcompendia/chemicalparent.py` and `src/createcompendia/inchi_components.py`.

### Charge states

An InChIKey has three blocks: a hash of the connectivity layer, a hash of the remaining layers
(stereochemistry, isotopes) with a standard flag and version character, and a single protonation
character (`N` for neutral). A clique's parent key is its InChIKey without the protonation block, so
cliques that differ only in protonation share one. This is rule 1 of
[#1173](https://github.com/NCATSTranslator/Babel/issues/1173).

The second block stays in the parent key on purpose, so stereoisomers (dexamethasone and
betamethasone) and isotope-labelled forms are never grouped. A clique whose InChIKeys have more than
one parent key is left out rather than guessed at.

Only structures with carbon are grouped. For a small inorganic molecule, protonation is the whole
difference between distinct chemicals: water, hydroxide and oxonium share a parent key, as do
ammonia and ammonium, and hydrogen chloride and chloride. So a parent key whose InChI has no carbon
never forms a group. `rule chemicalparent_inchi_components` lists those parent keys in
`carbon_free_parent_keys.tsv` as it reads every InChI, and the conflation's metadata counts the
groups this leaves out. The salt rule below uses the same test. Carbonic acid, bicarbonate and
carbonate have carbon, and still group.

The test fails closed. The same rule writes the parent key of every InChI it reads to
`inchi_parent_keys.tsv.gz`, and a parent key that isn't there (nor one a salt resolved to) has no
known formula, so it isn't grouped either. The metadata counts these as
`unknown_structure_groups_skipped`, and `rule chemicalparent_conflation` logs examples. A count
above zero means a source now gives cliques InChIKeys that the rule doesn't read, and should be
added to it.

### Salts and hydrates

A salt or hydrate is one record with several disconnected components (fluoxetine hydrochloride's
standard InChI is `C17H18F3NO.ClH`), so its InChIKey shares nothing with its parent's. Its parent
key is instead the parent key of the single component left after dropping counterions and solvents.
This is rule 3 of #1173.

- `rule chemicalparent_inchi_components` splits every multi-component InChI into components with
  RDKit. The InChIs come from UniChem's `structure.tsv.gz`, GtoPdb's `ligands.tsv` and PubChem's
  `CID-InChI-Key.gz`, the three files clique InChIKeys come from, so every clique key's InChI is
  present and from the same release. None is enough alone: PubChem's lacked 1.6% of 2025dec11's
  clique keys, and UniChem's key differs from PubChem's own for 2.47 million CIDs
  ([#1207](https://github.com/NCATSTranslator/Babel/issues/1207)). A key two files share is split
  once. A standard InChI whose key isn't a v1 InChIKey is skipped and counted. SMILES aren't used:
  the InChI is the exact string a clique's key hashes, while a source's SMILES may describe a
  different tautomer or charge. RDKit's InChI parser has hung on some structures, so each chunk of
  work runs under a timeout that kills its worker. A chunk that times out, or whose worker dies (a
  crash in RDKit's C++, or an out-of-memory kill), is re-run one InChI at a time. InChIs that time
  out, kill their worker or that RDKit can't split are counted in the rule's metadata and keep their
  own keys. More than 100 dead workers fail the rule, since that means the workers are broken rather
  than a few InChIs.
- [`input_data/chemical_parent_components.tsv`](../input_data/chemical_parent_components.tsv) is the
  reviewed list of components, each marked `drop` (a counterion or solvent) or `keep`. Anything not
  on the list is kept. Metal centres are `keep`: standard InChI disconnects metals, so cobalamin's
  cobalt and cisplatin's platinum would otherwise be stripped. So are the cations that are the
  active part of their salts (lithium, strontium, magnesium): dropping lithium would map lithium
  salicylate onto salicylic acid, and strontium ranelate onto ranelic acid.
- `rule chemicalparent_salt_parents` maps a salt to its parent only when exactly one distinct
  component remains *and* it contains carbon. If none remains (a bare counterion, or a salt whose
  every part is on the drop list, such as lysine hydrochloride), several remain (a combination
  product or a metal complex), or the one left is an inorganic ion, the salt keeps its own key. The
  carbon rule keeps distinct inorganic drugs apart: dropping the anion from magnesium sulfate,
  magnesium hydroxide and magnesium citrate would otherwise leave each as the magnesium cation, and
  merge them. Its cost is that an inorganic hydrate doesn't map to its anhydrous salt. The mapping
  is keyed by the salt's own parent key, so every charge state of the salt follows it. A salt whose
  charge states resolve to different parents is left out and counted.

The list was built by review against 2025dec11. Of the 135,810 multi-component records in cliques
with a curated (non-PubChem, non-CAS) identifier, 92.8% resolve to one parent, 92.2% onto an
existing clique; no unreviewed component blocks more than 5 of them. See
[`docs/conflation/chemical-parent/`](conflation/chemical-parent/) for the review script and its
report. Re-run the review when a build adds sources.

### Ordering

A clique that reaches the parent key directly leads one that reaches it through a salt. A neutral
HCl salt's key also ends `-N`, so without this rule it could outrank the free base. Then the neutral
(`-N`) form leads charged ones, and the rest are ordered as in DrugChemical.

### Overlap with DrugChemical

ChemicalParent and DrugChemical can overlap. NodeNorm applies each conflation with one lookup on the
queried clique and does not follow one conflation into another. So with both turned on, two members
of a ChemicalParent group may still get different DrugChemical members. How often this happens for
charge states is measured in [`docs/conflation/chemical-parent/`](conflation/chemical-parent/).

NameRes can only see a conflation through a synonym file with it applied, so Babel writes two for
chemicals, until NameRes can conflate at query time. `synonyms/DrugChemicalConflated.txt.gz` has
DrugChemical alone, and is the one in `get_all_synonyms_with_drugchemicalconflated()`, the files
NameRes loads. `synonyms/DrugChemicalParentConflated.txt.gz` has both conflations, so a NameRes
index can be loaded with it in place of `DrugChemicalConflated` to try ChemicalParent out. There is
no file with ChemicalParent alone, since DrugChemical stays on in NameRes. Both are built from the
per-type chemical files, so an index loads one or the other, never both.

To build the second, `rule drugchemicalparent_conflation` merges the two conflation files with
`merge_conflation_groups()` (`src/synonyms/synonymconflation.py`): a ChemicalParent group that
shares a clique with a DrugChemical group joins it, transitively, behind DrugChemical's leader. So
a merged record keeps the CURIE it has in `DrugChemicalConflated`, which NodeNorm with only
DrugChemical turned on agrees with. About 1,500 charge-state groups share a clique with a
DrugChemical group in 2026jul22, and one shares cliques with two. The merged conflation goes to
`intermediate/chemicalparent/DrugChemicalParent.txt`, not `conflation/`, so NodeNorm never sees it.

## How are conflations generated in Babel and used in NodeNorm?

Each conflation file is a JSON-Lines (JSONL) file, where every line is a JSON list of clique
identifiers, which are stored in Redis databases in NodeNorm. If a particular conflation is turned
on, NodeNorm will:

1. Normalize the input identifier to a clique identifier.
2. If the clique identifier is not part of any conflation, we return it as-is.
3. If the clique identifier is part of a conflation, we construct a new clique whose preferred
   identifier is the first identifier in the clique, and which consists of all the identifiers from
   all the cliques included in that conflation.

For how to turn each conflation on when querying, see the
[NodeNorm API documentation](https://github.com/NCATSTranslator/NodeNormalization/blob/main/documentation/API.md).

### Adding a conflation

A new file in `conflation/` reaches four places outside Babel, and each needs telling before the
first build that writes it:

- **NodeNorm Redis** loads each conflation it knows into a Redis database of its own
  (`gene_protein_db`, `chemical_drug_db`), so a new one is left out until its loader and API are
  extended
  ([NCATSTranslator/NodeNormalization#415](https://github.com/NCATSTranslator/NodeNormalization/issues/415)
  for ChemicalParent).
- **NodeNorm ES** refuses the whole build: biothings/annotation-hub's `plugins/nodenorm` loader
  raises on any conflation file not in its `NODENORM_CONFLATION_COLLECTION`. Its API lists the
  conflations it can apply in `ALLOWED_CONFLATIONS`
  ([biothings/NodeNormalizationAPI#68](https://github.com/biothings/NodeNormalizationAPI/issues/68)).
- **babel-validation** needs the new conflation's name first, before NodeNorm can apply it, so that
  BabelTests can ask for it in `conflations=`. It refuses a name it doesn't know, which stops an
  issue's whole `babel_tests` block from parsing
  ([TranslatorSRI/babel-validation#254](https://github.com/TranslatorSRI/babel-validation/issues/254)
  for ChemicalParent). Once it skips an assertion whose target NodeNorm can't apply the conflation
  yet
  ([TranslatorSRI/babel-validation#255](https://github.com/TranslatorSRI/babel-validation/issues/255)),
  adding the name there first lets the new conflation's BabelTests go on its Babel issue from the
  start. Until then, keep them in `tests/babel_tests/` with `purpose: no-issue`.
- **NameRes** can't apply a conflation itself, so it only sees one through a synonym file that Babel
  writes with the conflation already applied, such as `synonyms/DrugChemicalConflated.txt.gz`. Which
  conflations a NameRes index has is decided when it is loaded, by which synonym files it indexes
  (`get_all_synonyms_with_drugchemicalconflated()` in `src/snakefiles/util.py` lists today's). So a
  new conflation needs its own synonym file, and a decision on how NameRes loads it beside the
  others. That decision is harder when two conflations claim the same cliques, as ChemicalParent and
  DrugChemical do: `conflate_synonyms()` can't apply two overlapping conflation files straight, so
  their groups have to be merged first ("Overlap with DrugChemical" above,
  [#1380](https://github.com/NCATSTranslator/Babel/pull/1380)). Conflating at query time in NameRes
  would remove the need for these files
  ([NCATSTranslator/NameResolution#224](https://github.com/NCATSTranslator/NameResolution/issues/224)).

Say so in the pull request's `releases/unreleased/` file too, since a consumer that loads the
directory has to act on it.

## How are types handled for conflated cliques?

Babel does not assign a type to any conflations. When NodeNorm is called with a particular
conflation turned on, it determines the types of a conflated clique by:

1. Starting with the most specific type of the first identifier in the conflation.
2. Adding all the supertypes of the most specific type for the first identifier in the conflation as
   determined by the [Biolink Model Toolkit](https://github.com/biolink/biolink-model-toolkit).
3. Add all the types and ancestors for all the other identifiers in the conflation without
   duplication.

The conflated synonym files (`GeneProteinConflated.txt.gz`, `DrugChemicalConflated.txt.gz`, built by
`src/synonyms/synonymconflation.py`) merge types the same way: the types of each clique in
conflation order, without duplication. Conflation doesn't filter them: each record's types were
chosen when its synonym file was written, which leaves `OntologyClass` out of every synonym file
alike (see [Types in synonym files](DataFormats.md#types-in-synonym-files)).
