import json
import os
from collections import defaultdict
from pathlib import Path

from src.ubergraph import UberGraph
from src.util import Text
from src.utils.curie_prefix import prefix_or_whole

# The fewest deprecated CURIEs pull_uber_deprecated() accepts from UberGraph before it fails the download. UberGraph
# flagged about 61,000 in December 2026, a third of them ChEBI. A result far below that means the query stopped
# matching how most ontologies write the flag (a renamed graph, a changed datatype), and an empty or near-empty
# deprecated file would let every "obsolete ..." label back into the build without any error. The floor sits well
# below the real count so that an ontology leaving UberGraph, even ChEBI, doesn't trip it.
MIN_DEPRECATED_CURIES = 10_000


def pull_uber_icRDF(icrdf_filename):
    """
    Download the icRDF.tsv file that contains normalizedInformationContent for all the entities in UberGraph.
    """
    uber = UberGraph()
    _ = uber.write_normalized_information_content(icrdf_filename)


def pull_uber_deprecated(outputfile):
    """Write every CURIE UberGraph marks ``owl:deprecated true`` to ``outputfile``, one per line, sorted.

    pull_uber_labels(), pull_uber_synonyms() and pull_uber_descriptions() leave these CURIEs out. Ontologies keep a
    retired term under a name saying so ("obsolete Hypoplasia of choroid", HP:0007757); a deprecated term can still
    reach a clique through another source's xref, and there its name would ship as the member's label, or even the
    clique's preferred name (#1039). The member stays; only its label, synonyms and description go. Filtering on the
    flag rather than on "obsolete" in the text also leaves real names alone, such as NCIT's "Germ Cell Tumor by
    Obsolete Classification".

    Raises rather than writing a short file when UberGraph returns fewer than MIN_DEPRECATED_CURIES, since the
    filter would then silently do nothing.
    """
    deprecated = UberGraph().get_deprecated_curies()
    if len(deprecated) < MIN_DEPRECATED_CURIES:
        raise RuntimeError(
            f"UberGraph returned {len(deprecated):,} deprecated CURIEs, fewer than MIN_DEPRECATED_CURIES "
            f"({MIN_DEPRECATED_CURIES:,}): the owl:deprecated query in UberGraph.get_deprecated_curies() has probably "
            "stopped matching, and without it deprecated terms' labels would ship."
        )
    with open(outputfile, "w") as outf:
        for curie in sorted(deprecated):
            outf.write(f"{curie}\n")


def read_deprecated(deprecated_file):
    """Read the set of deprecated CURIEs pull_uber_deprecated() wrote.

    Raises on an empty file, which pull_uber_deprecated() never writes: filtering on it would leave every deprecated
    term's label in.
    """
    with open(deprecated_file) as inf:
        deprecated = {line.rstrip("\n") for line in inf if line.strip()}
    if not deprecated:
        raise ValueError(f"{deprecated_file} lists no deprecated CURIEs; rerun rule get_ubergraph_deprecated.")
    return deprecated


def pull_uber_labels(outputfile, prefix_labels_files_to_generate, deprecated_file):
    """
    Pulls all labels from an UberGraph, organizes them by their IRI prefixes, and writes
    them into a single output file. Note that ALL IRI prefixes will be included in this
    file, whether it's actually used in Babel or not.

    This function retrieves all labels available in the UberGraph resource using the
    `get_all_labels` method. The labels are categorized based on their IRI prefixes,
    skipping certain prefixes like 'http', 'ro', prefixes starting with 't', or those
    containing the '#' character. The categorized labels are then written to the specified
    output file in a tab-delimited format.

    To keep Snakemake working, we need to put labels for some prefixes into their own directories.
    These will be listed as label files to create in prefix_dirs_to_generate.

    :param outputfile: The path to the output file where the categorized labels will be written.
    :type outputfile: str
    :param prefix_labels_files_to_generate: Prefixes we need to create directories for in babel_downloads.
    :type prefix_labels_files_to_generate: list[str]
    :param deprecated_file: pull_uber_deprecated()'s output; these CURIEs' labels are left out of both files.
    :type deprecated_file: str
    :return: None
    """

    # Load all the labels from UberGraph.
    deprecated = read_deprecated(deprecated_file)
    uber = UberGraph()
    labels = uber.get_all_labels()
    ldict = defaultdict(set)
    for unit in labels:
        iri = unit["iri"]
        if iri in deprecated:
            continue
        # Not Text.get_prefix(), which raises: get_all_labels() passes on, as they are, the values it can't turn
        # into CURIEs, such as blank nodes (t27502167). Each becomes its own prefix and is filtered out below.
        p = prefix_or_whole(iri)
        ldict[p].add((unit["iri"], unit["label"]))

    # Write out the common output file.
    with open(outputfile, "w") as outf:
        for p in ldict:
            if p not in ["http", "ro"] and not p.startswith("t") and "#" not in p:
                for unit in ldict[p]:
                    outf.write(f"{unit[0]}\t{unit[1]}\n")

    # Create prefix directories and label files for some prefixes.
    for prefix_labels_file in prefix_labels_files_to_generate:
        prefix_dir = Path(prefix_labels_file).parent
        prefix = prefix_dir.name
        os.makedirs(prefix_dir, exist_ok=True)
        if prefix not in ldict:
            raise ValueError(f"Prefix {prefix} not found in UberGraph labels download.")
        with open(prefix_labels_file, "w") as outf:
            for unit in ldict[prefix]:
                outf.write(f"{unit[0]}\t{unit[1]}\n")


def pull_uber_descriptions(jsonloutputfile, deprecated_file):
    """Write every UberGraph term's descriptions to ``jsonloutputfile``, except those of the deprecated CURIEs in
    ``deprecated_file`` (see pull_uber_deprecated())."""
    deprecated = read_deprecated(deprecated_file)
    uber = UberGraph()
    descriptions = uber.get_all_descriptions()
    descriptions_by_curie = defaultdict(list)
    for unit in descriptions:
        if unit["iri"] in deprecated:
            continue
        descriptions_by_curie[unit["iri"]].append(unit["description"])

    with open(jsonloutputfile, "w") as outf:
        for curie in descriptions_by_curie.keys():
            try:
                prefix = Text.get_prefix(curie)
                if prefix not in ["http", "ro"] and not prefix.startswith("t") and "#" not in prefix:
                    outf.write(json.dumps({"curie": curie, "descriptions": descriptions_by_curie[curie]}) + "\n")
            except ValueError:
                # Couldn't extract a prefix for this CURIE, so let's ignore it.
                continue


def pull_uber_synonyms(jsonloutputfile, prefix_synonyms_files_to_generate, deprecated_file):
    """
    Extracts synonyms from the UberGraph, groups them by CURIE prefix, and writes them in JSON
    Lines format to the specified output file. The function filters synonyms based on certain
    prefix constraints and organizes them by predicates.

    :param jsonloutputfile: File path to write the output in JSON Lines format.
    :type jsonloutputfile: str
    :param prefix_synonyms_files_to_generate: A list of synonyms files to generate for certain prefixes.
    :type prefix_synonyms_files_to_generate: list[str]
    :param deprecated_file: pull_uber_deprecated()'s output; these CURIEs' synonyms are left out of every file.
    :type deprecated_file: str
    :return: None
    """
    # Load all the synonyms from UberGraph, grouped by CURIE prefix -- not by CURIE, which would
    # make every `prefix in ldict` check below false and silently produce empty per-prefix files.
    deprecated = read_deprecated(deprecated_file)
    uber = UberGraph()
    synonyms = uber.get_all_synonyms()
    ldict = defaultdict(list)
    for curie, predicate, synonym in synonyms:
        if curie in deprecated:
            continue
        try:
            prefix = Text.get_prefix(curie)
        except ValueError:
            continue
        if prefix in ["http", "ro"] or prefix.startswith("t") or "#" in prefix:
            continue
        ldict[prefix].append((curie, predicate, synonym))

    # Write all the synonyms into a common synonym file.
    with open(jsonloutputfile, "w") as outf:
        for units in ldict.values():
            for curie, predicate, synonym in units:
                outf.write(json.dumps({"curie": curie, "predicate": predicate, "synonym": synonym}) + "\n")

    # Create directories and synonyms files for some synonyms.
    for prefix_synonyms_file in prefix_synonyms_files_to_generate:
        prefix_dir = Path(prefix_synonyms_file).parent
        prefix = prefix_dir.name
        os.makedirs(prefix_dir, exist_ok=True)
        # Every prefix we generate a file for is a large OBO ontology that certainly has synonyms, so an
        # empty result means the download or our filtering broke. Fail the rule rather than write an empty
        # file, mirroring pull_uber_labels(). This is what makes the emptiness bug loud on the next build.
        if prefix not in ldict:
            raise ValueError(f"Prefix {prefix} not found in UberGraph synonyms download.")
        with open(prefix_synonyms_file, "w") as outf:
            for curie, predicate, synonym in ldict[prefix]:
                # 3 columns: CURIE, predicate, synonym -- see SynonymFactory.load_synonyms().
                outf.write(f"{curie}\t{predicate}\t{synonym}\n")


def write_obo_ids(irisandtypes, outfile, order, exclude=()):
    """Write every UberGraph subclass of each root in ``irisandtypes`` to ``outfile`` with its type.

    A term under several roots takes the type that comes first in ``order``. Every subclass of a
    CURIE in ``exclude`` (the CURIE itself included) is left out. The per-pipeline wrappers
    (``anatomy.write_obo_ids`` and its siblings) must forward ``exclude``: they used to pass
    ``exclude=[]`` here, so the NCIT anatomy exclusions in ``anatomy.write_ncit_ids`` never applied.

    Only descendants that share a prefix with one of the roots are written, since UberGraph's
    subclass closure crosses into other ontologies (a CL term has UBERON superclasses, and so on).
    This used to compare against the prefix of the *last* root only, with no ``:``, so a mixed-prefix
    root list silently lost every other ontology's terms.
    """
    if not irisandtypes:
        raise ValueError("write_obo_ids() needs at least one (root CURIE, type) pair.")
    root_prefixes = set()
    for iri, _ in irisandtypes:
        root_prefix, sep, _local_id = iri.partition(":")
        if not (root_prefix and sep):
            raise ValueError(f"write_obo_ids() root {iri!r} is not a CURIE.")
        root_prefixes.add(root_prefix)

    uber = UberGraph()
    iris_to_types = defaultdict(set)
    for iri, ntype in irisandtypes:
        uberres = uber.get_subclasses_of(iri)
        for k in uberres:
            iris_to_types[k["descendent"]].add(ntype)
    excludes = []
    for excluded_iri in exclude:
        excludes += uber.get_subclasses_of(excluded_iri)
    excluded_iris = set([k["descendent"] for k in excludes])
    with open(outfile, "w") as idfile:
        for kd, typeset in iris_to_types.items():
            # Not Text.get_prefix(), which raises: get_subclasses_of() passes on any descendant it can't turn into
            # a CURIE as it is, and such a descendant should fail this filter, not the rule.
            if kd not in excluded_iris and prefix_or_whole(kd) in root_prefixes:
                list_typeset = list(typeset)
                list_typeset.sort(key=lambda k: order.index(k))
                idfile.write(f"{kd}\t{list_typeset[0]}\n")
