"""Measure how close simple filters on species.json come to the genomes the Ensembl download selects.

The download chooses genomes from release 116's frozen species list, and
https://github.com/NCATSTranslator/Babel/issues/1438 asks how to choose them from the new platform's ``species.json``
instead. This prints, for a few filters on its fields, how many assemblies and species each takes and how many of the
selected ``ensembl`` genebuilds' assemblies it keeps; then, for each legacy species that could not be selected, the
assemblies under its taxon ID that have an ``ensembl`` genebuild.

Run from the repo root, after ``uv run snakemake get_ensembl`` (downloads species.json, ~60 MB, and the legacy list):

    uv run python docs/sources/ENSEMBL/scripts/species_json_filters.py babel_downloads/ENSEMBL

Last result (2026-12-16; the same on species.json of 2026-11-18 and 2026-12-09) is in #1438.
"""

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from src.datahandlers import ensembl
from src.util import get_config


def report(ensembl_dir):
    config = get_config()
    species_json = ensembl.fetch_species_json(config["ensembl_organisms_url"] + "species.json")
    legacy = {
        row["species"]: int(row["taxonomy_id"])
        for row in ensembl.fetch_legacy_species_list(config["ensembl_legacy_species_list_url"])
    }
    with open(Path(ensembl_dir) / "genesets.tsv", newline="") as inf:
        selected = {
            r["assembly"] for r in csv.DictReader(inf, delimiter="\t") if r["provider"] == ensembl.ENSEMBL_PROVIDER
        }
    with open(Path(ensembl_dir) / "selection.json") as inf:
        unselected = [u["species"] for u in json.load(inf)["unselected"]]

    # (species entry, accession, assembly entry) for every assembly with an `ensembl` genebuild.
    annotated = [
        (entry, accession, assembly)
        for entry in species_json["species"].values()
        for accession, assembly in entry["assemblies"].items()
        if ensembl.ENSEMBL_PROVIDER in assembly.get("genebuild_providers", {})
    ]
    print(f"species.json of {species_json['last_updated']}: {len(species_json['species']):,} entries")
    for name, keep in [
        ("ensembl genebuild", lambda entry, assembly: True),
        ("ensembl genebuild, no strain", lambda entry, assembly: not entry["strain"]),
        ("ensembl genebuild, level chromosome", lambda entry, assembly: assembly["level"] == "chromosome"),
    ]:
        kept = [(entry, accession) for entry, accession, assembly in annotated if keep(entry, assembly)]
        accessions = {accession for _, accession in kept}
        print(
            f"  {name}: {len(accessions):,} assemblies of {len({e['species_taxonomy_id'] for e, _ in kept}):,} species; "
            f"keeps {len(accessions & selected)} of the {len(selected)} selected"
        )
    most = Counter(entry["species_taxonomy_id"] for entry, _, _ in annotated).most_common(3)
    print(f"  most assemblies for one species taxon ID: {most}")

    by_taxon = defaultdict(set)
    for entry, accession, _ in annotated:
        by_taxon[entry["species_taxonomy_id"]].add(accession)
        by_taxon[entry["taxid"]].add(accession)
    print("Unselected legacy species, and the assemblies with an ensembl genebuild under their taxon ID:")
    for species in unselected:
        print(f"  {species} (NCBITaxon:{legacy[species]}): {', '.join(sorted(by_taxon[legacy[species]])) or 'none'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(f"usage: {sys.argv[0]} <ENSEMBL download directory>")
    report(sys.argv[1])
