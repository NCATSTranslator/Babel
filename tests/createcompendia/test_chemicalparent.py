"""
Unit tests for src/createcompendia/chemicalparent.py (the ChemicalParent charge-state conflation) and the
conflation ordering it shares with DrugChemical (drugchemical.conflation_member_sort_key()).

InChIKeys and CURIE pairs come from the 2025dec11 build; each is named where it is used. The compendium fixture
``tests/data/chemicalparent/ChemicalEntity-2025dec11-excerpt.txt`` is five lines copied verbatim from that build's
``compendia/ChemicalEntity.txt``: the cliques led by CHEBI:29205, CHEBI:29262, CHEBI:33463 (diphosphonic acid and
its two anions) and CHEBI:58975, CHEBI:58976 (p-azobenzenesulfonic acid and its anion).
"""

import json
from pathlib import Path

import pytest
import yaml

from src.createcompendia import chemicalparent
from src.createcompendia.chemicalparent import (
    CARBON_FREE_GROUPS_TSV_HEADER,
    build_conflation,
    group_cliques_by_parent_key,
    load_carbon_free_groups,
    load_carbon_free_parent_keys,
    load_salt_parents,
    order_group,
    parent_key_for_clique,
    split_inchikey,
)
from src.createcompendia.drugchemical import (
    MISSING_CLIQUE_IC,
    UNRANKED_PREFIX_ORDER,
    conflation_member_sort_key,
)
from src.createcompendia.inchi_components import has_carbon, parent_key

FIXTURE = Path(__file__).parent.parent / "data" / "chemicalparent" / "ChemicalEntity-2025dec11-excerpt.txt"
# Three lines copied verbatim from 2025dec11's compendia/ChemicalEntity.txt: (Z)-nifurstyrenic acid (CHEBI:234121),
# (Z)-nifurstyrenate (CHEBI:234141) and sodium (Z)-nifurstyrenate (CHEBI:234142).
NIFURSTYRENATE_FIXTURE = (
    Path(__file__).parent.parent / "data" / "chemicalparent" / "ChemicalEntity-2025dec11-nifurstyrenate.txt"
)
# The reviewed list of carbon-free parent keys that group anyway, as the pipeline reads it.
SHIPPED_CARBON_FREE_GROUPS = (
    Path(__file__).parent.parent.parent / "input_data" / "chemical_parent_carbon_free_groups.tsv"
)
# The salt's row of the salt-parents file written by inchi_components.write_salt_parents() from PubChem's
# CID-InChI-Key.gz (2026-11-10) and the reviewed component list: it splits into the (Z)-nifurstyrenate anion and Na+.
SODIUM_NIFURSTYRENATE_PARENT = ("FGNXRHWAZABZSZ-AQPBACSKSA", "NWSQQZAVPSDJIB-UTCJRWHESA")


def write_salt_parents(tmp_path, rows):
    """Write a salt-parents file with the given (InChIKey, parent key) rows and return its path."""
    path = tmp_path / "salt_parents.tsv"
    path.write_text("".join(f"{key}\t{parent}\n" for key, parent in [("salt_parent_key", "parent_key"), *rows]))
    return path


def write_carbon_free_groups(tmp_path, rows):
    """Write a list of carbon-free parent keys that group anyway, from (parent key, name) rows; return its path."""
    path = tmp_path / "carbon_free_groups.tsv"
    lines = ["\t".join(CARBON_FREE_GROUPS_TSV_HEADER)] + [f"{key}\t{name}\t\t" for key, name in rows]
    path.write_text("\n".join(lines) + "\n")
    return path


def write_carbon_free(tmp_path, parent_keys=()):
    """Write a carbon-free parent keys file holding the given parent keys and return its path."""
    path = tmp_path / "carbon_free_parent_keys.tsv"
    path.write_text("".join(f"{key}\n" for key in ["parent_key", *parent_keys]))
    return path


# Real InChIKeys from 2025dec11 (the INCHIKEY member of each named clique).
VALPROIC_ACID = ("CHEBI:39867", "INCHIKEY:NIJJYAXOARWZEE-UHFFFAOYSA-N")
VALPROATE = ("CHEBI:60654", "INCHIKEY:NIJJYAXOARWZEE-UHFFFAOYSA-M")
DEXAMETHASONE = ("CHEBI:41879", "INCHIKEY:UREBDLICKHMUKA-CXSFZGCWSA-N")
BETAMETHASONE = ("CHEBI:3077", "INCHIKEY:UREBDLICKHMUKA-DVTGEIKXSA-N")
D_GLUCOSE = ("CHEBI:17234", "INCHIKEY:GZCGUPFRVQAUEE-SLPGGIOYSA-N")
GALACTOSE = ("CHEBI:17118", "INCHIKEY:GZCGUPFRVQAUEE-KCDKBNATSA-N")

# Inorganic charge states that share a parent key: the INCHIKEY member of each named clique in 2026jul22's
# SmallMolecule Edge table.
WATER = ("CHEBI:15377", "INCHIKEY:XLYOFNOQVPJJNP-UHFFFAOYSA-N")
HYDROXIDE = ("CHEBI:16234", "INCHIKEY:XLYOFNOQVPJJNP-UHFFFAOYSA-M")
OXONIUM = ("CHEBI:29412", "INCHIKEY:XLYOFNOQVPJJNP-UHFFFAOYSA-O")
AMMONIA = ("CHEBI:16134", "INCHIKEY:QGZKDVFQNNGYKY-UHFFFAOYSA-N")
AMMONIUM = ("CHEBI:28938", "INCHIKEY:QGZKDVFQNNGYKY-UHFFFAOYSA-O")
CARBON_FREE_PARENT_KEYS = {"XLYOFNOQVPJJNP-UHFFFAOYSA", "QGZKDVFQNNGYKY-UHFFFAOYSA"}
# Diphosphonic acid (H4O5P2), led by CHEBI:29205 in FIXTURE, has no carbon either.
DIPHOSPHONIC_ACID_PARENT = "XQRLCLUYWUNEEH-UHFFFAOYSA"

# A hand-made prefix order for ordering tests, so they don't need the Biolink Model (a network fetch).
PREFIX_ORDER = {"CHEBI": 0, "UNII": 1, "PUBCHEM.COMPOUND": 2}


# SPLITTING INCHIKEYS


@pytest.mark.unit
def test_split_inchikey_separates_protonation_block():
    """Valproate's key should split into the parent key (first two blocks) and its protonation character."""
    assert split_inchikey(VALPROATE[1]) == ("NIJJYAXOARWZEE-UHFFFAOYSA", "M")


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie",
    [
        "INCHIKEY:NIJJYAXOARWZEE-UHFFFAOYSA",  # no protonation block
        "INCHIKEY:nijjyaxoarwzee-uhfffaoysa-n",  # lower case
        "INCHIKEY:NIJJYAXOARWZEE-UHFFFAOYSA-N ",  # trailing whitespace
        "CHEBI:39867",  # not an InChIKey
    ],
)
def test_split_inchikey_rejects_malformed(curie):
    """Anything but a well-formed INCHIKEY CURIE should raise rather than be grouped or silently skipped."""
    with pytest.raises(ValueError):
        split_inchikey(curie)


@pytest.mark.unit
def test_non_v1_inchikey_is_skipped_not_rejected():
    """UniChem's InChI beta key (UCI 201259320) is well formed but not v1: it should be skipped, not fail the build."""
    assert split_inchikey("INCHIKEY:MNCFTHPAOBNIAB-UHFFFAOYBA-N") is None


@pytest.mark.unit
def test_clique_with_only_a_non_v1_inchikey_is_counted_not_grouped():
    """A clique whose only key is non-v1 has nothing to group on, and should be counted rather than raise."""
    groups, counts = group_cliques_by_parent_key(
        [("PUBCHEM.COMPOUND:1", ["INCHIKEY:MNCFTHPAOBNIAB-UHFFFAOYBA-N"]), (VALPROATE[0], [VALPROATE[1]])]
    )
    assert groups == {}
    assert counts["cliques_without_v1_inchikey"] == 1


@pytest.mark.unit
def test_parent_key_for_clique_without_inchikey_is_none():
    """A clique with no InChIKey has nothing to group on."""
    assert parent_key_for_clique([]) is None


@pytest.mark.unit
def test_parent_key_for_clique_with_several_structures_is_none():
    """A clique whose InChIKeys have different parent keys holds several structures and should not be grouped."""
    assert parent_key_for_clique([VALPROATE[1], DEXAMETHASONE[1]]) is None


@pytest.mark.unit
def test_parent_key_for_clique_with_several_charge_states_keeps_all_flags():
    """A clique already holding two charge states of one structure should group, carrying both flags."""
    assert parent_key_for_clique([VALPROIC_ACID[1], VALPROATE[1]]) == (
        "NIJJYAXOARWZEE-UHFFFAOYSA",
        frozenset({"N", "M"}),
        False,
    )


# GROUPING


@pytest.mark.unit
def test_charge_states_group_together():
    """Valproic acid and valproate (issue #1173) differ only in protonation and should form one group."""
    groups, counts = group_cliques_by_parent_key(
        [(VALPROIC_ACID[0], [VALPROIC_ACID[1]]), (VALPROATE[0], [VALPROATE[1]])]
    )
    assert groups == {
        "NIJJYAXOARWZEE-UHFFFAOYSA": [(VALPROIC_ACID[0], frozenset("N"), False), (VALPROATE[0], frozenset("M"), False)]
    }
    assert counts["groups"] == 1
    assert counts["cliques_in_groups"] == 2
    assert counts["groups_with_neutral_member"] == 1


@pytest.mark.unit
@pytest.mark.parametrize("pair", [(DEXAMETHASONE, BETAMETHASONE), (D_GLUCOSE, GALACTOSE)])
def test_stereoisomers_never_group(pair):
    """Different drugs sharing a skeleton (dexamethasone/betamethasone, D-glucose/galactose) must stay apart."""
    groups, counts = group_cliques_by_parent_key([(curie, [key]) for curie, key in pair])
    assert groups == {}
    assert counts["groups"] == 0


@pytest.mark.unit
def test_clique_with_several_structures_is_counted_and_left_out():
    """A clique with two parent keys should be skipped and counted, and not join either structure's group."""
    groups, counts = group_cliques_by_parent_key(
        [
            ("MIXED:1", [VALPROATE[1], DEXAMETHASONE[1]]),
            (VALPROIC_ACID[0], [VALPROIC_ACID[1]]),
        ]
    )
    assert groups == {}
    assert counts["cliques_skipped_multiple_parent_keys"] == 1


@pytest.mark.unit
def test_inorganic_charge_states_stay_apart():
    """Water, hydroxide and oxonium are different chemicals, as are ammonia and ammonium: carbon-free, never grouped.

    Valproic acid and valproate, which have carbon, still group beside them.
    """
    cliques = [(curie, [key]) for curie, key in (WATER, HYDROXIDE, OXONIUM, AMMONIA, AMMONIUM)]
    cliques += [(VALPROIC_ACID[0], [VALPROIC_ACID[1]]), (VALPROATE[0], [VALPROATE[1]])]
    groups, counts = group_cliques_by_parent_key(cliques, {}, CARBON_FREE_PARENT_KEYS)
    assert list(groups) == ["NIJJYAXOARWZEE-UHFFFAOYSA"]
    assert counts["carbon_free_groups_skipped"] == 2
    assert counts["cliques_in_carbon_free_groups_skipped"] == 5
    assert counts["groups"] == 1


@pytest.mark.unit
def test_listed_carbon_free_parent_key_groups():
    """With ammonia's parent key on the list, ammonia and ammonium group; water and its ions still stay apart."""
    cliques = [(curie, [key]) for curie, key in (WATER, HYDROXIDE, OXONIUM, AMMONIA, AMMONIUM)]
    groups, counts = group_cliques_by_parent_key(cliques, {}, CARBON_FREE_PARENT_KEYS, {"QGZKDVFQNNGYKY-UHFFFAOYSA"})
    assert {parent: [leader for leader, _, _ in members] for parent, members in groups.items()} == {
        "QGZKDVFQNNGYKY-UHFFFAOYSA": [AMMONIA[0], AMMONIUM[0]]
    }
    assert counts["carbon_free_groups_allowed"] == 1
    assert counts["cliques_in_carbon_free_groups_allowed"] == 2
    assert counts["carbon_free_groups_skipped"] == 1
    assert counts["cliques_in_carbon_free_groups_skipped"] == 3


@pytest.mark.unit
def test_load_carbon_free_groups(tmp_path):
    """A well-formed list should load into a set of parent keys."""
    path = write_carbon_free_groups(tmp_path, [("QGZKDVFQNNGYKY-UHFFFAOYSA", "Ammonia")])
    assert load_carbon_free_groups(path) == {"QGZKDVFQNNGYKY-UHFFFAOYSA"}


@pytest.mark.unit
@pytest.mark.parametrize(
    "rows, message",
    [
        pytest.param([("QGZKDVFQNNGYKY-UHFFFAOYSA-N", "Ammonia")], "not a parent key", id="full InChIKey"),
        pytest.param([("qgzkdvfqnngyky-uhfffaoysa", "Ammonia")], "not a parent key", id="lower case"),
        pytest.param([("QGZKDVFQNNGYKY-UHFFFAOYSA", " ")], "has no name", id="no name"),
        pytest.param(
            [("QGZKDVFQNNGYKY-UHFFFAOYSA", "Ammonia"), ("QGZKDVFQNNGYKY-UHFFFAOYSA", "Ammonium")],
            "listed twice",
            id="repeated key",
        ),
    ],
)
def test_load_carbon_free_groups_rejects_bad_rows(tmp_path, rows, message):
    """A malformed or repeated parent key, or a row without a name, should fail the build rather than be ignored."""
    with pytest.raises(ValueError, match=message):
        load_carbon_free_groups(write_carbon_free_groups(tmp_path, rows))


@pytest.mark.unit
def test_load_carbon_free_groups_rejects_wrong_header(tmp_path):
    """A list whose columns have changed should fail loudly."""
    path = tmp_path / "carbon_free_groups.tsv"
    path.write_text("parent_key\tname\nQGZKDVFQNNGYKY-UHFFFAOYSA\tAmmonia\n")
    with pytest.raises(ValueError, match="expected header"):
        load_carbon_free_groups(path)


@pytest.mark.unit
def test_shipped_carbon_free_groups_match_their_example_inchis():
    """Each row of the shipped list should be carbon-free, with its example InChI hashing to its parent key.

    This catches a parent key copied from the wrong structure, and a row that the carbon rule doesn't apply to and so
    does nothing.
    """
    from rdkit import Chem

    keys = load_carbon_free_groups(SHIPPED_CARBON_FREE_GROUPS)
    assert "QGZKDVFQNNGYKY-UHFFFAOYSA" in keys  # Ammonia and ammonium (#1393).
    with open(SHIPPED_CARBON_FREE_GROUPS) as f:
        rows = [line.rstrip("\n").split("\t") for line in f][1:]
    for key, name, example_inchi, _ in rows:
        assert not has_carbon(example_inchi), f"{name}: {example_inchi} has carbon, so the carbon rule never applies"
        assert parent_key(Chem.InchiToInchiKey(example_inchi)) == key, f"{name}: {example_inchi} isn't {key}"


@pytest.mark.unit
def test_load_carbon_free_parent_keys(tmp_path):
    """The file inchi_components.write_inchi_components() writes should load into a set; a wrong header raises."""
    path = write_carbon_free(tmp_path, sorted(CARBON_FREE_PARENT_KEYS))
    assert load_carbon_free_parent_keys(path) == CARBON_FREE_PARENT_KEYS
    bad = tmp_path / "bad.tsv"
    bad.write_text("XLYOFNOQVPJJNP-UHFFFAOYSA\n")
    with pytest.raises(ValueError, match="expected header"):
        load_carbon_free_parent_keys(bad)


# ORDERING


@pytest.mark.unit
def test_member_sort_key_orders_by_prefix_then_ic_then_size_then_suffix():
    """Prefix rank should dominate, then lower IC, then larger clique, then smaller numerical suffix."""
    members = {
        "PUBCHEM.COMPOUND:1": (50.0, 10),  # worst prefix, despite best IC
        "CHEBI:9": (90.0, 2),
        "CHEBI:8": (80.0, 2),  # lower IC than CHEBI:9
        "CHEBI:7": (80.0, 5),  # same IC as CHEBI:8, larger clique
        "CHEBI:6": (80.0, 5),  # ties CHEBI:7 except for the smaller suffix
    }
    ordered = sorted(members, key=lambda c: conflation_member_sort_key(c, PREFIX_ORDER, *members[c]))
    assert ordered == ["CHEBI:6", "CHEBI:7", "CHEBI:8", "CHEBI:9", "PUBCHEM.COMPOUND:1"]


@pytest.mark.unit
def test_member_sort_key_puts_unranked_prefixes_and_missing_ic_last():
    """An unranked prefix sorts after every ranked one, and a clique with no IC after every scored one."""
    assert conflation_member_sort_key("NOTAPREFIX:1", PREFIX_ORDER, 1.0, 1)[0] == UNRANKED_PREFIX_ORDER
    assert conflation_member_sort_key("CHEBI:1", PREFIX_ORDER, None, 1) > conflation_member_sort_key(
        "CHEBI:2", PREFIX_ORDER, MISSING_CLIQUE_IC - 1, 1
    )


@pytest.mark.unit
def test_neutral_form_leads_even_when_it_would_otherwise_sort_last():
    """The neutral clique should lead the group even with a worse prefix, higher IC and smaller clique."""
    members = [("CHEBI:1", frozenset("M"), False), ("PUBCHEM.COMPOUND:2", frozenset("N"), False)]
    clique_info = {"CHEBI:1": (10.0, 20), "PUBCHEM.COMPOUND:2": (99.0, 1)}
    assert order_group(members, clique_info, PREFIX_ORDER) == ["PUBCHEM.COMPOUND:2", "CHEBI:1"]


@pytest.mark.unit
def test_group_without_neutral_form_uses_drugchemical_order():
    """With no neutral member, the DrugChemical order alone should pick the leader."""
    members = [("PUBCHEM.COMPOUND:2", frozenset("O"), False), ("CHEBI:1", frozenset("M"), False)]
    clique_info = {"CHEBI:1": (50.0, 2), "PUBCHEM.COMPOUND:2": (50.0, 2)}
    assert order_group(members, clique_info, PREFIX_ORDER) == ["CHEBI:1", "PUBCHEM.COMPOUND:2"]


# BUILDING FROM COMPENDIA


@pytest.mark.unit
def test_build_conflation_from_real_compendium_lines(tmp_path):
    """The verbatim 2025dec11 lines should give two groups, each led by its neutral acid, in parent-key order."""
    outfile = tmp_path / "conflation" / "ChemicalParent.txt"
    metadata = tmp_path / "metadata" / "ChemicalParent.yaml"
    build_conflation(
        [str(FIXTURE)],
        str(write_salt_parents(tmp_path, [])),
        str(write_carbon_free(tmp_path)),
        PREFIX_ORDER,
        str(outfile),
        str(metadata),
    )

    # AJMNDPOSKIBVGX-BUHFOSPRSA sorts before XQRLCLUYWUNEEH-UHFFFAOYSA. Diphosphonate(2-) (CHEBI:29262, -L) and
    # (1-) (CHEBI:33463, -M) tie on prefix, IC and size, so the smaller suffix comes first.
    assert [json.loads(line) for line in outfile.read_text().splitlines()] == [
        ["CHEBI:58975", "CHEBI:58976"],
        ["CHEBI:29205", "CHEBI:29262", "CHEBI:33463"],
    ]
    counts = yaml.safe_load(metadata.read_text())["counts"]
    assert counts == {
        "cliques_with_inchikey": 5,
        "salt_parent_keys": 0,
        "salt_parent_keys_conflicting": 0,
        "carbon_free_parent_keys": 0,
        "carbon_free_groups_listed": 0,
        "carbon_free_groups_listed_not_carbon_free": 0,
        "candidate_cliques": 5,
        "carbon_free_groups_skipped": 0,
        "cliques_in_carbon_free_groups_skipped": 0,
        "carbon_free_groups_allowed": 0,
        "cliques_in_carbon_free_groups_allowed": 0,
        "groups": 2,
        "cliques_in_groups": 5,
        "cliques_in_groups_via_salt": 0,
        "groups_with_neutral_member": 2,
    }


@pytest.mark.unit
def test_hash_collisions_do_not_merge_groups(tmp_path, monkeypatch):
    """If every parent key hashed alike, every clique becomes a candidate but the groups must not change."""
    monkeypatch.setattr(chemicalparent, "parent_key_hash", lambda parent_key: 0)
    outfile = tmp_path / "ChemicalParent.txt"
    build_conflation(
        [str(FIXTURE)],
        str(write_salt_parents(tmp_path, [])),
        str(write_carbon_free(tmp_path)),
        PREFIX_ORDER,
        str(outfile),
        str(tmp_path / "ChemicalParent.yaml"),
    )
    assert [json.loads(line) for line in outfile.read_text().splitlines()] == [
        ["CHEBI:58975", "CHEBI:58976"],
        ["CHEBI:29205", "CHEBI:29262", "CHEBI:33463"],
    ]


@pytest.mark.unit
def test_build_conflation_skips_carbon_free_groups(tmp_path):
    """Diphosphonic acid and its anions have no carbon, so with its parent key listed only the azo acid groups."""
    outfile = tmp_path / "ChemicalParent.txt"
    metadata = tmp_path / "ChemicalParent.yaml"
    build_conflation(
        [str(FIXTURE)],
        str(write_salt_parents(tmp_path, [])),
        str(write_carbon_free(tmp_path, [DIPHOSPHONIC_ACID_PARENT])),
        PREFIX_ORDER,
        str(outfile),
        str(metadata),
    )
    assert [json.loads(line) for line in outfile.read_text().splitlines()] == [["CHEBI:58975", "CHEBI:58976"]]
    counts = yaml.safe_load(metadata.read_text())["counts"]
    assert counts["carbon_free_parent_keys"] == 1
    assert counts["carbon_free_groups_skipped"] == 1
    assert counts["cliques_in_carbon_free_groups_skipped"] == 3


@pytest.mark.unit
def test_build_conflation_groups_listed_carbon_free_parent_keys(tmp_path):
    """With diphosphonic acid's carbon-free parent key on the list, it groups again, and the metadata says why.

    The list's second row names a parent key that isn't carbon-free in this build, which is counted, not an error.
    """
    outfile = tmp_path / "ChemicalParent.txt"
    metadata = tmp_path / "ChemicalParent.yaml"
    build_conflation(
        [str(FIXTURE)],
        str(write_salt_parents(tmp_path, [])),
        str(write_carbon_free(tmp_path, [DIPHOSPHONIC_ACID_PARENT])),
        PREFIX_ORDER,
        str(outfile),
        str(metadata),
        carbon_free_groups_filename=str(
            write_carbon_free_groups(
                tmp_path, [(DIPHOSPHONIC_ACID_PARENT, "Diphosphonic acid"), ("QGZKDVFQNNGYKY-UHFFFAOYSA", "Ammonia")]
            )
        ),
    )
    assert [json.loads(line) for line in outfile.read_text().splitlines()] == [
        ["CHEBI:58975", "CHEBI:58976"],
        ["CHEBI:29205", "CHEBI:29262", "CHEBI:33463"],
    ]
    written = yaml.safe_load(metadata.read_text())
    counts = written["counts"]
    assert counts["carbon_free_groups_listed"] == 2
    assert counts["carbon_free_groups_listed_not_carbon_free"] == 1
    assert counts["carbon_free_groups_skipped"] == 0
    assert counts["carbon_free_groups_allowed"] == 1
    assert counts["cliques_in_carbon_free_groups_allowed"] == 3


@pytest.mark.unit
def test_inchikey_outside_identifiers_fails_the_build(tmp_path):
    """If the line regex finds an InChIKey the JSON's identifiers don't hold, pass 1 can't be trusted: raise."""
    compendium = tmp_path / "Odd.txt"
    lines = [
        {"type": "biolink:ChemicalEntity", "identifiers": [{"i": "CHEBI:1"}], "extra": {"i": VALPROIC_ACID[1]}},
        {"type": "biolink:ChemicalEntity", "identifiers": [{"i": VALPROATE[0]}, {"i": VALPROATE[1]}]},
    ]
    compendium.write_text("".join(json.dumps(line) + "\n" for line in lines))
    with pytest.raises(RuntimeError, match="pass 1 may have missed cliques"):
        build_conflation(
            [str(compendium)],
            str(write_salt_parents(tmp_path, [])),
            str(write_carbon_free(tmp_path)),
            PREFIX_ORDER,
            str(tmp_path / "out.txt"),
            str(tmp_path / "out.yaml"),
        )


# SALTS AND HYDRATES


@pytest.mark.unit
def test_salt_groups_under_its_parent_key():
    """A salt's InChIKey in the salt-parents map should group under the parent key, marked as reached via a salt."""
    salt_key, parent = SODIUM_NIFURSTYRENATE_PARENT
    assert parent_key_for_clique([f"INCHIKEY:{salt_key}-M"], {salt_key: parent}) == (parent, frozenset("M"), True)


@pytest.mark.unit
def test_every_charge_state_of_a_salt_follows_it():
    """Another charge state of the salt, with no InChI of its own in PubChem, should follow the same mapping."""
    salt_key, parent = SODIUM_NIFURSTYRENATE_PARENT
    assert parent_key_for_clique([f"INCHIKEY:{salt_key}-N"], {salt_key: parent}) == (parent, frozenset("N"), True)


@pytest.mark.unit
def test_clique_holding_parent_and_salt_keys_is_direct():
    """A clique with both the parent's own key and a salt's should count as a direct member, not via a salt."""
    salt_key, parent = SODIUM_NIFURSTYRENATE_PARENT
    keys = [f"INCHIKEY:{salt_key}-M", f"INCHIKEY:{parent}-N"]
    assert parent_key_for_clique(keys, {salt_key: parent}) == (parent, frozenset({"M", "N"}), False)


@pytest.mark.unit
def test_salt_never_leads_even_when_neutral():
    """A neutral salt (an HCl salt's key ends -N) must not lead the free base, even with a better prefix and IC."""
    members = [("CHEBI:1", frozenset("N"), True), ("PUBCHEM.COMPOUND:2", frozenset("M"), False)]
    clique_info = {"CHEBI:1": (10.0, 20), "PUBCHEM.COMPOUND:2": (99.0, 1)}
    assert order_group(members, clique_info, PREFIX_ORDER) == ["PUBCHEM.COMPOUND:2", "CHEBI:1"]


@pytest.mark.unit
def test_build_conflation_groups_salt_with_charge_states(tmp_path):
    """Sodium (Z)-nifurstyrenate should join the acid and its anion, led by the acid, then the anion, then the salt."""
    outfile = tmp_path / "ChemicalParent.txt"
    metadata = tmp_path / "ChemicalParent.yaml"
    salt_parents = write_salt_parents(tmp_path, [SODIUM_NIFURSTYRENATE_PARENT])
    build_conflation(
        [str(NIFURSTYRENATE_FIXTURE)],
        str(salt_parents),
        str(write_carbon_free(tmp_path)),
        PREFIX_ORDER,
        str(outfile),
        str(metadata),
    )
    assert [json.loads(line) for line in outfile.read_text().splitlines()] == [
        ["CHEBI:234121", "CHEBI:234141", "CHEBI:234142"]
    ]
    counts = yaml.safe_load(metadata.read_text())["counts"]
    assert counts["cliques_in_groups_via_salt"] == 1


@pytest.mark.unit
def test_without_salt_parents_the_salt_stays_apart(tmp_path):
    """With no salt-parents row, the salt's own key shares nothing with the acid's, so only the charge states group."""
    outfile = tmp_path / "ChemicalParent.txt"
    build_conflation(
        [str(NIFURSTYRENATE_FIXTURE)],
        str(write_salt_parents(tmp_path, [])),
        str(write_carbon_free(tmp_path)),
        PREFIX_ORDER,
        str(outfile),
        str(tmp_path / "ChemicalParent.yaml"),
    )
    assert [json.loads(line) for line in outfile.read_text().splitlines()] == [["CHEBI:234121", "CHEBI:234141"]]


@pytest.mark.unit
def test_conflicting_salt_parents_are_left_out(tmp_path):
    """A salt whose records resolve to different parents is ambiguous: it should be left out and reported."""
    # Rows as write_salt_parents() writes them from UniChem for nitrobenzene with ammonia: the -N record (UCI
    # 50179722) resolves to nitrobenzene, the -O record (UCI 60606567) to protonated nitrobenzene.
    nitrobenzene = ("ADMVIFRMWYPPSZ-UHFFFAOYSA", "LQNUZADURLCDLV-UHFFFAOYSA")
    protonated = ("ADMVIFRMWYPPSZ-UHFFFAOYSA", "WKJCOXIVDNKDAA-UHFFFAOYSA")
    path = write_salt_parents(tmp_path, [nitrobenzene, SODIUM_NIFURSTYRENATE_PARENT, protonated])
    salt_parents, conflicting = load_salt_parents(str(path))
    assert salt_parents == dict([SODIUM_NIFURSTYRENATE_PARENT])
    assert conflicting == {"ADMVIFRMWYPPSZ-UHFFFAOYSA"}
