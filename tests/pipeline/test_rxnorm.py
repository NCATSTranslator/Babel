"""RxNorm pipeline tests.

The rxnorm_rrf_files fixture downloads config.yaml's rxnorm_version, which needs UMLS_API_KEY unless
babel_downloads/RxNorm/RXNCONSO.RRF is already cached. Skipped by default. Run with:
    uv run pytest tests/pipeline/test_rxnorm.py --pipeline --no-cov -v
"""

import pytest

from tests.pipeline.conftest import get_curies_from_ids_file


@pytest.mark.pipeline
def test_every_selected_rxcui_has_a_usable_rxnorm_atom(rxnorm_pipeline_outputs, rxnorm_rrf_files):
    """Every RXCUI in chemicals' ids/RXNORM has an English, unsuppressed SAB=RXNORM atom in RXNCONSO.

    This is the RxNorm side of https://github.com/NCATSTranslator/Babel/issues/70, where a UMLS CUI whose
    English atoms were all suppressed was still selected (by its MRSTY semantic type) and became a clique with no
    name. write_rxnorm_ids() selects an RXCUI from its RXNORM atoms after check_mrconso_line() has dropped the
    suppressed ones, so it should never select an RXCUI that has only obsolete or suppressed atoms.
    """
    selected = get_curies_from_ids_file(rxnorm_pipeline_outputs["chemicals"])
    assert selected, "ids/RXNORM is empty"

    usable = set()
    with open(rxnorm_rrf_files["rxnconso"]) as inf:
        for line in inf:
            x = line.split("|")
            # RXNCONSO columns: RXCUI(0) LAT(1) ... SAB(11) TTY(12) CODE(13) STR(14) SRL(15) SUPPRESS(16).
            if x[1] == "ENG" and x[11] == "RXNORM" and x[16] not in ("O", "E"):
                usable.add(f"RXCUI:{x[0]}")

    without = sorted(selected - usable)
    assert not without, f"{len(without)} selected RXCUIs have no usable RXNORM atom, e.g. {without[:10]}"
