"""Tabulate how UMLS decorates the names in its labels for the records in the taxon concords.

update_obsolete_ncbitaxon_ids() settles conflicting NCBITaxon links by asking which record is named after a taxon,
and undecorated_label() in src/createcompendia/taxon.py removes a leading rank ("Genus Eptesicus"), SNOMED CT's
"(organism)" and NCBI's "<...>" first. This counts every leading rank word, trailing "(...)" and trailing "<...>" among those labels,
which is what that function's choice of what to remove rests on. A record is "contested" if it links to several
taxa, or shares a taxon with another record of its prefix: only those labels ever decide anything.

Writes label-decorations.md to OUTDIR. Usage (from the repository root):

    PYTHONPATH=. uv run python docs/sources/NCBITaxon/umls-and-obsolete-ids/scripts/label_decorations.py \\
        INTERMEDIATE/taxon/raw_concords babel_downloads docs/sources/NCBITaxon/umls-and-obsolete-ids
"""

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from src.createcompendia.taxon import ncbitaxon_link, undecorated_label
from src.model.intermediates import read_concords
from src.util import Text

CONCORDS = ["UMLS", "NCBI_MESH"]
# Any word ending in a rank, so that a rank undecorated_label() doesn't know is counted too. The names of real genera
# ("Chalepogenus") end this way as well, so only a word that is a rank by itself, with or without a prefix, counts.
RANK = re.compile(
    r"^((?:sub|super|infra|parv|epi)?(?:genus|family|order|class|phylum|kingdom|tribe|species|section|series|cohort|"
    r"clade|domain|division))\s",
    re.IGNORECASE,
)
DECORATIONS = {
    "leading rank": RANK,
    'trailing "(...)"': re.compile(r"\s\(([^()]*)\)$"),
    'trailing "<...>"': re.compile(r"\s<([^<>]*)>$"),
}
# How many values of each decoration to list; the rest are summed in one row.
LISTED = 25


def read_records(raw_dir):
    """Return the MeSH and UMLS records in the raw concords, and those of them whose links are contested."""
    records = set()
    taxa_of = defaultdict(set)
    records_of = defaultdict(set)
    for name in CONCORDS:
        for row in read_concords(str(Path(raw_dir) / name)):
            link = ncbitaxon_link(row)
            if link:
                records.add(link[0])
                taxa_of[link[0]].add(link[1])
                records_of[(Text.get_prefix(link[0]), link[1])].add(link[0])
            else:
                records |= {row[0], row[2]}
    contested = {record for record, taxa in taxa_of.items() if len(taxa) > 1}
    contested |= {record for group in records_of.values() if len(group) > 1 for record in group}
    return records, contested


def main(raw_dir, downloads_dir, outdir):
    records, contested = read_records(raw_dir)
    counts = {decoration: Counter() for decoration in DECORATIONS}
    contested_counts = {decoration: Counter() for decoration in DECORATIONS}
    examples = {}
    # Whether undecorated_label() removes this value: False until a label with it comes out without it.
    removed = {decoration: defaultdict(bool) for decoration in DECORATIONS}
    for prefix in ["MESH", "UMLS"]:
        with open(Path(downloads_dir) / prefix / "labels") as inf:
            for line in inf:
                curie, label = line.rstrip("\n").split("\t")[:2]
                if curie not in records:
                    continue
                for decoration, pattern in DECORATIONS.items():
                    match = pattern.search(label)
                    if not match:
                        continue
                    value = match[1].casefold()
                    counts[decoration][value] += 1
                    contested_counts[decoration][value] += curie in contested
                    examples.setdefault((decoration, value), (curie, label))
                    removed[decoration][value] |= not pattern.search(undecorated_label(label.casefold()))

    lines = [
        "# How UMLS decorates the names in its taxon labels",
        "",
        f"Among the labels of the {len(records):,} MeSH and UMLS records in the raw taxon concords,",
        f"{len(contested):,} of which have a contested link to NCBITaxon. Written by",
        "`scripts/label_decorations.py`; `undecorated_label()` in `src/createcompendia/taxon.py` says",
        "which of these are removed before a label is compared with a taxon's names, and why.",
    ]
    for decoration, counter in counts.items():
        lines += [
            "",
            f"## {decoration[0].upper()}{decoration[1:]}",
            "",
            "| value | labels | contested | removed | example |",
            "|---|---:|---:|---|---|",
        ]
        ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0]))
        for value, n in ranked[:LISTED]:
            curie, label = examples[(decoration, value)]
            contested_n = contested_counts[decoration][value]
            lines.append(
                f"| {value} | {n:,} | {contested_n:,} | {'yes' if removed[decoration][value] else 'no'} | `{curie}` `{label}` |"
            )
        rest = ranked[LISTED:]
        if rest:
            total = sum(n for _, n in rest)
            contested_n = sum(contested_counts[decoration][value] for value, _ in rest)
            removed_n = sum(removed[decoration][value] for value, _ in rest)
            lines.append(f"| ({len(rest):,} others) | {total:,} | {contested_n:,} | {removed_n:,} of them | |")
    (Path(outdir) / "label-decorations.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:4])
