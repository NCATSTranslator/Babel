"""Unit test for the source-impact report CLI, end to end on synthetic data.

A fixture lays down two anatomy datasets in a temporary intermediate root:

- ``EXISTING`` — stands in for the current Babel set (four singleton cliques).
- ``NEWSOURCE`` — the source under evaluation, with concord rows chosen so that adding
  it produces a meaningful mix of clique changes against ``EXISTING``: two pure-new
  cliques, one expanded clique, and one merged clique.

The test drives the real ``src.tools.source_impact_report.cli.main`` in synthetic mode — the
same entrypoint the EMAPA pipeline test exercises — but because the intermediate files
are synthetic the whole run is offline and fast, so this is a ``unit`` test rather than
a ``pipeline`` one.
"""

import json

import pytest

import src.createcompendia.diseasephenotype as diseasephenotype
import src.util as util
from src.categories import CLINICAL_FINDING, PHENOTYPIC_FEATURE
from src.reports.source_impact import preferred_curie
from src.tools.source_impact_report.cli import PIPELINE_CONFIG, _build_lookup_context, _list_source_files, main
from src.util import get_config


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def synthetic_intermediate(tmp_path):
    """Build an intermediate root holding the current-Babel set and the source to add.

    Returns the intermediate-root path, an (empty) compendia-root path, and the name of
    the source under evaluation.
    """
    root = tmp_path / "intermediate"
    anatomy = root / "anatomy"

    # Dataset 1 — the current Babel set: four anatomy identifiers, no cross-references,
    # so each is its own singleton clique before NEWSOURCE is added.
    _write(
        anatomy / "ids" / "EXISTING",
        "UBERON:0001\tbiolink:AnatomicalEntity\n"
        "UBERON:0002\tbiolink:AnatomicalEntity\n"
        "GO:0000003\tbiolink:CellularComponent\n"
        "UBERON:0010\tbiolink:AnatomicalEntity\n",
    )

    # Dataset 2 — the source being added. NEWSRC:1 and NEWSRC:4 have no overlap with
    # EXISTING (pure-new); NEWSRC:2 cross-references into the UBERON:0001 clique
    # (expands it); NEWSRC:3 cross-references both UBERON:0002 and GO:0000003, bridging
    # two previously separate cliques (a merge).
    _write(
        anatomy / "ids" / "NEWSOURCE",
        "NEWSRC:1\tbiolink:AnatomicalEntity\n"
        "NEWSRC:2\tbiolink:AnatomicalEntity\n"
        "NEWSRC:3\tbiolink:AnatomicalEntity\n"
        "NEWSRC:4\tbiolink:GrossAnatomicalStructure\n",
    )
    _write(
        anatomy / "concords" / "NEWSOURCE",
        "NEWSRC:2\txref\tUBERON:0001\nNEWSRC:3\txref\tUBERON:0002\nNEWSRC:3\txref\tGO:0000003\n",
    )

    return {
        "intermediate_root": root,
        "compendia_root": tmp_path / "compendia",
        "source": "NEWSOURCE",
    }


@pytest.mark.unit
def test_cli_synthetic_report_covers_all_sections(synthetic_intermediate, tmp_path):
    output = tmp_path / "NEWSOURCE-impact-report.md"

    exit_code = main(
        [
            "--source",
            synthetic_intermediate["source"],
            "--mode",
            "synthetic",
            "--intermediate-root",
            str(synthetic_intermediate["intermediate_root"]),
            "--compendia-root",
            str(synthetic_intermediate["compendia_root"]),
            "--output",
            str(output),
            "--format",
            "md",
            "--no-biolink-lookup",
        ]
    )

    assert exit_code == 0, "CLI should exit 0 for a discoverable source in synthetic mode"
    report = output.read_text()

    # Header and the four documented sections.
    assert "# Source impact report: NEWSOURCE" in report
    assert "## 1. Identifiers added" in report
    assert "## 2. Biolink types" in report
    assert "## 3. Cross-references added" in report
    assert "## 4. Clique impact" in report
    assert "Comparison mode: synthetic" in report

    # Section 1: 4 identifiers under one prefix, one pipeline.
    assert "- NEWSRC: 4" in report
    assert "- anatomy: 4" in report

    # Section 2: both declared biolink types are counted, and the overall roll-up across
    # pipelines is present.
    assert "### Overall declared type breakdown" in report
    assert "biolink:AnatomicalEntity: 3" in report
    assert "biolink:GrossAnatomicalStructure: 1" in report

    # Section 3: 3 concord rows, partner prefixes UBERON x2 / GO x1.
    assert "3 cross-reference rows" in report
    assert "UBERON: 2" in report
    assert "GO: 1" in report

    # Section 4: the overlap with EXISTING yields 2 pure-new, 1 expanded, 1 merged.
    assert "2 new cliques composed only of NEWSOURCE identifiers" in report
    assert "1 existing cliques contain NEWSOURCE identifiers" in report
    assert "1 existing cliques will be merged" in report

    # Markdown hygiene: the report is committed to docs/, so it must satisfy the repo
    # markdown linter — every list item preceded by a blank line or another list item
    # (MD032), and no trailing blank lines (MD012).
    report_lines = report.split("\n")
    for i, line in enumerate(report_lines[1:], start=1):
        if line.lstrip().startswith("- "):
            prev = report_lines[i - 1]
            assert not prev.strip() or prev.lstrip().startswith("- "), (
                f"list item not preceded by a blank line or list item: {line!r}"
            )
    assert report == report.rstrip("\n") + "\n", "report must end with exactly one newline"


@pytest.mark.unit
def test_cli_synthetic_report_json_diff_counts(synthetic_intermediate, tmp_path):
    output = tmp_path / "NEWSOURCE-impact-report.json"

    exit_code = main(
        [
            "--source",
            synthetic_intermediate["source"],
            "--mode",
            "synthetic",
            "--intermediate-root",
            str(synthetic_intermediate["intermediate_root"]),
            "--compendia-root",
            str(synthetic_intermediate["compendia_root"]),
            "--output",
            str(output),
            "--format",
            "json",
            "--no-biolink-lookup",
        ]
    )

    assert exit_code == 0
    payload = json.loads(output.read_text())

    assert payload["source"] == "NEWSOURCE"
    assert payload["total_identifier_count"] == 4
    assert payload["total_concord_row_count"] == 3
    assert payload["pipelines"] == ["anatomy"]
    assert payload["declared_type_counts_overall"] == {
        "biolink:AnatomicalEntity": 3,
        "biolink:GrossAnatomicalStructure": 1,
    }

    anatomy_diff = payload["clique_diffs"]["anatomy"]
    assert anatomy_diff["pure_new_clique_count"] == 2
    assert anatomy_diff["expanded_clique_count"] == 1
    assert anatomy_diff["merged_clique_count"] == 1


# ----
# PIPELINE_CONFIG / config.yaml CONSISTENCY
# ----


@pytest.mark.unit
@pytest.mark.parametrize(
    ("pipeline", "config_key"),
    [("anatomy", "anatomy_outputs"), ("disease", "disease_outputs"), ("process", "process_outputs")],
)
def test_compendium_files_match_config_outputs(pipeline, config_key):
    """A pipeline's PIPELINE_CONFIG biolink types should cover exactly the compendium files
    that Snakemake builds for it. Adding a biolink type to config.yaml's ``<pipeline>_outputs``
    without adding the matching constant to the CLI (or vice versa) should fail here."""
    assert set(PIPELINE_CONFIG[pipeline]["compendium_files"]) == set(get_config()[config_key])


@pytest.mark.unit
def test_list_source_files_follows_config_order(tmp_path):
    """Source files should come in config.yaml's order, which is the compendium rule's, then any others
    alphabetically, with metadata sidecars left out."""
    for name in ("EC", "GO", "MONDO_close", "UMLS", "metadata-GO.yaml"):
        (tmp_path / name).write_text("")
    listed = [p.name for p in _list_source_files(tmp_path, ["UMLS", "GO", "EC"])]
    assert listed == ["UMLS", "GO", "EC", "MONDO_close"]


# ----
# DISEASE CLASSIFIER AND THE BIOLINK LOOKUP
# ----

# An EFO measurement clique: every member typed ClinicalFinding, every prefix one Biolink registers for it.
_MEASUREMENT_CLIQUE = frozenset({"EFO:0004339", "NCIT:C25347"})
_MEASUREMENT_TYPES = {"EFO:0004339": CLINICAL_FINDING, "NCIT:C25347": CLINICAL_FINDING}


class _FakeToolkit:
    """Stands in for the Biolink Model toolkit: get_element(name).id_prefixes, for the three disease types."""

    _ID_PREFIXES = {
        "Disease": ["MONDO", "DOID"],
        "PhenotypicFeature": ["HP", "EFO", "NCIT"],
        "ClinicalFinding": ["LOINC", "NCIT", "EFO"],
    }

    def get_element(self, name):
        prefixes = self._ID_PREFIXES.get(name)
        return None if prefixes is None else type("Element", (), {"id_prefixes": prefixes})()


def _forbid_model_fetch(monkeypatch):
    """Make any fetch of the Biolink Model fail the test, as it would fail the report offline."""

    def fetch(*args, **kwargs):
        raise AssertionError("the report fetched the Biolink Model")

    monkeypatch.setattr(diseasephenotype, "clinical_finding_prefixes", fetch)
    monkeypatch.setattr(util, "get_biolink_model_toolkit", fetch)
    monkeypatch.setattr(util, "get_biolink_prefix_map", fetch)


@pytest.mark.unit
def test_disease_report_looks_up_clinical_finding_prefixes(monkeypatch, tmp_path):
    """The build writes ClinicalFinding cliques into PhenotypicFeature.txt, so ClinicalFinding has no compendium file,
    but the report still needs its id_prefixes: they pick the preferred CURIE of a clique it types ClinicalFinding (NCIT
    before EFO, as NodeFactory orders them) and decide whether its members survive."""
    _forbid_model_fetch(monkeypatch)
    monkeypatch.setattr(util, "get_biolink_model_toolkit", lambda version: _FakeToolkit())
    lookup = _build_lookup_context(
        pipelines=["disease"], types_by_pipeline={}, downloads_root=tmp_path, skip_biolink=False
    )
    assert lookup.prefix_priority_by_type[CLINICAL_FINDING] == ["LOINC", "NCIT", "EFO"]
    biolink_type = lookup.clique_classifier["disease"](_MEASUREMENT_CLIQUE, _MEASUREMENT_TYPES)
    assert biolink_type == CLINICAL_FINDING
    assert preferred_curie(_MEASUREMENT_CLIQUE, biolink_type, lookup.prefix_priority_by_type) == "NCIT:C25347"


@pytest.mark.unit
def test_disease_report_without_biolink_lookup_fetches_nothing(monkeypatch, tmp_path):
    """--no-biolink-lookup promises no network fetches, so the disease classifier must not ask the Biolink Model which
    prefixes it registers for ClinicalFinding. Without them a measurement clique is reported as the PhenotypicFeature
    whose file the build writes it into."""
    _forbid_model_fetch(monkeypatch)
    lookup = _build_lookup_context(
        pipelines=["disease"], types_by_pipeline={}, downloads_root=tmp_path, skip_biolink=True
    )
    assert lookup.prefix_priority_by_type == {}
    assert lookup.clique_classifier["disease"](_MEASUREMENT_CLIQUE, _MEASUREMENT_TYPES) == PHENOTYPIC_FEATURE
