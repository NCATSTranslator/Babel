"""Tabulate the disorder statuses in an Orphanet nomenclature pack, for the "Disorder status" section of
docs/sources/Orphanet/README.md.

Each <Disorder> in ORPHAnomenclature_en_<year>.xml carries a <Totalstatus> ("Active", "Inactive: Obsolete", ...)
and a numeric <FlagValue>. src/datahandlers/orphanet.py decides from Totalstatus which disorders reach Babel, so
this prints, per status: how many disorders have it, their FlagValues, how many names start with an upper-case
marker such as "OBSOLETE:" (and which markers), and the types of their disorder-to-disorder associations
("Moved to", "Referred to").

Given a build's compendium DuckDBs (``--compendium-duckdb``, once per file), it also counts, per status, how many of
those codes the build shipped as singleton cliques and how many joined a larger clique: the cost of ingesting them.

Usage:
    uv run python docs/sources/Orphanet/scripts/count_statuses.py babel_downloads/ORDO/Orphanet_Nomenclature_Pack_EN.zip \
        [--compendium-duckdb <build>/duckdb/duckdbs/filename=Disease/compendium.duckdb ...]

The pack is what `uv run snakemake --cores 1 babel_downloads/ORDO/Orphanet_Nomenclature_Pack_EN.zip` downloads. A
build's compendium DuckDBs come from its `duckdb` rules, or from a published build's
`duckdb/duckdbs/filename=<Type>/compendium.duckdb` on stars.renci.org. Builds before Biolink 4.4.6 write Orphanet as
`orphanet:<n>`, later ones as `ORDO:Orphanet_<n>`; both are recognized.
"""

import argparse
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from zipfile import ZipFile

import duckdb

from src.datahandlers.orphanet import find_nomenclature_xml

# A name marker is an upper-case phrase ending in a colon at the start of the name, e.g. "OBSOLETE: " or
# "NON RARE IN EUROPE: ". Acronym names such as "MELAS" have no colon, so they don't count.
NAME_MARKER = re.compile(r"^([A-Z][A-Z ]+):\s")


def clique_sizes_by_code(duckdb_paths):
    """Map each Orphanet code shipped in the given compendium DuckDBs to the size of the clique it is in."""
    sizes = {}
    for path in duckdb_paths:
        with duckdb.connect(path, read_only=True) as db:
            rows = db.sql(
                """SELECT e.curie, c.clique_identifier_count FROM Edge e JOIN Clique c USING (clique_leader)
                   WHERE lower(e.curie) LIKE 'orphanet:%' OR e.curie LIKE 'ORDO:Orphanet\\_%' ESCAPE '\\'"""
            ).fetchall()
        for curie, size in rows:
            sizes[curie.split(":", 1)[1].removeprefix("Orphanet_")] = size
    return sizes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pack", help="Orphanet_Nomenclature_Pack_EN.zip")
    parser.add_argument(
        "--compendium-duckdb", action="append", default=[], help="a build's compendium.duckdb (repeatable)"
    )
    args = parser.parse_args()

    with ZipFile(args.pack) as pack:
        xml_name = find_nomenclature_xml(pack.namelist())
        root = ET.fromstring(pack.read(xml_name))

    sizes = clique_sizes_by_code(args.compendium_duckdb)
    in_build = defaultdict(Counter)
    count = Counter()
    flag_values = defaultdict(Counter)
    markers = defaultdict(Counter)
    associations = defaultdict(Counter)
    example = {}
    for disorder in root.find("DisorderList"):
        status = disorder.findtext("Totalstatus")
        name = disorder.findtext("Name")
        count[status] += 1
        flag_values[status][disorder.findtext("FlagValue")] += 1
        marker = NAME_MARKER.match(name)
        markers[status][marker.group(1) if marker else "(none)"] += 1
        for association in disorder.find("DisorderDisorderAssociationList"):
            associations[status][association.findtext("DisorderDisorderAssociationType/Name")] += 1
        size = sizes.get(disorder.findtext("OrphaCode"))
        in_build[status]["absent" if size is None else "singleton" if size == 1 else "joined"] += 1
        example.setdefault(status, f"{disorder.findtext('OrphaCode')} {name}")

    print(f"# {xml_name}: {sum(count.values())} disorders\n")
    build_column = sizes and " In build |"
    print(f"| Totalstatus | Disorders | FlagValue | Name marker | Associations |{build_column or ''} Example |")
    print("|---|---|---|---|---|" + ("---|" if sizes else "") + "---|")
    for status, n in count.most_common():

        def fmt(counter):
            return ", ".join(f"{key} ({value})" for key, value in counter.most_common()) or "none"

        print(
            f"| {status} | {n} | {fmt(flag_values[status])} | {fmt(markers[status])} | "
            f"{fmt(associations[status])} |"
            + (f" {fmt(in_build[status])} |" if sizes else "")
            + f" {example[status]} |"
        )


if __name__ == "__main__":
    main()
