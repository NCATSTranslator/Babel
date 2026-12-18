import json
import os

import duckdb
import pytest

from src.exporters.duckdb_exporters import (
    export_compendia_to_parquet,
    export_conflation_to_parquet,
    export_intermediates_to_parquet,
)
from src.utils.duckdb_setup import connect_duckdb
from tests.conftest import CONFLATION_FIXTURE_ROWS

# A minimal two-clique compendium in the same format write_compendium() produces.
_COMPENDIUM_FIXTURE = [
    {
        "type": "biolink:SmallMolecule",
        "ic": None,
        "identifiers": [
            {"i": "CHEBI:15422", "l": "ATP", "d": [], "t": []},
            {"i": "PUBCHEM.COMPOUND:5957", "l": "", "d": [], "t": []},
        ],
        "preferred_name": "ATP",
        "taxa": [],
    },
    {
        "type": "biolink:SmallMolecule",
        "ic": 42.0,
        "identifiers": [
            {"i": "CHEBI:15903", "l": "caffeine", "d": [], "t": []},
        ],
        "preferred_name": "caffeine",
        "taxa": [],
    },
]


@pytest.fixture
def compendium_file(tmp_path):
    path = tmp_path / "Chemical.txt"
    with open(path, "w") as fout:
        for record in _COMPENDIUM_FIXTURE:
            fout.write(json.dumps(record) + "\n")
    return str(path)


@pytest.mark.unit
def test_export_compendia_to_parquet_edge_biolink_type(compendium_file, tmp_path):
    """Edge.parquet must contain biolink_type denormalized from each clique's type field."""
    clique_parquet = str(tmp_path / "Clique.parquet")
    edge_parquet = str(tmp_path / "Edge.parquet")
    duckdb_file = str(tmp_path / "compendium.duckdb")

    export_compendia_to_parquet(compendium_file, clique_parquet, edge_parquet, duckdb_file)

    assert os.path.exists(edge_parquet), "Edge.parquet was not written"

    rows = duckdb.execute(f"SELECT curie, biolink_type FROM read_parquet('{edge_parquet}') ORDER BY curie").fetchall()
    by_curie = {curie: btype for curie, btype in rows}

    # Every edge must carry the owning clique's biolink_type.
    assert by_curie["CHEBI:15422"] == "biolink:SmallMolecule"
    assert by_curie["PUBCHEM.COMPOUND:5957"] == "biolink:SmallMolecule"
    assert by_curie["CHEBI:15903"] == "biolink:SmallMolecule"


@pytest.mark.unit
def test_export_compendia_to_parquet_edge_columns(compendium_file, tmp_path):
    """Edge.parquet must contain the expected columns including the new biolink_type."""
    clique_parquet = str(tmp_path / "Clique.parquet")
    edge_parquet = str(tmp_path / "Edge.parquet")
    duckdb_file = str(tmp_path / "compendium.duckdb")

    export_compendia_to_parquet(compendium_file, clique_parquet, edge_parquet, duckdb_file)

    columns = {col[0] for col in duckdb.execute(f"DESCRIBE SELECT * FROM read_parquet('{edge_parquet}')").fetchall()}
    assert columns == {"clique_leader", "curie", "conflation", "clique_leader_prefix", "curie_prefix", "biolink_type"}


# Cliques, and the identifiers within each, listed in an order that is not the sort order of either column: the
# UNII-led clique comes first, and each clique lists its preferred identifier ahead of one that sorts before it.
_UNSORTED_COMPENDIUM_FIXTURE = [
    {
        "type": "biolink:SmallMolecule",
        "ic": None,
        "identifiers": [
            {"i": "UNII:2SPH1IMO2V", "l": "third", "d": [], "t": []},
            {"i": "CAS:50-00-0", "l": "", "d": [], "t": []},
        ],
        "preferred_name": "third",
        "taxa": [],
    },
    {
        "type": "biolink:SmallMolecule",
        "ic": 42.0,
        "identifiers": [
            {"i": "PUBCHEM.COMPOUND:5957", "l": "second", "d": ["a description"], "t": []},
            {"i": "INCHIKEY:ZKHQWZAMYRWXGA-KQYNXXCUSA-N", "l": "", "d": [], "t": []},
            {"i": "DRUGBANK:DB00171", "l": "", "d": [], "t": []},
        ],
        "preferred_name": "second",
        "taxa": [],
    },
    {
        "type": "biolink:SmallMolecule",
        "ic": None,
        "identifiers": [{"i": "CHEBI:15903", "l": "first", "d": [], "t": []}],
        "preferred_name": "first",
        "taxa": [],
    },
]


@pytest.mark.unit
@pytest.mark.parametrize(
    "table, sort_column",
    [("Edge", "curie"), ("Node", "curie"), ("Clique", "clique_leader")],
)
def test_export_compendia_to_parquet_sorts_parquet_but_not_duckdb(table, sort_column, tmp_path):
    """Each Parquet file is sorted by the column it is looked up by, so a lookup can skip row groups (#1374), while the
    Edge and Clique tables in the .duckdb file keep the compendium's order, which is where a clique's identifier order
    survives. The .duckdb file's Node table has never kept that order, so nothing is asserted about it."""
    compendium = tmp_path / "Chemical.txt"
    compendium.write_text("".join(json.dumps(record) + "\n" for record in _UNSORTED_COMPENDIUM_FIXTURE))
    duckdb_file = str(tmp_path / "compendium.duckdb")
    export_compendia_to_parquet(
        str(compendium), str(tmp_path / "Clique.parquet"), str(tmp_path / "Edge.parquet"), duckdb_file
    )

    if table == "Clique":
        compendium_order = [record["identifiers"][0]["i"] for record in _UNSORTED_COMPENDIUM_FIXTURE]
    else:
        compendium_order = [i["i"] for record in _UNSORTED_COMPENDIUM_FIXTURE for i in record["identifiers"]]
    assert compendium_order != sorted(compendium_order), "the fixture must be out of order to test anything"

    parquet_rows = duckdb.execute(
        f"SELECT * EXCLUDE (file_row_number) FROM read_parquet('{tmp_path / table}.parquet', file_row_number=true) "
        "ORDER BY file_row_number"
    )
    column = [col[0] for col in parquet_rows.description].index(sort_column)
    parquet_rows = parquet_rows.fetchall()
    assert [row[column] for row in parquet_rows] == sorted(compendium_order)

    with duckdb.connect(duckdb_file, read_only=True) as db:
        duckdb_rows = db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
    if table != "Node":
        assert [row[column] for row in duckdb_rows] == compendium_order

    # Sorting moves whole rows: nothing is lost, and no column is separated from its row.
    assert sorted(map(repr, parquet_rows)) == sorted(map(repr, duckdb_rows))


@pytest.mark.unit
def test_export_compendia_to_parquet_row_groups_do_not_overlap(tmp_path):
    """What the sort is for: a CURIE falls in the curie range of one row group, so a lookup can skip the others."""
    compendium = tmp_path / "Chemical.txt"
    cliques = 300_000  # more than two of DuckDB's 122,880-row row groups
    with open(compendium, "w") as fout:
        for i in range(cliques):
            # Multiplying by a number coprime to `cliques` visits every ID once, in a scattered order.
            curie = f"PUBCHEM.COMPOUND:{i * 7919 % cliques}"
            fout.write(
                f'{{"type": "biolink:SmallMolecule", "ic": null, "identifiers": [{{"i": "{curie}", "l": "", "d": [], '
                f'"t": []}}], "preferred_name": "", "taxa": []}}\n'
            )
    edge_parquet = str(tmp_path / "Edge.parquet")
    export_compendia_to_parquet(
        str(compendium), str(tmp_path / "Clique.parquet"), edge_parquet, str(tmp_path / "compendium.duckdb")
    )

    ranges = duckdb.execute(
        "SELECT stats_min_value, stats_max_value FROM parquet_metadata(?) WHERE path_in_schema = 'curie' "
        "ORDER BY row_group_id",
        [edge_parquet],
    ).fetchall()
    assert len(ranges) > 2
    for (_, previous_max), (next_min, _) in zip(ranges, ranges[1:]):
        assert previous_max < next_min


@pytest.mark.unit
def test_export_compendia_to_parquet_memory_limit(compendium_file, tmp_path, monkeypatch):
    """memory_limit_mb reaches DuckDB: without it, the sort may use most of the node's RAM, not the job's share."""
    configs = []

    def recording_connect(filename, duckdb_config=None):
        configs.append(duckdb_config)
        return connect_duckdb(filename, duckdb_config)

    monkeypatch.setattr("src.exporters.duckdb_exporters.connect_duckdb", recording_connect)
    export_compendia_to_parquet(
        compendium_file,
        str(tmp_path / "Clique.parquet"),
        str(tmp_path / "Edge.parquet"),
        str(tmp_path / "compendium.duckdb"),
        memory_limit_mb=2000,
    )
    assert configs == [{"memory_limit": "2000MB"}]


@pytest.mark.unit
@pytest.mark.parametrize(
    "clique_taxa",
    [
        # One clique with two taxa and one with none.
        [["NCBITaxon:9606", "NCBITaxon:40674"], []],
        # Every clique without taxa: read_json then infers no element type, and the column must still be STRING[].
        [[], []],
    ],
)
def test_export_compendia_to_parquet_clique_taxa(tmp_path, clique_taxa):
    """Clique.parquet must carry each record's top-level taxa, so a clique's taxa need no Edge-Node join."""
    compendium = tmp_path / "Disease.txt"
    records = [
        {**record, "taxa": taxa, "type": "biolink:Disease"}
        for record, taxa in zip(_COMPENDIUM_FIXTURE, clique_taxa, strict=True)
    ]
    compendium.write_text("".join(json.dumps(record) + "\n" for record in records))
    clique_parquet = str(tmp_path / "Clique.parquet")
    export_compendia_to_parquet(
        str(compendium), clique_parquet, str(tmp_path / "Edge.parquet"), str(tmp_path / "compendium.duckdb")
    )

    rows = duckdb.execute(f"SELECT clique_leader, taxa FROM read_parquet('{clique_parquet}') ORDER BY clique_leader")
    assert rows.fetchall() == [("CHEBI:15422", clique_taxa[0]), ("CHEBI:15903", clique_taxa[1])]
    column_types = {
        row[0]: row[1] for row in duckdb.execute(f"DESCRIBE SELECT * FROM read_parquet('{clique_parquet}')").fetchall()
    }
    assert column_types["taxa"] == "VARCHAR[]"


@pytest.mark.unit
def test_export_compendia_to_parquet_clique_taxa_after_the_inference_sample(tmp_path):
    """Clique.taxa should hold plain CURIEs even when the file's first taxon comes after the records read_json samples
    to infer types. An all-empty sample makes it infer JSON[], and casting that to STRING[] keeps each string's JSON
    quotes ('"NCBITaxon:9606"'), so every comparison with a taxon would silently match nothing."""
    taxa = ["NCBITaxon:9606", "NCBITaxon:10090"]
    # read_json samples 20,480 records by default; this is comfortably more.
    records = [
        {**_COMPENDIUM_FIXTURE[1], "identifiers": [{"i": f"CHEBI:{n}", "l": "", "d": [], "t": []}]}
        for n in range(50_000)
    ]
    records.append({**_COMPENDIUM_FIXTURE[0], "taxa": taxa})
    compendium = tmp_path / "Protein.txt"
    compendium.write_text("".join(json.dumps(record) + "\n" for record in records))
    clique_parquet = str(tmp_path / "Clique.parquet")
    export_compendia_to_parquet(
        str(compendium), clique_parquet, str(tmp_path / "Edge.parquet"), str(tmp_path / "compendium.duckdb")
    )

    rows = duckdb.execute(f"SELECT taxa, count(*) FROM read_parquet('{clique_parquet}') GROUP BY taxa ORDER BY ALL")
    assert rows.fetchall() == [([], 50_000), (taxa, 1)]


@pytest.mark.unit
def test_export_conflation_to_parquet(geneprotein_conflation_file, tmp_path):
    duckdb_file = str(tmp_path / "conflation.duckdb")
    parquet_file = str(tmp_path / "Conflation.parquet")

    export_conflation_to_parquet(geneprotein_conflation_file, "GeneProtein", duckdb_file, parquet_file)

    assert os.path.exists(parquet_file)

    rows = duckdb.execute(f"SELECT * FROM read_parquet('{parquet_file}') ORDER BY curie").fetchall()

    # Build expected rows from the fixture definition so the test stays in sync.
    expected = sorted(
        [("GeneProtein", group[0], curie, curie.split(":")[0]) for group in CONFLATION_FIXTURE_ROWS for curie in group],
        key=lambda r: r[2],
    )
    assert rows == expected


@pytest.mark.unit
def test_export_conflation_to_parquet_raises_on_existing_duckdb(geneprotein_conflation_file, tmp_path):
    duckdb_file = str(tmp_path / "conflation.duckdb")
    parquet_file = str(tmp_path / "Conflation.parquet")

    # Create the duckdb file so the guard triggers.
    open(duckdb_file, "w").close()

    with pytest.raises(RuntimeError, match="Will not overwrite"):
        export_conflation_to_parquet(geneprotein_conflation_file, "GeneProtein", duckdb_file, parquet_file)


@pytest.mark.unit
def test_export_conflation_conflation_type_stored(geneprotein_conflation_file, tmp_path):
    duckdb_file = str(tmp_path / "conflation.duckdb")
    parquet_file = str(tmp_path / "Conflation.parquet")

    export_conflation_to_parquet(geneprotein_conflation_file, "DrugChemical", duckdb_file, parquet_file)

    types = duckdb.execute(f"SELECT DISTINCT conflation_type FROM read_parquet('{parquet_file}')").fetchall()
    assert types == [("DrugChemical",)]


@pytest.mark.unit
def test_export_conflation_leader_is_first_curie(geneprotein_conflation_file, tmp_path):
    duckdb_file = str(tmp_path / "conflation.duckdb")
    parquet_file = str(tmp_path / "Conflation.parquet")

    export_conflation_to_parquet(geneprotein_conflation_file, "GeneProtein", duckdb_file, parquet_file)

    leaders = set(duckdb.execute(f"SELECT DISTINCT conflation_leader FROM read_parquet('{parquet_file}')").fetchall())
    expected_leaders = {(group[0],) for group in CONFLATION_FIXTURE_ROWS}
    assert leaders == expected_leaders


@pytest.mark.unit
def test_export_conflation_curie_prefix(geneprotein_conflation_file, tmp_path):
    duckdb_file = str(tmp_path / "conflation.duckdb")
    parquet_file = str(tmp_path / "Conflation.parquet")

    export_conflation_to_parquet(geneprotein_conflation_file, "GeneProtein", duckdb_file, parquet_file)

    mismatched = duckdb.execute(
        f"SELECT curie, curie_prefix FROM read_parquet('{parquet_file}') "
        "WHERE split_part(curie, ':', 1) != curie_prefix"
    ).fetchall()
    assert mismatched == [], f"curie_prefix mismatch: {mismatched}"


def _build_intermediate_tree(intermediate_dir):
    """Create a small intermediate tree with a concords dir and an ids dir for the
    export_intermediates_to_parquet tests. Returns the directory path."""
    concords_dir = intermediate_dir / "datacollect" / "concords"
    ids_dir = intermediate_dir / "datacollect" / "ids"
    concords_dir.mkdir(parents=True)
    ids_dir.mkdir(parents=True)

    # A concord file, including a value with an embedded double quote to exercise quote handling.
    (concords_dir / "Anatomy.txt").write_text('UBERON:0000001\teq\tMESH:D000001\nUBERON:0000002\teq\tFOO:"bar"\n')
    # A metadata sidecar describing the concord file above, plus a bare directory metadata file.
    (concords_dir / "metadata-Anatomy.txt.yaml").write_text("xref(UBERON, MESH): 2\n")
    (concords_dir / "metadata.yaml").write_text("source: datacollect\n")
    # An empty concord file, which should be skipped.
    (concords_dir / "empty.txt").write_text("")

    # A two-column ids file (curie + biolink type) and a one-column ids file (curie only).
    (ids_dir / "CHEBI").write_text("CHEBI:1\tbiolink:SmallMolecule\nCHEBI:2\tbiolink:SmallMolecule\n")
    (ids_dir / "PLAIN").write_text("PLAIN:1\nPLAIN:2\n")

    return intermediate_dir


@pytest.mark.unit
def test_export_intermediates_to_parquet(tmp_path):
    intermediate_dir = _build_intermediate_tree(tmp_path / "intermediate")
    duckdb_file = str(tmp_path / "concords.duckdb")
    ids_parquet = str(tmp_path / "Identifier.parquet")
    concords_parquet = str(tmp_path / "Concord.parquet")
    metadata_parquet = str(tmp_path / "Metadata.parquet")

    export_intermediates_to_parquet(str(intermediate_dir), duckdb_file, ids_parquet, concords_parquet, metadata_parquet)

    # Concords: both rows loaded, and the embedded double quote is preserved literally
    # (quote='' on read_csv).
    concords = duckdb.execute(
        f"SELECT subj, pred, obj FROM read_parquet('{concords_parquet}') ORDER BY subj"
    ).fetchall()
    assert concords == [
        ("UBERON:0000001", "eq", "MESH:D000001"),
        ("UBERON:0000002", "eq", 'FOO:"bar"'),
    ]

    # Identifier: two-column file keeps its Biolink type, one-column file gets NULL.
    identifiers = duckdb.execute(
        f"SELECT curie, biolink_type FROM read_parquet('{ids_parquet}') ORDER BY curie"
    ).fetchall()
    assert identifiers == [
        ("CHEBI:1", "biolink:SmallMolecule"),
        ("CHEBI:2", "biolink:SmallMolecule"),
        ("PLAIN:1", None),
        ("PLAIN:2", None),
    ]

    # Metadata: the sidecar describing Anatomy.txt resolves its subject filename, and the bare
    # metadata.yaml keeps its own name as the subject.
    metadata = {
        row[0]: row[1:]
        for row in duckdb.execute(
            f"SELECT subject_filename, metadata_json, subject_file_path FROM read_parquet('{metadata_parquet}')"
        ).fetchall()
    }
    concords_dir = intermediate_dir / "datacollect" / "concords"
    # metadata-Anatomy.txt.yaml describes the sibling file Anatomy.txt.
    assert metadata["Anatomy.txt"][0].strip() == "xref(UBERON, MESH): 2"
    assert metadata["Anatomy.txt"][1] == str(concords_dir / "Anatomy.txt")
    # A bare metadata.yaml describes the directory it lives in, so subject_file_path is that dir.
    assert metadata["metadata.yaml"][0].strip() == "source: datacollect"
    assert metadata["metadata.yaml"][1] == str(concords_dir)


@pytest.mark.unit
def test_export_intermediates_to_parquet_filename_is_absolute(tmp_path, monkeypatch):
    """The `filename` column (and the metadata subject paths derived from it) must be absolute
    even when the intermediate directory is passed as a relative path, as the DataFormats docs
    promise -- config passes it in relative to the run directory."""
    _build_intermediate_tree(tmp_path / "intermediate")
    monkeypatch.chdir(tmp_path)

    concords_parquet = str(tmp_path / "Concord.parquet")
    ids_parquet = str(tmp_path / "Identifier.parquet")
    metadata_parquet = str(tmp_path / "Metadata.parquet")
    export_intermediates_to_parquet(
        "intermediate",  # deliberately relative
        str(tmp_path / "concords.duckdb"),
        ids_parquet,
        concords_parquet,
        metadata_parquet,
    )

    for parquet_file, columns in (
        (concords_parquet, ["filename"]),
        (ids_parquet, ["filename"]),
        (metadata_parquet, ["filename", "subject_file_path"]),
    ):
        for column in columns:
            paths = duckdb.execute(f"SELECT DISTINCT {column} FROM read_parquet('{parquet_file}')").fetchall()
            assert paths, f"{parquet_file} unexpectedly empty"
            for (path,) in paths:
                assert os.path.isabs(path), f"{column} in {parquet_file} is not absolute: {path}"


@pytest.mark.unit
def test_export_intermediates_to_parquet_extensionless_concords_with_sidecar(tmp_path):
    """Regression test for the DrugChemical conflation concords (Babel #754 triage input): they
    live at `intermediate/drugchemical/concords/{RXNORM,UMLS,PUBCHEM_RXNORM}` with no file
    extension and each has a sibling `metadata-<name>.yaml`. Confirm the `**/concords/**/*` glob
    picks up the extension-less data files (loading them into Concord) while the `metadata-*.yaml`
    sidecars are routed to Metadata, not mistaken for concord data."""
    intermediate_dir = tmp_path / "intermediate"
    concords_dir = intermediate_dir / "drugchemical" / "concords"
    concords_dir.mkdir(parents=True)
    # Extension-less concord data files, exactly as build_rxnorm_relationships() et al. write them.
    (concords_dir / "RXNORM").write_text("RXCUI:1\teq\tRXCUI:2\n")
    (concords_dir / "PUBCHEM_RXNORM").write_text("RXCUI:1\tlinked\tPUBCHEM.COMPOUND:3\n")
    # A sidecar describing the RXNORM file above; it must land in Metadata, not Concord.
    (concords_dir / "metadata-RXNORM.yaml").write_text("xref(RXCUI, RXCUI): 1\n")

    concords_parquet = str(tmp_path / "Concord.parquet")
    metadata_parquet = str(tmp_path / "Metadata.parquet")
    export_intermediates_to_parquet(
        str(intermediate_dir),
        str(tmp_path / "concords.duckdb"),
        str(tmp_path / "Identifier.parquet"),
        concords_parquet,
        metadata_parquet,
    )

    # Both extension-less data files are loaded; the sidecar's contents are not among them.
    concords = duckdb.execute(
        f"SELECT subj, pred, obj FROM read_parquet('{concords_parquet}') ORDER BY subj, obj"
    ).fetchall()
    assert concords == [
        ("RXCUI:1", "linked", "PUBCHEM.COMPOUND:3"),
        ("RXCUI:1", "eq", "RXCUI:2"),
    ]
    # The sidecar is captured as metadata for its subject file (RXNORM), keyed by subject filename.
    metadata = {
        row[0]: row[1]
        for row in duckdb.execute(
            f"SELECT subject_filename, metadata_json FROM read_parquet('{metadata_parquet}')"
        ).fetchall()
    }
    assert metadata["RXNORM"].strip() == "xref(RXCUI, RXCUI): 1"


@pytest.mark.unit
def test_export_intermediates_to_parquet_empty_tree(tmp_path):
    # An intermediate directory with no concords/ or ids/ subdirectories must not raise
    # (regression test: a trailing `del concord_path` used to NameError on an empty glob).
    intermediate_dir = tmp_path / "intermediate"
    intermediate_dir.mkdir()
    duckdb_file = str(tmp_path / "concords.duckdb")
    ids_parquet = str(tmp_path / "Identifier.parquet")
    concords_parquet = str(tmp_path / "Concord.parquet")
    metadata_parquet = str(tmp_path / "Metadata.parquet")

    export_intermediates_to_parquet(str(intermediate_dir), duckdb_file, ids_parquet, concords_parquet, metadata_parquet)

    for parquet_file in (ids_parquet, concords_parquet, metadata_parquet):
        count = duckdb.execute(f"SELECT COUNT(*) FROM read_parquet('{parquet_file}')").fetchone()[0]
        assert count == 0


@pytest.mark.unit
def test_export_intermediates_to_parquet_raises_on_existing_duckdb(tmp_path):
    intermediate_dir = _build_intermediate_tree(tmp_path / "intermediate")
    duckdb_file = str(tmp_path / "concords.duckdb")
    open(duckdb_file, "w").close()

    with pytest.raises(RuntimeError, match="Will not overwrite"):
        export_intermediates_to_parquet(
            str(intermediate_dir),
            duckdb_file,
            str(tmp_path / "Identifier.parquet"),
            str(tmp_path / "Concord.parquet"),
            str(tmp_path / "Metadata.parquet"),
        )


@pytest.mark.unit
def test_export_intermediates_to_parquet_inconsistent_columns(tmp_path):
    intermediate_dir = tmp_path / "intermediate"
    ids_dir = intermediate_dir / "ids"
    ids_dir.mkdir(parents=True)
    # First line has one column, second line has two: this must be rejected.
    (ids_dir / "BAD").write_text("BAD:1\nBAD:2\tbiolink:SmallMolecule\n")

    with pytest.raises(RuntimeError, match="Inconsistent number of columns"):
        export_intermediates_to_parquet(
            str(intermediate_dir),
            str(tmp_path / "concords.duckdb"),
            str(tmp_path / "Identifier.parquet"),
            str(tmp_path / "Concord.parquet"),
            str(tmp_path / "Metadata.parquet"),
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_line",
    [
        "C:2\tD:2\n",  # two columns
        "C:2\teq\tD:2\tEXTRA\n",  # four columns
    ],
)
def test_export_intermediates_to_parquet_raises_on_malformed_concord_line(tmp_path, bad_line):
    """A concord line that isn't three columns should fail the export, naming the file it is in,
    rather than be skipped -- every other concord reader rejects it (src/model/intermediates.py), so a
    Concord table that silently dropped it would disagree with the compendia. Clean.txt sits
    beside the bad file to check that the error names the right one."""
    intermediate_dir = tmp_path / "intermediate"
    concords_dir = intermediate_dir / "datacollect" / "concords"
    concords_dir.mkdir(parents=True)
    (concords_dir / "Clean.txt").write_text("A:1\teq\tB:1\nA:2\teq\tB:2\n")
    (concords_dir / "Bad.txt").write_text("C:1\teq\tD:1\n" + bad_line)

    with pytest.raises(RuntimeError, match=r"Malformed concord file .*Bad\.txt"):
        export_intermediates_to_parquet(
            str(intermediate_dir),
            str(tmp_path / "concords.duckdb"),
            str(tmp_path / "Identifier.parquet"),
            str(tmp_path / "Concord.parquet"),
            str(tmp_path / "Metadata.parquet"),
        )


@pytest.mark.unit
def test_export_intermediates_to_parquet_accepts_trailing_tab(tmp_path):
    """A concord line with a trailing tab should load as its first three columns.

    This pins current, known-imperfect behavior: DuckDB's read_csv treats a trailing delimiter as
    harmless, so the export's strict mode does not catch it, while parse_concord_line() in
    src/model/intermediates.py rejects the same line as four columns. It is harmless because every
    concord a compendium reads has already been through that parser before this export runs. If
    the export ever validates rows itself, invert this assertion to expect a RuntimeError rather
    than deleting it.
    """
    intermediate_dir = tmp_path / "intermediate"
    concords_dir = intermediate_dir / "datacollect" / "concords"
    concords_dir.mkdir(parents=True)
    (concords_dir / "Trailing.txt").write_text("C:1\teq\tD:1\nC:2\teq\tD:2\t\n")
    concords_parquet = str(tmp_path / "Concord.parquet")

    export_intermediates_to_parquet(
        str(intermediate_dir),
        str(tmp_path / "concords.duckdb"),
        str(tmp_path / "Identifier.parquet"),
        concords_parquet,
        str(tmp_path / "Metadata.parquet"),
    )

    concords = duckdb.execute(
        f"SELECT subj, pred, obj FROM read_parquet('{concords_parquet}') ORDER BY subj"
    ).fetchall()
    assert concords == [("C:1", "eq", "D:1"), ("C:2", "eq", "D:2")]


@pytest.mark.unit
def test_export_intermediates_to_parquet_creates_missing_output_dirs(tmp_path):
    """The Parquet outputs may live in directories that don't exist yet (DuckDB's write_parquet
    won't create parents); the exporter must create them rather than failing."""
    intermediate_dir = _build_intermediate_tree(tmp_path / "intermediate")
    out = tmp_path / "does" / "not" / "exist"  # deliberately absent
    ids_parquet = str(out / "Identifier.parquet")
    concords_parquet = str(out / "Concord.parquet")
    metadata_parquet = str(out / "Metadata.parquet")

    export_intermediates_to_parquet(
        str(intermediate_dir), str(tmp_path / "concords.duckdb"), ids_parquet, concords_parquet, metadata_parquet
    )

    for parquet_file in (ids_parquet, concords_parquet, metadata_parquet):
        assert os.path.exists(parquet_file)
