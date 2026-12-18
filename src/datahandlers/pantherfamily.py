import os
import urllib.error

from src.babel_utils import get_config
from src.metadata.provenance import write_metadata
from src.prefixes import PANTHERFAMILY
from src.util import ensure_parent_dir
from src.utils.http_download import download_url, is_transient_error


def family_file_location(version) -> tuple[str, str]:
    """Return (directory URL, file name) of a PANTHER release's human sequence classification file.

    The directory is the release's own rather than current_release/: the file name has the version in it, so
    under current_release/ it stops existing on the day PANTHER publishes the next release.
    """
    return (
        f"https://data.pantherdb.org/ftp/sequence_classifications/{version}/PANTHER_Sequence_Classification_files/",
        f"PTHR{version}_human",
    )


def pull_pantherfamily(version):
    """Download a PANTHER release's human sequence classification file to PANTHER.FAMILY/family.csv.

    version is config.yaml's panther_family_version. Uses HTTPS alone, because PANTHER no longer serves FTP
    (docs/sources/PANTHER/README.md, "Download"). download_url() retries transient failures with doubling waits and
    writes the file atomically. If the download still fails, raises RuntimeError with a manual-download command; an
    error writing the local file propagates unchanged.
    """
    url = "".join(family_file_location(version))
    ofilename = os.path.join(get_config()["download_directory"], PANTHERFAMILY, "family.csv")
    ensure_parent_dir(ofilename)
    try:
        download_url(url, ofilename)
    except Exception as e:
        # An HTTPError such as a 404 is not transient, but it is still the server failing, not the local disk.
        if not (isinstance(e, urllib.error.HTTPError) or is_transient_error(e)):
            raise
        # The command makes the directory because Snakemake removes an empty one when the rule fails, and renames the
        # file because a failed wget -O leaves an empty one, which Snakemake would accept as the rule's output.
        raise RuntimeError(
            f"Could not download the PANTHER family file.\n"
            f"  URL: {url}\n"
            f"  Local path: {ofilename}\n"
            f"  To download manually: mkdir -p '{os.path.dirname(ofilename)}' && wget '{url}' -O '{ofilename}.part'"
            f" && mv '{ofilename}.part' '{ofilename}'"
        ) from e


def pull_labels(infile, version, outfile, metadata_yaml):
    """Write PANTHER main-family and subfamily labels from infile to outfile, and their provenance to metadata_yaml.

    version is the release pull_pantherfamily() downloaded infile from, whose URL the metadata records as the source.
    """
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
                "url": "".join(family_file_location(version)),
            }
        ],
    )
