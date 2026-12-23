import gzip
import json

import requests

from src.babel_utils import pull_via_wget
from src.prefixes import PUBCHEMCOMPOUND
from src.utils.download import HTTP_TIMEOUT_SECS


def pull_pubchem():
    files = ["CID-MeSH", "CID-Synonym-filtered.gz", "CID-Title.gz"]
    pull(files)


def pull_pubchem_structures():
    files = ["CID-InChI-Key.gz", "CID-SMILES.gz"]
    pull(files)


def pull(files):
    for f in files:
        pull_via_wget(
            "https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/Extras/", f, decompress=False, subpath=PUBCHEMCOMPOUND
        )


def pull_rxnorm_annotations(outname):
    pagenum = 1
    base_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/annotations/heading/JSON/?source=NLM%20RxNorm%20Terminology&heading_type=Compound&heading=RXCUI&page={pagenum}&response_type=save&response_basename=PubChemAnnotations_NLM%20RxNorm%20Terminology_heading%3DRXCUI"
    response = requests.get(base_url, timeout=HTTP_TIMEOUT_SECS)
    base_response = response.json()
    n_pages = base_response["Annotations"]["TotalPages"]
    for pagenum in range(2, n_pages + 1):
        base_url = f"https://pubchem.ncbi.nlm.nih.gov/rest/pug_view/annotations/heading/JSON/?source=NLM%20RxNorm%20Terminology&heading_type=Compound&heading=RXCUI&page={pagenum}&response_type=save&response_basename=PubChemAnnotations_NLM%20RxNorm%20Terminology_heading%3DRXCUI"
        response = requests.get(base_url, timeout=HTTP_TIMEOUT_SECS)
        new_results = response.json()
        base_response["Annotations"]["Annotation"] += new_results["Annotations"]["Annotation"]
    with open(outname, "w") as outf:
        outf.write(json.dumps(base_response, indent=4))


def make_labels_or_synonyms(infile, outfile):
    with gzip.open(infile, "r") as inf, open(outfile, "w") as outf:
        for undecoded_line in inf:
            line = undecoded_line.decode("latin1")
            x = line.strip().split("\t")
            outf.write(f"{PUBCHEMCOMPOUND}:{x[0]}\t{x[1]}\n")
