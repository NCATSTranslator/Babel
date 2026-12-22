"""Characterize MONDO's MedDRA hasDbXrefs: how close to 1:1 they are, and what the collisions are.

This is the evidence behind ``OVERUSE_FILTERED_CONCORDS["MONDO_MEDDRA"]`` in
``src/createcompendia/diseasephenotype.py`` (docs/sources/MONDO/meddra/README.md). It reads a
``MONDO_MEDDRA`` concord -- the one ``get_disease_obo_relationships`` writes, or one written by the
same production call over UberGraph -- and UMLS's MedDRA atoms (``SAB=MDR`` in MRCONSO), and
writes:

* ``--summary``: rows, distinct subjects and targets, targets claimed by 2+ MONDO terms, worst
  fan-out, MONDO terms with 2+ MedDRA codes, and how many targets are MedDRA preferred terms (PT)
  versus lowest-level terms (LLT) or something else, or are absent from UMLS's copy of MedDRA.
* ``--collisions``: one row per (target, subject) for every MedDRA code claimed by 2+ MONDO
  terms, with both labels and the code's MedDRA term types, sorted so re-runs diff cleanly.
  These are the rows ``remove_overused_xrefs`` drops.

With ``--mondo-obo`` (``mondo.obo``, whose xrefs keep the ``source`` annotations UberGraph drops),
the summary also counts the rows by where MONDO says each mapping came from (``provenance()``):
most are Orphanet's own MedDRA mappings, which Orphanet marks exact (``source="Orphanet:437/e"``)
even where its MedDRA term is broader than its disease, and most of the rest come from EFO.

Usage::

    uv run python docs/sources/MONDO/meddra/scripts/analyze_meddra_xrefs.py \
        --concord babel_outputs/intermediate/disease/concords/MONDO_MEDDRA \
        --mondo-labels babel_downloads/MONDO/labels \
        --mrconso babel_downloads/UMLS/MRCONSO.RRF \
        --mondo-obo data/mondo-meddra/download/mondo.obo \
        --summary docs/sources/MONDO/meddra/xref-summary.json \
        --collisions docs/sources/MONDO/meddra/collisions.csv
"""

import argparse
import collections
import csv
import json
import re

from src.model.intermediates import read_concords
from src.prefixes import MEDDRA

# MRCONSO.RRF column positions (https://www.ncbi.nlm.nih.gov/books/NBK9685/table/ch03.T.concept_names_and_sources_file_mr/).
MRCONSO_CUI, MRCONSO_SAB, MRCONSO_TTY, MRCONSO_CODE, MRCONSO_STR = 0, 11, 12, 13, 14


def read_mdr_atoms(mrconso_path):
    """Return {MEDDRA curie: {"label": str, "ttys": set, "cuis": set}} from UMLS's MDR atoms.

    The label is the PT string where the code has one, else the first string seen.
    """
    atoms = {}
    with open(mrconso_path, encoding="utf-8", errors="replace") as inf:
        for line in inf:
            fields = line.split("|")
            if fields[MRCONSO_SAB] != "MDR":
                continue
            curie = f"{MEDDRA}:{fields[MRCONSO_CODE]}"
            entry = atoms.setdefault(curie, {"label": fields[MRCONSO_STR], "ttys": set(), "cuis": set()})
            entry["ttys"].add(fields[MRCONSO_TTY])
            entry["cuis"].add(fields[MRCONSO_CUI])
            if fields[MRCONSO_TTY] == "PT":
                entry["label"] = fields[MRCONSO_STR]
    return atoms


def read_labels(path):
    """Return {curie: label} from a Babel ``labels`` file (tab-separated CURIE, label)."""
    labels = {}
    with open(path, encoding="utf-8") as inf:
        for line in inf:
            curie, _, label = line.rstrip("\n").partition("\t")
            labels.setdefault(curie, label)
    return labels


def term_type(ttys):
    """Classify a code by MedDRA level: PT if it is a preferred term, else LLT, else whatever it is."""
    if not ttys:
        return "not in UMLS MDR"
    if "PT" in ttys:
        return "PT"
    if "LLT" in ttys:
        return "LLT"
    return "+".join(sorted(ttys))


def read_obo_meddra_sources(obo_path):
    """Return {(MONDO curie, MEDDRA curie): [source, ...]} from the ``xref: MedDRA:...`` lines of ``mondo.obo``."""
    sources, term = {}, None
    with open(obo_path, encoding="utf-8") as inf:
        for line in inf:
            if line.startswith("[Term]") or line.startswith("[Typedef]"):
                term = None
            elif line.startswith("id: "):
                term = line[4:].strip()
            elif term and line.lower().startswith("xref: meddra:"):
                code = line.split()[1].split(":", 1)[1]
                sources[(term, f"{MEDDRA}:{code}")] = re.findall(r'source="([^"]*)"', line)
    return sources


def provenance(sources):
    """Classify one mapping by its ``source`` annotations, strongest first.

    Orphanet's mapping relations are suffixed to its id: ``/e`` is Orphanet's "exact", and MONDO also
    carries ``/btnt``, ``/ntbt``, ``/specific`` and others. ``MONDO:equivalentTo`` and ``MONDO:relatedTo`` are
    MONDO's own curation.
    """
    if sources is None:
        return "not in mondo.obo"
    if not sources:
        return "no source"
    if "MONDO:equivalentTo" in sources:
        return "MONDO:equivalentTo"
    if any(s.startswith("Orphanet:") and s.endswith("/e") for s in sources):
        return "Orphanet exact (/e)"
    if any(s.startswith("Orphanet:") for s in sources):
        return "Orphanet, not exact"
    if any(s.startswith("EFO:") for s in sources):
        return "EFO"
    return "other: " + ", ".join(sorted({s.split(":")[0] for s in sources}))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--concord", required=True)
    parser.add_argument("--mondo-labels", required=True)
    parser.add_argument("--mrconso", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--collisions", required=True)
    parser.add_argument("--mondo-obo", help="mondo.obo, to count the rows by the source MONDO gives for each")
    args = parser.parse_args()

    rows = [(s, o) for s, _p, o in read_concords(args.concord)]
    by_target = collections.defaultdict(set)
    by_subject = collections.defaultdict(set)
    for subject, target in rows:
        by_target[target].add(subject)
        by_subject[subject].add(target)

    mdr = read_mdr_atoms(args.mrconso)
    mondo_labels = read_labels(args.mondo_labels)

    def ttys(curie):
        return mdr.get(curie, {}).get("ttys", set())

    collided = {t: s for t, s in by_target.items() if len(s) > 1}
    summary = {
        "rows": len(rows),
        "distinct_rows": len(set(rows)),
        "distinct_subjects": len(by_subject),
        "distinct_targets": len(by_target),
        "targets_claimed_by_2plus_subjects": len(collided),
        "rows_on_those_targets": sum(len(s) for s in collided.values()),
        "worst_fan_out": max((len(s) for s in by_target.values()), default=0),
        "subjects_with_2plus_targets": sum(1 for t in by_subject.values() if len(t) > 1),
        "targets_by_meddra_term_type": dict(sorted(collections.Counter(term_type(ttys(t)) for t in by_target).items())),
    }
    if args.mondo_obo:
        obo = read_obo_meddra_sources(args.mondo_obo)
        summary["rows_by_provenance"] = dict(
            sorted(collections.Counter(provenance(obo.get(row)) for row in rows).items())
        )
    with open(args.summary, "w") as outf:
        json.dump(summary, outf, indent=2)
        outf.write("\n")

    with open(args.collisions, "w", newline="") as outf:
        writer = csv.writer(outf, lineterminator="\n")
        writer.writerow(["target", "target_label", "target_term_type", "subject_count", "subject", "subject_label"])
        for target in sorted(collided, key=lambda t: (-len(collided[t]), t)):
            for subject in sorted(collided[target]):
                writer.writerow(
                    [
                        target,
                        mdr.get(target, {}).get("label", ""),
                        term_type(ttys(target)),
                        len(collided[target]),
                        subject,
                        mondo_labels.get(subject, ""),
                    ]
                )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
