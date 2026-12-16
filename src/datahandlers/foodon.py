"""FoodOn, the Food Ontology: the food pipeline's FoodOn ids, labels and synonyms.

The food pipeline takes FoodOn's own classes (``FOODON_`` IRIs) under its two food branches,
``food_roots`` in config.yaml's ``food`` block: FOODON:00001002 "food product" and FOODON:00002403 "food
material". Everything else in FoodOn -- the organisms it imports from NCBITaxon, plant and animal parts,
processes, packaging -- is not food and stays out, so it never competes with the taxon or anatomy pipelines
for a name.

Two groups of classes under those roots are left out too:

- deprecated classes;
- mirrors of other agencies' product lists, recognizable by a label suffix (``MIRROR_LABEL_SUFFIXES``):
  "(efsa foodex2)" and "(gs1 gpc)". They restate another vocabulary's codes rather than name foods FoodOn
  defines, and would sit beside FoodOn's own class for the same food as a second clique with no concord to
  join them (about 5,400 classes in release 2026-09-20).

This is the same selection the ArtisanalConcords FoodOn curations predicted from
(https://github.com/RobokopU24/ArtisanalConcords, ``sources/foodon.py``), so every FoodOn class those
concords name is in the ids file.
"""

import os

import pyoxigraph as ox

from src.babel_utils import pull_via_urllib
from src.categories import FOOD
from src.metadata.provenance import write_download_metadata
from src.predicates import HAS_EXACT_SYNONYM
from src.prefixes import FOODON
from src.util import get_logger

logger = get_logger(__name__)

OBO = "http://purl.obolibrary.org/obo/"
FOODON_IRI_PREFIX = OBO + "FOODON_"
# Label suffixes (compared case-insensitively) that mark a class as a mirror of another agency's product list.
MIRROR_LABEL_SUFFIXES = ("(efsa foodex2)", "(gs1 gpc)")
# FoodOn's RDF/XML declares <owl:Ontology rdf:about="..."> with its own IRI; pyoxigraph needs a base IRI regardless.
FOODON_BASE_IRI = OBO + "foodon.owl"

SPARQL_PREFIXES = """PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX oio: <http://www.geneontology.org/formats/oboInOwl#>
"""


def pull_foodon(url, outfile, metadata_yaml):
    """Download a FoodOn OWL (RDF/XML) release from ``url`` (config.yaml: food.foodon_owl_url) to ``outfile``,
    which must be ``foodon.owl`` in ``babel_downloads/FOODON/``, where pull_via_urllib() puts it."""
    base, filename = url.rsplit("/", 1)
    downloaded = pull_via_urllib(base + "/", filename, decompress=False, subpath=FOODON)
    if not os.path.samefile(downloaded, outfile):
        raise ValueError(f"pull_via_urllib wrote {downloaded}, but the rule expects {outfile}")
    write_download_metadata(metadata_yaml, name="FoodOn", url=url, description="The Food Ontology (FoodOn).")


def foodon_curie(iri):
    """``http://purl.obolibrary.org/obo/FOODON_03301701`` -> ``FOODON:03301701``. Raises ValueError on any other IRI."""
    if not iri.startswith(FOODON_IRI_PREFIX):
        raise ValueError(f"Not a FoodOn class IRI: {iri}")
    return f"{FOODON}:{iri[len(FOODON_IRI_PREFIX) :]}"


def foodon_iri(curie):
    """``FOODON:03301701`` -> ``http://purl.obolibrary.org/obo/FOODON_03301701``. Raises ValueError otherwise."""
    prefix, _, local = curie.partition(":")
    if prefix != FOODON or not local:
        raise ValueError(f"Not a FoodOn CURIE: {curie}")
    return FOODON_IRI_PREFIX + local


def load_foodon(owl_path):
    """Load a FoodOn OWL (RDF/XML) file into an in-memory pyoxigraph store."""
    store = ox.Store()
    with open(owl_path, "rb") as inf:
        store.bulk_load(inf, ox.RdfFormat.RDF_XML, base_iri=FOODON_BASE_IRI)
    return store


def read_food_classes(store, roots):
    """Return ``(labels, synonyms)`` for FoodOn's live, non-mirror classes at or under any of ``roots``.

    :param store: A store from load_foodon().
    :param roots: FoodOn CURIEs (config.yaml: food.foodon_roots).
    :return: ``labels``: {CURIE -> rdfs:label}, one per class (the first in sorted order, should FoodOn ever give a
        class two). ``synonyms``: sorted (CURIE, exact synonym) pairs for those classes.
    """
    labels = {}
    for root in roots:
        query = f"""{SPARQL_PREFIXES}
            SELECT ?c ?label WHERE {{
                ?c rdfs:subClassOf* <{foodon_iri(root)}> ;
                   rdfs:label ?label .
                FILTER STRSTARTS(STR(?c), "{FOODON_IRI_PREFIX}")
                FILTER NOT EXISTS {{ ?c owl:deprecated true }}
            }}"""
        for row in store.query(query):
            curie = foodon_curie(row["c"].value)
            label = row["label"].value.strip()
            if curie not in labels or label < labels[curie]:
                labels[curie] = label
    # Drop every class with a mirror label, whatever other label it has, so which label sorted first can't matter.
    mirrors = set()
    for row in store.query(f"{SPARQL_PREFIXES} SELECT ?c ?label WHERE {{ ?c rdfs:label ?label }}"):
        if row["label"].value.strip().lower().endswith(MIRROR_LABEL_SUFFIXES):
            iri = row["c"].value
            if iri.startswith(FOODON_IRI_PREFIX):
                mirrors.add(foodon_curie(iri))
    for curie in mirrors:
        labels.pop(curie, None)

    synonyms = set()
    query = f"{SPARQL_PREFIXES} SELECT ?c ?syn WHERE {{ ?c oio:hasExactSynonym ?syn }}"
    for row in store.query(query):
        iri = row["c"].value
        if iri.startswith(FOODON_IRI_PREFIX):
            curie = foodon_curie(iri)
            if curie in labels:
                synonyms.add((curie, row["syn"].value.strip()))
    return labels, sorted(s for s in synonyms if s[1])


def write_foodon_files(owl_path, roots, ids_file, labels_file, synonyms_file):
    """Write the food pipeline's ``ids/FOODON`` (every class typed biolink:Food) and FoodOn's labels and synonyms.

    One function for all three so the 40 MB OWL is parsed once; the labels and synonyms cover exactly the classes in
    the ids file.
    """
    labels, synonyms = read_food_classes(load_foodon(owl_path), roots)
    if not labels:
        raise ValueError(f"No FoodOn classes found under {roots} in {owl_path}")
    with open(ids_file, "w") as ids, open(labels_file, "w") as labs:
        for curie in sorted(labels):
            ids.write(f"{curie}\t{FOOD}\n")
            labs.write(f"{curie}\t{labels[curie]}\n")
    with open(synonyms_file, "w") as syns:
        for curie, synonym in synonyms:
            syns.write(f"{curie}\t{HAS_EXACT_SYNONYM}\t{synonym}\n")
    logger.info("FoodOn: %d food classes and %d exact synonyms under %s", len(labels), len(synonyms), roots)
