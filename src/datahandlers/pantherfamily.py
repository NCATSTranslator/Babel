import ftplib
import os
import urllib.error

from src.babel_utils import get_config, pull_via_ftp
from src.metadata.provenance import write_metadata
from src.prefixes import PANTHERFAMILY
from src.util import ensure_parent_dir, get_logger
from src.utils.http_download import download_url, is_transient_error

logger = get_logger(__name__)

FTP_HOST = "ftp.pantherdb.org"
# PANTHER's HTTP mirror of FTP_HOST: the same paths, below this.
HTTP_ROOT = "https://data.pantherdb.org/ftp"


def family_file_location(version) -> tuple[str, str]:
    """Return (directory, file name) of a PANTHER release's human sequence classification file, on FTP_HOST.

    The directory is the release's own rather than current_release/: the file name has the version in it, so
    under current_release/ it stops existing on the day PANTHER publishes the next release.
    """
    return f"/sequence_classifications/{version}/PANTHER_Sequence_Classification_files/", f"PTHR{version}_human"


def pull_pantherfamily(version, source_url_file):
    """Download a PANTHER release's human sequence classification file to PANTHER.FAMILY/family.csv.

    version is config.yaml's panther_family_version. Tries FTP first, then PANTHER's HTTPS mirror of the same file,
    since ftp.pantherdb.org may not answer (docs/sources/PANTHER/README.md, "Download"). The mirror goes through
    download_url(), which retries transient failures with doubling waits and writes the file atomically. If the mirror
    also fails with a network error, raises RuntimeError with a manual-download command; an error writing the local
    file propagates unchanged.

    Writes the URL the file actually came from to source_url_file, so pull_labels() can record it as the source.
    """
    ftp_dir, ftp_file = family_file_location(version)
    outfile = f"{PANTHERFAMILY}/family.csv"
    config = get_config()
    ofilename = os.path.join(config["download_directory"], outfile)

    try:
        pull_via_ftp(FTP_HOST, ftp_dir, ftp_file, outfilename=outfile)
        _write_source_url(source_url_file, f"ftp://{FTP_HOST}{ftp_dir}{ftp_file}")
        return
    except ftplib.all_errors as e:
        logger.warning(f"FTP download from {FTP_HOST} failed ({e}); falling back to HTTP mirror.")

    http_url = HTTP_ROOT + ftp_dir + ftp_file
    ensure_parent_dir(ofilename)
    try:
        download_url(http_url, ofilename)
    except Exception as e:
        # An HTTPError such as a 404 is not transient, but it is still the mirror failing, not the local disk.
        if not (isinstance(e, urllib.error.HTTPError) or is_transient_error(e)):
            raise
        # The command has to leave both of get_pantherfamily's outputs: if either is missing, Snakemake deletes the
        # other and reruns the rule. It makes the directory because Snakemake removes an empty one when the rule fails.
        raise RuntimeError(
            f"Both FTP and HTTP downloads failed for PANTHER family file.\n"
            f"  URL: {http_url}\n"
            f"  Local path: {ofilename}\n"
            f"  To download manually: mkdir -p '{os.path.dirname(ofilename)}' && wget '{http_url}' -O '{ofilename}'"
            f" && echo '{http_url}' > '{source_url_file}'\n"
            f"  If you get the file from another URL, put that one in both places: the build records it as the source."
        ) from e
    _write_source_url(source_url_file, http_url)


def _write_source_url(source_url_file, url):
    with open(source_url_file, "w") as f:
        f.write(url + "\n")


def pull_labels(infile, source_url_file, outfile, metadata_yaml):
    """Write PANTHER main-family and subfamily labels from infile to outfile, and their provenance to metadata_yaml.

    source_url_file is the file pull_pantherfamily() wrote: the URL infile was downloaded from, FTP or the HTTPS
    mirror, which the metadata records as the source.
    """
    with open(source_url_file) as f:
        source_url = f.read().strip()
    SUBFAMILY_COLUMN = 3
    MAINFAMILY_NAME_COLUMN = 4
    SUBFAMILY_NAME_COLUMN = 5
    done = set()
    with open(infile) as inf, open(outfile, "w") as labelf:
        for raw_line in inf:
            line = raw_line.strip()
            parts = line.split("\t")
            if len(parts) < 5:
                continue
            sf = parts[SUBFAMILY_COLUMN]
            mf = sf.split(":")[0]  # PTHR10845:SF155 -> PTHR10845
            mfname = parts[MAINFAMILY_NAME_COLUMN]  # REGULATOR OF G PROTEIN SIGNALING
            sfname = parts[SUBFAMILY_NAME_COLUMN]  # REGULATOR OF G-PROTEIN SIGNALING 18
            if mf not in done:
                main_family = f"{PANTHERFAMILY}:{mf}"
                # panther_families.append(main_family)
                # labels[main_family]=mfname
                labelf.write(f"{main_family}\t{mfname}\n")
                done.add(mf)
            if sf not in done:
                sub_family = f"{PANTHERFAMILY}:{sf}"
                # panther_families.append(sub_family)
                # labels[sub_family]=sfname
                labelf.write(f"{sub_family}\t{sfname}\n")
                done.add(sf)

    write_metadata(
        metadata_yaml,
        typ="transform",
        name="pantherfamily.pull_labels()",
        description="Main families and subfamily labels extracted from PANTHER Sequence Classification human.",
        sources=[
            {
                "type": "download",
                "name": "PANTHER Sequence Classification: Human",
                "url": source_url,
            }
        ],
    )
