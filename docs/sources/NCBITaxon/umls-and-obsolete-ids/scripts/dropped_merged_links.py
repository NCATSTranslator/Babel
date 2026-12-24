"""Measure what dropping merged NCBITaxon links costs, against taxon cliques as they were before UMLS's NCBI atoms
were read.

Before, no UMLS row linked to an NCBITaxon, and MeSH's obsolete IDs went into the compendium as they were. The "before"
side is therefore the raw concords without UMLS's NCBITaxon rows; the "after" side is what the current
update_obsolete_ncbitaxon_ids() makes of the raw concords. Both are joined with glom(). Writes:

- dropped-merged-links.md: what becomes of each clique an obsolete ID used to lead; whether the records left without a
  taxon by two of the rules (merges into a broader taxon, and competing merged IDs) had one before; and how many of
  those links could be restored.
- dropped-merged-links.csv: every row those two rules drop, with the class NCBI gives the record's label under the taxon
  and the records that have the taxon instead.

Usage (from the repository root; takes about half a minute):

    PYTHONPATH=. uv run python docs/sources/NCBITaxon/umls-and-obsolete-ids/scripts/dropped_merged_links.py \\
        INTERMEDIATE/taxon/raw_concords babel_downloads "description of the inputs" \\
        docs/sources/NCBITaxon/umls-and-obsolete-ids
"""

import csv
import sys
import tempfile
import textwrap
from collections import Counter, defaultdict
from pathlib import Path

from glom_replay import CONCORDS, glommed_taxon

from src.createcompendia.taxon import (
    DROPPED_MERGED_AMBIGUOUS,
    DROPPED_MERGED_INTO_BROADER_TAXON,
    update_obsolete_ncbitaxon_ids,
)
from src.datahandlers.ncbitaxon import read_obsolete_taxa, read_taxon_names

RULES = [DROPPED_MERGED_INTO_BROADER_TAXON, DROPPED_MERGED_AMBIGUOUS]


def members_by_taxon(taxon_of):
    members = defaultdict(set)
    for record, taxon in taxon_of.items():
        if taxon:
            members[taxon].add(record)
    return members


def same_epithet(label, scientific_name):
    """Whether two names of two or more words end in the same one: a species moved to another genus usually keeps it."""
    a, b = label.casefold().split(), scientific_name.casefold().split()
    return len(a) > 1 and len(b) > 1 and a[-1] == b[-1]


def table(header, rows):
    return ["", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)] + [
        "| " + " | ".join(f"{cell:,}" if isinstance(cell, int) else cell for cell in row) + " |" for row in rows
    ]


def paragraph(text):
    # 100 columns, which rumdl (MD013) allows.
    return ["", textwrap.fill(text, width=100, break_on_hyphens=False, break_long_words=False)]


def main(raw_dir, downloads_dir, inputs_description, outdir):
    raw_dir, downloads_dir, outdir = Path(raw_dir), Path(downloads_dir), Path(outdir)
    taxdump = str(downloads_dir / "NCBITaxon" / "taxdump.tar")
    label_files = [str(downloads_dir / prefix / "labels") for prefix in ["MESH", "UMLS"]]
    with tempfile.TemporaryDirectory() as tmp:
        before_dir, after_dir = Path(tmp) / "before", Path(tmp) / "after"
        before_dir.mkdir()
        after_dir.mkdir()
        (before_dir / "NCBI_MESH").write_text((raw_dir / "NCBI_MESH").read_text())
        with open(raw_dir / "UMLS") as inf, open(before_dir / "UMLS", "w") as outf:
            outf.writelines(line for line in inf if "\tNCBITaxon:" not in line)
        _, decisions = update_obsolete_ncbitaxon_ids(
            {name: (str(raw_dir / name), str(after_dir / name)) for name in CONCORDS},
            taxdump,
            label_files,
            [str(downloads_dir / "UMLS" / "synonyms")],
        )
        before, after = glommed_taxon(before_dir), glommed_taxon(after_dir)

    merged, deleted = read_obsolete_taxa(taxdump)
    obsolete = set(merged) | deleted
    decisions_by_record = defaultdict(set)
    for d in decisions:
        decisions_by_record[d["identifier"]].add(d["decision"])

    # Cliques an obsolete ID used to lead. NCBITaxon is the first prefix for biolink:OrganismTaxon, so it led them all.
    outcomes = Counter()
    for taxon, members in members_by_taxon(before).items():
        if taxon not in obsolete:
            continue
        if any(after.get(record) for record in members):
            outcomes["joins a current taxon", ""] += 1
        else:
            reasons = sorted(set().union(*(decisions_by_record[r] for r in members if r.startswith("MESH:"))))
            outcomes["left without a taxon", ", ".join(reasons)] += 1

    rows = [d for d in decisions if d["decision"] in RULES]
    records = {d["identifier"] for d in rows}
    labels = {}
    for filename in label_files:
        with open(filename) as inf:
            for line in inf:
                curie, label = line.rstrip("\n").split("\t")[:2]
                if curie in records:
                    labels.setdefault(curie, label)
    taxon_names = read_taxon_names(taxdump, {d["current"] for d in rows})
    after_members = members_by_taxon(after)
    details = []
    for d in sorted(rows, key=lambda d: (d["decision"], d["current"], d["identifier"], d["obsolete"])):
        names = taxon_names[d["current"]]
        label = labels.get(d["identifier"], "")
        classes = set().union(*(c for name, c in names.items() if name.casefold() == label.casefold()))
        scientific_name = next(name for name, c in names.items() if "scientific name" in c)
        details.append(
            {
                "decision": d["decision"],
                "identifier": d["identifier"],
                "label": label,
                "obsolete": d["obsolete"],
                "current": d["current"],
                "current_scientific_name": scientific_name,
                "label_class": ", ".join(sorted(classes)),
                "same_epithet": "yes" if same_epithet(label, scientific_name) else "",
                "taxon_before": before.get(d["identifier"]) or "",
                "taxon_after": after.get(d["identifier"]) or "",
                "records_with_taxon": " ".join(sorted(after_members.get(d["current"], ()))),
            }
        )
    with open(outdir / "dropped-merged-links.csv", "w", newline="") as outf:
        writer = csv.DictWriter(outf, fieldnames=list(details[0]))
        writer.writeheader()
        writer.writerows(details)

    def taxon_kind(taxon):
        return "none" if not taxon else "obsolete ID" if taxon in obsolete else "current taxon"

    states = Counter()
    for identifier, taxon_before, taxon_after in {
        (r["identifier"], r["taxon_before"], r["taxon_after"]) for r in details
    }:
        states[identifier.split(":")[0], taxon_kind(taxon_before), taxon_kind(taxon_after)] += 1
    free = Counter(r["decision"] for r in details if not r["records_with_taxon"])
    totals = Counter(r["decision"] for r in details)
    competitors = defaultdict(dict)
    for r in details:
        if r["decision"] == DROPPED_MERGED_AMBIGUOUS:
            competitors[r["current"]][r["identifier"]] = bool(r["same_epithet"])
    epithets = Counter(min(sum(records.values()), 2) for records in competitors.values())

    lines = ["# What dropping merged NCBITaxon links costs"]
    lines += paragraph(f"Inputs: {inputs_description}.")
    lines += paragraph(
        "Before: the raw concords without UMLS's NCBITaxon rows, as Babel read them before this change. After: the raw "
        "concords resolved by `update_obsolete_ncbitaxon_ids()`. The rules are in `src/createcompendia/taxon.py`."
    )
    lines += ["", "## Cliques led by an obsolete NCBITaxon ID before"]
    lines += paragraph(
        f"{sum(outcomes.values()):,} cliques, each of which gets a new preferred identifier. The decisions are those "
        "on the rows of its MeSH record."
    )
    lines += table(
        ["after", "decisions", "cliques"], [(*key, n) for key, n in sorted(outcomes.items(), key=lambda kv: -kv[1])]
    )
    lines += ["", "## Records two of the rules leave without that taxon"]
    lines += paragraph(
        f"The {len(records):,} records with a row dropped by `{RULES[0]}` or `{RULES[1]}`, by the NCBITaxon their "
        "clique held:"
    )
    lines += table(["prefix", "before", "after", "records"], [(*key, n) for key, n in sorted(states.items())])
    lines += ["", "## Links that could be restored"]
    lines += paragraph(
        "A clique holds one MeSH and one UMLS identifier, so a dropped link could only be restored where no other "
        "record has the taxon:"
    )
    lines += table(["decision", "rows", "taxon has no record"], [(rule, totals[rule], free[rule]) for rule in RULES])
    lines += paragraph(
        f"Records compete for {len(competitors):,} taxa under `{DROPPED_MERGED_AMBIGUOUS}`. Choosing the one whose "
        "label ends in the same species epithet as the taxon's scientific name:"
    )
    lines += table(
        ["competitors with that epithet", "taxa"],
        [(name, epithets[n]) for n, name in [(1, "one"), (2, "several"), (0, "none")]],
    )
    (outdir / "dropped-merged-links.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:5])
