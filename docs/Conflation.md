# Babel Conflation

Babel is designed to produce cliques of *identical* identifiers, but our users would sometimes like
to combine identifiers that are similar in some other way. Babel generates "conflations" to support
this.

Babel currently generates three conflations:

1. GeneProtein conflates gene with the protein transcribed from it.
   The gene identifier will always be returned.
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

A few carbon-free charge states are one chemical in biology all the same, and group despite the
rule: those whose parent keys are listed in
[`input_data/chemical_parent_carbon_free_groups.tsv`](../input_data/chemical_parent_carbon_free_groups.tsv),
one row per parent key with a name, an example InChI and the reason. It lists only ammonia, whose
group joins ammonia, ammonium and three PubChem-only multiply protonated forms. The list can only
add groups, so a carbon-free parent key that isn't on it stays apart, as water and hydroxide do. A
unit test checks each row's example InChI against its parent key, and the conflation's metadata
counts the listed parent keys that grouped and any that are no longer carbon-free.
[#1393](https://github.com/NCATSTranslator/Babel/issues/1393) tracks which others to add.

### Salts and hydrates

A salt or hydrate is one record with several disconnected components (fluoxetine hydrochloride's
standard InChI is `C17H18F3NO.ClH`), so its InChIKey shares nothing with its parent's. Its parent
key is instead the parent key of the single component left after dropping counterions and solvents.
This is rule 3 of #1173.

- `rule chemicalparent_inchi_components` splits every multi-component InChI into components with
  RDKit. The InChIs come from UniChem's `structure.tsv.gz` and GtoPdb's `ligands.tsv`, the two files
  clique InChIKeys come from, so every clique key's InChI is present and from the same release.
  (PubChem's `CID-InChI-Key.gz` lacked 1.6% of 2025dec11's clique keys.) SMILES aren't used: the
  InChI is the exact string a clique's key hashes, while a source's SMILES may describe a different
  tautomer or charge. RDKit's InChI parser has hung on some structures, so each chunk of work
  runs under a timeout that kills its worker. A chunk that times out, or whose worker dies (a crash
  in RDKit's C++, or an out-of-memory kill), is re-run one InChI at a time. InChIs that time out,
  kill their worker or that RDKit can't split are counted in the rule's metadata and keep their own
  keys. More than 100 dead workers fail the rule, since that means the workers are broken rather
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
NameRes has no ChemicalParent-conflated synonym file yet.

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
