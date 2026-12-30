"""HP's SNOMED CT mappings, which HP's own releases stopped carrying in 2026-09-01.

Babel reads HP's terms and its other cross-references from UberGraph (diseasephenotype.py). HP 2026-09-01 removed
its UMLS and SNOMED CT hasDbXrefs (obophenotype/human-phenotype-ontology#11730), and HPO publishes no replacement
for the SNOMED CT ones, so this module reads them from two frozen files instead, both pinned in
``config.yaml: disease_hp_snomedct``:

* Monarch's hand-curated HPO-SNOMED CT mapping set (``hpo-snomed.sssom.tsv``), made with SNOMED International.
  It covers a few hundred HP terms, and for those it is the better source: of HP's own xrefs on the terms both
  cover, about a quarter point to a different SNOMED code.
* HP v2026-06-23, the last release with SNOMED CT xrefs, for every HP term the curated set doesn't cover.

diseasephenotype.build_hp_snomedct_concord() combines them. HP's UMLS links need no such file: see
docs/sources/HP/lost-xrefs/README.md for why, and for the numbers behind the choice of SNOMED CT sources.
"""

import csv
import re
from collections import defaultdict

from src.prefixes import HP, SNOMEDCT
from src.utils.http_download import download_pinned_url

# How each file spells a SNOMED CT concept. Both files are pinned by SHA-256, so these can't go stale: the curated
# set writes only SCTID:, and HP 2026-06-23 writes SNOMEDCT_US: on 4,594 xref lines and SNOMED_CT: on two
# (HP:0046507 "Bradypnea" and HP:0046508 "Abnormal cervical spine morphology"). Both spellings are read, as
# config.yaml: disease_xref_prefixes.HP reads them from UberGraph: neither of those two codes reaches its term any
# other way.
CURATED_SNOMED_PREFIX = "SCTID"
LEGACY_SNOMED_PREFIXES = frozenset({"SNOMEDCT_US", "SNOMED_CT"})

# The object the curated set gives when its curators looked for a SNOMED CT concept and found none (40 rows in
# the 2026-10-04 snapshot, all with the predicate skos:exactMatch). The HP term still counts as covered, so its
# 2026-06-23 xrefs are not used.
NO_TERM_FOUND = "sssom:NoTermFound"

EXACT_MATCH = "skos:exactMatch"

SNOMED_LOCAL_ID = re.compile(r"[0-9]+")


def pull_hp_snomedct_sources(curated, legacy_hp, curated_path, legacy_hp_path):
    """Download the two pinned files, each an entry ({url, sha256}) of config.yaml: disease_hp_snomedct."""
    download_pinned_url(curated["url"], curated_path, curated["sha256"])
    download_pinned_url(legacy_hp["url"], legacy_hp_path, legacy_hp["sha256"])


def _snomed_curie(prefix, local_id, source):
    """Return Babel's SNOMEDCT CURIE for a SNOMED CT concept, raising ValueError if local_id isn't a concept id."""
    if not SNOMED_LOCAL_ID.fullmatch(local_id):
        raise ValueError(f"{source}: {prefix}:{local_id} is not a SNOMED CT concept id")
    return f"{SNOMEDCT}:{local_id}"


def read_curated_snomed(sssom_path):
    """Read the curated HPO-SNOMED CT SSSOM file.

    Returns ``(exact, covered)``: ``exact`` maps each HP CURIE to the set of SNOMEDCT CURIEs it has an
    exactMatch to, and ``covered`` is every HP CURIE the file has any row for, under any predicate. An HP term
    the curators mapped only as broad, narrow or close, or found no SNOMED CT concept for, is in ``covered`` but
    not ``exact``.

    Raises ValueError on a row whose subject isn't HP, or whose exactMatch object is neither a SCTID nor
    NO_TERM_FOUND: a new shape in a new snapshot should be looked at before it is read as an equivalence.
    """
    exact = defaultdict(set)
    covered = set()
    with open(sssom_path, newline="") as inf:
        lines = (line for line in inf if not line.startswith("#"))
        for row in csv.DictReader(lines, delimiter="\t"):
            subject, predicate, obj = row["subject_id"], row["predicate_id"], row["object_id"]
            if subject.partition(":")[0] != HP:
                raise ValueError(f"{sssom_path}: subject {subject!r} is not an {HP} CURIE")
            covered.add(subject)
            if predicate != EXACT_MATCH or obj == NO_TERM_FOUND:
                continue
            prefix, _, local_id = obj.partition(":")
            if prefix != CURATED_SNOMED_PREFIX:
                raise ValueError(f"{sssom_path}: {subject} has an exactMatch to {obj!r}, not a {CURATED_SNOMED_PREFIX}")
            exact[subject].add(_snomed_curie(prefix, local_id, sssom_path))
    return dict(exact), covered


def read_obo_xrefs(obo_path, prefixes):
    """Return ``(prefix, local id)`` of each non-obsolete term's ``xref: <prefix>:...`` lines in an OBO file, for
    every prefix in ``prefixes``.

    A line parser rather than an OBO library, since it needs only three kinds of line. It takes the first token
    after ``xref:``, so a trailing description or ``{source=...}`` qualifier, which HP 2026-06-23's SNOMED CT and
    UMLS xrefs don't have, wouldn't be read as part of the id.
    """
    xrefs = defaultdict(set)
    obsolete = set()
    term = None
    in_term = False  # The header, before the first stanza, holds no terms.
    with open(obo_path) as inf:
        for line in inf:
            line = line.rstrip("\n")
            if line.startswith("["):
                term = None
                in_term = line == "[Term]"
            elif not in_term:
                continue
            elif line.startswith("id: "):
                term = line[len("id: ") :].strip()
            elif line.strip() == "is_obsolete: true" and term:
                obsolete.add(term)
            elif line.startswith("xref: ") and term:
                xref_prefix, _, local_id = line[len("xref: ") :].split()[0].partition(":")
                if xref_prefix in prefixes:
                    xrefs[term].add((xref_prefix, local_id))
    return {term: ids for term, ids in xrefs.items() if term not in obsolete}


def read_legacy_snomed(obo_path):
    """Return each non-obsolete HP term's SNOMEDCT CURIEs, from the SNOMED CT xrefs of an hp.obo, under either of
    LEGACY_SNOMED_PREFIXES."""
    return {
        term: {_snomed_curie(prefix, local_id, obo_path) for prefix, local_id in ids}
        for term, ids in read_obo_xrefs(obo_path, LEGACY_SNOMED_PREFIXES).items()
    }
