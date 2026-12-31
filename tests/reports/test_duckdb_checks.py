"""Tests for src/reports/duckdb_checks.py, the declarative YAML checks over a build's DuckDB Parquet tables.

The Parquet tree the checks run over is written by the real exporters (src/exporters/duckdb_exporters.py) from tiny
fixture files, so every committed check is run against the exact schema a build produces: a check naming a column
that doesn't exist fails here, not at the end of a build.
"""

import gzip
import json
import urllib.error

import duckdb
import pytest

from src.exporters.duckdb_exporters import (
    export_compendia_to_parquet,
    export_conflation_to_parquet,
    export_intermediates_to_parquet,
    export_synonyms_to_parquet,
)
from src.reports import duckdb_checks
from tests.conftest import CONFLATION_FIXTURE_ROWS

HUMAN, MAMMALIA, DOG = "NCBITaxon:9606", "NCBITaxon:40674", "NCBITaxon:9615"


def _clique(*identifiers):
    """A compendium record whose identifiers are (CURIE, taxa) pairs."""
    return {
        "type": "biolink:Disease",
        "ic": None,
        "identifiers": [{"i": curie, "l": curie, "d": [], "t": taxa} for curie, taxa in identifiers],
        "preferred_name": identifiers[0][0],
        "taxa": sorted({taxon for _, taxa in identifiers for taxon in taxa}),
    }


# Three Disease cliques: a MONDO human disease merged with an MP term (human + Mammalia), a human
# disease merged with a dog disease (human + dog), and a single-taxon clique, which is not mixed.
_DISEASE_COMPENDIUM = [
    _clique(("MONDO:0000101", [HUMAN]), ("MP:0000101", [MAMMALIA])),
    _clique(("MONDO:0000102", [HUMAN]), ("MONDO:0000103", [DOG])),
    _clique(("MONDO:0000104", [HUMAN]), ("UMLS:C0000104", [])),
]


# Concord rows by file under intermediate/, copied from 2026jul22's Concord.parquet unless marked synthetic.
_CONCORDS = {
    # A publication on both sides, which is what a publication concord is for.
    "publications/concords/PMID_DOI": [
        ("PMID:1081497", "eq", "doi:10.1002/ijc.2910160615"),
        ("PMID:1081492", "eq", "PMC:PMC1446036"),
        # Synthetic: a paper's PMID and the web address of its DOI.
        ("PMID:4", "eq", "https://doi.org/10.1000/example"),
    ],
    "disease/concords/HP": [("HP:0032417", "xref", "PMID:32866505"), ("HP:0000030", "xref", "NCIT:C3754")],
    "disease/concords/EFO": [
        ("EFO:0011031", "oboInOwl:hasDbXref", "doi:10.1111/nmo.12871"),
        # Papers cited by web address, and a web address that isn't a paper.
        ("EFO:0600081", "oboInOwl:hasDbXref", "https://doi.org/10.1101/2021.09.02.21262942"),
        ("EFO:0009961", "oboInOwl:hasDbXref", "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3083884/"),
        ("EFO:0020014", "oboInOwl:hasDbXref", "https://pubchem.ncbi.nlm.nih.gov/compound/122198213"),
    ],
    "process/concords/GO": [
        ("GO:0052165", "xref", "PMID:28805743"),
        ("GO:0180012", "xref", "PMID:31499460"),
        # Synthetic: the other spellings.
        ("GO:0000001", "xref", "pmid:1"),
        ("GO:0000002", "xref", "PMCID:PMC2"),
    ],
    # Synthetic: the publication as the subject.
    "anatomy/concords/UBERON": [("PMID:3", "xref", "UBERON:0000001")],
}


def _export_concords(tmp, concords):
    """Write ``concords`` as an intermediate/ tree under ``tmp`` and export it to ``tmp``/Concord.parquet, which is
    beside ``tmp``/parquet/ as in a build's duckdb/ directory."""
    for name, rows in concords.items():
        concord = tmp / "intermediate" / name
        concord.parent.mkdir(parents=True, exist_ok=True)
        concord.write_text("".join("\t".join(row) + "\n" for row in rows))
    export_intermediates_to_parquet(
        str(tmp / "intermediate"),
        str(tmp / "concords.duckdb"),
        str(tmp / "Identifier.parquet"),
        str(tmp / "Concord.parquet"),
        str(tmp / "Metadata.parquet"),
    )


@pytest.fixture(scope="module")
def parquet_root(tmp_path_factory):
    """A duckdb/parquet/ tree with every table the checks can name, Concord.parquet beside it, written by the build's
    own exporters."""
    tmp = tmp_path_factory.mktemp("duckdb_checks")
    root = tmp / "parquet"
    _export_concords(tmp, _CONCORDS)

    compendium = tmp / "Disease.txt"
    compendium.write_text("".join(json.dumps(record) + "\n" for record in _DISEASE_COMPENDIUM))
    export_compendia_to_parquet(
        str(compendium),
        str(root / "filename=Disease" / "Clique.parquet"),
        str(root / "filename=Disease" / "Edge.parquet"),
        str(tmp / "compendium.duckdb"),
    )

    synonyms = tmp / "Disease.txt.gz"
    with gzip.open(synonyms, "wt") as outf:
        outf.write(json.dumps({"curie": "MONDO:0000101", "preferred_name": "x", "types": ["Disease"], "names": ["x"]}))
        outf.write("\n")
    export_synonyms_to_parquet(
        str(synonyms), str(tmp / "synonyms.duckdb"), str(root / "filename=Disease" / "Synonyms.parquet")
    )

    conflation = tmp / "GeneProtein.txt"
    conflation.write_text("".join(json.dumps(row) + "\n" for row in CONFLATION_FIXTURE_ROWS))
    export_conflation_to_parquet(
        str(conflation),
        "GeneProtein",
        str(tmp / "conflation.duckdb"),
        str(root / "filename=GeneProtein" / "Conflation.parquet"),
    )
    return str(root)


@pytest.fixture(scope="module")
def committed_results(parquet_root, tmp_path_factory):
    """Every committed check, run over the fixture tree."""
    outdir = tmp_path_factory.mktemp("duckdb_checks_out")
    return duckdb_checks.run_checks(parquet_root, ":memory:", str(outdir)), outdir


@pytest.mark.unit
def test_every_committed_check_runs(committed_results):
    """Each YAML file in src/reports/duckdb_checks/ loads, and its SQL runs against the schema a build writes."""
    summary, outdir = committed_results
    assert set(summary) == set(duckdb_checks.load_checks())
    for name in summary:
        assert (outdir / f"{name}.tsv").exists()
    assert json.loads((outdir / "summary.json").read_text()).keys() == summary.keys()


@pytest.mark.unit
def test_mixed_taxa_cliques_finds_each_combination(committed_results):
    """mixed_taxa_cliques lists each set of taxa once per compendium, and leaves single-taxon cliques out."""
    result = committed_results[0]["mixed_taxa_cliques"]
    assert result["passed"]
    rows = {tuple(row["taxa"]): (row["cliques"], row["example_clique_leaders"]) for row in result["sample"]}
    assert rows == {
        (MAMMALIA, HUMAN): (1, ["MONDO:0000101"]),
        (HUMAN, DOG): (1, ["MONDO:0000102"]),
    }


@pytest.mark.unit
def test_disease_cliques_have_one_taxon_fails_on_a_mixed_clique(committed_results):
    """Both mixed-taxa Disease cliques fail the check by name; the single-taxon clique isn't listed."""
    result = committed_results[0]["disease_cliques_have_one_taxon"]
    assert [(row["clique_leader"], row["taxa"]) for row in result["sample"]] == [
        ("MONDO:0000101", [MAMMALIA, HUMAN]),
        ("MONDO:0000102", [HUMAN, DOG]),
    ]
    assert not result["passed"]


@pytest.mark.unit
def test_mondo_ids_have_taxa_fails_below_its_bound(committed_results):
    """Four MONDO identifiers with taxa is far below the check's minimum, so the build would fail on it."""
    result = committed_results[0]["mondo_ids_have_taxa"]
    assert result["row_count"] == 4
    assert not result["passed"]


# PUBLICATION XREFS (docs/publication-xrefs/README.md)


@pytest.mark.unit
def test_publication_xrefs_groups_every_row_with_one_publication(committed_results):
    """Every row with a publication on exactly one side is counted, in any spelling and on either side, by concord
    and prefix pair. Rows between two publications, other xrefs and other web addresses aren't. The build fails."""
    result = committed_results[0]["publication_xrefs"]
    assert [tuple(row.values()) for row in result["sample"]] == [
        (
            "disease/concords/EFO",
            "EFO",
            "https",
            2,
            [
                "EFO:0009961 oboInOwl:hasDbXref https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3083884/",
                "EFO:0600081 oboInOwl:hasDbXref https://doi.org/10.1101/2021.09.02.21262942",
            ],
        ),
        (
            "process/concords/GO",
            "GO",
            "PMID",
            2,
            ["GO:0052165 xref PMID:28805743", "GO:0180012 xref PMID:31499460"],
        ),
        ("anatomy/concords/UBERON", "PMID", "UBERON", 1, ["PMID:3 xref UBERON:0000001"]),
        ("disease/concords/EFO", "EFO", "doi", 1, ["EFO:0011031 oboInOwl:hasDbXref doi:10.1111/nmo.12871"]),
        ("disease/concords/HP", "HP", "PMID", 1, ["HP:0032417 xref PMID:32866505"]),
        ("process/concords/GO", "GO", "PMCID", 1, ["GO:0000002 xref PMCID:PMC2"]),
        ("process/concords/GO", "GO", "pmid", 1, ["GO:0000001 xref pmid:1"]),
    ]
    assert not result["passed"]


@pytest.mark.unit
def test_publication_xrefs_passes_without_citations(parquet_root, tmp_path):
    """Concords holding only ordinary xrefs and publication-to-publication rows pass, so a clean build does."""
    _export_concords(
        tmp_path,
        {
            "publications/concords/PMID_DOI": _CONCORDS["publications/concords/PMID_DOI"],
            "disease/concords/HP": [("HP:0000030", "xref", "NCIT:C3754")],
        },
    )
    files = {**duckdb_checks.find_parquet_files(parquet_root), "Concord": [str(tmp_path / "Concord.parquet")]}
    checks = {"publication_xrefs": duckdb_checks.load_checks()["publication_xrefs"]}
    summary = duckdb_checks.run_checks(
        parquet_root, ":memory:", str(tmp_path / "out"), checks=checks, files_by_table=files
    )
    assert summary["publication_xrefs"]["row_count"] == 0
    assert summary["publication_xrefs"]["passed"]


# CHEBI POLYMERS (issue #1394)

# Chemical cliques, as lists of (CURIE, label). The identifiers and labels are 2026jul22's, a few from each clique.
_POLYMER_CLIQUES = [
    # A polymer in another ChEBI compound's clique, which other sources also name as one molecule. CHEBI:14296 is a
    # secondary ID: it has no label, so it isn't a second compound.
    [
        ("CHEBI:137934", "polyprenal"),
        ("CHEBI:16980", "geranial"),
        ("CHEBI:14296", ""),
        ("UNII:758ZMW724E", "GERANIAL"),
        ("UNII:T7EU0O9VPP", "CITRAL"),
        ("PUBCHEM.COMPOUND:638011", "Citral"),
        ("INCHIKEY:WTEVQBCEXWBHNA-JXMROGBWSA-N", ""),
    ],
    # A polymer with the structure of a molecule only another source has.
    [
        ("CHEBI:53379", "poly(ethylene glycol diacrylate)"),
        ("UNII:42Q902RIYE", "ETHYLENE GLYCOL DIACRYLATE"),
        ("INCHIKEY:KUDUQBURMYMBIJ-UHFFFAOYSA-N", ""),
    ],
    # A polymer with its own records and no structure, as #1394's fix leaves it.
    [("CHEBI:46793", "poly(ethylene glycol)"), ("DrugCentral:4253", "macrogol")],
    # Two ChEBI compounds, neither of them a polymer.
    [
        ("CHEBI:15428", "glycine"),
        ("CHEBI:57305", "glycine zwitterion"),
        ("UNII:TE7660XO1C", "GLYCINE"),
        ("INCHIKEY:DHMQDGOQFOQNFH-UHFFFAOYSA-N", ""),
    ],
]


@pytest.fixture(scope="module")
def polymer_results(tmp_path_factory):
    """The two ChEBI polymer checks, run over _POLYMER_CLIQUES as a SmallMolecule compendium."""
    tmp = tmp_path_factory.mktemp("polymer_checks")
    compendium = tmp / "SmallMolecule.txt"
    with open(compendium, "w") as outf:
        for members in _POLYMER_CLIQUES:
            identifiers = [{"i": curie, "l": label, "d": [], "t": []} for curie, label in members]
            record = {"type": "biolink:SmallMolecule", "ic": None, "identifiers": identifiers, "taxa": []}
            outf.write(json.dumps({**record, "preferred_name": members[0][1]}) + "\n")
    partition = tmp / "parquet" / "filename=SmallMolecule"
    export_compendia_to_parquet(
        str(compendium),
        str(partition / "Clique.parquet"),
        str(partition / "Edge.parquet"),
        str(tmp / "compendium.duckdb"),
    )
    checks = {name: check for name, check in duckdb_checks.load_checks().items() if name.startswith("chebi_polymers_")}
    return duckdb_checks.run_checks(str(tmp / "parquet"), ":memory:", str(tmp / "out"), checks=checks)


@pytest.mark.unit
def test_chebi_polymers_merged_with_chebi_compounds(polymer_results):
    """Only the clique holding a polymer and another labelled ChEBI compound is listed, with both of their names."""
    result = polymer_results["chebi_polymers_merged_with_chebi_compounds"]
    assert [(row["clique_leader"], row["polymers"], row["compounds"]) for row in result["sample"]] == [
        ("CHEBI:137934", ["CHEBI:137934 polyprenal"], ["CHEBI:16980 geranial"])
    ]


@pytest.mark.unit
def test_chebi_polymers_merged_with_other_sources_molecules(polymer_results):
    """A polymer in a clique with an InChIKey is listed with the names other sources give that clique, leaving out
    PubChem's. One whose clique has no structure isn't, whatever its other records are called."""
    result = polymer_results["chebi_polymers_merged_with_other_sources_molecules"]
    assert [(row["curie"], row["other_names"]) for row in result["sample"]] == [
        ("CHEBI:137934", ["UNII:758ZMW724E GERANIAL", "UNII:T7EU0O9VPP CITRAL"]),
        ("CHEBI:53379", ["UNII:42Q902RIYE ETHYLENE GLYCOL DIACRYLATE"]),
    ]
    assert result["passed"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "expect,row_count,passed",
    [
        ("report", 5, True),
        ({"rows": 0}, 0, True),
        ({"rows": 0}, 1, False),
        ({"min_rows": 10}, 10, True),
        ({"min_rows": 10}, 9, False),
        ({"max_rows": 3}, 3, True),
        ({"max_rows": 3}, 4, False),
    ],
)
def test_evaluate(expect, row_count, passed):
    assert duckdb_checks.evaluate(expect, row_count) is passed


@pytest.mark.unit
@pytest.mark.parametrize(
    "text,error",
    [
        ("- not a mapping\n", "must be a YAML mapping"),
        ("description: d\nsql: SELECT 1\nexpect: report\nsevertiy: high\n", "unknown keys"),
        ("sql: SELECT 1\nexpect: report\n", "`description`"),
        ("description: d\nsql: ''\nexpect: report\n", "`sql`"),
        ("description: d\nsql: SELECT 1\n", "`expect`"),
        ("description: d\nsql: SELECT 1\nexpect: warn\n", "`expect`"),
        ("description: d\nsql: SELECT 1\nexpect: {rows: 0, max_rows: 1}\n", "`expect`"),
        ("description: d\nsql: SELECT 1\nexpect: {minrows: 1}\n", "`expect`"),
        ("description: d\nsql: SELECT 1\nexpect: {rows: -1}\n", "`expect`"),
        ("description: d\nsql: SELECT 1\nexpect: {rows: '0'}\n", "`expect`"),
    ],
)
def test_load_checks_rejects_malformed_files(tmp_path, text, error):
    """A malformed check fails when loaded, naming its file, rather than after a build."""
    (tmp_path / "bad.yaml").write_text(text)
    with pytest.raises(ValueError, match=error) as excinfo:
        duckdb_checks.load_checks(str(tmp_path))
    assert "bad.yaml" in str(excinfo.value)


@pytest.mark.unit
def test_assert_checks_pass(tmp_path):
    """A failed check raises with its name, count, expectation and issue; all passing writes the sentinel."""
    summary = tmp_path / "summary.json"
    checked = tmp_path / "checks.checked"
    passing = {"description": "d", "issue": None, "expect": "report", "row_count": 2, "passed": True, "sample": []}
    failing = {
        "description": "No dog diseases in human cliques.",
        "issue": "https://github.com/NCATSTranslator/Babel/issues/1",
        "expect": {"rows": 0},
        "row_count": 3,
        "passed": False,
        "sample": [],
    }

    summary.write_text(json.dumps({"ok": passing, "bad": failing}))
    with pytest.raises(RuntimeError, match=r"bad: 3 rows, expected \{'rows': 0\} \(https://.*issues/1\)"):
        duckdb_checks.assert_checks_pass(str(summary), str(checked))
    assert not checked.exists()

    summary.write_text(json.dumps({"ok": passing}))
    duckdb_checks.assert_checks_pass(str(summary), str(checked))
    assert checked.read_text() == "1 DuckDB checks passed.\n"


# FINDING A BUILD'S PARQUET FILES


@pytest.mark.unit
def test_find_parquet_files_in_a_local_tree(parquet_root):
    """Each table maps to its files, and only to files with exactly that table's name."""
    files = duckdb_checks.find_parquet_files(parquet_root)
    assert set(files) == {*duckdb_checks.TABLES, *duckdb_checks.INTERMEDIATE_TABLES}
    assert files["Node"] == [f"{parquet_root}/filename=Disease/Node.parquet"]
    assert files["Conflation"] == [f"{parquet_root}/filename=GeneProtein/Conflation.parquet"]


@pytest.mark.unit
def test_find_parquet_files_decodes_nginx_listings(monkeypatch):
    """nginx lists filename=Cell/ as filename%3DCell/; the URLs DuckDB reads must have a literal "=" for hive
    partitioning to set `filename` (with the encoded form it silently becomes the whole URL)."""
    root = "https://example.org/babel/2025dec11/duckdb/parquet/"
    listed = [root + "done", root + "filename%3DCell/Node.parquet", root + "filename%3dCell/Edge.parquet"]
    monkeypatch.setattr(duckdb_checks, "crawl_directory_listing", lambda url: listed)
    monkeypatch.setattr(duckdb_checks, "fetch_directory_listing", lambda url: ["parquet/"])
    files = duckdb_checks.find_parquet_files(root.rstrip("/"))
    assert files["Node"] == [root + "filename=Cell/Node.parquet"]
    assert files["Edge"] == [root + "filename=Cell/Edge.parquet"]
    assert files["Clique"] == []


@pytest.mark.unit
def test_find_parquet_files_finds_concords_beside_a_local_tree(parquet_root, monkeypatch):
    """Concord.parquet is one level above the tree, including when the tree is named as the current directory."""
    concord = parquet_root.removesuffix("parquet") + "Concord.parquet"
    assert duckdb_checks.find_parquet_files(parquet_root)["Concord"] == [concord]
    monkeypatch.chdir(parquet_root)
    assert duckdb_checks.find_parquet_files(".")["Concord"] == [concord]


@pytest.mark.unit
def test_find_parquet_files_without_concords(tmp_path):
    """A build with no Concord.parquet, such as 2025dec11, has an empty list for it, like any other absent table."""
    (tmp_path / "parquet" / "filename=Cell").mkdir(parents=True)
    (tmp_path / "parquet" / "filename=Cell" / "Node.parquet").touch()
    assert duckdb_checks.find_parquet_files(str(tmp_path / "parquet"))["Concord"] == []


def _http_error(code):
    return urllib.error.HTTPError("https://example.org/", code, "", None, None)


@pytest.mark.unit
@pytest.mark.parametrize(
    "listing,found",
    [
        (["Concord.parquet", "Identifier.parquet", "parquet/"], True),
        (["parquet/"], False),
        (_http_error(403), False),
        (_http_error(404), False),
    ],
    ids=["listed", "not-listed", "listing-forbidden", "listing-missing"],
)
def test_find_parquet_files_finds_concords_over_http(monkeypatch, listing, found):
    """Over HTTP only the page above parquet/ is read. A server that doesn't list it has no concords to offer."""
    duckdb_url = "https://example.org/babel/2026jul22/duckdb/"
    fetched = []

    def fetch(url):
        fetched.append(url)
        if isinstance(listing, Exception):
            raise listing
        return listing

    monkeypatch.setattr(duckdb_checks, "crawl_directory_listing", lambda url: [url + "filename=Cell/Node.parquet"])
    monkeypatch.setattr(duckdb_checks, "fetch_directory_listing", fetch)
    files = duckdb_checks.find_parquet_files(duckdb_url + "parquet")
    assert files["Concord"] == ([duckdb_url + "Concord.parquet"] if found else [])
    assert fetched == [duckdb_url]


@pytest.mark.unit
def test_find_parquet_files_raises_on_a_server_error(monkeypatch):
    """A server failure isn't an answer: read as "no concords", it would hide a table the build has."""

    def fetch(url):
        raise _http_error(503)

    monkeypatch.setattr(duckdb_checks, "crawl_directory_listing", lambda url: [url + "filename=Cell/Node.parquet"])
    monkeypatch.setattr(duckdb_checks, "fetch_directory_listing", fetch)
    with pytest.raises(urllib.error.HTTPError):
        duckdb_checks.find_parquet_files("https://example.org/duckdb/parquet/")


@pytest.mark.unit
def test_find_parquet_files_raises_when_there_are_none(tmp_path):
    """A root with no Parquet tables is an error, not an empty run that reports nothing."""
    with pytest.raises(ValueError, match="No Parquet tables"):
        duckdb_checks.find_parquet_files(str(tmp_path))


@pytest.mark.unit
@pytest.mark.parametrize("missing_table", ["Clique", "Edge", "Node"])
@pytest.mark.parametrize("root", ["/build/parquet/", "parquet/", ""], ids=["absolute", "relative", "current-directory"])
def test_find_missing_compendium_tables(root, missing_table):
    """A compendium without any one of Clique, Edge and Node should be reported, whichever it is and however the
    Parquet directory was named: given ``.``, find_parquet_files() returns paths that start with ``filename=``.
    Partitions with only Conflation or Synonyms (GeneProtein, GeneProteinConflated) aren't compendia."""
    files = {
        table: [f"{root}filename=Disease/{table}.parquet", f"{root}filename=Protein/{table}.parquet"]
        for table in ("Clique", "Edge", "Node")
    }
    files["Synonyms"] = [f"{root}filename=GeneProteinConflated/Synonyms.parquet"]
    files["Conflation"] = [f"{root}filename=GeneProtein/Conflation.parquet"]
    assert duckdb_checks.find_missing_compendium_tables(files) == {}

    files[missing_table] = files[missing_table][:1]
    assert duckdb_checks.find_missing_compendium_tables(files) == {missing_table: ["Protein"]}


# CHECKS THAT ERROR


def _check(sql, expect="report"):
    return {"description": "d", "sql": sql, "expect": expect}


@pytest.mark.unit
def test_an_erroring_check_raises_by_default(parquet_root, tmp_path):
    """In a build, a check whose SQL errors is broken, so run_checks() raises."""
    with pytest.raises(duckdb.BinderException):
        duckdb_checks.run_checks(
            parquet_root, ":memory:", str(tmp_path), checks={"bad": _check("SELECT nope FROM Node")}
        )


@pytest.mark.unit
def test_an_erroring_check_is_recorded_when_asked(parquet_root, tmp_path):
    """With stop_on_error=False the error is recorded as a failed check, a stale TSV is removed, and the next check
    still runs. A table with no files has no view, so a check that reads it errors rather than counting zero."""
    (tmp_path / "bad.tsv").write_text("from an earlier run\n")
    files = duckdb_checks.find_parquet_files(parquet_root)
    files["Conflation"] = []
    checks = {
        "bad": _check("SELECT nope FROM Node"),
        "no_table": _check("SELECT * FROM Conflation"),
        "good": _check("SELECT curie FROM Node", {"min_rows": 1}),
    }
    summary = duckdb_checks.run_checks(
        parquet_root, ":memory:", str(tmp_path), checks=checks, files_by_table=files, stop_on_error=False
    )
    assert summary["bad"]["passed"] is False
    assert summary["bad"]["row_count"] is None
    assert "nope" in summary["bad"]["error"]
    assert not (tmp_path / "bad.tsv").exists()
    assert "Conflation" in summary["no_table"]["error"]
    assert summary["good"]["passed"] and summary["good"]["row_count"] == 6

    with pytest.raises(RuntimeError, match=r"bad: error: .*nope"):
        duckdb_checks.assert_checks_pass(str(tmp_path / "summary.json"), str(tmp_path / "checks.checked"))


# DUCKDB SETTINGS


@pytest.mark.unit
def test_run_checks_uses_the_build_settings_unless_overridden(parquet_root, tmp_path, monkeypatch):
    """Checks run under CHECKS_DUCKDB_CONFIG, spill cap included, in the build and in babel-duckdb-checks alike; a
    caller's setting replaces only its own key. Under DuckDB's defaults an Edge-Node join ran out of memory over
    2025dec11, and under these settings without the cap it spilled 57 GB."""
    seen = []
    real_connect = duckdb_checks.connect_duckdb

    def recording_connect(filename, config):
        seen.append(config)
        return real_connect(filename, config)

    monkeypatch.setattr(duckdb_checks, "connect_duckdb", recording_connect)
    checks = {"one": _check("SELECT 1")}
    duckdb_checks.run_checks(parquet_root, ":memory:", str(tmp_path / "a"), checks=checks)
    duckdb_checks.run_checks(parquet_root, ":memory:", str(tmp_path / "b"), checks=checks, duckdb_config={"threads": 4})
    build = {"memory_limit": "16G", "threads": 1, "preserve_insertion_order": False, "max_temp_directory_size": "50GB"}
    assert seen == [build, {**build, "threads": 4}]


# SPILL CAP


@pytest.mark.unit
@pytest.mark.parametrize("cap,fails", [("1MB", True), ("2GB", False)])
def test_a_check_over_its_spill_cap_errors(parquet_root, tmp_path, cap, fails):
    """A query that must spill more than max_temp_directory_size stops with an error naming that setting, and the
    next check still runs; the same query under a cap it fits within succeeds, so it's the cap that stopped it."""
    sql = "SELECT i, md5(i::VARCHAR) AS h FROM range(3000000) t(i) ORDER BY h"
    checks = {"spills": _check(f"SELECT count(h) AS n FROM ({sql} LIMIT 2900000)"), "good": _check("SELECT 1 AS n")}
    summary = duckdb_checks.run_checks(
        parquet_root,
        ":memory:",
        str(tmp_path / "out"),
        checks=checks,
        duckdb_config={
            "memory_limit": "60MB",
            "max_temp_directory_size": cap,
            "temp_directory": str(tmp_path / "spill"),
        },
        stop_on_error=False,
    )
    assert summary["spills"]["passed"] is not fails
    if fails:
        assert "max_temp_directory_size" in summary["spills"]["error"]
    assert summary["good"]["passed"]


# TIME LIMIT

# A query that would run for hours at one thread unless it is interrupted.
_SLOW_SQL = "SELECT count(*) AS n FROM range(100000000000)"


@pytest.mark.unit
def test_a_check_over_its_time_limit_fails_the_build(parquet_root, tmp_path):
    """In a build, a check still running at its time limit is interrupted and raises, naming the check."""
    with pytest.raises(RuntimeError, match=r"DuckDB check slow stopped after its time limit of 0\.5 s"):
        duckdb_checks.run_checks(
            parquet_root, ":memory:", str(tmp_path), checks={"slow": _check(_SLOW_SQL)}, time_limit_seconds=0.5
        )


@pytest.mark.unit
def test_a_check_over_its_time_limit_is_recorded_when_asked(parquet_root, tmp_path):
    """With stop_on_error=False the interrupted check is recorded as an error, and the next check runs in full."""
    checks = {"slow": _check(_SLOW_SQL), "good": _check("SELECT curie FROM Node", {"min_rows": 1})}
    summary = duckdb_checks.run_checks(
        parquet_root, ":memory:", str(tmp_path), checks=checks, stop_on_error=False, time_limit_seconds=0.5
    )
    assert summary["slow"]["passed"] is False
    assert "time limit of 0.5 s" in summary["slow"]["error"]
    assert summary["good"]["passed"] and summary["good"]["row_count"] == 6
