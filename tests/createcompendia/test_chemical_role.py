"""Tests for src/createcompendia/chemical_role.py.

The UMLS selection (MeSH ownership) and the clique build's owned-elsewhere skip are tested with the other
MeSH-owning pipelines in tests/datahandlers/test_umls.py; the MeSH tree split in
tests/datahandlers/test_mesh_tree_numbers.py.
"""

import gzip

import pytest

from src.categories import CHEMICAL_ROLE
from src.createcompendia import chemical_role
from src.createcompendia.chemicals import fetch_wikidata_mesh_chebi_pairs
from src.model.intermediates import write_manual_concord
from src.predicates import HAS_ALTERNATIVE_ID
from src.properties import Property
from src.util import get_config, get_repo_root
from tests.conftest import assert_ids_file_valid

# Two rows of ChEBI's secondary_ids.tsv, verbatim (fetched 2026-12-24): the IDs merged into the role CHEBI:15339
# "acceptor". Its row of compounds.tsv follows, verbatim (fetched 2026-12-28).
RETIRED_ROLES_TSV = "compound_id\tsecondary_id\n15339\t2377\n15339\t13699\n"
ROLE_COMPOUNDS_TSV = (
    "id\tname\tstatus_id\tsource\tparent_id\tmerge_type\tchebi_accession\tdefinition\tascii_name\tstars\tmodif"
    "ied_on\trelease_date\tsubmitted_by\n"
    "15339\tacceptor\t1\tChEBI\t\tC\tCHEBI:15339\tA molecular entity that can accept an electron, a pair of electr"
    "ons, an atom or a group from another molecular entity.\tacceptor\t3\t2018-12-21T09:49:12.000000+0000\t\tMarc"
    "us Ennis\n"
)


def _write_retired_roles(tmp_path):
    """Write a secondary_ids.tsv and a compounds.tsv and return their paths, in the order the writers take them."""
    secondary_ids, compounds = tmp_path / "secondary_ids.tsv", tmp_path / "compounds.tsv"
    secondary_ids.write_text(RETIRED_ROLES_TSV)
    compounds.write_text(ROLE_COMPOUNDS_TSV)
    return str(secondary_ids), str(compounds)


@pytest.mark.network
def test_write_chebi_ids(tmp_path):
    """ChEBI ids should include the role root and its descendants, and no chemical entity."""
    outfile = tmp_path / "CHEBI"
    chemical_role.write_chebi_ids(str(outfile), str(tmp_path / "metadata.yaml"), *_write_retired_roles(tmp_path))
    assert_ids_file_valid(outfile)
    rows = [line.split("\t") for line in outfile.read_text().splitlines()]
    ids = [curie for curie, _ in rows]
    assert ids == sorted(ids)
    assert {t for _, t in rows} == {CHEMICAL_ROLE}
    # role, chemical role, antidepressant, vitamin (role)
    assert {"CHEBI:50906", "CHEBI:51086", "CHEBI:35469", "CHEBI:33229"} <= set(ids)
    assert "CHEBI:15377" not in ids  # water


@pytest.mark.unit
@pytest.mark.parametrize("listed", [("CHEBI:2377", "CHEBI:15339"), ("CHEBI:2377", "CHEBI:13699")])
def test_write_chebi_ids_writes_a_retired_role_as_its_replacement(tmp_path, monkeypatch, listed):
    """A retired role that UberGraph still lists should be written as its replacement, once, whether or not UberGraph
    lists that too. Otherwise it would be in its own clique as well as its replacement's."""

    class FakeUberGraph:
        def get_subclasses_of(self, curie):
            return [{"descendent": c} for c in ("CHEBI:50906", *listed)]

    monkeypatch.setattr(chemical_role, "UberGraph", FakeUberGraph)
    outfile = tmp_path / "CHEBI"
    chemical_role.write_chebi_ids(str(outfile), str(tmp_path / "metadata.yaml"), *_write_retired_roles(tmp_path))
    assert outfile.read_text() == f"CHEBI:15339\t{CHEMICAL_ROLE}\nCHEBI:50906\t{CHEMICAL_ROLE}\n"


@pytest.mark.network
def test_build_wikidata_relationships_keeps_only_role_to_role_pairs(tmp_path):
    """Only Wikidata MeSH<->ChEBI pairs with both sides in the chemical role id lists should be written."""
    chebi_ids = tmp_path / "CHEBI"
    chebi_ids.write_text(f"CHEBI:35469\t{CHEMICAL_ROLE}\n")
    mesh_ids = tmp_path / "MESH"
    mesh_ids.write_text(f"MESH:D000928\t{CHEMICAL_ROLE}\n")
    outfile = tmp_path / "wikidata_mesh_chebi"
    chemical_role.build_wikidata_relationships(
        str(chebi_ids), str(mesh_ids), str(outfile), str(tmp_path / "m.yaml"), *_write_retired_roles(tmp_path)
    )
    assert outfile.read_text() == "MESH:D000928\txref\tCHEBI:35469\n"


@pytest.mark.unit
def test_build_wikidata_relationships_keeps_the_listed_mesh_roles_outside_d27(tmp_path, monkeypatch):
    """A descriptor in MESH_ROLES_OUTSIDE_D27 should keep its pair with a role though no ids/MESH has it, or it stops
    normalizing. One that is neither listed nor in ids/MESH should not, and nor should a listed one's chemical pair."""
    chebi_ids = tmp_path / "CHEBI"
    chebi_ids.write_text(f"CHEBI:33284\t{CHEMICAL_ROLE}\nCHEBI:35469\t{CHEMICAL_ROLE}\n")
    mesh_ids = tmp_path / "MESH"
    mesh_ids.write_text(f"MESH:D000928\t{CHEMICAL_ROLE}\n")
    monkeypatch.setattr(
        chemical_role,
        "fetch_wikidata_mesh_chebi_pairs",
        lambda: [
            ("MESH:D000928", "CHEBI:35469"),
            ("MESH:D000078622", "CHEBI:33284"),  # Nutrients, nutrient
            ("MESH:D000078622", "CHEBI:15377"),  # constructed: a chemical (water)
            ("MESH:D014867", "CHEBI:33284"),  # constructed: Water, in no role list
        ],
    )
    outfile = tmp_path / "wikidata_mesh_chebi"
    chemical_role.build_wikidata_relationships(
        str(chebi_ids), str(mesh_ids), str(outfile), str(tmp_path / "m.yaml"), *_write_retired_roles(tmp_path)
    )
    assert outfile.read_text() == "MESH:D000078622\txref\tCHEBI:33284\nMESH:D000928\txref\tCHEBI:35469\n"


@pytest.mark.unit
def test_build_wikidata_relationships_redirects_a_retired_role(tmp_path, monkeypatch):
    """A MeSH role paired only with a retired ChEBI role should be linked to the replacement, even when a chemical is
    paired with that replacement. The pairs are constructed: Wikidata named no retired role on 2026-12-30."""
    chebi_ids = tmp_path / "CHEBI"
    chebi_ids.write_text(f"CHEBI:15339\t{CHEMICAL_ROLE}\n")
    mesh_ids = tmp_path / "MESH"
    mesh_ids.write_text(f"MESH:D000928\t{CHEMICAL_ROLE}\n")
    monkeypatch.setattr(
        chemical_role,
        "fetch_wikidata_mesh_chebi_pairs",
        lambda: [("MESH:D014867", "CHEBI:15339"), ("MESH:D000928", "CHEBI:2377")],  # Water, a chemical, comes first
    )
    outfile = tmp_path / "wikidata_mesh_chebi"
    chemical_role.build_wikidata_relationships(
        str(chebi_ids), str(mesh_ids), str(outfile), str(tmp_path / "m.yaml"), *_write_retired_roles(tmp_path)
    )
    assert outfile.read_text() == "MESH:D000928\txref\tCHEBI:15339\n"


# Rows of 2026jul22's chemicals/concords/CHEBI. CHEBI:15339 "acceptor" and CHEBI:18282 "nucleobase" are roles;
# CHEBI:22695 is a chemical that shares KEGG.COMPOUND:C00701 with the second.
CHEBI_KEGG_ROWS = (
    "CHEBI:15339\txref\tKEGG.COMPOUND:C16722\n"
    "CHEBI:15339\txref\tKEGG.COMPOUND:C00028\n"
    "CHEBI:22695\txref\tKEGG.COMPOUND:C00701\n"
    "CHEBI:18282\txref\tKEGG.COMPOUND:C00701\n"
)


@pytest.mark.unit
def test_kegg_compounds_only_on_roles_join_their_role(tmp_path):
    """A KEGG compound ChEBI lists only under a role should join that role's clique, both of them when it has two. One
    also on a chemical should be left to chemicals, and a PubChem compound (constructed row) always is: chemicals has
    an ids file for those."""
    chebi_ids = tmp_path / "ids_CHEBI"
    chebi_ids.write_text(f"CHEBI:15339\t{CHEMICAL_ROLE}\nCHEBI:18282\t{CHEMICAL_ROLE}\n")
    concord = tmp_path / "chemicals_CHEBI"
    concord.write_text(CHEBI_KEGG_ROWS + "CHEBI:15339\txref\tPUBCHEM.COMPOUND:1\n")
    outfile = tmp_path / "CHEBI"

    chemical_role.build_chebi_relationships(str(chebi_ids), str(concord), str(outfile), str(tmp_path / "m.yaml"))

    assert outfile.read_text() == ("CHEBI:15339\txref\tKEGG.COMPOUND:C00028\nCHEBI:15339\txref\tKEGG.COMPOUND:C16722\n")
    dicts, _ = chemical_role.compute_cliques_for_impact_report([str(outfile)], [str(chebi_ids)])
    assert {frozenset(s) for s in dicts.values()} == {
        frozenset({"CHEBI:15339", "KEGG.COMPOUND:C00028", "KEGG.COMPOUND:C16722"}),
        frozenset({"CHEBI:18282"}),
    }


@pytest.mark.unit
def test_build_chebi_relationships_raises_when_no_kegg_compound_is_only_on_roles(tmp_path):
    """An empty concord would mean the ChEBI concord or the role list changed shape, so it should fail."""
    chebi_ids = tmp_path / "ids_CHEBI"
    chebi_ids.write_text(f"CHEBI:35469\t{CHEMICAL_ROLE}\n")
    concord = tmp_path / "chemicals_CHEBI"
    concord.write_text(CHEBI_KEGG_ROWS)
    with pytest.raises(RuntimeError, match="KEGG.COMPOUND"):
        chemical_role.build_chebi_relationships(
            str(chebi_ids), str(concord), str(tmp_path / "out"), str(tmp_path / "m.yaml")
        )


@pytest.mark.unit
def test_cliques_join_a_mesh_role_to_its_chebi_role_and_keep_mesh_only_roles(tmp_path):
    """A Wikidata pair should join a MeSH role to its ChEBI role, and a MeSH role with no ChEBI partner should
    stay a clique of its own rather than being dropped."""
    (tmp_path / "MESH").write_text(f"MESH:D000928\t{CHEMICAL_ROLE}\nMESH:D007004\t{CHEMICAL_ROLE}\n")
    (tmp_path / "CHEBI").write_text(f"CHEBI:35469\t{CHEMICAL_ROLE}\n")
    (tmp_path / "wikidata_mesh_chebi").write_text("MESH:D000928\txref\tCHEBI:35469\n")
    dicts, types = chemical_role.compute_cliques_for_impact_report(
        [str(tmp_path / "wikidata_mesh_chebi")], [str(tmp_path / "CHEBI"), str(tmp_path / "MESH")]
    )
    assert {frozenset(s) for s in dicts.values()} == {
        frozenset({"MESH:D000928", "CHEBI:35469"}),
        frozenset({"MESH:D007004"}),
    }
    assert set(types.values()) == {CHEMICAL_ROLE}


@pytest.mark.unit
def test_build_compendia_passes_chebi_secondary_ids_and_labels_to_write_compendium(tmp_path, monkeypatch):
    """The ChEBI property file should reach write_compendium(), or a ChEBI role's secondary IDs stop normalizing
    once the role moves out of the chemical compendia. So should the labels read_missing_chebi_labels() finds, or a
    role newer than UberGraph's copy of ChEBI can be written with no name and no synonym record."""
    (tmp_path / "CHEBI").write_text(f"CHEBI:35469\t{CHEMICAL_ROLE}\n")
    (tmp_path / "concord").write_text("")
    writes = []
    labels = {"CHEBI:35469": "antidepressant"}
    monkeypatch.setattr(chemical_role, "write_compendium", lambda *args, **kwargs: writes.append(kwargs))

    chemical_role.build_compendia(
        [str(tmp_path / "concord")],
        [],
        [str(tmp_path / "CHEBI")],
        "icRDF.tsv",
        mesh_ownership=None,
        labels=labels,
        properties_jsonl_gz_files=["get_chebi_concord.jsonl.gz"],
    )

    assert [kwargs["properties_jsonl_gz_files"] for kwargs in writes] == [["get_chebi_concord.jsonl.gz"]]
    assert [kwargs["labels"] for kwargs in writes] == [labels]


def _write_alternative_ids(path, pairs):
    """Write a get_chebi_concord-style property file of (primary, secondary) HAS_ALTERNATIVE_ID pairs."""
    with gzip.open(path, "wt") as f:
        for curie, value in pairs:
            f.write(Property(curie=curie, predicate=HAS_ALTERNATIVE_ID, value=value).to_json_line())
    return str(path)


@pytest.mark.unit
def test_write_secondary_chebi_ids_keeps_only_the_roles_secondaries(tmp_path):
    """Only the secondary IDs listed under a role should be written, typed ChemicalRole and sorted. The pairs are from
    ChEBI's secondary_ids.tsv (December 2026): two roles, "acceptor" and "vitamin (role)", and "vitamin C"."""
    chebi_ids = tmp_path / "CHEBI"
    chebi_ids.write_text(f"CHEBI:15339\t{CHEMICAL_ROLE}\nCHEBI:33229\t{CHEMICAL_ROLE}\n")
    props = _write_alternative_ids(
        tmp_path / "props.jsonl.gz",
        [("CHEBI:33229", "CHEBI:27305"), ("CHEBI:15339", "CHEBI:13699"), ("CHEBI:176783", "CHEBI:21241")],
    )
    outfile = tmp_path / "secondary_CHEBI"
    chemical_role.write_secondary_chebi_ids(str(chebi_ids), [props], str(outfile))
    assert outfile.read_text() == f"CHEBI:13699\t{CHEMICAL_ROLE}\nCHEBI:27305\t{CHEMICAL_ROLE}\n"


@pytest.mark.unit
def test_write_secondary_chebi_ids_raises_on_a_secondary_shared_with_a_chemical(tmp_path):
    """A secondary ID listed under both a role and a chemical would be added to both cliques, so it should fail."""
    chebi_ids = tmp_path / "CHEBI"
    chebi_ids.write_text(f"CHEBI:35469\t{CHEMICAL_ROLE}\n")
    props = _write_alternative_ids(
        tmp_path / "props.jsonl.gz", [("CHEBI:35469", "CHEBI:9002"), ("CHEBI:15377", "CHEBI:9002")]
    )
    with pytest.raises(ValueError, match="CHEBI:9002"):
        chemical_role.write_secondary_chebi_ids(str(chebi_ids), [props], str(tmp_path / "out"))


@pytest.mark.unit
def test_write_secondary_chebi_ids_raises_without_role_secondaries(tmp_path):
    """ChEBI has dozens of retired roles, so a property file that lists none means something upstream broke. It should
    fail, because an empty file would let chemicals take those IDs."""
    chebi_ids = tmp_path / "CHEBI"
    chebi_ids.write_text(f"CHEBI:35469\t{CHEMICAL_ROLE}\n")
    props = _write_alternative_ids(tmp_path / "props.jsonl.gz", [("CHEBI:176783", "CHEBI:21241")])
    with pytest.raises(RuntimeError, match="No role"):
        chemical_role.write_secondary_chebi_ids(str(chebi_ids), [props], str(tmp_path / "secondary_CHEBI"))


# MANUAL CONCORD

MANUAL_FILE = get_repo_root() / "input_data" / "manual_concords" / "chemical_role.txt"


def _write_role_ids(tmp_path, *curies):
    path = tmp_path / "ids"
    path.write_text("".join(f"{curie}\t{CHEMICAL_ROLE}\n" for curie in curies))
    return str(path)


@pytest.mark.unit
def test_the_manual_concord_joins_nsaids_whatever_wikidata_says(tmp_path):
    """The checked-in file should join CHEBI:35475 to MESH:D000894, which Wikidata stopped doing on 2026-10-25, and with
    the concords in config.yaml's order should win over a Wikidata pair (constructed) giving the MeSH ID another role."""
    ids = _write_role_ids(tmp_path, "CHEBI:35475", "CHEBI:35469", "MESH:D000894")
    build = {
        "Manual": lambda out: chemical_role.build_manual_relationships(MANUAL_FILE, [ids], out, tmp_path / "m.yaml"),
        "wikidata_mesh_chebi": lambda out: out.write_text("MESH:D000894\txref\tCHEBI:35469\n"),
    }
    concords = [tmp_path / name for name in get_config()["chemical_role_concords"] if name in build]
    for path in concords:
        build[path.name](path)

    dicts, _ = chemical_role.compute_cliques_for_impact_report([str(path) for path in concords], [ids])

    assert {frozenset(s) for s in dicts.values()} == {
        frozenset({"CHEBI:35475", "MESH:D000894"}),
        frozenset({"CHEBI:35469"}),
    }


@pytest.mark.unit
def test_a_manual_row_naming_a_chemical_is_refused(tmp_path):
    """glom() would add the chemical to the role's clique, so it would be in two compendia."""
    manual = tmp_path / "manual.txt"
    manual.write_text("CHEBI:35475\txref\tCHEBI:15365\n")  # aspirin
    ids = _write_role_ids(tmp_path, "CHEBI:35475")
    with pytest.raises(ValueError, match="CHEBI:15365"):
        chemical_role.build_manual_relationships(manual, [ids], tmp_path / "Manual", tmp_path / "m.yaml")


@pytest.mark.unit
def test_a_manual_row_can_name_a_mesh_role_outside_d27(tmp_path):
    """Dietary Supplements is in no ids file, so if Wikidata lost its link to "nutraceutical", a manual row would be the
    only way to keep it normalizing. The row should be accepted and should join the two."""
    manual = tmp_path / "manual.txt"
    manual.write_text("CHEBI:50733\tskos:exactMatch\tMESH:D019587\n")
    ids = _write_role_ids(tmp_path, "CHEBI:50733")
    concord = tmp_path / "Manual"
    chemical_role.build_manual_relationships(manual, [ids], concord, tmp_path / "m.yaml")

    dicts, _ = chemical_role.compute_cliques_for_impact_report([str(concord)], [ids])

    assert {frozenset(s) for s in dicts.values()} == {frozenset({"CHEBI:50733", "MESH:D019587"})}


# Wikidata pairs that disagree with a row of chemical_role.txt and that someone has reviewed and overruled, as
# (MESH, CHEBI). test_manual_rows_are_still_needed() skips them. Say beside each one why the row is right.
OVERRULED_WIKIDATA_PAIRS = frozenset()


def _rows_to_review(rows, wikidata_pairs):
    """Return a message for each Wikidata pair that makes a manual row redundant or disagrees with it."""
    problems = []
    for subject, _, obj in rows:
        for pair in sorted(set(wikidata_pairs) - OVERRULED_WIKIDATA_PAIRS):
            if set(pair) == {subject, obj}:
                problems.append(f"{subject} - {obj} is redundant: Wikidata links the two again. Delete the row.")
            elif subject in pair or obj in pair:
                problems.append(
                    f"{subject} - {obj} overrides Wikidata, which now links {pair[0]} to {pair[1]}. If Wikidata is "
                    "right, change or delete the row; if not, add the pair to OVERRULED_WIKIDATA_PAIRS."
                )
    return problems


@pytest.mark.unit
@pytest.mark.parametrize(
    "wikidata_pairs, expected",
    [
        pytest.param([("MESH:D000928", "CHEBI:35469")], [], id="neither-id-in-wikidata"),
        pytest.param([("MESH:D000894", "CHEBI:35475")], ["is redundant"], id="same-link"),
        pytest.param([("MESH:D000894", "CHEBI:35469")], ["overrides Wikidata"], id="mesh-id-linked-elsewhere"),
        pytest.param([("MESH:D000928", "CHEBI:35475")], ["overrides Wikidata"], id="chebi-id-linked-elsewhere"),
    ],
)
def test_rows_to_review(wikidata_pairs, expected):
    """A row should be reported when Wikidata has its link or links either identifier to something else. The pairs that
    differ from the NSAID row are constructed, but for antidepressants' (MESH:D000928, CHEBI:35469)."""
    problems = _rows_to_review([("CHEBI:35475", "skos:exactMatch", "MESH:D000894")], wikidata_pairs)
    assert len(problems) == len(expected)
    assert all(text in problem for text, problem in zip(expected, problems))


@pytest.mark.network
def test_manual_rows_are_still_needed(tmp_path):
    """No row of chemical_role.txt should repeat or contradict Wikidata as it is now. A build shows neither: a repeated
    link merges nothing new, and glom() drops the pair that loses to a manual row without a warning."""
    rows = write_manual_concord(MANUAL_FILE, tmp_path / "Manual")
    problems = _rows_to_review(rows, fetch_wikidata_mesh_chebi_pairs())
    assert not problems, f"Review {MANUAL_FILE}:\n" + "\n".join(problems)
