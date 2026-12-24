"""Unit tests for src.datahandlers.mods, which reads the Alliance of Genome Resources' gene descriptions."""

import json

import pytest

from src.datahandlers.mods import modmap, write_labels
from src.prefixes import WORMBASE

# The first record of each GENE-DESCRIPTION-JSON_<MOD>.json, release 9.3 (2026-12-10), with only the two fields read.
FIRST_GENES = {
    "WB": {"gene_id": "WB:WBGene00000001", "gene_name": "aap-1"},
    "FB": {"gene_id": "FB:FBgn0000001", "gene_name": "snRNA:4.5S"},
    "ZFIN": {"gene_id": "ZFIN:ZDB-GENE-000112-32", "gene_name": "couptf3"},
    "MGI": {"gene_id": "MGI:101757", "gene_name": "Cfl1"},
    "RGD": {"gene_id": "RGD:10043200", "gene_name": "Rps27a-ps29"},
    "SGD": {"gene_id": "SGD:S000000001", "gene_name": "TFC3"},
}


@pytest.mark.unit
def test_write_labels_puts_each_gene_under_babels_prefix(tmp_path):
    """Each gene should be written under Babel's prefix for its database, which for WormBase isn't the source's "WB",
    and a colon in the gene's name should be left alone."""
    for mod, prefix in modmap.items():
        (tmp_path / prefix).mkdir()
        source = tmp_path / prefix / f"GENE-DESCRIPTION-JSON_{prefix}.json"
        source.write_text(json.dumps({"data": [FIRST_GENES[mod]]}))

    write_labels(str(tmp_path))

    labels = {prefix: (tmp_path / prefix / "labels").read_text() for prefix in modmap.values()}
    assert labels == {
        WORMBASE: f"{WORMBASE}:WBGene00000001\taap-1\n",
        "FB": "FB:FBgn0000001\tsnRNA:4.5S\n",
        "ZFIN": "ZFIN:ZDB-GENE-000112-32\tcouptf3\n",
        "MGI": "MGI:101757\tCfl1\n",
        "RGD": "RGD:10043200\tRps27a-ps29\n",
        "SGD": "SGD:S000000001\tTFC3\n",
    }
