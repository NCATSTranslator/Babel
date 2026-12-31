"""Tests for ``src/reports/duplicate_curie_routes.py``, the duplicate-CURIE route tracer.

The fixtures are a miniature of the 2026jul22 situation behind Babel issues #308 and #513: a UMLS
CUI typed T116 sits in a UMLS-led Protein clique and, via a DrugCentral xref, in a CHEBI-led
SmallMolecule clique; its MeSH descriptor is claimed by the chemical ids file and reaches Protein
only through the protein UMLS concord. The report rows are shaped exactly as the two build reports
write them (a `Protein.txt[biolink:Protein, leader=..., name=...]; ...` occurrences column, and
DuckDB's list reprs), since the parsers are the part most likely to drift.
"""

import shutil
import textwrap

import duckdb
import pytest
import requests

from src.reports import duplicate_curie_routes as routes
from src.util import get_config

pytestmark = pytest.mark.unit


def _write_parquet(con, path, columns, rows):
    con.execute(f"CREATE OR REPLACE TABLE t({', '.join(f'{c} VARCHAR' for c in columns)})")
    con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(columns))})", rows)
    con.execute(f"COPY t TO '{path}' (FORMAT PARQUET)")


@pytest.fixture
def build(tmp_path):
    """A tiny build directory: the two duplicate reports plus Identifier/Concord Parquet exports."""
    for directory in ("reports/umls", "reports/duckdb", "duckdb"):
        (tmp_path / directory).mkdir(parents=True)
    inter = "/runs/x/babel_outputs/intermediate"
    umls_csv = tmp_path / routes.UMLS_DUPLICATES_REPORT
    umls_csv.write_text(
        textwrap.dedent(
            """\
            umls_curie,umls_label,tui_set,tui_set_labels,num_compendia,num_distinct_cliques,duplicate_scope,occurrences
            UMLS:C0000578,5-hydroxytryptophan,T116|T121,"Amino Acid, Peptide, or Protein|Pharmacologic Substance",2,2,cross-file,"Protein.txt[biolink:Protein, leader=UMLS:C0000578, name=5-hydroxytryptophan]; SmallMolecule.txt[biolink:SmallMolecule, leader=CHEBI:17780, name=Oxitriptan]"
            UMLS:C0016390,Foam Cells,T025,Cell,2,2,cross-file,"Cell.txt[biolink:Cell, leader=CL:0000517, name=macrophage derived foam cell]; PhenotypicFeature.txt[biolink:PhenotypicFeature, leader=HP:0003651, name=Foam cells; with a semicolon]"
            """
        )
    )
    duckdb_tsv = tmp_path / routes.DUCKDB_DUPLICATES_REPORT
    duckdb_tsv.write_text(
        textwrap.dedent(
            """\
            curie\tclique_leaders\tfilenames\tconflations\tclique_leader_count
            MESH:D006916\t['CHEBI:17780', 'UMLS:C0000578']\t[SmallMolecule, Protein]\t[None, None]\t2
            UMLS:C0000578\t['CHEBI:17780', 'UMLS:C0000578']\t[SmallMolecule, Protein]\t[None, None]\t2
            MESH:D003064\t['MESH:D003064', 'UBERON:0008280']\t[ComplexMolecularMixture, AnatomicalEntity]\t[None, None]\t2
            """
        )
    )
    con = duckdb.connect()
    _write_parquet(
        con,
        str(tmp_path / "duckdb" / "Identifier.parquet"),
        ["filename", "curie", "biolink_type"],
        [
            (f"{inter}/protein/ids/UMLS", "UMLS:C0000578", "biolink:Protein"),
            (f"{inter}/chemicals/ids/MESH", "MESH:D006916", "biolink:ChemicalEntity"),
            (f"{inter}/chemicals/ids/UMLS", "UMLS:C9999999", "biolink:ChemicalEntity"),
        ],
    )
    _write_parquet(
        con,
        str(tmp_path / "duckdb" / "Concord.parquet"),
        ["filename", "subj", "pred", "obj"],
        [
            (f"{inter}/chemicals/concords/DrugCentral", "DrugCentral:4006", "xref", "UMLS:C0000578"),
            (f"{inter}/protein/concords/UMLS", "UMLS:C0000578", "eq", "MESH:D006916"),
            (f"{inter}/protein/concords/NCIT_UMLS", "UMLS:C0000578", "eq", "NCIT:C52181"),
            (f"{inter}/chemicals/concords/UNII", "UNII:XXXX", "xref", "CHEBI:17780"),
        ],
    )
    return {
        "dir": str(tmp_path),
        "umls_csv": str(umls_csv),
        "duckdb_tsv": str(duckdb_tsv),
        "identifier": str(tmp_path / "duckdb" / "Identifier.parquet"),
        "concord": str(tmp_path / "duckdb" / "Concord.parquet"),
    }


def test_parse_umls_occurrences_ignores_names():
    """A name containing '; ' or ']' should not break the compendium/leader parse."""
    parsed = routes.parse_umls_occurrences(
        "Cell.txt[biolink:Cell, leader=CL:0000517, name=a; b]; PhenotypicFeature.txt[biolink:PhenotypicFeature, "
        "leader=HP:0003651, name=x]y]"
    )
    assert parsed == {"Cell": ["CL:0000517"], "PhenotypicFeature": ["HP:0003651"]}


def test_two_cliques_of_one_compendium_are_both_counted(build, tmp_path, no_network):
    """The UMLS report also lists CUIs in two cliques of one compendium (``duplicate_scope`` ``within-file`` or
    ``both``). Every leader should be counted, and a CUI in only one compendium should not be reported as in two."""
    umls_csv = tmp_path / routes.UMLS_DUPLICATES_REPORT
    with open(umls_csv, "a") as f:
        f.write(
            'UMLS:C0000001,within,T116,"Amino Acid, Peptide, or Protein",1,2,within-file,"Protein.txt[biolink:Protein, '
            'leader=UMLS:C0000001, name=a]; Protein.txt[biolink:Protein, leader=UniProtKB:P00001, name=b]"\n'
            'UMLS:C0000002,both,T116,"Amino Acid, Peptide, or Protein",2,3,both,"Protein.txt[biolink:Protein, '
            "leader=UMLS:C0000002, name=a]; Protein.txt[biolink:Protein, leader=UniProtKB:P00002, name=b]; "
            'SmallMolecule.txt[biolink:SmallMolecule, leader=CHEBI:2, name=c]"\n'
        )
    analysis = routes.analyze(
        routes.load_umls_duplicates(umls_csv), [], build["identifier"], build["concord"], "Protein", {"SmallMolecule"}
    )
    assert [row["umls_curie"] for row in analysis["umls_selected"]] == ["UMLS:C0000578", "UMLS:C0000002"]
    assert analysis["side_a_leaders"] == {"UMLS": 2, "UniProtKB": 1}
    assert analysis["side_b_leaders"] == {"CHEBI": 2}
    assert analysis["umls_pairs"] == {("Protein", "SmallMolecule"): 2, ("Cell", "PhenotypicFeature"): 1}
    report = routes.render_report(analysis, "testbuild")
    assert "3 UMLS CUIs are in two or more compendia" in report
    assert "1 more is in two or more cliques of a single compendium" in " ".join(report.split())


def test_load_duckdb_duplicates_parses_list_reprs(build):
    rows = routes.load_duckdb_duplicates(build["duckdb_tsv"])
    assert rows[0]["compendia"] == ["SmallMolecule", "Protein"]
    assert rows[0]["leaders"] == ["CHEBI:17780", "UMLS:C0000578"]


def test_analyze_traces_protein_vs_chemical_routes(build):
    """The Protein-vs-chemical CUI should be attributed to protein/ids/UMLS and the DrugCentral concord."""
    analysis = routes.analyze(
        routes.load_umls_duplicates(build["umls_csv"]),
        routes.load_duckdb_duplicates(build["duckdb_tsv"]),
        build["identifier"],
        build["concord"],
        "Protein",
        {"SmallMolecule", "ChemicalEntity"},
    )
    assert analysis["umls_total"] == 2
    assert analysis["umls_pairs"][("Cell", "PhenotypicFeature")] == 1
    assert [row["umls_curie"] for row in analysis["umls_selected"]] == ["UMLS:C0000578"]
    assert analysis["side_a_leaders"] == {"UMLS": 1}
    assert analysis["side_b_leaders"] == {"CHEBI": 1}
    assert analysis["duckdb_by_prefix"] == {"MESH": 1, "UMLS": 1}
    assert [row["curie"] for row in analysis["mesh_selected"]] == ["MESH:D006916"]

    umls = analysis["routes"]["umls"]
    assert umls["ids_files"] == {"protein/ids/UMLS": 1}
    assert umls["concord_files"] == {
        "chemicals/concords/DrugCentral": 1,
        "protein/concords/UMLS": 1,
        "protein/concords/NCIT_UMLS": 1,
    }
    assert umls["touched"]["UMLS:C0000578"] == {
        "chemicals/concords/DrugCentral",
        "protein/concords/UMLS",
        "protein/concords/NCIT_UMLS",
    }
    mesh = analysis["routes"]["mesh"]
    assert mesh["ids_files"] == {"chemicals/ids/MESH": 1}
    assert mesh["concord_files"] == {"protein/concords/UMLS": 1}


def test_render_report_mentions_every_route(build):
    analysis = routes.analyze(
        routes.load_umls_duplicates(build["umls_csv"]),
        routes.load_duckdb_duplicates(build["duckdb_tsv"]),
        build["identifier"],
        build["concord"],
        "Protein",
        {"SmallMolecule", "ChemicalEntity"},
    )
    report = routes.render_report(analysis, "testbuild")
    assert "# Duplicate CURIE routes: Protein vs ChemicalEntity, SmallMolecule in testbuild" in report
    assert "| `chemicals/concords/DrugCentral` | 1 | 1 |" in report
    assert "| `protein/ids/UMLS` | 1 |" in report
    assert "Touched by a `protein/` concord: 1; by a `chemicals/` concord: 1; by no concord at all: 0." in report
    assert "- `chemicals/concords/DrugCentral`: `DrugCentral:4006` xref `UMLS:C0000578`" in report
    # The Cell/PhenotypicFeature pair is reported in the overview but not traced.
    assert "| Cell + PhenotypicFeature | 1 |" in report


def test_main_reads_a_local_build_and_names_its_files_relative_to_it(build, tmp_path, no_network):
    """A complete local copy should be traced without the network, and the report should name the build's files by
    their path inside it: a Translator-only build's location must not end up in a committed report."""
    output = tmp_path / "report.md"
    routes.main(["--build", "testbuild", "--build-dir", build["dir"], "--output", str(output)])
    report = output.read_text()
    assert "`duckdb/Identifier.parquet` and `duckdb/Concord.parquet`" in " ".join(report.split())
    assert build["dir"] not in report
    assert "://" not in report


class FakeResponse:
    def __init__(self, status_code):
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


def test_a_build_path_with_an_apostrophe_is_traced(build, tmp_path):
    """The Parquet paths are inlined in the SQL, so a quote in the build's path must not end the literal early."""
    directory = tmp_path / "it's a build"
    directory.mkdir()
    identifier, concord = (shutil.copy(build[name], directory) for name in ("identifier", "concord"))
    traced = routes.trace_routes({"umls": {"UMLS:C0000578"}}, identifier, concord)
    assert traced["umls"]["ids_files"] == {"protein/ids/UMLS": 1}
    assert traced["umls"]["concord_files"]["chemicals/concords/DrugCentral"] == 1


def test_build_source_falls_back_to_the_published_build(tmp_path, monkeypatch):
    """A Parquet export with no local copy should be read in place from the server."""
    monkeypatch.setattr(routes.requests, "head", lambda url, **kwargs: FakeResponse(200))
    assert routes.build_source(str(tmp_path), routes.CONCORD_PARQUET, "https://example.org/builds", "b1") == (
        "https://example.org/builds/b1/duckdb/Concord.parquet"
    )


@pytest.mark.parametrize(
    "method, find, path",
    [
        ("get", routes.fetch_build_file, routes.UMLS_DUPLICATES_REPORT),
        ("head", routes.build_source, routes.IDENTIFIER_PARQUET),
    ],
)
def test_a_file_the_published_build_lacks_is_named(tmp_path, monkeypatch, method, find, path):
    """A build published without one of the files (2025dec11 has neither Parquet export) should be reported as that,
    with the file, the build and where to put a copy, not as a bare HTTP 404."""
    monkeypatch.setattr(routes.requests, method, lambda url, **kwargs: FakeResponse(404))
    with pytest.raises(FileNotFoundError) as error:
        find(str(tmp_path), path, "https://example.org/builds", "b1")
    for expected in (path, "b1", str(tmp_path)):
        assert expected in str(error.value)
    assert not (tmp_path / path).exists()


def test_a_server_error_is_not_reported_as_a_missing_file(tmp_path, monkeypatch):
    """Only a 404 means the build lacks the file: any other failure should stay an HTTP error."""
    monkeypatch.setattr(routes.requests, "get", lambda url, **kwargs: FakeResponse(503))
    with pytest.raises(requests.HTTPError):
        routes.fetch_build_file(str(tmp_path), routes.UMLS_DUPLICATES_REPORT, "https://example.org/builds", "b1")


def test_a_pair_that_shares_nothing_is_reported_as_zero(build, tmp_path, no_network):
    """No duplicates is the result a fix is meant to give, so it should be a report of zero, not a DuckDB error."""
    output = tmp_path / "report.md"
    argv = ["--build", "testbuild", "--build-dir", build["dir"], "--output", str(output)]
    routes.main([*argv, "--side-a", "Protein", "--side-b", "OrganismTaxon"])
    report = output.read_text()
    assert "### The 0 CUIs shared between Protein and OrganismTaxon" in report
    assert "### The 0 MeSH descriptors" in report


def test_touched_by_counts_use_the_pipeline_directory(build, tmp_path, no_network):
    """A compendium is built in its pipeline's directory, not one named after it: PhenotypicFeature in ``disease/``
    and Cell in ``anatomy/``. Read as directory names, both sides count 0."""
    inter = "/runs/x/babel_outputs/intermediate"
    _write_parquet(
        duckdb.connect(),
        build["concord"],
        ["filename", "subj", "pred", "obj"],
        [
            (f"{inter}/anatomy/concords/UMLS", "UMLS:C0016390", "eq", "MESH:D005487"),
            (f"{inter}/disease/concords/HP", "HP:0003651", "xref", "UMLS:C0016390"),
        ],
    )
    output = tmp_path / "report.md"
    argv = ["--build", "testbuild", "--build-dir", build["dir"], "--output", str(output)]
    routes.main([*argv, "--side-a", "PhenotypicFeature", "--side-b", "Cell"])
    assert "Touched by a `disease/` concord: 1; by a `anatomy/` concord: 1; by no concord at all: 0." in (
        output.read_text()
    )


def test_every_compendium_has_a_pipeline_directory():
    """Every compendium a ``config.yaml`` ``*_outputs`` list names should map to its pipeline's directory, so that a
    new semantic type can't be traced with counts of 0. Conflations and synonym files are not compendia."""
    config = get_config()
    not_compendia = {"geneprotein_outputs", "drugchemical_outputs", "chemicalparent_outputs"}
    keys = {k for k in config if k.endswith("_outputs") and not k.endswith("_synonym_outputs")} - not_compendia
    assert keys == set(routes.PIPELINE_DIRECTORIES)
    assert routes.pipeline_directory("SmallMolecule") == "chemicals"
    assert routes.pipeline_directory("Pathway") == "process"


def test_an_unknown_compendium_is_rejected():
    with pytest.raises(ValueError, match="protein"):
        routes.pipeline_directory("protein")


def test_a_chemical_side_a_is_not_compared_with_itself(build, tmp_path, no_network):
    """By default side B is the *other* chemical compendia. With SmallMolecule on both sides, every duplicate it has
    with any compendium counted as shared with "the chemical compendia"."""
    output = tmp_path / "report.md"
    argv = ["--build", "testbuild", "--build-dir", build["dir"], "--output", str(output)]
    routes.main([*argv, "--side-a", "SmallMolecule"])
    report = output.read_text()
    assert "### The 0 CUIs shared between SmallMolecule and the other chemical compendia" in report


def test_analyze_rejects_a_compendium_on_both_sides(build):
    with pytest.raises(ValueError, match="Protein"):
        routes.analyze([], [], build["identifier"], build["concord"], "Protein", {"Protein", "SmallMolecule"})


def test_two_compendia_of_one_pipeline_share_one_touched_by_count(build, tmp_path, no_network):
    """SmallMolecule and ChemicalEntity are both built in ``chemicals/``, whose concords can't be split by side."""
    umls_csv = tmp_path / routes.UMLS_DUPLICATES_REPORT
    umls_csv.write_text(umls_csv.read_text().replace("Protein", "ChemicalEntity"))
    output = tmp_path / "report.md"
    argv = ["--build", "testbuild", "--build-dir", build["dir"], "--output", str(output)]
    routes.main([*argv, "--side-a", "SmallMolecule", "--side-b", "ChemicalEntity"])
    assert "Touched by a `chemicals/` concord: 1; by no concord at all: 0." in output.read_text()


def test_the_build_must_be_named(build, capsys):
    """The report's title and the URLs of missing files come from --build, so a --build-dir alone must not be labelled
    with some default build's name."""
    with pytest.raises(SystemExit):
        routes.main(["--build-dir", build["dir"]])
    assert "--build" in capsys.readouterr().err


def test_trace_routes_samples_the_same_edges_on_every_run(build, tmp_path):
    """Example edges should be the first in sorted order, not the first DuckDB's parallel scan returns, so that
    regenerating a committed report changes only what the build changed."""
    concord = tmp_path / "unordered.parquet"
    edges = [("/x/intermediate/protein/concords/UMLS", "UMLS:C1", "eq", f"MESH:D{n}") for n in (5, 3, 1, 4, 2)]
    _write_parquet(duckdb.connect(), str(concord), ["filename", "subj", "pred", "obj"], edges)
    traced = routes.trace_routes({"umls": {"UMLS:C1"}}, build["identifier"], str(concord))
    assert traced["umls"]["sample_edges"]["protein/concords/UMLS"] == [
        ("UMLS:C1", "eq", "MESH:D1"),
        ("UMLS:C1", "eq", "MESH:D2"),
        ("UMLS:C1", "eq", "MESH:D3"),
    ]
