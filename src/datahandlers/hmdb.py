from collections import Counter
from os import path
from zipfile import ZipFile

import xmltodict

from src.babel_utils import pull_via_urllib
from src.prefixes import HMDB
from src.util import get_config, get_logger

logger = get_logger(__name__)

HMDB_DOWNLOAD_URL = "https://hmdb.ca/system/downloads/current/"
HMDB_ZIP_FILENAME = "hmdb_metabolites.zip"


def pull_hmdb():
    """Download and unpack the HMDB metabolites dump.

    HMDB sits behind a Cloudflare bot challenge that no unattended client can pass, so
    raise_if_cloudflare_challenge() tells the operator to fetch the zip in a browser and drop it
    in place. An already-present zip is therefore used as-is rather than re-downloaded --
    pull_via_urllib() deletes its target before each attempt, so without this the manual copy
    would be wiped and the rule would fail again the same way.
    """
    dname = path.join(get_config()["download_directory"], "HMDB", HMDB_ZIP_FILENAME)
    if path.exists(dname):
        logger.info("Using previously downloaded %s instead of downloading it again.", dname)
    else:
        dname = pull_via_urllib(HMDB_DOWNLOAD_URL, HMDB_ZIP_FILENAME, decompress=False, subpath="HMDB")
    ddir = path.dirname(dname)
    with ZipFile(dname, "r") as zipObj:
        zipObj.extractall(ddir)


def tsv_value(hmdbident, value):
    """Return value for a TSV column, raising if it holds a tab or line break that would split the row.

    No name, synonym or SMILES in HMDB 5.0 does (docs/sources/HMDB/metabolite_field_counts.json),
    so this fails a future dump loudly rather than guessing how to repair it.
    """
    if "\t" in value or "\n" in value or "\r" in value:
        raise ValueError(f"{hmdbident} has a value with a tab or line break: {value!r}")
    return value


def handle_metabolite(metabolite, lfile, synfile, smifile):
    """Write one metabolite's label, synonyms and SMILES, skipping empty elements (xmltodict's None).

    An empty <name/> or <smiles/> would otherwise be written as the string "None"; HMDB 5.0 has 24
    empty <smiles/> and no empty <name/>.
    """
    hmdbident = f"{HMDB}:{metabolite['accession']}"
    if metabolite["name"] is not None:
        lfile.write(f"{hmdbident}\t{tsv_value(hmdbident, metabolite['name'])}\n")
    syns = metabolite["synonyms"]
    if (syns is not None) and ("synonym" in syns):
        # In some cases, syns['synonym'] may be a single string.
        # If so, we turn it into a single-element list.
        synonyms_list = syns["synonym"]
        if not isinstance(synonyms_list, list):
            synonyms_list = [synonyms_list]

        for sname in synonyms_list:
            if sname is None:
                continue
            synfile.write(f"{hmdbident}\toio:exact\t{tsv_value(hmdbident, sname)}\n")
    if metabolite.get("smiles") is not None:
        smifile.write(f"{hmdbident}\t{tsv_value(hmdbident, metabolite['smiles'])}\n")


def make_labels_and_synonyms_and_smiles(inputfile, labelfile, synfile, smifile):
    """Write HMDB labels, synonyms and SMILES from hmdb_metabolites.xml, one <metabolite> at a time.

    xmltodict's streaming mode (item_depth=2) hands each <metabolite> under the <hmdb> root to the
    callback as the same dict a whole-document parse would build, then drops it. Reading the whole
    file into a string and parsing it in one go peaked at ~30 GB on babel-1.17.

    Every child of <hmdb> must be a <metabolite>, as all 217,920 are in HMDB 5.0
    (docs/sources/HMDB/metabolite_field_counts.json). Anything else means the dump's layout has
    changed, so after the parse this raises ValueError naming every other element and its count,
    rather than skipping elements whose meaning nobody has checked.
    """
    others = Counter()

    with open(labelfile, "w") as lfile, open(synfile, "w") as sfile, open(smifile, "w") as smiles:

        def write_metabolite(path, metabolite):
            if path[-1][0] == "metabolite":
                handle_metabolite(metabolite, lfile, sfile, smiles)
            else:
                others[path[-1][0]] += 1
            return True  # Anything false-ish makes xmltodict stop parsing.

        with open(inputfile, "rb") as inf:
            xmltodict.parse(inf, item_depth=2, item_callback=write_metabolite)

    if others:
        raise ValueError(f"{inputfile} has elements other than <metabolite> under <hmdb>: {dict(others)}")
