"""Count MONDO's "equivalentObsolete" cross-references to retired Orphanet codes, by Orphanet status.

Regenerates the evidence behind the MONDO_Orphanet concord (``build_mondo_orphanet_concord()`` in
``src/createcompendia/diseasephenotype.py``) and ``MONDO_ORPHANET_STATUSES`` beside it:

- how many codes of each Orphanet ``Totalstatus`` MONDO names on a term with a cross-reference
  annotated ``MONDO:equivalentObsolete``, and whether any is named on two terms;
- for the retired codes Orphanet points elsewhere ("Moved to", "Referred to"), whether MONDO's term
  for the code is the one MONDO maps Orphanet's target to by exact match, which is what decides
  whether MONDO's route could also settle those codes (#1334);
- every "non rare in Europe" code, with the MONDO term the concord puts it with, if any.

MONDO is read from UberGraph with the same query the build uses
(``UberGraph.get_subclasses_and_xrefs_with_source()``), under the same two MONDO roots, so the counts
are those of the MONDO release UberGraph holds on the day it is run; the report names it.

Usage, on the pack the pipeline downloads (``uv run snakemake --cores 1
babel_downloads/ORDO/Orphanet_Nomenclature_Pack_EN.zip``)::

    uv run python docs/sources/Orphanet/scripts/count_mondo_equivalent_obsolete.py \\
        --pack babel_downloads/ORDO/Orphanet_Nomenclature_Pack_EN.zip \\
        --out docs/sources/Orphanet/mondo-equivalent-obsolete-2026.md
"""

import argparse
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from zipfile import ZipFile

from characterize_nomenclature import read_records, table

from src.babel_utils import norm
from src.createcompendia.diseasephenotype import MONDO_ORPHANET_STATUSES, get_xref_prefix_map
from src.datahandlers.orphanet import NON_RARE_IN_EUROPE, find_nomenclature_xml, normalize_orphanet_curie
from src.prefixes import MONDO, ORPHANET
from src.ubergraph import XREF_SOURCE_MONDO_EQUIVALENT_OBSOLETE, UberGraph

# The roots build_disease_obo_relationships() and build_mondo_orphanet_concord() read MONDO under.
MONDO_ROOTS = ("MONDO:0000001", "MONDO:0042489")

# MONDO terms per label query.
LABEL_BATCH = 200


def mondo_to_orphanet(results, mondo_prefixes):
    """Turn {MONDO term: targets} from UberGraph into {Orphanet CURIE: set of MONDO terms}."""
    by_code = defaultdict(set)
    for mondo_id, targets in results.items():
        if mondo_id.partition(":")[0] != MONDO:
            continue
        for target in targets:
            target = norm(target, mondo_prefixes)
            if target.partition(":")[0] == ORPHANET:
                by_code[target].add(mondo_id)
    return by_code


def fetch_mondo_version(uber):
    """Return the versionIRI of the MONDO UberGraph holds."""
    rows = uber.triplestore.query(
        """
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        SELECT ?version WHERE { ?ontology a owl:Ontology ; owl:versionIRI ?version .
                                FILTER(CONTAINS(STR(?version), "/mondo/")) }
        """,
        ["version"],
    )
    return ", ".join(sorted(row["version"] for row in rows)) or "unknown"


def fetch_mondo_labels(uber, curies):
    """Return {MONDO CURIE: rdfs:label} for ``curies``."""
    labels = {}
    curies = sorted(curies)
    for start in range(0, len(curies), LABEL_BATCH):
        values = " ".join(
            f"<http://purl.obolibrary.org/obo/MONDO_{c.partition(':')[2]}>" for c in curies[start : start + LABEL_BATCH]
        )
        rows = uber.triplestore.query(
            f"""
            PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
            SELECT ?term ?label FROM <http://reasoner.renci.org/ontology>
            WHERE {{ VALUES ?term {{ {values} }} ?term rdfs:label ?label . }}
            """,
            ["term", "label"],
            post=True,  # a GET of this many VALUES is refused (HTTP 403)
        )
        for row in rows:
            labels[f"{MONDO}:{row['term'].rsplit('_', 1)[1]}"] = row["label"]
    return labels


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--pack", required=True, help="Orphanet_Nomenclature_Pack_EN.zip")
    parser.add_argument("--out", required=True, help="Markdown report to write")
    args = parser.parse_args()

    with ZipFile(args.pack) as pack:
        member = find_nomenclature_xml(pack.namelist())
        root = ET.fromstring(pack.read(member))
    records = {normalize_orphanet_curie(f"{ORPHANET}:{r['orphacode']}"): r for r in read_records(root)}

    uber = UberGraph()
    mondo_prefixes = get_xref_prefix_map(MONDO)
    equivalent_obsolete, exact = defaultdict(set), defaultdict(set)
    for mondo_root in MONDO_ROOTS:
        sourced = uber.get_subclasses_and_xrefs_with_source(mondo_root, XREF_SOURCE_MONDO_EQUIVALENT_OBSOLETE)
        for code, terms in mondo_to_orphanet(sourced, mondo_prefixes).items():
            equivalent_obsolete[code] |= terms
        for code, terms in mondo_to_orphanet(uber.get_subclasses_and_exacts(mondo_root), mondo_prefixes).items():
            exact[code] |= terms

    out = [
        "# MONDO's equivalentObsolete cross-references to Orphanet",
        "",
        "Generated by",
        "[`scripts/count_mondo_equivalent_obsolete.py`](scripts/count_mondo_equivalent_obsolete.py); do not",
        "edit by hand.",
        "",
        f"- Orphanet: `{member}`, `ExtractionDate`",
        f"  {root.get('ExtractionDate')}",
        "- MONDO, as UberGraph holds it:",
        f"  <{fetch_mondo_version(uber)}>",
        f"- Orphanet codes MONDO names with `{XREF_SOURCE_MONDO_EQUIVALENT_OBSOLETE}`: {len(equivalent_obsolete)}",
        "",
        "## Codes by Orphanet status",
        "",
        '"In MONDO_Orphanet" is read from `MONDO_ORPHANET_STATUSES` in',
        "`src/createcompendia/diseasephenotype.py`.",
        "",
    ]
    by_status, on_two_terms = Counter(), Counter()
    for code, terms in equivalent_obsolete.items():
        status = records[code]["status"] if code in records else "not in the nomenclature"
        by_status[status] += 1
        if len(terms) > 1:
            on_two_terms[status] += 1
    out.append(
        table(
            ["Totalstatus", "Codes", "Named on more than one MONDO term", "In MONDO_Orphanet"],
            [
                [status, n, on_two_terms[status], "yes" if status in MONDO_ORPHANET_STATUSES else "no"]
                for status, n in sorted(by_status.items())
            ],
        )
    )
    code_counts_per_term = Counter(t for terms in equivalent_obsolete.values() for t in terms)
    shared = Counter()
    for code, terms in equivalent_obsolete.items():
        if any(code_counts_per_term[t] > 1 for t in terms):
            shared[records[code]["status"] if code in records else "not in the nomenclature"] += 1
    out += [
        "",
        "Codes that share their MONDO term with another code, by status:",
        "",
        *([f"- {status}: {n}" for status, n in sorted(shared.items())] or ["- none"]),
        "",
        "## Where Orphanet and MONDO put a retired code that Orphanet points elsewhere",
        "",
        "For each code MONDO names that Orphanet also points to another code, whether MONDO's term for",
        "the code is a term MONDO maps that other code to by exact match (the MONDO concord's mappings).",
        "",
    ]
    agreement = Counter()
    for code, terms in equivalent_obsolete.items():
        record = records.get(code)
        if record is None:
            continue
        for kind, target in record["associations"]:
            target_terms = exact.get(normalize_orphanet_curie(f"{ORPHANET}:{target}"), set())
            if not target_terms:
                verdict = "the other code has no MONDO exact match"
            elif terms & target_terms:
                verdict = "the same MONDO term"
            else:
                verdict = "a different MONDO term"
            agreement[(record["status"], kind, verdict)] += 1
    out.append(
        table(
            ["Totalstatus", "Orphanet's association", "MONDO puts the code on", "Codes"],
            [[*key, n] for key, n in sorted(agreement.items())],
        )
    )

    non_rare = sorted(
        (code for code, r in records.items() if r["status"] == NON_RARE_IN_EUROPE),
        key=lambda c: int(c.partition(":")[2].removeprefix("Orphanet_")),
    )
    with_term = [c for c in non_rare if c in equivalent_obsolete]
    labels = fetch_mondo_labels(uber, {t for c in with_term for t in equivalent_obsolete[c]})
    out += [
        "",
        f'## Every "{NON_RARE_IN_EUROPE}" code',
        "",
        f"{len(with_term)} of {len(non_rare)} have a MONDO term, which MONDO_Orphanet puts them with.",
        "",
        table(
            ["CURIE", "Orphanet's name", "MONDO term"],
            [
                [
                    code,
                    records[code]["name"],
                    ", ".join(f'{t} "{labels.get(t, "?")}"' for t in sorted(equivalent_obsolete.get(code, ())))
                    or "none",
                ]
                for code in non_rare
            ],
        ),
        "",
    ]
    with open(args.out, "w") as outf:
        outf.write("\n".join(out))


if __name__ == "__main__":
    main()
