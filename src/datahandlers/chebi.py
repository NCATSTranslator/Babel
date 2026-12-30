from src.babel_utils import pull_via_ftp


def pull_chebi():
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/SDF",
        "chebi.sdf.gz",
        decompress_data=True,
        outfilename="CHEBI/ChEBI_complete.sdf",
    )
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "database_accession.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/database_accession.tsv",
    )
    # database_accession.tsv names its source and curation status by number only; source.tsv and
    # status.tsv are the lookup tables that turn those into "KEGG COMPOUND" / "PubChem Compound" and
    # "CHECKED" / "OK" / "SUBMITTED". Resolving by name rather than hardcoding the ids means a
    # renumbering fails loudly instead of silently changing which rows the ingest accepts.
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "source.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/source.tsv",
    )
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "status.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/status.tsv",
    )
    # Secondary IDs for every ChEBI entry. The SDF's SECONDARY_ID tag has the same values but only for
    # entries with a structure, which leaves out roles and classes such as CHEBI:176783 "vitamin C".
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "secondary_ids.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/secondary_ids.tsv",
    )
    # Every entry ChEBI publishes. secondary_ids.tsv also merges IDs into entries that ChEBI has withdrawn, and
    # chemicals.read_chebi_replacements() uses this list to leave those out.
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "compounds.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/compounds.tsv",
    )


def x(inputfile, labelfile, synfile):
    pass
