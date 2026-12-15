"""Tabulate the records of an Orphanet nomenclature pack, and where the released build puts the codes Babel skips.

Regenerates the evidence behind ``docs/sources/Orphanet/README.md``: how many Disorder records carry
each ``Totalstatus`` (with its ``FlagValue``) and whether ``src/datahandlers/orphanet.py`` ingests
it, how statuses split across ``DisorderType``, which codes a retired code points to (and their
status), whether any name or synonym is blank, padded or holds a tab or line break, and which names
open with an all-capitals marker such as "OBSOLETE:". The counts are read from the XML directly;
only the ingested/skipped split comes from the handler (``ACTIVE_STATUSES``), so the report shows
what the file holds and what the build keeps of it.

With ``--nodenorm`` it also asks the development Node Normalization service, which serves the last
released build, where each code that is not plain "Active" sits there: a clique of its own, a
shared clique, or absent. That part reflects the build NodeNorm serves on the day it is run, so the
report records the date. Builds before the move to Biolink 4.5.0 wrote Orphanet as ``orphanet:<n>``
rather than ``ORDO:Orphanet_<n>``, so each code is looked up under both spellings.

Besides the Markdown report it writes a CSV with one row per skipped code, which is the record of
what the change to skip them removed.

Usage, on the pack the pipeline downloads (``uv run snakemake --cores 1
babel_downloads/ORDO/Orphanet_Nomenclature_Pack_EN.zip``)::

    uv run python docs/sources/Orphanet/scripts/characterize_nomenclature.py \\
        --pack babel_downloads/ORDO/Orphanet_Nomenclature_Pack_EN.zip --nodenorm \\
        --out docs/sources/Orphanet/nomenclature-2026.md \\
        --csv-out docs/sources/Orphanet/skipped-codes-2026.csv
"""

import argparse
import csv
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date
from zipfile import ZipFile

import requests

from src.babel_utils import get_user_agent
from src.datahandlers.orphanet import (
    ACTIVE_STATUSES,
    INACTIVE_STATUSES,
    find_nomenclature_xml,
    normalize_orphanet_curie,
)

NODENORM_URL = "https://nodenormalization-sri.renci.org/get_normalized_nodes"

# How builds before Biolink 4.5.0 spelled an Orphanet CURIE, which NodeNorm serves until a build with
# ORDO:Orphanet_<n> is released.
LEGACY_CURIE_FORMAT = "orphanet:{}"

# CURIEs per NodeNorm request; the service accepts a few hundred comfortably.
NODENORM_BATCH = 400

# Examples of skipped codes shown per status in the Markdown; the CSV has them all.
EXAMPLES_PER_STATUS = 3

# A name that opens with an all-capitals marker and a colon, as Orphanet writes "OBSOLETE: ..." and
# "NON RARE IN EUROPE: ...".
MARKER_RE = re.compile(r"^([A-Z][A-Z ]+):")


def table(header, rows):
    """Render a Markdown table, escaping any ``|`` in a cell so an Orphanet name can't split its row."""

    def cell(value):
        return str(value).replace("|", "\\|")

    lines = ["| " + " | ".join(cell(h) for h in header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(cell(value) for value in row) + " |" for row in rows]
    return "\n".join(lines)


def ingested(status):
    """Say whether the handler writes codes with this status, from its own sets."""
    if status in ACTIVE_STATUSES:
        return "yes"
    if status in INACTIVE_STATUSES:
        return "no"
    return "unrecognized: the build stops"


def read_records(root):
    """Return one dict per Disorder record under ``root``, in file order."""
    records = []
    for disorder in root.find("DisorderList").findall("Disorder"):
        associations = []
        for association in disorder.findall("DisorderDisorderAssociationList/DisorderDisorderAssociation"):
            # The record is the association's RootDisorder (marked cycle="true") or its TargetDisorder;
            # only the first kind points from this record to another code.
            if association.find("RootDisorder") is not None and association.find("RootDisorder").get("cycle"):
                associations.append(
                    (
                        association.findtext("DisorderDisorderAssociationType/Name"),
                        association.findtext("TargetDisorder/OrphaCode"),
                    )
                )
        records.append(
            {
                "orphacode": disorder.findtext("OrphaCode"),
                "status": disorder.findtext("Totalstatus"),
                "flag": disorder.findtext("FlagValue"),
                "type": disorder.findtext("DisorderType/Name"),
                "name": disorder.findtext("Name"),
                "synonyms": [s.text for s in disorder.findall("SynonymList/Synonym")],
                "associations": associations,
            }
        )
    return records


def text_problems(records):
    """Count blank, padded and tab-bearing names and synonyms."""
    problems = Counter()
    for record in records:
        for kind, text in [("Name", record["name"])] + [("Synonym", s) for s in record["synonyms"]]:
            if text is None or not text.strip():
                problems[f"{kind} blank"] += 1
            elif text != text.strip():
                problems[f"{kind} padded"] += 1
            elif any(c in text for c in "\t\r\n"):
                problems[f"{kind} with a tab or line break"] += 1
    return problems


def fetch_nodenorm_placement(orphacodes):
    """Return, for each OrphaCode, its placement in NodeNorm and its clique leader, keyed by Babel's CURIE.

    Each code is looked up as both ``ORDO:Orphanet_<n>`` and ``orphanet:<n>`` (LEGACY_CURIE_FORMAT), and
    whichever NodeNorm knows is used; a code it knows under neither is "not in the build".
    """
    spellings = {
        code: [normalize_orphanet_curie(f"orphanet:{code}"), LEGACY_CURIE_FORMAT.format(code)] for code in orphacodes
    }
    queries = sorted(curie for curies in spellings.values() for curie in curies)
    nodes = {}
    session = requests.Session()
    session.headers["User-Agent"] = get_user_agent()
    for start in range(0, len(queries), NODENORM_BATCH):
        batch = queries[start : start + NODENORM_BATCH]
        response = session.post(NODENORM_URL, json={"curies": batch, "conflate": False}, timeout=300)
        response.raise_for_status()
        nodes.update(response.json())
    placement = {}
    for babel_curie, legacy_curie in spellings.values():
        node = nodes.get(babel_curie) or nodes.get(legacy_curie)
        if node is None:
            placement[babel_curie] = ("not in the build", "")
        elif len(node["equivalent_identifiers"]) == 1:
            placement[babel_curie] = ("a clique of its own", "")
        else:
            placement[babel_curie] = ("shares a clique", node["id"]["identifier"])
    return placement


def spread(items, n):
    """Pick ``n`` items spread evenly across ``items``, so the sample isn't just the lowest codes."""
    if len(items) <= n:
        return items
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--pack", required=True, help="Orphanet_Nomenclature_Pack_EN.zip")
    parser.add_argument("--out", required=True, help="Markdown report to write")
    parser.add_argument("--csv-out", required=True, help="CSV of every code the handler skips")
    parser.add_argument("--nodenorm", action="store_true", help="Look up codes that aren't Active in NodeNorm")
    args = parser.parse_args()

    with ZipFile(args.pack) as pack:
        member = find_nomenclature_xml(pack.namelist())
        root = ET.fromstring(pack.read(member))
    records = read_records(root)
    status_of = {r["orphacode"]: r["status"] for r in records}
    curie = {r["orphacode"]: normalize_orphanet_curie(f"orphanet:{r['orphacode']}") for r in records}

    status_flag = Counter((r["status"], r["flag"]) for r in records)
    type_status = Counter((r["type"], r["status"]) for r in records)
    associations = Counter(
        (r["status"], kind, status_of.get(target, "not in the file"))
        for r in records
        for kind, target in r["associations"]
    )
    markers = Counter((m.group(1), r["status"]) for r in records if (m := MARKER_RE.match(r["name"] or "")) is not None)
    problems = text_problems(records)
    placement = {}
    if args.nodenorm:
        placement = fetch_nodenorm_placement(r["orphacode"] for r in records if r["status"] != "Active")

    skipped = [r for r in records if r["status"] not in ACTIVE_STATUSES]
    with open(args.csv_out, "w", newline="") as csvf:
        writer = csv.writer(csvf, lineterminator="\n")
        writer.writerow(["curie", "status", "name", "points_to", "points_to_status", "nodenorm", "clique_leader"])
        for r in sorted(skipped, key=lambda r: int(r["orphacode"])):
            targets = "; ".join(f"{kind} {curie.get(t, t)}" for kind, t in r["associations"])
            target_statuses = "; ".join(status_of.get(t, "not in the file") for _, t in r["associations"])
            where, leader = placement.get(curie[r["orphacode"]], ("", ""))
            writer.writerow([curie[r["orphacode"]], r["status"], r["name"], targets, target_statuses, where, leader])

    by_status = defaultdict(list)
    for r in sorted(skipped, key=lambda r: int(r["orphacode"])):
        by_status[r["status"]].append(r)
    examples = [
        (curie[r["orphacode"]], status, r["name"], placement.get(curie[r["orphacode"]], ("not looked up",))[0])
        for status in sorted(by_status)
        for r in spread(by_status[status], EXAMPLES_PER_STATUS)
    ]

    disorder_list = root.find("DisorderList")
    out = [
        "# Orphanet nomenclature: what the pack holds",
        "",
        "Generated by [`scripts/characterize_nomenclature.py`](scripts/characterize_nomenclature.py);",
        "do not edit by hand.",
        "",
        f"- File: `{member}`",
        f"- `ExtractionDate`: {root.get('ExtractionDate')}; `version`: {root.get('version')}",
        f"- `DisorderList count`: {disorder_list.get('count')}; Disorder records read: {len(records)}",
        f"- Codes ingested: {len(records) - len(skipped)}; skipped: {len(skipped)}, listed in "
        f"[`{args.csv_out.rsplit('/', 1)[-1]}`]({args.csv_out.rsplit('/', 1)[-1]})",
        "",
        "## Records by `Totalstatus` and `FlagValue`",
        "",
        '"Ingested" is read from `ACTIVE_STATUSES` and `INACTIVE_STATUSES` in `src/datahandlers/orphanet.py`.',
        "",
        table(
            ["Totalstatus", "FlagValue", "Records", "Ingested"],
            [(s, f, n, ingested(s)) for (s, f), n in sorted(status_flag.items())],
        ),
        "",
        "## Records by `DisorderType` and `Totalstatus`",
        "",
        table(["DisorderType", "Totalstatus", "Records"], [(t, s, n) for (t, s), n in sorted(type_status.items())]),
        "",
        "## Codes a record points to, by the status of each",
        "",
        table(
            ["Record's Totalstatus", "Association", "Status of the code pointed to", "Count"],
            [(s, a, t, n) for (s, a, t), n in sorted(associations.items())],
        ),
        "",
        "## Names that open with an all-capitals marker",
        "",
        table(["Marker", "Totalstatus", "Records"], [(m, s, n) for (m, s), n in sorted(markers.items())])
        if markers
        else "None.",
        "",
        "## Blank, padded or tab-bearing names and synonyms",
        "",
        table(["Problem", "Count"], sorted(problems.items())) if problems else "None.",
    ]
    if args.nodenorm:
        status_of_curie = {curie[code]: status for code, status in status_of.items()}
        counts = Counter((status_of_curie[c], where) for c, (where, _) in placement.items())
        out += [
            "",
            f'## Where the released build puts codes that aren\'t plain "Active" (NodeNorm, {date.today()})',
            "",
            table(["Totalstatus", "Placement", "Codes"], [(s, w, n) for (s, w), n in sorted(counts.items())]),
        ]
    out += [
        "",
        "## Examples of skipped codes",
        "",
        f"{EXAMPLES_PER_STATUS} per status, spread evenly through each status's codes in numeric order.",
        "",
        table(["CURIE", "Totalstatus", "Name", "Released build"], examples),
    ]
    with open(args.out, "w") as outf:
        outf.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
