"""Tests for babel-compare-resolution, the normalization comparison behind it, and the Babel Explorer links it makes.

The unit tests replace the services with the unedited dev responses in ``data/`` (see its README), which show
the #1206 regression: ``GTOPDB:5688`` sits with the stereo-unspecified ``CHEBI:91405``, not the drug
``CHEBI:66919``. One network test queries dev itself.
"""

import json
import pathlib
import urllib.parse

import pytest
import requests
import yaml

from src.model.inchikeys import InchikeyRelation
from src.reports import normalization_comparison as nc
from src.tools.compare_resolution import cli
from src.utils import translator_services as ts

DATA = pathlib.Path(__file__).parent / "data"
CURIES = ["CHEBI:66919", "CHEBI:91405", "GTOPDB:5688", "NOTAPREFIX:1"]


def _load(name):
    return json.loads((DATA / name).read_text())


@pytest.fixture
def fake_services(monkeypatch):
    """Serve the saved dev responses in place of the network, recording which URLs were asked."""
    calls = []

    def normalized_nodes(url, curies, conflate=True, drug_chemical_conflate=False):
        calls.append(("nodenorm", url))
        response = _load(f"dev_ruxolitinib_dc_{str(drug_chemical_conflate).lower()}.json")
        return {c: response.get(c) for c in curies}

    def name_lookup(url, name, limit=20):
        calls.append(("nameres", url))
        return _load("dev_lookup_ruxolitinib.json") if name == "ruxolitinib" else []

    def babel_version(url):
        return _load("dev_status.json")["babel_version"]

    monkeypatch.setattr(cli, "fetch_normalized_nodes", normalized_nodes)
    monkeypatch.setattr(cli, "fetch_name_lookup", name_lookup)
    monkeypatch.setattr(cli, "fetch_babel_version", babel_version)
    return calls


# BABEL EXPLORER LINKS


@pytest.mark.unit
def test_explorer_url_puts_state_in_the_fragment():
    """Should put each CURIE and target in the fragment, in order, with the CURIE colon escaped."""
    url = ts.babel_explorer_url(["CHEBI:50275", "CHEBI:77260"], targets=("dev", "ci", "prod", "test"))
    # The exact link gaurav gave as the format to use (Babel#559's comparison, without GTOPDB:5488).
    assert url == (
        "https://translatorsri.github.io/babel-explorer/nodenorm/#curie=CHEBI%3A50275&curie=CHEBI%3A77260"
        "&target=dev&target=ci&target=prod&target=test"
    )


@pytest.mark.unit
def test_explorer_url_writes_only_options_turned_off():
    """Should write an option only when it is False, since Babel Explorer defaults every option to on."""
    url = ts.babel_explorer_url(["CHEBI:9168"], targets=("dev",), drug_chemical_conflate=False, conflate=True)
    fragment = urllib.parse.parse_qs(urllib.parse.urlparse(url).fragment)
    assert fragment == {"curie": ["CHEBI:9168"], "target": ["dev"], "drug_chemical_conflate": ["false"]}


@pytest.mark.unit
@pytest.mark.parametrize("kwargs", [{"targets": ("staging",)}, {"individual_types": False}])
def test_explorer_url_rejects_unknown_targets_and_options(kwargs):
    """Should raise rather than build a link Babel Explorer would silently ignore part of."""
    with pytest.raises(ValueError):
        ts.babel_explorer_url(["CHEBI:9168"], **kwargs)


# COMPARISON


@pytest.mark.unit
def test_summarize_instance_reads_the_cliques():
    """Should find GTOPDB:5688 in the stereo-less clique, and CHEBI:66919 growing under DrugChemical conflation."""
    result = nc.summarize_instance(
        "dev", "2026jul22", CURIES, _load("dev_ruxolitinib_dc_false.json"), _load("dev_ruxolitinib_dc_true.json")
    )
    assert result.unconflated["GTOPDB:5688"].leader == "CHEBI:91405"
    assert result.unconflated["CHEBI:91405"].inchikeys == ("INCHIKEY:HFNKQEVNSGCOJV-UHFFFAOYSA-N",)
    assert "GTOPDB:5688" in result.unconflated["CHEBI:91405"].highlighted
    assert result.unconflated["NOTAPREFIX:1"] is None
    assert result.conflated["CHEBI:66919"].size > result.unconflated["CHEBI:66919"].size
    cliques = nc.distinct_cliques(result.unconflated)
    assert [c.leader for c in cliques] == ["CHEBI:66919", "CHEBI:91405"]
    assert nc.relate_cliques(*cliques) == InchikeyRelation.ONE_STEREO_UNSPECIFIED


@pytest.mark.unit
def test_summarize_clique_counts_a_repeated_member_once():
    """Should count each member once when dev repeats a conflated clique's members for each CURIE asked about."""
    response = _load("dev_insulin_gp_true.json")
    identifiers = [eq["identifier"] for eq in response["NCBIGene:3630"]["equivalent_identifiers"]]
    assert len(identifiers) == 2 * len(set(identifiers)), "the fixture no longer shows the repeats"
    summary = nc.summarize_clique(response["NCBIGene:3630"])
    assert summary.size == len(set(identifiers))
    assert summary.highlighted == ("DRUGBANK:DB16187",)
    assert nc.shared_identifiers([summary]) == {}


@pytest.mark.unit
@pytest.mark.parametrize("prefix", ["DrugCentral", "DRUGCENTRAL", "drugcentral"])
def test_summarize_clique_highlights_a_mixed_case_prefix(prefix):
    """Should list the members with a prefix however its case is typed, since DrugCentral isn't all upper case."""
    response = _load("dev_ruxolitinib_dc_false.json")
    assert nc.summarize_clique(response["CHEBI:66919"], (prefix,)).highlighted == ("DrugCentral:4190",)


@pytest.mark.unit
def test_same_label_curies_matches_whole_labels_only():
    """Should keep 'Ruxolitinib' and 'ruxolitinib' but not 'ruxolitinib phosphate' or 'RUXOLITINIB, (S)-'."""
    hits = _load("dev_lookup_ruxolitinib.json")
    assert nc.same_label_curies(hits, "ruxolitinib") == ["CHEBI:66919", "CHEBI:91405"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("label", "name"),
    [
        ("β-Tocopherol", "α-tocopherol"),
        ("(-)-epicatechin", "(+)-epicatechin"),
        ("(−)-epicatechin", "(+)-epicatechin"),  # U+2212 MINUS SIGN
        ("(±)-epicatechin", "(+)-epicatechin"),
        ("Iron(3+)", "iron(3-)"),
        ("Na+", "Na"),
        ("Tramadol(+-)", "tramadol"),  # PUBCHEM.COMPOUND:91898401
        ("", "---"),
        ("", ""),
    ],
)
def test_same_label_curies_keeps_different_substances_apart(label, name):
    """Should not match labels that differ in a Greek letter or a sign, nor any two labels with nothing in them."""
    assert nc.same_label_curies([{"curie": "X:1", "label": label}], name) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("label", "name"),
    [
        ("Α-TOCOPHEROL", "α-tocopherol"),  # a Greek capital alpha
        ("(−)-Epicatechin", "(-)-epicatechin"),  # U+2212 MINUS SIGN
        ("(+/-)-epicatechin", "(±)-epicatechin"),
        ("5‐fluorouracil", "5-Fluorouracil"),  # U+2010 HYPHEN
        ("omeprazole / sodium bicarbonate", "omeprazole + sodium bicarbonate"),
    ],
)
def test_same_label_curies_ignores_case_and_punctuation(label, name):
    """Should match labels that differ only in case, in punctuation, or in how the same sign is written."""
    assert nc.same_label_curies([{"curie": "X:1", "label": label}], name) == ["X:1"]


@pytest.mark.unit
def test_shared_identifiers_flags_a_member_of_two_cliques():
    """Should report an identifier two cliques both carry, as when two compendia claim one (#308)."""
    a = nc.CliqueSummary("CHEBI:64356", "Pregabalin", "", 3, (), (), ("CHEBI:64356", "MESH:D000069583"))
    b = nc.CliqueSummary("UMLS:C0657912", "pregabalin", "", 2, (), (), ("UMLS:C0657912", "MESH:D000069583"))
    assert nc.shared_identifiers([a, b]) == {"MESH:D000069583": ["CHEBI:64356", "UMLS:C0657912"]}


@pytest.mark.unit
def test_instance_disagreements_ignores_unreachable_instances():
    """Should list a CURIE whose leader differs between reachable instances, and skip one that errored."""
    summary = nc.CliqueSummary("CHEBI:66919", "", "", 1, (), ())
    other = nc.CliqueSummary("CHEBI:91405", "", "", 1, (), ())
    instances = [
        nc.InstanceResult("dev", unconflated={"GTOPDB:5688": other}),
        nc.InstanceResult("test", unconflated={"GTOPDB:5688": summary}),
        nc.InstanceResult("prod", error="timed out"),
    ]
    assert nc.instance_disagreements(instances, ["GTOPDB:5688"]) == {
        "GTOPDB:5688": {"dev": "CHEBI:91405", "test": "CHEBI:66919"}
    }


@pytest.mark.unit
def test_draft_babel_tests_is_valid_yaml_in_babel_validation_shape():
    """Should produce a block that parses to the same structure babel-validation reads from an issue."""
    block = nc.draft_babel_tests(
        [["GTOPDB:5688", "CHEBI:66919"]], [["CHEBI:66919", "CHEBI:91405"]], ["CHEBI:66919", "CHEBI:91405"]
    )
    assert yaml.safe_load(block) == {
        "babel_tests": {
            "ResolvesWith": [["GTOPDB:5688", "CHEBI:66919"]],
            "DoesNotResolveWith": [["CHEBI:66919", "CHEBI:91405"]],
            "Resolves": [["CHEBI:66919", "CHEBI:91405"]],
        }
    }


# RENDERED INSTANCE


def _clique(leader, label="", inchikeys=()):
    """A clique with only the parts the rendered relations depend on."""
    return nc.CliqueSummary(leader, label, "", 1, tuple(inchikeys), (), (leader, *inchikeys))


def _render(unconflated, conflated=None):
    """Render one instance as a single string; conflation changes nothing unless ``conflated`` is given."""
    instance = nc.InstanceResult("dev", unconflated=unconflated, conflated=conflated or unconflated)
    return "\n".join(nc._render_instance(instance, list(unconflated), ("MESH",)))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("unconflated", "expected"),
    [
        ({"A:1": _clique("A:1"), "A:2": _clique("A:1")}, "All of these CURIEs are in one clique."),
        (
            {"A:1": _clique("A:1"), "A:2": _clique("A:1"), "A:3": None},
            "1 of these 3 CURIEs does not normalize; the rest are in one clique.",
        ),
        ({"A:1": None, "A:2": None}, "None of these CURIEs normalize."),
    ],
)
def test_render_instance_says_one_clique_only_of_curies_that_normalize(unconflated, expected):
    """Should say every CURIE is in one clique only when every CURIE normalizes."""
    out = _render(unconflated)
    assert expected in out
    assert ("All of these CURIEs" in out) == (None not in unconflated.values())


@pytest.mark.unit
def test_render_instance_leaves_out_unrelated_unlabelled_cliques():
    """Should not treat two cliques with no label as having the same name."""
    out = _render({"RXCUI:1": _clique("RXCUI:1"), "RXCUI:2": _clique("RXCUI:2")})
    assert "`RXCUI:1` and `RXCUI:2`" not in out
    assert "1 more pair" in out


@pytest.mark.unit
def test_render_instance_lists_a_pair_that_conflation_joins():
    """Should list a pair that shares neither a skeleton nor a label when conflation joins it, as a gene and its protein."""
    gene, protein = _clique("NCBIGene:3630", "INS"), _clique("UniProtKB:P01308", "INS_HUMAN Insulin (sprot)")
    out = _render(
        {"NCBIGene:3630": gene, "UniProtKB:P01308": protein}, {"NCBIGene:3630": gene, "UniProtKB:P01308": gene}
    )
    assert "`NCBIGene:3630` and `UniProtKB:P01308`: at least one has no InChIKey; joined by conflation" in out


@pytest.mark.unit
def test_render_instance_reports_a_malformed_inchikey():
    """Should compare the InChIKeys that parse and list the one that doesn't, rather than raise."""
    good, stereoless = "INCHIKEY:HFNKQEVNSGCOJV-OAHLLOKOSA-N", "INCHIKEY:HFNKQEVNSGCOJV-UHFFFAOYSA-N"
    a = _clique("CHEBI:66919", "Ruxolitinib", [good, "INCHIKEY:HFNKQEVNSGCOJV"])
    b = _clique("CHEBI:91405", "ruxolitinib", [stereoless])
    out = _render({"CHEBI:66919": a, "CHEBI:91405": b})
    assert "`CHEBI:66919` and `CHEBI:91405`: same skeleton; one has no stereo layer" in out
    assert "- `INCHIKEY:HFNKQEVNSGCOJV` in `CHEBI:66919`" in out
    # One clique is not compared with anything, but its malformed key is still worth reporting.
    assert "- `INCHIKEY:HFNKQEVNSGCOJV` in `CHEBI:66919`" in _render({"CHEBI:66919": a})


# CLI


@pytest.mark.unit
def test_cli_report(fake_services, capsys):
    """Should report each instance's cliques, the relation, the Explorer link and a draft test block."""
    assert cli.main([*CURIES, "--target", "dev", "--same", "GTOPDB:5688,CHEBI:66919"]) == 0
    out = capsys.readouterr().out
    assert "## dev (Babel 2026jul22)" in out
    assert "| `NOTAPREFIX:1` | does not normalize |" in out
    assert "`CHEBI:66919` and `CHEBI:91405`: same skeleton; one has no stereo layer" in out
    assert "babel-explorer/nodenorm/#curie=CHEBI%3A66919" in out
    assert "    - ['GTOPDB:5688', 'CHEBI:66919']" in out
    # NOTAPREFIX:1 resolves nowhere, so it gets no Resolves guard.
    assert "    - ['CHEBI:66919', 'CHEBI:91405', 'GTOPDB:5688']" in out
    assert ("nodenorm", ts.NODENORM_INSTANCES["dev"]) in fake_services


@pytest.mark.unit
def test_cli_turns_both_conflations_off_then_on(fake_services, monkeypatch, capsys):
    """Should query once with GeneProtein and DrugChemical conflation both off, then once with both on."""
    asked = []

    def normalized_nodes(url, curies, conflate=True, drug_chemical_conflate=False):
        asked.append((conflate, drug_chemical_conflate))
        return dict.fromkeys(curies)

    monkeypatch.setattr(cli, "fetch_normalized_nodes", normalized_nodes)
    assert cli.main(["UniProtKB:P01308", "NCBIGene:3630"]) == 0
    assert asked == [(False, False), (True, True)]
    assert "GeneProtein" in capsys.readouterr().out


@pytest.mark.unit
def test_cli_name_adds_same_label_hits(fake_services, capsys, tmp_path):
    """Should add the NameRes hits labelled with --name, and write to --out when given."""
    out_file = tmp_path / "report.md"
    assert cli.main(["--name", "ruxolitinib", "--out", str(out_file)]) == 0
    report = out_file.read_text()
    assert "How 2 CURIEs normalize" in report
    assert ("nameres", ts.NAMERES_INSTANCES["dev"]) in fake_services
    assert capsys.readouterr().out == ""


@pytest.mark.unit
def test_cli_reports_an_unreachable_instance(fake_services, monkeypatch, capsys):
    """Should report an instance it can't reach and carry on with the others."""

    def failing_version(url):
        if url == ts.NODENORM_INSTANCES["test"]:
            raise requests.ConnectionError("no route to host")
        return "2026jul22"

    monkeypatch.setattr(cli, "fetch_babel_version", failing_version)
    assert cli.main(["CHEBI:66919", "--target", "dev", "--target", "test"]) == 0
    out = capsys.readouterr().out
    assert "Could not query this instance: no route to host" in out
    assert "## dev (Babel 2026jul22)" in out


@pytest.mark.unit
def test_cli_creates_the_output_directory_before_querying(fake_services, monkeypatch, tmp_path):
    """Should create --out's directory, and do it first, so a bad path can't lose a finished report."""
    out_file = tmp_path / "data" / "feedback-1438" / "compare.md"
    lookup = cli.fetch_name_lookup

    def lookup_after_directory(*args):
        assert out_file.parent.is_dir()
        return lookup(*args)

    monkeypatch.setattr(cli, "fetch_name_lookup", lookup_after_directory)
    assert cli.main(["--name", "ruxolitinib", "--out", str(out_file)]) == 0
    assert "How 2 CURIEs normalize" in out_file.read_text()


@pytest.fixture
def nameres_down(fake_services, monkeypatch):
    """Make every NameRes search fail, as when the deployment is down."""

    def failing_lookup(url, name, limit=20):
        raise requests.ConnectionError("no route to host")

    monkeypatch.setattr(cli, "fetch_name_lookup", failing_lookup)


@pytest.mark.unit
def test_cli_reports_a_failed_name_search(nameres_down, capsys):
    """Should say in the report that a --name search failed, since duplicates may be missing from it."""
    assert cli.main(["CHEBI:66919", "--name", "ruxolitinib"]) == 0
    out = capsys.readouterr().out
    assert "- `ruxolitinib` on dev: no route to host" in out
    assert "## dev (Babel 2026jul22)" in out


@pytest.mark.unit
def test_cli_blames_the_outage_when_only_a_name_is_given(nameres_down, capsys):
    """Should exit saying the search failed, not that NameRes doesn't know the name."""
    with pytest.raises(SystemExit):
        cli.main(["--name", "ruxolitinib"])
    err = capsys.readouterr().err
    assert "search for 'ruxolitinib' on dev failed: no route to host" in err
    assert "that NameRes finds" not in err


@pytest.mark.unit
def test_cli_rejects_a_one_curie_group(fake_services):
    """Should refuse a --same group with one CURIE, which can't assert anything."""
    with pytest.raises(ValueError):
        cli.main(["--same", "CHEBI:66919"])


# NETWORK


@pytest.mark.network
def test_dev_serves_ruxolitinib():
    """Should normalize CHEBI:66919 on dev NodeNorm and report a Babel version."""
    url = ts.NODENORM_INSTANCES["dev"]
    assert ts.fetch_babel_version(url)
    assert ts.fetch_normalized_nodes(url, ["CHEBI:66919"])["CHEBI:66919"]["id"]["identifier"] == "CHEBI:66919"
