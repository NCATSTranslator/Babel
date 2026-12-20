from src.babel_utils import pull_via_urllib
from src.prefixes import PANTHERPATHWAY


def pathway_file_location(version) -> tuple[str, str]:
    """Return (directory URL, file name) of a PANTHER pathway release's protein-to-pathway file.

    The directory is the release's own rather than current_release/: the file name has the version in it, so
    under current_release/ it stops existing on the day PANTHER publishes the next release.
    """
    return f"https://data.pantherdb.org/ftp/pathway/{version}/", f"SequenceAssociationPathway{version}.txt"


def pull_panther_pathways(version):
    """Download a PANTHER pathway release's file to PANTHER.PATHWAY/, under its own name.

    version is config.yaml's panther_pathway_version.
    """
    directory, name = pathway_file_location(version)
    pull_via_urllib(directory, name, decompress=False, subpath="PANTHER.PATHWAY")


def make_pathway_labels(infile, outfile):
    with open(infile) as inf:
        data = inf.read()
    lines = data.split("\n")
    wrote = set()
    with open(outfile, "w") as outf:
        for line in lines:
            x = line.strip().split("\t")
            if len(x) < 2:
                print(x)
                continue
            pw_id = f"{PANTHERPATHWAY}:{x[0]}"
            name = x[1]
            outline = f"{pw_id}\t{name}\n"
            if outline in wrote:
                continue
            outf.write(outline)
            wrote.add(outline)
