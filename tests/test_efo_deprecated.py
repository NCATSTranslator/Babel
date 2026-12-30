import gzip
import json

from src.datahandlers.efo import EFOgraph
from src.predicates import OWL_DEPRECATED

MINI_EFO_OWL = """<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:efo="http://www.ebi.ac.uk/efo/"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
  <owl:Class rdf:about="http://www.ebi.ac.uk/efo/EFO_0003063">
    <owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>
    <efo:reason_for_obsolescence>outdated</efo:reason_for_obsolescence>
  </owl:Class>
  <owl:Class rdf:about="http://www.ebi.ac.uk/efo/EFO_0009999">
    <owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>
  </owl:Class>
  <owl:Class rdf:about="http://www.ebi.ac.uk/efo/EFO_0000001">
    <rdfs:label>experimental factor</rdfs:label>
  </owl:Class>
</rdf:RDF>
"""


def test_write_efo_deprecated_properties(tmp_path):
    owl_file = tmp_path / "efo.owl"
    owl_file.write_text(MINI_EFO_OWL, encoding="utf-8")
    out_file = tmp_path / "efo_deprecated.jsonl.gz"

    graph = EFOgraph(str(owl_file))
    graph.write_EFO_deprecated_properties(str(out_file))

    with gzip.open(out_file, "rt", encoding="utf-8") as f:
        lines = [line for line in f.read().splitlines() if line.strip()]
    assert len(lines) == 2

    records = {json.loads(line)["curie"]: json.loads(line) for line in lines}

    assert records["EFO:0003063"]["predicate"] == OWL_DEPRECATED
    assert records["EFO:0003063"]["value"] == "outdated"
    assert records["EFO:0003063"]["source"] == "EFO"

    assert records["EFO:0009999"]["predicate"] == OWL_DEPRECATED
    assert records["EFO:0009999"]["value"] == "true"
    assert records["EFO:0009999"]["source"] == "EFO"

    assert "EFO:0000001" not in records
