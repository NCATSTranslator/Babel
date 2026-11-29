"""Tests for src/createcompendia/proteindomain.py."""

import pytest
import yaml

from src.categories import PROTEIN_DOMAIN
from src.createcompendia import proteindomain
from src.datahandlers import obo


class _FakeSubclassUberGraph:
    """Stand-in for src.ubergraph.UberGraph returning a fixed subclass closure (root included) per CURIE."""

    def __init__(self, closures):
        self._closures = closures

    def get_subclasses_of(self, iri):
        return [{"descendent": curie} for curie in self._closures.get(iri, [])]


@pytest.mark.unit
def test_write_ncit_ids_types_domains_and_leaves_out_epitopes(tmp_path, monkeypatch):
    """Every subclass of NCIT:C13379 "Protein Domain" should be written as ProteinDomain, except the
    NCIT:C13189 "Epitope" branch, which holds NCIT:C13239 "Hapten", a small molecule."""
    closures = {
        "NCIT:C13379": ["NCIT:C13379", "NCIT:C13339", "NCIT:C13189", "NCIT:C13239"],
        "NCIT:C13189": ["NCIT:C13189", "NCIT:C13239"],
    }
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeSubclassUberGraph(closures))
    outfile, metadata = tmp_path / "NCIT", tmp_path / "metadata-NCIT.yaml"

    proteindomain.write_ncit_ids(str(outfile), str(metadata))

    rows = dict(line.split("\t") for line in outfile.read_text().splitlines())
    assert rows == {"NCIT:C13379": PROTEIN_DOMAIN, "NCIT:C13339": PROTEIN_DOMAIN}
    assert yaml.safe_load(metadata.read_text())["counts"] == {"identifiers": 2}
