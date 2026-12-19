"""ZFS, the Zebrafish Developmental Stages ontology, read from ZFIN's zfs.owl.

Babel's UberGraph does not load ZFS: its terms appear there only as the objects of other ontologies' axioms,
with no label and no hierarchy (checked 2026-11-30: ``ZFS:0000044`` has only ``owl:Thing`` as a superclass),
so the life-stage pipeline cannot walk it the way it walks HsapDv or MmusDv. ZFIN publishes the stages in
zfs.owl, which also carries the zebrafish anatomy (ZFA); only the ``ZFS_`` classes are read.
"""

import pyoxigraph

from src.babel_utils import parse_rdf_literal, pull_via_urllib
from src.metadata.provenance import write_download_metadata
from src.prefixes import ZFS
from src.util import get_logger

logger = get_logger(__name__)

ZFS_OWL_URL = "http://purl.obolibrary.org/obo/zfs.owl"
ZFS_IRI_PREFIX = "http://purl.obolibrary.org/obo/ZFS_"


def pull_zfs(metadata_file):
    """Download zfs.owl into ``<download_directory>/ZFS/`` and record where it came from."""
    pull_via_urllib("http://purl.obolibrary.org/obo/", "zfs.owl", subpath=ZFS, decompress=False)
    write_download_metadata(metadata_file, name="Zebrafish Developmental Stages (ZFS)", url=ZFS_OWL_URL)


def zfs_curie_from_iri(iri):
    """Turn ``http://purl.obolibrary.org/obo/ZFS_0000044`` (with or without angle brackets) into ``ZFS:0000044``."""
    bare = iri[1:-1] if iri.startswith("<") and iri.endswith(">") else iri
    if not bare.startswith(ZFS_IRI_PREFIX) or len(bare) == len(ZFS_IRI_PREFIX):
        raise ValueError(f"{iri!r} is not a ZFS IRI (expected {ZFS_IRI_PREFIX}<id>)")
    return f"{ZFS}:{bare[len(ZFS_IRI_PREFIX) :]}"


def load_zfs(infile):
    """Load zfs.owl (RDF/XML) into an in-memory pyoxigraph store."""
    store = pyoxigraph.Store()
    with open(infile, "rb") as inf:
        store.bulk_load(input=inf, format=pyoxigraph.RdfFormat.RDF_XML, base_iri=ZFS_OWL_URL)
    return store


def read_zfs_stages(store, root):
    """Return ``{CURIE: label}`` for every non-deprecated ZFS class at or below ``root`` (a ZFS CURIE).

    Raises if the walk finds nothing, so a renamed root or an emptied file fails here rather than producing an
    empty ids file.
    """
    root_iri = ZFS_IRI_PREFIX + root.split(":", 1)[1]
    query = f"""
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        SELECT DISTINCT ?x ?label WHERE {{
            ?x rdfs:subClassOf* <{root_iri}> .
            OPTIONAL {{ ?x rdfs:label ?label }}
            FILTER NOT EXISTS {{ ?x owl:deprecated true }}
        }}
    """
    stages = {}
    for row in store.query(query):
        iri = str(row["x"])
        if not iri.startswith("<" + ZFS_IRI_PREFIX):
            continue
        label = row["label"]
        stages[zfs_curie_from_iri(iri)] = parse_rdf_literal(str(label)) if label is not None else None
    if not stages:
        raise ValueError(f"No ZFS classes found at or below {root}")
    return stages


def write_zfs_ids_and_labels(infile, root, biolink_type, ids_outfile, labels_outfile, exclude=frozenset()):
    """Write the ZFS stages under ``root`` as an ids file (``CURIE\\t<type>``) and a labels file
    (``CURIE\\tlabel``), both sorted by CURIE so reruns are byte-identical. CURIEs in ``exclude`` are left out
    of both; each must be a stage the walk found, so a stale exclusion fails instead of silently doing nothing."""
    stages = read_zfs_stages(load_zfs(infile), root)
    missing = sorted(set(exclude) - set(stages))
    if missing:
        raise ValueError(f"Excluded ZFS stages {missing} are not under {root}")
    with open(ids_outfile, "w") as ids_out, open(labels_outfile, "w") as labels_out:
        for curie in sorted(set(stages) - set(exclude)):
            ids_out.write(f"{curie}\t{biolink_type}\n")
            if stages[curie]:
                labels_out.write(f"{curie}\t{stages[curie]}\n")
    logger.info("Wrote %d ZFS stages under %s", len(stages), root)
