# How Babel uses the Biolink Model

The [Biolink Model](https://biolink.github.io/biolink-model/) is the shared vocabulary of the
Biomedical Data Translator: it defines the classes of things that Translator knowledge graphs
describe (`biolink:Gene`, `biolink:Disease`, `biolink:SmallMolecule`) and lists, for each class, the
identifier prefixes it accepts, most preferred first. Babel takes the type of every clique from it,
and it decides which identifier leads the clique and which identifiers are left out.

## What Babel takes from the model

### The type of each clique

Every clique has one Biolink class, written as its `type`. The model supplies the classes, but
Babel's pipelines choose among them: each source's ids file proposes a class for each identifier,
and the pipeline settles on one for the clique.
[Which Biolink type a chemical clique gets](Architecture.md#which-biolink-type-a-chemical-clique-gets)
describes the most involved case. The exception is leftover UMLS, where Biolink's own mappings from
UMLS semantic types choose the class unless Babel overrides them
([`sources/UMLS/Leftover.md`](sources/UMLS/Leftover.md)).

### The preferred identifier

A class's list of prefixes is called its `id_prefixes`. `NodeFactory.create_node()` in
[`src/node.py`](../src/node.py) sorts a clique's identifiers into that order, and the first one is
the preferred identifier. If Biolink reorders the list, preferred identifiers change.
DrugChemical conflation also uses the order for `biolink:ChemicalEntity` to sort the cliques it
joins. See
[How does Babel choose a preferred identifier for a clique?](Understanding.md#how-does-babel-choose-a-preferred-identifier-for-a-clique)

### Which identifiers are kept

**An identifier is dropped if the clique's class doesn't list its prefix.** If that leaves a clique
with no identifiers, the whole clique is dropped. The build logs a warning but doesn't fail. Two
things make this easy to miss:

- What counts is the class of the finished *clique*, not the class the identifier's source proposed.
  Changing a clique's class can therefore drop identifiers that were fine before.
- It happens when the compendium is written, after cliques have been merged. A dropped identifier
  may already have joined two others, and they stay joined.

To keep a prefix that Biolink doesn't list, a pipeline names it in `config.yaml`, as described in
[step 1 of "Adding new sources"](AddingNewSources.md#1-register-the-prefix).

### The classes above each class

A class inherits from broader ones: a `biolink:SmallMolecule` is also a `biolink:ChemicalEntity`.
Synonym files list all of a clique's classes in `types`, narrowest first
([`DataFormats.md`](DataFormats.md)). Some settings in `config.yaml` use this too:
`preferred_name_boost_prefixes` and `demote_labels_longer_than` are set once, for
`biolink:ChemicalEntity`, and apply to every kind of chemical.

### The prefix map

Biolink publishes a map from each prefix to the start of its IRIs. The build uses it to turn the
IRIs in UberGraph's information content file into CURIEs, so that each clique can be given an
information content value (`InformationContentFactory` in `src/node.py`). Reports and analysis
scripts use it the other way, to turn a CURIE into a link.

### What Babel doesn't use

Babel's cliques say that identifiers are equivalent, not how different things are related, so it has
almost no use for Biolink's predicates. The one it writes is `biolink:same_as`, on the edges of the
KGX export.

## Where the version is set

`config.yaml: biolink_version` sets the version for the whole build, as the tag of a
[Biolink Model release](https://github.com/biolink/biolink-model/releases) (`v4.6.0`) or a full
commit SHA. The files Babel reads are kept in
[`input_data/biolink_model/`](../input_data/biolink_model/README.md), so a build doesn't download
them. Code reads them through two functions in [`src/util.py`](../src/util.py):

- `get_biolink_model_toolkit(version)` returns a
  [Biolink Model Toolkit](https://github.com/biolink/biolink-model-toolkit) (bmt), which answers
  questions about classes. It is shared by everything in the process, so don't modify what it
  returns: copy a list before changing it.
- `get_biolink_prefix_map()` returns the prefix map.

To see the prefixes a class accepts, in order:

```python
from src.util import get_biolink_model_toolkit, get_config

toolkit = get_biolink_model_toolkit(get_config()["biolink_version"])
print(toolkit.get_element("biolink:Disease").id_prefixes)
```

## When Babel and Biolink don't match

- **Biolink doesn't list a prefix for a class that needs it.** Ask Biolink to add it, and until then
  add an `extra_prefixes` entry that names the issue tracking the request
  ([step 1 of "Adding new sources"](AddingNewSources.md#1-register-the-prefix), which lists the
  current entries).
- **Biolink renames a prefix.** Babel has to change its own spelling in the same pull request as the
  version, or it loses every identifier with that prefix. Biolink 4.4.5 did this to Orphanet
  ([`sources/Orphanet/README.md`](sources/Orphanet/README.md)).
- **No class lists the prefix at all.** The source may not name the kind of thing Babel covers.
  Biolink uses the Sequence Ontology to define its own classes, for example, which is why Babel
  doesn't ingest it ([`sources/SO/README.md`](sources/SO/README.md)).

## Moving to a new version

Follow [`tools/RefreshBiolinkModel.md`](tools/RefreshBiolinkModel.md), which compares the two
versions, replaces the files and sets `biolink_version`. A weekly test fails when Biolink publishes
a newer release, so that Babel can move between builds rather than just before one.

## Other resources

- [Biolink Model documentation](https://biolink.github.io/biolink-model/): a page for each class,
  with its valid prefixes. It describes the latest version, which may not be the one Babel uses.
- [biolink/biolink-model](https://github.com/biolink/biolink-model): the model's source, its
  releases, and where to ask for a prefix.
- [biolink/biolink-model-toolkit](https://github.com/biolink/biolink-model-toolkit): bmt.
- [`AddingNewSources.md`](AddingNewSources.md): choosing a class for a new source, and checking that
  its identifiers survive.
