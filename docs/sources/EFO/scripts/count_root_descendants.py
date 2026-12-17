"""Count the EFO classes under each root Babel could walk for EFO's disease and phenotype ids.

`diseasephenotype.write_efo_ids()` builds `ids/EFO` from the EFO classes under a few roots, following named
`rdfs:subClassOf` links (`EFOgraph.pull_EFO_ids()`). This prints, for each candidate root: whether the root itself is
deprecated, how many `EFO_` classes are under it, how many of those are deprecated, and how many are also under each
other root, which decides which Biolink type `write_efo_ids()` gives a class under two of them.

Given a build's compendium DuckDBs (`--compendium-duckdb`, once per file), it also says where the build put the
classes under each root: in a clique with other identifiers, alone, or nowhere. Pass both the Disease and the
PhenotypicFeature DuckDB: a class under a disease root can be typed `PhenotypicFeature` (see the EFO README), and
any class missing from the files given is counted as absent.

Usage:
    uv run python docs/sources/EFO/scripts/count_root_descendants.py babel_downloads/EFO/efo.owl \\
        [--compendium-duckdb <build>/duckdb/duckdbs/filename=Disease/compendium.duckdb \\
         --compendium-duckdb <build>/duckdb/duckdbs/filename=PhenotypicFeature/compendium.duckdb]

`efo.owl` is what `uv run snakemake --cores 1 babel_downloads/EFO/efo.owl` downloads.
"""

import argparse
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

import duckdb

OWL = "{http://www.w3.org/2002/07/owl#}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RDFS = "{http://www.w3.org/2000/01/rdf-schema#}"
EFO_IRI = "http://www.ebi.ac.uk/efo/EFO_"

# The roots write_efo_ids() has used, and the MONDO roots EFO files its own disease classes under since EFO 3.88.0
# deprecated EFO_0000408 "disease" in favour of MONDO_0000001.
ROOTS = {
    "EFO:0000408 (disease, deprecated)": "http://www.ebi.ac.uk/efo/EFO_0000408",
    "MONDO:0000001 (disease)": "http://purl.obolibrary.org/obo/MONDO_0000001",
    "MONDO:0042489 (disease susceptibility)": "http://purl.obolibrary.org/obo/MONDO_0042489",
    "EFO:0000651 (phenotype)": "http://www.ebi.ac.uk/efo/EFO_0000651",
    "EFO:0001444 (measurement)": "http://www.ebi.ac.uk/efo/EFO_0001444",
}


def read_classes(owl_path):
    """Return ({class IRI: set of named superclass IRIs}, set of deprecated class IRIs) from an RDF/XML OWL file."""
    parents = defaultdict(set)
    deprecated = set()
    for _, element in ET.iterparse(owl_path):
        if element.tag != OWL + "Class":
            continue
        iri = element.get(RDF + "about")
        if iri:
            for superclass in element.findall(RDFS + "subClassOf"):
                if superclass.get(RDF + "resource"):
                    parents[iri].add(superclass.get(RDF + "resource"))
            if any((flag.text or "").strip() == "true" for flag in element.findall(OWL + "deprecated")):
                deprecated.add(iri)
        element.clear()
    return parents, deprecated


def descendants(root, children):
    """Every class under ``root``, the root included, as `rdfs:subClassOf*` would find it."""
    found, stack = {root}, [root]
    while stack:
        for child in children[stack.pop()]:
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def placement(duckdb_paths):
    """Map each EFO CURIE in the given compendium DuckDBs to the size of its clique."""
    sizes = {}
    for path in duckdb_paths:
        with duckdb.connect(path, read_only=True) as db:
            sizes.update(
                db.sql(
                    """SELECT e.curie, c.clique_identifier_count FROM Edge e JOIN Clique c USING (clique_leader)
                       WHERE e.curie LIKE 'EFO:%'"""
                ).fetchall()
            )
    return sizes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("owl", help="efo.owl")
    parser.add_argument("--compendium-duckdb", action="append", default=[], help="a build's compendium.duckdb")
    args = parser.parse_args()

    parents, deprecated = read_classes(args.owl)
    children = defaultdict(set)
    for child, supers in parents.items():
        for superclass in supers:
            children[superclass].add(child)
    efo_under = {
        name: {iri for iri in descendants(root, children) if iri.startswith(EFO_IRI)} for name, root in ROOTS.items()
    }
    sizes = placement(args.compendium_duckdb)

    for name, root in ROOTS.items():
        classes = efo_under[name]
        overlaps = ", ".join(
            f"{other.split(' ')[0]} {len(classes & efo_under[other])}"
            for other in ROOTS
            if other != name and classes & efo_under[other]
        )
        print(f"{name}: root deprecated: {root in deprecated}; EFO classes: {len(classes)}", end="")
        print(f"; deprecated: {len(classes & deprecated)}; also under: {overlaps or 'none'}")
        if sizes:
            where = Counter()
            for iri in classes:
                size = sizes.get("EFO:" + iri.removeprefix(EFO_IRI))
                where["absent" if size is None else "alone" if size == 1 else "in a larger clique"] += 1
            print(f"    in the build: {dict(where.most_common())}")


if __name__ == "__main__":
    main()
