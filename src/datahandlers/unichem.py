import gzip

from src.babel_utils import pull_via_wget
from src.prefixes import CHEBI, CHEMBLCOMPOUND, DRUGBANK, DRUGCENTRAL, HMDB, UNII

# global for this file
data_sources: dict = {
    "1": CHEMBLCOMPOUND,
    "2": DRUGBANK,
    # "4": GTOPDB is deliberately absent. Between the 2025dec11 and 2026jul22 builds UniChem began
    # assigning GtoPdb ligands stereo-less structures (98.5% of its GtoPdb InChIKeys in 2026jul22,
    # against 47.2% of GtoPdb's own), which put 5,728 GTOPDB IDs in the clique of the stereo-unspecified
    # record instead of the drug's. GtoPdb structures come from GtoPdb's ligands.tsv instead: see
    # rule chemical_unichem_concordia and docs/sources/GTOPDB/README.md (#1206). Don't re-add it
    # without rerunning docs/sources/GTOPDB/unichem-stereo/scripts/compare_gtopdb_inchikeys.py.
    # "6": KEGGCOMPOUND,  # Removed from UniChem — https://github.com/NCATSTranslator/Babel/issues/834
    "7": CHEBI,
    "14": UNII,
    "18": HMDB,
    # "22": PUBCHEM.COMPOUND is deliberately absent, for the same reason as GtoPdb above and from the
    # same UniChem change. In 2025sep1 and 2025dec11 UniChem's key differed from PubChem's own for
    # about 800 of 116 million CIDs; in 2026jul22 it differed for 2.47 million of 124 million, almost
    # all in the stereo layer, which split sirolimus and temsirolimus from their PubChem CIDs (#1165,
    # #1207). PubChem's keys come from PubChem's CID-InChI-Key.gz instead: see
    # make_pubchem_inchikey_concord() and docs/sources/UniChem/README.md.
    "34": DRUGCENTRAL,
}

_UNICHEM_HTTP_BASE = "http://ftp.ebi.ac.uk/pub/databases/chembl/UniChem/data/table_dumps/"

# Expected headers for UniChem table dumps — validated at filter/parse time.
# Note: upstream uses "ASSIGMENT" (missing 'N') in the reference file — this matches the upstream typo exactly.
UNICHEM_REFERENCE_TSV_HEADER = "UCI\tSRC_ID\tSRC_COMPOUND_ID\tASSIGMENT\n"
UNICHEM_STRUCT_TSV_HEADER = "UCI\tSTANDARDINCHI\tSTANDARDINCHIKEY\n"


def download_unichem_structure():
    """Download UniChem structure file. Gzip integrity is verified at download time; column-format
    validation happens in read_inchikeys() (called from write_unichem_concords).

    structure.tsv.gz is ~12GB, so we let wget itself retry+resume (--continue) across transient
    connection drops rather than relying on Snakemake's retries, which deletes the partial output
    before rerunning the rule and would restart the download from 0% every time."""
    pull_via_wget(
        _UNICHEM_HTTP_BASE, "structure.tsv.gz", decompress=False, subpath="UNICHEM", verify_gzip=True, retries=5
    )


def download_unichem_reference():
    """Download UniChem reference file. Gzip integrity is verified at download time; header and
    column-format validation happens in filter_unichem()."""
    pull_via_wget(
        _UNICHEM_HTTP_BASE, "reference.tsv.gz", decompress=False, subpath="UNICHEM", verify_gzip=True, retries=5
    )


def filter_unichem(ref_file, ref_filtered, source_ids):
    """Filter UniChem reference file to the sources in source_ids (UniChem SRC_IDs, the keys of
    data_sources).

    rule filter_unichem passes the source list in through ``params:`` rather than this function
    reading data_sources itself, so that Snakemake re-runs the rule whenever the list changes. A
    filtered file left over from an older list would otherwise be reused, since the rule's code
    and input are unchanged, and write_unichem_concords() would then meet rows for a source it no
    longer knows (or none for one it has just gained)."""
    srcs = set(source_ids)
    try:
        rf_handle = gzip.open(ref_file, "rt")
    except (OSError, gzip.BadGzipFile) as e:
        raise RuntimeError(f"Cannot open UniChem reference file {ref_file}: {e}") from e

    with rf_handle, open(ref_filtered, "w") as out:
        try:
            header_line = rf_handle.readline()
        except EOFError as e:
            raise RuntimeError(f"UniChem reference file {ref_file} is truncated (could not read header): {e}") from e

        if header_line != UNICHEM_REFERENCE_TSV_HEADER:
            raise ValueError(
                f"UniChem reference file {ref_file} has an unexpected header — "
                f"examine the file and update UNICHEM_REFERENCE_TSV_HEADER in src/datahandlers/unichem.py if the format has changed.\n"
                f"  Expected : {UNICHEM_REFERENCE_TSV_HEADER!r}\n"
                f"  Got      : {header_line!r}"
            )
        out.write(header_line)

        for line_num, line in enumerate(rf_handle, start=2):
            x = line.rstrip().split("\t")
            if len(x) < 4:
                raise ValueError(
                    f"UniChem reference file {ref_file} line {line_num}: "
                    f"expected ≥4 tab-separated columns, got {len(x)}: {line!r}"
                )
            if x[1] in srcs and x[3] == "1":
                # Only use rows with assignment == 1 (current), not 0 (obsolete)
                # As per https://chembl.gitbook.io/unichem/definitions/what-is-an-assignment
                out.write(line)
