import gzip
import json
from zipfile import ZipFile

from src.datahandlers.orphanet import write_orphanet_deprecated_properties
from src.predicates import OWL_DEPRECATED

MINI_NOMENCLATURE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<JDBOR ExtractionDate="2026-01-01" version="2026">
  <DisorderList count="3">
    <Disorder>
      <OrphaCode>558</OrphaCode>
      <Totalstatus>Active</Totalstatus>
      <Name>Marfan syndrome</Name>
    </Disorder>
    <Disorder>
      <OrphaCode>1000</OrphaCode>
      <Totalstatus>Inactive: Obsolete</Totalstatus>
      <Name>OBSOLETE: old disorder</Name>
    </Disorder>
    <Disorder>
      <OrphaCode>2000</OrphaCode>
      <Totalstatus>Inactive: Deprecated</Totalstatus>
      <Name>DEPRECATED: moved disorder</Name>
    </Disorder>
  </DisorderList>
</JDBOR>
"""


def _write_pack(path):
    with ZipFile(path, "w") as zf:
        zf.writestr(
            "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml",
            MINI_NOMENCLATURE_XML,
        )


def test_write_orphanet_deprecated_properties(tmp_path):
    pack = tmp_path / "pack.zip"
    _write_pack(pack)
    out_file = tmp_path / "ORDO_deprecated.jsonl.gz"

    write_orphanet_deprecated_properties(str(pack), str(out_file))

    with gzip.open(out_file, "rt", encoding="utf-8") as f:
        lines = [line for line in f.read().splitlines() if line.strip()]
    assert len(lines) == 2

    records = {json.loads(line)["curie"]: json.loads(line) for line in lines}

    assert records["ORDO:Orphanet_1000"]["predicate"] == OWL_DEPRECATED
    assert records["ORDO:Orphanet_1000"]["value"] == "Inactive: Obsolete"
    assert records["ORDO:Orphanet_1000"]["source"] == "Orphanet"

    assert records["ORDO:Orphanet_2000"]["predicate"] == OWL_DEPRECATED
    assert records["ORDO:Orphanet_2000"]["value"] == "Inactive: Deprecated"
    assert records["ORDO:Orphanet_2000"]["source"] == "Orphanet"

    assert "ORDO:Orphanet_558" not in records
