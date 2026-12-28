"""Measure how close simple filters on species.json come to the genomes the Ensembl download selects.

The download takes the genomes listed in ``input_data/ensembl_genomes.tsv``, and
https://github.com/NCATSTranslator/Babel/issues/1438 asks how to choose them from the new platform's ``species.json``
instead. This prints, for a few filters on its fields, how many assemblies and species each takes and how many of the
selected ``ensembl`` genebuilds' assemblies it keeps. Then, for each genome of release 116, legacy Ensembl's last, whose
assembly the new platform doesn't have (and which the genome list therefore leaves out), it prints the assemblies under
its taxon ID that have an ``ensembl`` genebuild.

Run from the repo root (downloads species.json, ~60 MB, and release 116's species list):

    uv run python docs/sources/ENSEMBL/scripts/species_json_filters.py

Last result (2026-12-17, on species.json of 2026-12-09; the same on that of 2026-11-18) is in #1438.
"""

import csv
from collections import Counter, defaultdict

from src.datahandlers import ensembl
from src.util import get_config
from src.utils.http_download import fetch_url_bytes

# Release 116's species list: tab-separated, with a header line starting "#name". Frozen, as legacy Ensembl ended there.
LEGACY_SPECIES_LIST_URL = "https://ftp.ensembl.org/pub/release-116/species_EnsemblVertebrates.txt"


def unmatched_legacy_species(species_json):
    """Return {species: taxon ID} for each genome of release 116 with no version of its assembly in species.json.

    Includes those the list gives no assembly accession for.
    """
    bases = {
        accession.rpartition(".")[0] for entry in species_json["species"].values() for accession in entry["assemblies"]
    }
    text = fetch_url_bytes(LEGACY_SPECIES_LIST_URL).decode("utf-8")
    return {
        row["species"]: int(row["taxonomy_id"])
        for row in csv.DictReader(text.removeprefix("#").splitlines(), delimiter="\t")
        if row["assembly_accession"].strip().rpartition(".")[0] not in bases
    }


def report():
    species_json = ensembl.fetch_species_json(get_config()["ensembl_organisms_url"] + "species.json")
    genebuilds, _ = ensembl.select_genebuilds(species_json, ensembl.read_genome_list("input_data/ensembl_genomes.tsv"))
    selected = {g.assembly for g in genebuilds if g.provider == ensembl.ENSEMBL_PROVIDER}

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
    print("Release 116's unmatched genomes, and the assemblies with an ensembl genebuild under their taxon ID:")
    for species, taxon in unmatched_legacy_species(species_json).items():
        print(f"  {species} (NCBITaxon:{taxon}): {', '.join(sorted(by_taxon[taxon])) or 'none'}")


if __name__ == "__main__":
    report()
