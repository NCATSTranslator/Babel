"""Unit tests for src.createcompendia.chemicals.

Covers write_unichem_concords()'s handling of UniChem compound IDs that already embed their source
prefix (e.g. the CHEBI source stores "CHEBI:12345" rather than a bare "12345"), which previously
produced invalid "CHEBI:CHEBI:12345" CURIEs across the chemical compendia; make_chebi_relations()'s
reading of the ChEBI SDF, whose tags ChEBI renames between releases; and combine_unichem()'s
one-prefix-per-file guards, which decide whether remove_overused_xrefs() runs for a given source;
and build_untyped_compendia()'s handling of a concord that leaves no pairs to glom.
"""

import ast
import gzip
import json
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest

import src.createcompendia.chemicals as chemicals
import src.model.compendia as compendia
from src import categories
from src.babel_utils import glom
from src.categories import (
    CHEMICAL_ENTITY,
    CHEMICAL_MIXTURE,
    COMPLEX_MOLECULAR_MIXTURE,
    DRUG,
    FOOD,
    MOLECULAR_MIXTURE,
    POLYPEPTIDE,
    SMALL_MOLECULE,
)
from src.createcompendia.chemicals import (
    CHEBI_DBX_SOURCE_NAMES,
    CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE,
    build_drugcentral_relations,
    build_umls_unii_relationships,
    build_untyped_compendia,
    combine_unichem,
    create_typed_sets,
    find_unit_structure_chebis,
    get_wikipedia_relationships,
    glom_without_joining_two,
    make_chebi_relations,
    make_gtopdb_relations,
    make_pubchem_inchikey_concord,
    make_pubchem_mesh_concord,
    read_chebi_compound_names,
    read_chebi_lookup_ids,
    read_chebi_replacements,
    read_chebi_secondary_ids,
    read_missing_chebi_labels,
    read_unit_structure_chebis,
    read_untyped_compendium,
    redirect_retired_chebi_ids,
    split_chebi_sdf_values,
    write_chebi_ids,
    write_pubchem_ids,
    write_unichem_concords,
    write_untyped_compendium,
)
from src.datahandlers.unichem import UNICHEM_REFERENCE_TSV_HEADER, UNICHEM_STRUCT_TSV_HEADER
from src.datahandlers.unichem import data_sources as unichem_data_sources
from src.predicates import HAS_ALTERNATIVE_ID
from src.prefixes import CHEBI, DRUGBANK, GTOPDB, INCHIKEY, KEGGCOMPOUND, PUBCHEMCOMPOUND, RXCUI, UNII
from src.sdfreader import POLYMER_SGROUP_KEY, is_polymer_sgroup_line, read_sdf
from src.util import get_config, get_repo_root

# Derive CHEBI's UniChem source ID from the authoritative dict rather than hardcoding it.
CHEBI_SRC_ID = next(k for k, v in unichem_data_sources.items() if v == CHEBI)


def _bare_rows_for_other_sources():
    """One bare-ID row per non-CHEBI source.

    write_unichem_concords() raises if any configured source produces no entries,
    so a focused test still has to feed every source at least one row.
    """
    return [("1", src_id, "100") for src_id in unichem_data_sources if src_id != CHEBI_SRC_ID]


def _write_struct(path):
    """Write a minimal gzipped UniChem structure file with one UCI→InChIKey row."""
    with gzip.open(path, "wt") as out:
        out.write(UNICHEM_STRUCT_TSV_HEADER)
        out.write("1\tInChI=1S/H2O/h1H2\tXLYOFNOQVPJJNP-UHFFFAOYSA-N\n")


# Rows of ChEBI's secondary_ids.tsv, verbatim (fetched 2026-12-24), for retired IDs that other sources still used
# in 2026jul22: CHEBI:23652 (now CHEBI:28675 "dextrin"), CHEBI:80509 (now CHEBI:747450 "trans-geranoyl-CoA"),
# CHEBI:92913 (now CHEBI:180480), CHEBI:32011 (now CHEBI:94770) and CHEBI:47343 (now CHEBI:8673 "Pyrimethamine").
RETIRED_IDS_TSV = "compound_id\tsecondary_id\n8673\t47343\n28675\t23652\n94770\t32011\n180480\t92913\n747450\t80509\n"


# Rows of ChEBI's compounds.tsv, verbatim (fetched 2026-12-28), for those five replacements, and one whose
# definition holds a line break (CHEBI:746965 "Holo-transferrin").
COMPOUNDS_TSV = (
    "id\tname\tstatus_id\tsource\tparent_id\tmerge_type\tchebi_accession\tdefinition\tascii_name\tstars\tmodif"
    "ied_on\trelease_date\tsubmitted_by\n"
    "8673\tpyrimethamine\t1\tKEGG COMPOUND\t\t\tCHEBI:8673\tAn aminopyrimidine that is pyrimidine-2,4-diami"
    "ne which is substituted at position 5 by a <em>p</em>-chlorophenyl group and at position 6 by a"
    "n ethyl group. It is a folic acid antagonist used as an antimalarial or with a sulfonamide to t"
    "reat toxoplasmosis.\tpyrimethamine\t3\t2026-05-18T13:34:23.346341+0100\t\tAnonymous\n"
    "28675\tdextrin\t1\tChEBI\t\tC\tCHEBI:28675\tGlucans produced by the hydrolysis of starch or glycogen. "
    "They are mixtures of polymers of <small>D</small>-glucose units linked by α(1→4) or α(1→6) glyc"
    "osidic bonds.\tdextrin\t3\t2023-09-15T12:10:21.000000+0100\t\tAnonymous\n"
    "94770\tpirarubicin\t1\tLINCS\t\tC\tCHEBI:94770\tAn anthracycline that is doxorubicin in which the hydr"
    "oxy group at position 4' is replaced by a (2<i>R</i>)-tetrahydro-2<em>H</em>-pyran-2-yloxy grou"
    "p.\tpirarubicin\t3\t2025-06-09T16:47:22.000000+0100\t\tAnonymous\n"
    "180480\tamperozide\t1\tChEBI\t\tC\tCHEBI:180480\tA member of the class of ureas that is urea in which "
    "three of the four hydrogens are replaced by ethyl and 4-[4,4-bis(4-fluorophenyl)butyl]piperazin"
    "-1-yl groups. An atypical antipsychotic which was in clinical development for the treatment of "
    "schizophrenia and substance-related disorders. It is a potent 5-HT<small><sub>2A</sub></small> "
    "antagonist and used in veterinary medicine because of its sedative effect on pigs.\tamperozide\t3"
    "\t2021-09-20T10:26:42.000000+0100\t\tAdnan\n"
    "747450\t<i>trans</i>-geranoyl-CoA\t9\tChEBI\t\t\tCHEBI:747450\tA <i>trans</i>-2-enoyl-CoA that results"
    " from the formal condensation of the thiol group of coenzyme A with the carboxy group geranic a"
    "cid.\ttrans-geranoyl-CoA\t3\t2026-08-20T12:53:28.601078+0100\t\tAdnan\n"
    '746965\tHolo-transferrin\t9\tSUBMITTER\t\t\tCHEBI:746965\t"Holo-Transferrin is a glycoprotein with hom'
    'ologous\nN-terminal and C-terminal iron-binding domains"\tHolo-transferrin\t2\t2025-11-24T20:21:29.'
    "551520+0000\t2025-11-24\tcyan\n"
)


def _write_retired_ids(tmp_path, contents=RETIRED_IDS_TSV, compounds=COMPOUNDS_TSV):
    """Write a ChEBI secondary_ids.tsv and a compounds.tsv and return their paths, in the order the writers take them."""
    secondary_ids, compounds_tsv = tmp_path / "retired_ids.tsv", tmp_path / "compounds.tsv"
    secondary_ids.write_text(contents)
    compounds_tsv.write_text(compounds)
    return str(secondary_ids), str(compounds_tsv)


def _write_ref(path, rows):
    """Write a UniChem reference file; rows are (uci, src_id, compound_id) tuples (assignment is always '1')."""
    with open(path, "w") as out:
        out.write(UNICHEM_REFERENCE_TSV_HEADER)
        for uci, src_id, compound_id in rows:
            out.write(f"{uci}\t{src_id}\t{compound_id}\t1\n")


@pytest.mark.unit
def test_write_unichem_concords_strips_embedded_chebi_prefix(tmp_path):
    """A CHEBI compound ID stored as 'CHEBI:12345' must yield CHEBI:12345, not CHEBI:CHEBI:12345."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.tsv"
    _write_struct(struct)
    _write_ref(ref, [("1", CHEBI_SRC_ID, "CHEBI:12345"), *_bare_rows_for_other_sources()])

    write_unichem_concords(str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records=set())

    content = (tmp_path / f"UNICHEM_{CHEBI}").read_text()
    assert "CHEBI:12345\t" in content
    assert "CHEBI:CHEBI" not in content


@pytest.mark.unit
@pytest.mark.parametrize("retired_id", ["80509", "CHEBI:80509"])
def test_write_unichem_concords_drops_retired_chebi_ids(tmp_path, retired_id):
    """UniChem's row for a retired ChEBI ID is dropped when the replacement has a row of its own: it gives
    CHEBI:80509 a different InChIKey from CHEBI:747450, the entry ChEBI merged it into (#1125)."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.tsv"
    _write_struct(struct)
    rows = [("1", CHEBI_SRC_ID, retired_id), ("1", CHEBI_SRC_ID, "747450"), *_bare_rows_for_other_sources()]
    _write_ref(ref, rows)

    write_unichem_concords(str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records=set())

    lines = (tmp_path / f"UNICHEM_{CHEBI}").read_text().splitlines()
    assert [line.split("\t")[0] for line in lines] == ["CHEBI:747450"]


@pytest.mark.unit
def test_write_unichem_concords_moves_a_retired_row_when_the_replacement_has_none(tmp_path):
    """If UniChem predates a merge into a new entry, the retired ID's row is the structure's only link to ChEBI, so
    it must go to the replacement rather than be dropped."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.tsv"
    _write_struct(struct)
    _write_ref(ref, [("1", CHEBI_SRC_ID, "80509"), *_bare_rows_for_other_sources()])

    write_unichem_concords(str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records=set())

    concord = (tmp_path / f"UNICHEM_{CHEBI}").read_text()
    assert concord == "CHEBI:747450\toio:equivalent\tINCHIKEY:XLYOFNOQVPJJNP-UHFFFAOYSA-N\n"


@pytest.mark.unit
@pytest.mark.parametrize("reverse", [False, True])
def test_write_unichem_concords_drops_retired_rows_that_disagree_on_the_structure(tmp_path, reverse):
    """CHEBI:23651 and CHEBI:23652 are both now CHEBI:28675. If UniChem gives them different structures and
    CHEBI:28675 none, neither can be trusted: INCHIKEY is a unique prefix, so glom() would keep whichever row came
    first. Rows that agree are written once."""
    struct = tmp_path / "structure.tsv.gz"
    with gzip.open(struct, "wt") as out:
        out.write(UNICHEM_STRUCT_TSV_HEADER)
        out.write("1\tInChI=1S/H2O/h1H2\tXLYOFNOQVPJJNP-UHFFFAOYSA-N\n")
        out.write("2\tInChI=1S/CH4/h1H4\tVNWKTOKETHGBQD-UHFFFAOYSA-N\n")
    ref = tmp_path / "reference.tsv"
    # Verbatim from secondary_ids.tsv, 2026-12-24.
    retired = _write_retired_ids(tmp_path, RETIRED_IDS_TSV + "28675\t23651\n")

    def concord(uci_of_second):
        rows = [("1", CHEBI_SRC_ID, "23652"), (uci_of_second, CHEBI_SRC_ID, "23651"), ("1", CHEBI_SRC_ID, "15377")]
        _write_ref(ref, [*(rows[::-1] if reverse else rows), *_bare_rows_for_other_sources()])
        write_unichem_concords(str(struct), str(ref), str(tmp_path), *retired, excluded_records=set())
        return sorted(line.split("\t")[0] for line in (tmp_path / f"UNICHEM_{CHEBI}").read_text().splitlines())

    assert concord("2") == ["CHEBI:15377"]
    assert concord("1") == ["CHEBI:15377", "CHEBI:28675"]


@pytest.mark.unit
def test_write_unichem_concords_raises_on_unexpected_embedded_prefix(tmp_path):
    """A CHEBI row carrying a foreign embedded prefix is a format change worth a loud failure."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.tsv"
    _write_struct(struct)
    _write_ref(ref, [("1", CHEBI_SRC_ID, "FOO:9")])

    with pytest.raises(ValueError, match="unexpected embedded prefix"):
        write_unichem_concords(
            str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records=set()
        )


@pytest.mark.unit
def test_write_unichem_concords_raises_when_source_produces_no_entries(tmp_path):
    """Any configured source that contributes zero rows should raise RuntimeError."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.tsv"
    _write_struct(struct)
    # Feed rows for every source except CHEBI — CHEBI should trigger the empty-source guard.
    rows = [("1", src_id, "100") for src_id in unichem_data_sources if src_id != CHEBI_SRC_ID]
    _write_ref(ref, rows)

    with pytest.raises(RuntimeError, match="no entries for the following sources"):
        write_unichem_concords(
            str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records=set()
        )


@pytest.mark.unit
def test_write_unichem_concords_raises_on_a_source_it_does_not_know(tmp_path):
    """A reference.filtered.tsv filtered for an older source list (here, one still carrying
    GtoPdb's source "4", dropped in #1206) should fail with a message saying how to fix it,
    not with a bare KeyError."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.filtered.tsv"
    _write_struct(struct)
    assert "4" not in unichem_data_sources
    _write_ref(ref, [*_bare_rows_for_other_sources(), ("1", CHEBI_SRC_ID, "100"), ("1", "4", "5688")])

    with pytest.raises(RuntimeError, match="re-run rule filter_unichem"):
        write_unichem_concords(
            str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records=set()
        )


@pytest.mark.unit
def test_write_unichem_concords_leaves_out_excluded_records(tmp_path):
    """An excluded record (a ChEBI polymer, #1394) should get no UniChem InChIKey row, and a source whose only rows
    are excluded still counts as present rather than tripping the empty-source guard."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.tsv"
    _write_struct(struct)
    _write_ref(ref, [("1", CHEBI_SRC_ID, "16838"), ("1", CHEBI_SRC_ID, "12345"), *_bare_rows_for_other_sources()])

    write_unichem_concords(
        str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records={f"{CHEBI}:16838"}
    )
    assert (tmp_path / f"UNICHEM_{CHEBI}").read_text().splitlines() == [
        f"{CHEBI}:12345\toio:equivalent\t{INCHIKEY}:XLYOFNOQVPJJNP-UHFFFAOYSA-N"
    ]

    _write_ref(ref, [("1", CHEBI_SRC_ID, "16838"), *_bare_rows_for_other_sources()])
    write_unichem_concords(
        str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records={f"{CHEBI}:16838"}
    )
    assert (tmp_path / f"UNICHEM_{CHEBI}").read_text() == ""


@pytest.mark.unit
@pytest.mark.parametrize("unichem_ids", [["23652"], ["23652", "28675"], ["28675", "23652"]])
def test_write_unichem_concords_leaves_out_an_excluded_records_retired_id(tmp_path, unichem_ids):
    """A polymer's repeat-unit InChIKey must not come back through the retired ID that ChEBI merged into it, whether
    or not UniChem also has a row for the polymer itself. CHEBI:23652 is now CHEBI:28675 "dextrin"."""
    struct = tmp_path / "structure.tsv.gz"
    ref = tmp_path / "reference.tsv"
    _write_struct(struct)
    _write_ref(ref, [*(("1", CHEBI_SRC_ID, i) for i in unichem_ids), *_bare_rows_for_other_sources()])

    write_unichem_concords(
        str(struct), str(ref), str(tmp_path), *_write_retired_ids(tmp_path), excluded_records={"CHEBI:28675"}
    )

    assert (tmp_path / f"UNICHEM_{CHEBI}").read_text() == ""


@pytest.mark.unit
def test_read_unit_structure_chebis_checks_its_header(tmp_path):
    """The list of excluded polymers should load into a set of CURIEs, and a file without its header should raise."""
    good = tmp_path / "good.tsv"
    good.write_text("chebi_id\nCHEBI:16838\nCHEBI:3814\n")
    assert read_unit_structure_chebis(str(good)) == {"CHEBI:16838", "CHEBI:3814"}
    bad = tmp_path / "bad.tsv"
    bad.write_text("CHEBI:16838\n")
    with pytest.raises(ValueError, match="expected header"):
        read_unit_structure_chebis(str(bad))


# ----
# FOOD-AND-EXTRACT TYPE VOTE (issues #828, #935)
# ----


@pytest.mark.unit
def test_create_typed_sets_types_a_structureless_food_clique_as_food():
    """A clique whose only evidence is a DRUGBANK food CURIE, and whose members are all
    biolink:ChemicalEntity, should be typed biolink:Food and keep every member (incl. RXCUI).
    This is the #828/#918 behaviour that must survive the change to a vote."""
    trout = frozenset({"DRUGBANK:DB10626", "UMLS:C2725895", "RXCUI:882482"})
    # ChemicalEntity is what these cliques vote today; Food outranks it, so the evidence wins.
    types = {"UMLS:C2725895": CHEMICAL_ENTITY}

    typed = create_typed_sets({trout}, types, food_types={"DRUGBANK:DB10626": FOOD})

    assert trout in typed[FOOD]
    assert all(trout not in sets for t, sets in typed.items() if t != FOOD)


@pytest.mark.unit
def test_create_typed_sets_does_not_demote_a_small_molecule_to_food():
    """Food evidence must NOT retype a clique that votes for a structure-bearing type (issue #935).

    This is the D-glucose clique from the babel-1.18 build, which the old clique-level override
    typed biolink:Food. DRUGBANK:DB09341 "Dextrose, unspecified form" is a structureless DrugBank
    food row that gloms into the real D-glucose clique via its UMLS/RxNorm concords; the clique
    votes SmallMolecule, which outranks Food, so it must stay a SmallMolecule -- with the food
    CURIE still a member.
    """
    glucose = frozenset(
        {
            "CHEBI:17234",
            "PUBCHEM.COMPOUND:107526",
            "DRUGBANK:DB01914",
            "DRUGBANK:DB09341",
            "MESH:D005947",
            "UMLS:C0017725",
            "RXCUI:4850",
        }
    )
    types = {
        "PUBCHEM.COMPOUND:107526": SMALL_MOLECULE,
        "CHEBI:17234": CHEMICAL_ENTITY,
        "DRUGBANK:DB01914": CHEMICAL_ENTITY,
        "MESH:D005947": CHEMICAL_ENTITY,
    }

    typed = create_typed_sets({glucose}, types, food_types={"DRUGBANK:DB09341": FOOD})

    assert glucose in typed[SMALL_MOLECULE]
    assert glucose not in typed[FOOD]


@pytest.mark.unit
def test_create_typed_sets_types_an_extract_as_a_complex_molecular_mixture():
    """A DRUGBANK allergen extract with ComplexMolecularMixture evidence lands there, not in Food:
    ComplexMolecularMixture outranks Food, so an extract stays an extract."""
    pollen = frozenset({"DRUGBANK:DB10351", "UMLS:C2684343"})

    typed = create_typed_sets({pollen}, {}, food_types={"DRUGBANK:DB10351": COMPLEX_MOLECULAR_MIXTURE})

    assert pollen in typed[COMPLEX_MOLECULAR_MIXTURE]
    assert pollen not in typed[FOOD]


@pytest.mark.unit
def test_a_split_cliques_halves_vote_on_their_own_food_evidence():
    """When a clique is split into a MolecularMixture and a SmallMolecule half (issue #83), each half
    must be typed by the evidence *it* holds, not by the whole pre-split clique's.

    ComplexMolecularMixture outranks MolecularMixture (but not SmallMolecule), so an extract CURIE
    that lands in the small molecule half — where it correctly loses the vote — would otherwise
    still retype the *mixture* half it isn't even a member of.
    """
    clique = frozenset({"PUBCHEM.COMPOUND:962", "PUBCHEM.COMPOUND:22247451", "DRUGBANK:DB10351"})
    types = {
        "PUBCHEM.COMPOUND:962": SMALL_MOLECULE,
        "PUBCHEM.COMPOUND:22247451": MOLECULAR_MIXTURE,
    }

    typed = create_typed_sets({clique}, types, food_types={"DRUGBANK:DB10351": COMPLEX_MOLECULAR_MIXTURE})

    # The extract CURIE is in the small-molecule half, so the mixture half never sees the evidence.
    assert frozenset({"PUBCHEM.COMPOUND:22247451"}) in typed[MOLECULAR_MIXTURE]
    # ...and in its own half SmallMolecule outranks it, so it loses there too.
    assert frozenset({"PUBCHEM.COMPOUND:962", "DRUGBANK:DB10351"}) in typed[SMALL_MOLECULE]
    assert not typed[COMPLEX_MOLECULAR_MIXTURE]


@pytest.mark.unit
def test_food_evidence_beats_a_drug_vote():
    """PINS KNOWN-IMPERFECT BEHAVIOUR (issue #935). chemical_type_order ranks biolink:Drug last, below
    biolink:Food, so a clique that votes Drug and also carries food evidence is typed Food. That is
    mildly wrong -- a drug formulation is not a food -- but it is accepted rather than special-cased:
    it does not occur in any build so far (no clique carrying food evidence holds a Drug member), and
    Drug is last for good reason (see config.yaml: chemical_type_order).

    INVERT this assertion, don't delete it, if the tradeoff is ever revisited -- i.e. if Food starts
    appearing where a drug formulation belongs and Drug is promoted above Food.
    """
    formulation = frozenset({"DRUGBANK:DB09341", "RXCUI:4850"})
    types = {"RXCUI:4850": DRUG}

    typed = create_typed_sets({formulation}, types, food_types={"DRUGBANK:DB09341": FOOD})

    assert formulation in typed[FOOD]
    assert formulation not in typed[DRUG]


@pytest.mark.unit
def test_chemical_type_order_is_well_formed():
    """Every entry in config.yaml's chemical_type_order should be a known src/categories.py constant,
    with no duplicates. create_typed_sets() calls order.index() on every type it sees, so a typo or a
    missing entry is a ValueError tens of millions of cliques into a build."""
    order = get_config()["chemical_type_order"]
    known = {value for name, value in vars(categories).items() if name.isupper() and isinstance(value, str)}

    assert len(order) == len(set(order)), "chemical_type_order contains duplicates"
    assert set(order) <= known, f"unknown Biolink types in chemical_type_order: {set(order) - known}"


@pytest.mark.unit
def test_chemical_type_order_ranks_food_below_structure_bearing_types():
    """Food must rank below every structure-bearing type and above ChemicalEntity (issue #935).

    This is the property that keeps food evidence from demoting a defined molecule, and it is what
    the babel-1.18 D-glucose bug came down to. ComplexMolecularMixture must also outrank Food so an
    extract stays an extract when NCIt also calls the concept a food, and ChemicalMixture likewise:
    a mixture asserts a composition that a whole food does not."""
    order = get_config()["chemical_type_order"]

    for structural in (
        SMALL_MOLECULE,
        MOLECULAR_MIXTURE,
        POLYPEPTIDE,
        COMPLEX_MOLECULAR_MIXTURE,
        CHEMICAL_MIXTURE,
    ):
        assert order.index(structural) < order.index(FOOD), f"{structural} must outrank {FOOD}"
    assert order.index(FOOD) < order.index(CHEMICAL_ENTITY), f"{FOOD} must outrank {CHEMICAL_ENTITY}"


@pytest.mark.unit
def test_create_typed_sets_leaves_a_clique_without_food_evidence_untouched():
    """A clique holding none of the food/extract CURIEs should keep its normal voted type
    (no food_types leakage across cliques)."""
    normal = frozenset({"CHEBI:15377", "PUBCHEM.COMPOUND:962"})
    types = {"CHEBI:15377": SMALL_MOLECULE, "PUBCHEM.COMPOUND:962": SMALL_MOLECULE}

    typed = create_typed_sets({normal}, types, food_types={"DRUGBANK:DB10626": FOOD})

    assert normal in typed[SMALL_MOLECULE]
    assert normal not in typed[FOOD]


# MAKE_CHEBI_RELATIONS / CHEBI SDF TAG NAMES

# tests/data/chebi_abacavir.sdf is the CHEBI:421707 "abacavir" entry copied verbatim out of
# babel_downloads/CHEBI/ChEBI_complete.sdf as downloaded for babel-1.18. It is the single record
# that motivated this fix, and it happens to carry every tag make_chebi_relations() reads, so one
# entry exercises all of CHEBI_SDF_KEYS. Re-derive it by extracting the chunk whose "> <ChEBI ID>"
# tag holds CHEBI:421707.
ABACAVIR_SDF = get_repo_root() / "tests" / "data" / "chebi_abacavir.sdf"

# tests/data/chebi_polyphosphate.sdf is the CHEBI:16838 "polyphosphate" entry copied verbatim out of the ChEBI SDF
# downloaded 2026-12-14 (re-derive it as for abacavir). Its molfile draws one phosphate inside an SRU bracket, so its
# INCHIKEY and PubChem Compound link (CID 3681305) are hydrogenphosphate's (#1394). Copied verbatim from the SDF
# downloaded 2026-12-24 are CHEBI:43474 "hydrogenphosphate", the record they belong to, and CHEBI:7935 "paromomycin
# sulfate", which also has an SRU bracket, around its sulfate, but whose InChIKey and CID are its own.
# make_chebi_relations() raises on an SDF with no polymer that shares a structure, so _run_make_chebi_relations()
# reads all four entries unless a test passes its own SDF.
POLYPHOSPHATE_SDF = get_repo_root() / "tests" / "data" / "chebi_polyphosphate.sdf"
HYDROGENPHOSPHATE_SDF = get_repo_root() / "tests" / "data" / "chebi_hydrogenphosphate.sdf"
PAROMOMYCIN_SULFATE_SDF = get_repo_root() / "tests" / "data" / "chebi_paromomycin_sulfate.sdf"

# The header of database_accession.tsv, copied verbatim from
# https://ftp.ebi.ac.uk/pub/databases/chebi/flat_files/database_accession.tsv.gz (fetched 2026-07-21).
# Passing it alone gives a dbx with no usable rows, which make_chebi_relations() now rejects -- so
# every test that isn't specifically about that rejection supplies at least one row as well.
DBX_HEADER = "id\tcompound_id\taccession_number\ttype\tstatus_id\tsource_id\n"

# The first KEGG COMPOUND row of that same file, verbatim: CHEBI:3 -> KEGG.COMPOUND:C06147.
DBX_KEGG_ROW = "9\t3\tC06147\tMANUAL_X_REF\t3\t45\n"

# A PubChem Compound row, verbatim: CHEBI:132338 -> PUBCHEM.COMPOUND:101936044.
DBX_PUBCHEM_ROW = "970951\t132338\t101936044\tMANUAL_X_REF\t1\t68\n"

# A CAS row attributed to source_id 45 (KEGG COMPOUND), verbatim. CAS is a shared namespace, so this
# is a CAS registry number ChEBI got *from* KEGG COMPOUND, not a KEGG accession;
# reading source_id at face value would emit "KEGG.COMPOUND:498-15-7". 10,476 real rows look like this.
DBX_CAS_ROW_UNDER_KEGG_SOURCE = "17\t7\t498-15-7\tCAS\t1\t45\n"

# source.tsv, subset to the rows these tests need. Header and the two source rows are verbatim from
# https://ftp.ebi.ac.uk/pub/databases/chebi/flat_files/source.tsv.gz (fetched 2026-07-21); the
# trailing description column of the PubChem row is elided for width, which the parser ignores.
SOURCE_TSV = (
    "id\tname\turl\tprefix\tdescription\n"
    "45\tKEGG COMPOUND\thttps://bioregistry.io/kegg.compound:*\tkegg.compound\t\n"
    "68\tPubChem Compound\thttps://bioregistry.io/pubchem.compound:*\tpubchem.compound\t\n"
)

# status.tsv in full, verbatim from the same directory (fetched 2026-07-21) -- it really is this
# short. DBX_KEGG_ROW is status 3 (OK) and DBX_PUBCHEM_ROW is status 1 (CHECKED); 9 (SUBMITTED) is
# the one the ingest drops.
STATUS_TSV = "id\tname\n1\tCHECKED\n3\tOK\n9\tSUBMITTED\n"

# A KEGG row identical in shape to DBX_KEGG_ROW but SUBMITTED (status 9): CHEBI:1690 -> C05478.
# Verbatim from database_accession.tsv; 793 KEGG rows look like this and none are ingested.
DBX_SUBMITTED_KEGG_ROW = "1071122\t1690\tC05478\tMANUAL_X_REF\t9\t45\n"

# secondary_ids.tsv's header and the rows for two entries, verbatim from
# https://ftp.ebi.ac.uk/pub/databases/chebi/flat_files/secondary_ids.tsv.gz (fetched 2026-12-20).
# CHEBI:421707 "abacavir" is in the SDF too, which lists the same five secondary IDs; CHEBI:176783
# "vitamin C" has no structure, so it is not in the SDF, and its CHEBI:21241 is the one #621 reported
# missing.
SECONDARY_IDS_HEADER = "compound_id\tsecondary_id\n"
SECONDARY_IDS_ROWS = "176783\t21241\n421707\t2360\n421707\t193608\n421707\t441792\n421707\t520984\n421707\t525912\n"


def _join_sdfs(tmp_path, *sdfs):
    """Write the given fixture SDFs one after another into one file, returning its path."""
    joined = tmp_path / "joined.sdf"
    joined.write_text("".join(sdf.read_text() for sdf in sdfs))
    return joined


def _run_make_chebi_relations(
    tmp_path,
    sdf=None,
    dbx_contents=DBX_HEADER + DBX_KEGG_ROW,
    source_contents=SOURCE_TSV,
    status_contents=STATUS_TSV,
    secondary_ids_contents=SECONDARY_IDS_HEADER + SECONDARY_IDS_ROWS,
):
    """Run make_chebi_relations() over a fixture SDF, returning (concord lines, Property dicts).

    ``sdf`` defaults to the four fixture entries above. The list of excluded polymers is written to
    ``chebi_unit_structures.tsv`` in ``tmp_path``.
    """
    if sdf is None:
        sdf = _join_sdfs(tmp_path, ABACAVIR_SDF, POLYPHOSPHATE_SDF, HYDROGENPHOSPHATE_SDF, PAROMOMYCIN_SULFATE_SDF)
    dbx = tmp_path / "database_accession.tsv"
    dbx.write_text(dbx_contents)
    dbx_source = tmp_path / "source.tsv"
    dbx_source.write_text(source_contents)
    dbx_status = tmp_path / "status.tsv"
    dbx_status.write_text(status_contents)
    secondary_ids = tmp_path / "secondary_ids.tsv"
    secondary_ids.write_text(secondary_ids_contents)
    concord = tmp_path / "CHEBI"
    propfile = tmp_path / "props.jsonl.gz"

    make_chebi_relations(
        str(sdf),
        str(dbx),
        str(dbx_source),
        str(dbx_status),
        str(secondary_ids),
        str(concord),
        propfile_gz=str(propfile),
        metadata_yaml=str(tmp_path / "metadata.yaml"),
        unit_structures_outfile=str(tmp_path / "chebi_unit_structures.tsv"),
    )

    with gzip.open(propfile, "rt") as inf:
        props = [json.loads(line) for line in inf]
    return concord.read_text().splitlines(), props


@pytest.mark.unit
def test_make_chebi_relations_emits_secondary_chebi_ids(tmp_path):
    """Every row of secondary_ids.tsv should become a hasAlternativeId property on its primary CURIE.

    CHEBI:520984 is the secondary ID that stopped normalizing in babel-1.18, when the SDF tag holding
    it was renamed. CHEBI:21241 of CHEBI:176783 "vitamin C" is #621: vitamin C has no structure, so it
    isn't in the SDF at all, and reading secondary IDs from the SDF never found it.
    """
    _, props = _run_make_chebi_relations(tmp_path)

    secondary_ids = {(p["curie"], p["value"]) for p in props if p["predicate"] == HAS_ALTERNATIVE_ID}
    assert secondary_ids == {
        ("CHEBI:176783", "CHEBI:21241"),
        ("CHEBI:421707", "CHEBI:193608"),
        ("CHEBI:421707", "CHEBI:441792"),
        ("CHEBI:421707", "CHEBI:2360"),
        ("CHEBI:421707", "CHEBI:525912"),
        ("CHEBI:421707", "CHEBI:520984"),
    }


@pytest.mark.unit
def test_make_chebi_relations_reads_gzipped_secondary_ids(tmp_path):
    """secondary_ids.tsv may arrive as ChEBI publishes it, gzipped, as well as decompressed."""
    gzipped = tmp_path / "secondary_ids.tsv.gz"
    with gzip.open(gzipped, "wt") as outf:
        outf.write(SECONDARY_IDS_HEADER + SECONDARY_IDS_ROWS)

    assert list(read_chebi_secondary_ids(str(gzipped)))[0] == ("CHEBI:176783", "CHEBI:21241")


@pytest.mark.unit
@pytest.mark.parametrize(
    "contents,expected_message",
    [
        # ChEBI renamed or reordered the columns.
        ("secondary_id\tcompound_id\n" + SECONDARY_IDS_ROWS, "header"),
        # A row that isn't two bare ChEBI numbers, e.g. already-prefixed CURIEs.
        (SECONDARY_IDS_HEADER + "176783\tCHEBI:21241\n", "line 2"),
        (SECONDARY_IDS_HEADER + "176783\n", "line 2"),
    ],
)
def test_make_chebi_relations_raises_on_reshaped_secondary_ids(tmp_path, contents, expected_message):
    """A secondary_ids.tsv in a shape the reader doesn't know should fail the build, not drop rows."""
    with pytest.raises(ValueError, match=expected_message):
        _run_make_chebi_relations(tmp_path, secondary_ids_contents=contents)


@pytest.mark.unit
@pytest.mark.parametrize(
    "rows,expected_message",
    [
        ("28675\t23652\n8673\t23652\n", "CHEBI:23652 two replacements"),
        ("28675\t23652\n8673\t28675\n", "itself retired"),
    ],
)
def test_read_chebi_replacements_raises_on_an_ambiguous_replacement(tmp_path, rows, expected_message):
    """A retired ID with two replacements, or a retired replacement, would still end up in two cliques."""
    with pytest.raises(ValueError, match=expected_message):
        read_chebi_replacements(*_write_retired_ids(tmp_path, SECONDARY_IDS_HEADER + rows))


@pytest.mark.unit
def test_redirect_retired_chebi_ids_leaves_out_a_pair_already_present(tmp_path):
    """A redirected pair must not repeat one that is there already, before or after it: remove_overused_xrefs()
    counts rows, so it would drop both copies and MESH:C049058 would lose its ChEBI entry."""
    replacements = read_chebi_replacements(*_write_retired_ids(tmp_path))
    # Wikidata's rows for Q4748133, and the same two the other way round.
    pairs = [("MESH:C049058", "CHEBI:92913"), ("MESH:C049058", "CHEBI:180480")]

    for ordering in (pairs, pairs[::-1]):
        redirected = redirect_retired_chebi_ids(ordering, replacements, bad_pairs=())
        assert redirected == [("MESH:C049058", "CHEBI:180480")]
        assert chemicals.remove_overused_xrefs(redirected) == redirected


@pytest.mark.unit
@pytest.mark.parametrize("retired_first", [True, False])
def test_redirect_retired_chebi_ids_keeps_another_subjects_row_for_the_replacement(tmp_path, retired_first):
    """When another subject already names the replacement, only the retired ID's row goes. Redirecting it would make
    two subjects claim one ChEBI ID, and remove_overused_xrefs() would drop the correct row too."""
    replacements = read_chebi_replacements(*_write_retired_ids(tmp_path))
    correct, retired = ("MESH:A", "CHEBI:28675"), ("MESH:B", "CHEBI:23652")
    pairs = [retired, correct] if retired_first else [correct, retired]

    redirected = redirect_retired_chebi_ids(pairs, replacements, bad_pairs=())

    assert redirected == [correct]
    assert chemicals.remove_overused_xrefs(redirected) == [correct]


@pytest.mark.unit
def test_redirect_retired_chebi_ids_writes_one_row_for_two_retired_ids_with_one_replacement(tmp_path):
    """Two retired IDs merged into one entry become one row: as two, remove_overused_xrefs() would drop both."""
    # Verbatim from secondary_ids.tsv, 2026-12-24: both were merged into CHEBI:28675 "dextrin".
    contents = RETIRED_IDS_TSV + "28675\t23651\n"
    replacements = read_chebi_replacements(*_write_retired_ids(tmp_path, contents))
    pairs = [("MESH:D003912", "CHEBI:23651"), ("MESH:D003912", "CHEBI:23652")]

    assert redirect_retired_chebi_ids(pairs, replacements, bad_pairs=()) == [("MESH:D003912", "CHEBI:28675")]


# The listed bad pair MESH:D002809 "Chondroitin Sulfates" -> CHEBI:18250 "chondroitin 4'-sulfate", and a retired ID that
# ChEBI merged into CHEBI:18250 (verbatim from secondary_ids.tsv, 2026-12-24). MESH:X stands for any other record: no
# source in 2026jul22 gives one of CHEBI:18250's retired IDs to anything.
CHONDROITIN_REPLACEMENTS = {"CHEBI:3674": "CHEBI:18250"}
CHONDROITIN_BAD_ROW = ("MESH:D002809", "CHEBI:18250")


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_pair",
    [
        ("MESH:D002809", "CHEBI:18250"),
        # Bad pairs match in either direction, and under a retired ID's replacement, as in build_untyped_compendia().
        ("CHEBI:18250", "MESH:D002809"),
        ("MESH:D002809", "CHEBI:3674"),
    ],
)
@pytest.mark.parametrize("retired_first", [True, False])
def test_redirect_retired_chebi_ids_ignores_a_bad_pair_naming_the_replacement(bad_pair, retired_first):
    """A listed bad pair is skipped before glom(), so it is no reason to leave out a retired ID's row: with both gone,
    MESH:X would lose its ChEBI entry. The bad row itself stays, for build_untyped_compendia() to skip and count."""
    retired = ("MESH:X", "CHEBI:3674")
    pairs = [retired, CHONDROITIN_BAD_ROW] if retired_first else [CHONDROITIN_BAD_ROW, retired]

    redirected = redirect_retired_chebi_ids(pairs, CHONDROITIN_REPLACEMENTS, bad_pairs={bad_pair})

    assert sorted(redirected) == [CHONDROITIN_BAD_ROW, ("MESH:X", "CHEBI:18250")]


@pytest.mark.unit
def test_redirect_retired_chebi_ids_counts_a_good_pair_beside_a_bad_one():
    """A row that will be kept still names the replacement, whatever bad pair names it too, so the retired ID's row
    is left out: remove_overused_xrefs() would otherwise drop the good row with it."""
    good = ("MESH:Y", "CHEBI:18250")
    pairs = [CHONDROITIN_BAD_ROW, good, ("MESH:X", "CHEBI:3674")]

    redirected = redirect_retired_chebi_ids(pairs, CHONDROITIN_REPLACEMENTS, bad_pairs={CHONDROITIN_BAD_ROW})

    assert redirected == [CHONDROITIN_BAD_ROW, good]


@pytest.mark.unit
def test_redirect_retired_chebi_ids_does_not_repeat_a_bad_pair():
    """A bad row's own retired ID is redirected onto the row already there, so it is left out, not written twice."""
    pairs = [CHONDROITIN_BAD_ROW, ("MESH:D002809", "CHEBI:3674")]

    redirected = redirect_retired_chebi_ids(pairs, CHONDROITIN_REPLACEMENTS, bad_pairs={CHONDROITIN_BAD_ROW})

    assert redirected == [CHONDROITIN_BAD_ROW]


@pytest.mark.unit
def test_read_chebi_replacements_leaves_out_a_replacement_chebi_does_not_publish(tmp_path):
    """CHEBI:3324 was merged into CHEBI:16203, which is not in compounds.tsv, so it has no label and no page. The
    retired ID is left alone, or CHEBI:16203 would lead MESH:D002147's clique without a name."""
    # Verbatim from secondary_ids.tsv, 2026-12-24.
    contents = RETIRED_IDS_TSV + "16203\t3324\n"
    replacements = read_chebi_replacements(*_write_retired_ids(tmp_path, contents))

    assert "CHEBI:3324" not in replacements
    assert replacements["CHEBI:23652"] == "CHEBI:28675"
    pairs = [("MESH:D002147", "CHEBI:3324")]
    assert redirect_retired_chebi_ids(pairs, replacements, bad_pairs=()) == pairs


@pytest.mark.unit
@pytest.mark.parametrize(
    "compounds,expected_message",
    [
        (COMPOUNDS_TSV.replace("id\t", "compound\t", 1), "header"),
        (COMPOUNDS_TSV.replace("ascii_name", "plain_name", 1), "header"),
        (COMPOUNDS_TSV.split("\n")[0] + "\n", "no compounds"),
        (COMPOUNDS_TSV + "CHEBI:1\tx\n", "CHEBI:1"),
    ],
)
def test_read_chebi_replacements_raises_on_a_reshaped_compounds_file(tmp_path, compounds, expected_message):
    """Unread compounds would make every replacement look unpublished, and turn the redirecting off."""
    with pytest.raises(ValueError, match=expected_message):
        read_chebi_replacements(*_write_retired_ids(tmp_path, compounds=compounds))


@pytest.mark.unit
def test_read_chebi_compound_names_reads_a_definition_with_a_line_break(tmp_path):
    """The second line of such a definition is not a compound. The names are the plain-text ones, without the markup
    in CHEBI:747450's `name` column."""
    _, compounds = _write_retired_ids(tmp_path)
    assert read_chebi_compound_names(compounds) == {
        "CHEBI:8673": "pyrimethamine",
        "CHEBI:28675": "dextrin",
        "CHEBI:94770": "pirarubicin",
        "CHEBI:180480": "amperozide",
        "CHEBI:747450": "trans-geranoyl-CoA",
        "CHEBI:746965": "Holo-transferrin",
    }


@pytest.mark.unit
def test_read_missing_chebi_labels_names_only_replacements_without_a_label(tmp_path):
    """When UberGraph's ChEBI predates a merge into a new entry, the entry's name must come from compounds.tsv. An
    entry with a label keeps it, and one that replaced nothing (CHEBI:746965) is not touched."""
    labels = tmp_path / "labels"
    labels.write_text("CHEBI:8673\tPyrimethamine\nCHEBI:94770\tpirarubicin\nCHEBI:180480\t\nCHEBI:23652\tdextrins\n")

    assert read_missing_chebi_labels(str(labels), *_write_retired_ids(tmp_path)) == {
        "CHEBI:28675": "dextrin",
        "CHEBI:180480": "amperozide",
        "CHEBI:747450": "trans-geranoyl-CoA",
    }


@pytest.mark.unit
def test_get_wikipedia_relationships_redirects_retired_chebi_ids(tmp_path, monkeypatch):
    """Wikidata gives MESH:D003912 "Dextrins" only the retired CHEBI:23652, so the row must name its replacement,
    CHEBI:28675 "dextrin": dropping it would leave MeSH's dextrins without a ChEBI entry."""
    # Values from Wikidata's live query service, 2026-12-24 (Q191978, Q4748133).
    values = [("D003912", "23652"), ("C049058", "92913"), ("C049058", "180480")]
    bindings = [{"mesh": {"value": mesh}, "chebi": {"value": chebi}} for mesh, chebi in values]

    class FakeResponse:
        def json(self):
            return {"results": {"bindings": bindings}}

    monkeypatch.setattr(chemicals.requests, "get", lambda *args, **kwargs: FakeResponse())
    concord = tmp_path / "wikipedia_mesh_chebi"
    get_wikipedia_relationships(
        str(concord),
        None,
        str(tmp_path / "metadata.yaml"),
        *_write_retired_ids(tmp_path),
        badxrefs=_write_badxrefs(tmp_path),
    )

    assert concord.read_text() == "MESH:D003912\txref\tCHEBI:28675\nMESH:C049058\txref\tCHEBI:180480\n"


@pytest.mark.unit
def test_build_drugcentral_relations_redirects_retired_chebi_ids(tmp_path):
    """DrugCentral:2198 names the retired CHEBI:32011; its other xrefs must come through unchanged."""
    # DrugCentral:2198's identifiers in 2026jul22's concord, in the column layout pull_drugcentral() writes.
    xrefs = tmp_path / "xrefs"
    xrefs.write_text("1\t32011\tCHEBI\t2198\tNone\n2\tD58G680W0G\tUNII\t2198\tNone\n")
    concord = tmp_path / "DrugCentral"
    build_drugcentral_relations(
        str(xrefs),
        str(concord),
        str(tmp_path / "metadata.yaml"),
        *_write_retired_ids(tmp_path),
        badxrefs=_write_badxrefs(tmp_path),
    )

    assert concord.read_text() == "DrugCentral:2198\txref\tCHEBI:94770\nDrugCentral:2198\txref\tUNII:D58G680W0G\n"


def _write_badxrefs(tmp_path, contents=""):
    """Write a bad xrefs file, empty unless given contents, and return its path."""
    path = tmp_path / "badxrefs.txt"
    path.write_text(contents)
    return str(path)


@pytest.mark.unit
def test_get_wikipedia_relationships_does_not_count_a_bad_pair_as_naming_the_replacement(tmp_path, monkeypatch):
    """The writer must pass its bad xrefs on, or MESH:X loses its ChEBI entry to a row the build then skips."""
    # Made up: see CHONDROITIN_REPLACEMENTS for why no real rows show this. CHEBI:92913 is now CHEBI:180480.
    bindings = [
        {"mesh": {"value": "X"}, "chebi": {"value": "92913"}},
        {"mesh": {"value": "Y"}, "chebi": {"value": "180480"}},
    ]
    response = SimpleNamespace(json=lambda: {"results": {"bindings": bindings}})
    monkeypatch.setattr(chemicals.requests, "get", lambda *args, **kwargs: response)
    concord = tmp_path / "wikipedia_mesh_chebi"
    get_wikipedia_relationships(
        str(concord),
        None,
        str(tmp_path / "metadata.yaml"),
        *_write_retired_ids(tmp_path),
        badxrefs=_write_badxrefs(tmp_path, "MESH:Y CHEBI:180480\n"),
    )

    assert concord.read_text() == "MESH:X\txref\tCHEBI:180480\nMESH:Y\txref\tCHEBI:180480\n"


@pytest.mark.unit
def test_build_drugcentral_relations_does_not_count_a_bad_pair_as_naming_the_replacement(tmp_path):
    """As for Wikidata: DrugCentral:1 must keep its ChEBI entry when the only other row for it is a bad pair."""
    # Made up. CHEBI:32011 is now CHEBI:94770.
    xrefs = tmp_path / "xrefs"
    xrefs.write_text("1\t32011\tCHEBI\t1\tNone\n2\t94770\tCHEBI\t2\tNone\n")
    concord = tmp_path / "DrugCentral"
    build_drugcentral_relations(
        str(xrefs),
        str(concord),
        str(tmp_path / "metadata.yaml"),
        *_write_retired_ids(tmp_path),
        badxrefs=_write_badxrefs(tmp_path, "DrugCentral:2 CHEBI:94770\n"),
    )

    assert concord.read_text() == "DrugCentral:1\txref\tCHEBI:94770\nDrugCentral:2\txref\tCHEBI:94770\n"


@pytest.mark.unit
def test_write_chebi_ids_writes_a_retired_id_as_its_replacement(tmp_path, monkeypatch):
    """UberGraph lists CHEBI:47343 beside CHEBI:8673, which replaced it, so only CHEBI:8673 is written. When it
    lists a retired ID alone (its copy of ChEBI predates the merge), the replacement is written instead."""

    class FakeUberGraph:
        def get_subclasses_and_smiles(self, curie):
            return [{"descendent": c} for c in ("CHEBI:47343", "CHEBI:8673", "CHEBI:23652", "CHEBI:15377")]

        def get_subclasses_of(self, curie):
            return []

    monkeypatch.setattr(chemicals, "UberGraph", FakeUberGraph)
    ids = tmp_path / "CHEBI"
    write_chebi_ids(str(ids), *_write_retired_ids(tmp_path))

    assert [line.split("\t")[0] for line in ids.read_text().splitlines()] == [
        "CHEBI:8673",
        "CHEBI:28675",
        "CHEBI:15377",
    ]


@pytest.mark.unit
@pytest.mark.parametrize("reverse", [False, True])
def test_write_chebi_ids_writes_one_type_for_two_retired_ids_with_one_replacement(tmp_path, monkeypatch, reverse):
    """If UberGraph lists two retired IDs but not the entry both became, that entry is written once, with the type
    chemical_type_order prefers, whatever order UberGraph returns them in."""
    rows = [{"descendent": "CHEBI:23652", "SMILES": "OCC1OC(O)C(O)C(O)C1O"}, {"descendent": "CHEBI:23651"}]

    class FakeUberGraph:
        def get_subclasses_and_smiles(self, curie):
            return rows[::-1] if reverse else rows

        def get_subclasses_of(self, curie):
            return []

    monkeypatch.setattr(chemicals, "UberGraph", FakeUberGraph)
    ids = tmp_path / "CHEBI"
    write_chebi_ids(str(ids), *_write_retired_ids(tmp_path, RETIRED_IDS_TSV + "28675\t23651\n"))

    assert ids.read_text() == f"CHEBI:28675\t{SMALL_MOLECULE}\n"


@pytest.mark.unit
def test_write_chebi_ids_keeps_a_retired_id_whose_replacement_is_not_published(tmp_path, monkeypatch):
    """If UberGraph lists CHEBI:3324, it is written as it is: ChEBI doesn't publish CHEBI:16203, its replacement."""

    class FakeUberGraph:
        def get_subclasses_and_smiles(self, curie):
            return [{"descendent": "CHEBI:3324"}]

        def get_subclasses_of(self, curie):
            return []

    monkeypatch.setattr(chemicals, "UberGraph", FakeUberGraph)
    ids = tmp_path / "CHEBI"
    write_chebi_ids(str(ids), *_write_retired_ids(tmp_path, RETIRED_IDS_TSV + "16203\t3324\n"))

    assert ids.read_text() == f"CHEBI:3324\t{CHEMICAL_ENTITY}\n"


@pytest.mark.unit
def test_make_chebi_relations_raises_when_secondary_ids_is_empty(tmp_path):
    """A secondary_ids.tsv with a header and no rows (a truncated download) should fail the build."""
    with pytest.raises(ValueError, match="secondary_ids.tsv"):
        _run_make_chebi_relations(tmp_path, secondary_ids_contents=SECONDARY_IDS_HEADER)


@pytest.mark.unit
def test_make_chebi_relations_emits_kegg_and_pubchem_xrefs(tmp_path):
    """The SDF's KEGG COMPOUND and PubChem *Compound* links should both become concord xrefs.

    PubChem is the regression-prone one: ChEBI split a single "PubChem Database Links" tag into
    separate Compound and Substance tags, and only the Compound side belongs in the concord.
    """
    concord_lines, _ = _run_make_chebi_relations(tmp_path)

    assert f"CHEBI:421707\txref\t{KEGGCOMPOUND}:C07624" in concord_lines
    assert f"CHEBI:421707\txref\t{PUBCHEMCOMPOUND}:441300" in concord_lines
    # 85612588 is this entry's "PubChem Substance Database Links" value; a substance ID must never be
    # picked up as a compound.
    assert not any(f"{PUBCHEMCOMPOUND}:85612588" in line for line in concord_lines)


@pytest.mark.unit
def test_make_chebi_relations_splits_multivalue_tags(tmp_path):
    """A semicolon-delimited tag value should never survive into a CURIE.

    Before the fix, a multi-value KEGG line produced "KEGG.COMPOUND:C00001;C00002", which matches
    nothing downstream and was invisible because it still looked like a populated concord.
    """
    concord_lines, props = _run_make_chebi_relations(tmp_path)

    assert not any(";" in line for line in concord_lines)
    assert not any(";" in p["value"] for p in props)


@pytest.mark.unit
@pytest.mark.parametrize(
    "renamed_tag,expected_key",
    [
        ("> <KEGG COMPOUND Database Links>", "keggcompounddatabaselinks"),
        ("> <PubChem Compound Database Links>", "pubchemcompounddatabaselinks"),
        # The canary keys. make_chebi_relations() reads none of these, but a rename landing on one
        # means ChEBI has reworked the file and the tags we do consume need re-auditing, so the
        # check must fail the build for them too. SECONDARY_ID is the rename that actually happened
        # (`Secondary ChEBI ID` in babel-1.18); secondary IDs are now read from secondary_ids.tsv.
        ("> <SECONDARY_ID>", "secondary_id"),
        ("> <ChEBI NAME>", "chebiname"),
        ("> <INCHIKEY>", "inchikey"),
        ("> <SMILES>", "smiles"),
    ],
)
def test_make_chebi_relations_raises_when_chebi_renames_a_tag(tmp_path, renamed_tag, expected_key):
    """A renamed SDF tag should fail the build, naming the tag, rather than silently emitting nothing.

    This is the check that babel-1.18 lacked. Canary tags are covered as well as consumed ones: a
    rename we tolerate is a rename nobody re-audits.
    """
    renamed = tmp_path / "renamed.sdf"
    renamed.write_text(ABACAVIR_SDF.read_text().replace(renamed_tag, "> <Renamed By ChEBI>"))

    with pytest.raises(ValueError, match=expected_key):
        _run_make_chebi_relations(tmp_path, sdf=renamed)


@pytest.mark.unit
@pytest.mark.parametrize(
    "emptied_value,expected_key",
    [
        ("> <KEGG COMPOUND Database Links>\nC07624", "keggcompounddatabaselinks"),
        ("> <PubChem Compound Database Links>\n441300", "pubchemcompounddatabaselinks"),
    ],
)
def test_make_chebi_relations_raises_when_one_tag_yields_nothing(tmp_path, emptied_value, expected_key):
    """A tag that is present but yields no values should fail the build, naming that tag.

    Each consumed tag is counted separately rather than in aggregate, because a total-row check
    cannot protect an individual input: PubChem's ~181,000 xrefs could vanish entirely and KEGG's
    ~16,000 would keep it quiet. That is the exact shape of the bug this ingest shipped.

    A tag-name check can't see this at all — the tag is still there, only its values changed shape,
    were truncated, or stopped parsing.
    """
    emptied = tmp_path / "emptied.sdf"
    # Keep the tag line, blank the value, so check_chebi_sdf_keys() passes and this check is what
    # fires. The replaced text starts with the tag line for the two xref cases, so re-emit it.
    replacement = emptied_value.split("\n")[0] + "\n " if emptied_value.startswith("> <") else " "
    emptied.write_text(ABACAVIR_SDF.read_text().replace(emptied_value, replacement))

    with pytest.raises(ValueError, match=expected_key):
        _run_make_chebi_relations(tmp_path, sdf=emptied)


@pytest.mark.unit
def test_split_chebi_sdf_values_joins_values_across_lines():
    """read_sdf() returns a tag's value as a list of lines, so splitting must cover both axes: several
    values on one line and several lines under one tag.

    No tag make_chebi_relations() reads spans more than one line in the babel-1.18 SDF (only
    DEFINITION does, in 5 entries), but the code this replaced concatenated multiple lines, so the
    behaviour is asserted rather than assumed away.
    """
    assert split_chebi_sdf_values(["C00001;C00002", "  C00003  ", "", "  ", "C00004;"]) == [
        "C00001",
        "C00002",
        "C00003",
        "C00004",
    ]


@pytest.mark.unit
def test_make_chebi_relations_emits_database_accession_xrefs(tmp_path):
    """A database_accession.tsv row should become a concord xref, with its prefix resolved through
    source.tsv and its accession read from the accession_number column.

    This is the inverted form of the assertion that pinned issue #954: the branch used to match
    column 3 against "KEGG COMPOUND accession", but that column is `type`, and it read the accession
    from `status_id`. It fired on 0 of 422,561 rows.
    """
    concord_lines, _ = _run_make_chebi_relations(tmp_path, dbx_contents=DBX_HEADER + DBX_KEGG_ROW + DBX_PUBCHEM_ROW)

    assert f"CHEBI:3\txref\t{KEGGCOMPOUND}:C06147" in concord_lines
    assert f"CHEBI:132338\txref\t{PUBCHEMCOMPOUND}:101936044" in concord_lines


@pytest.mark.unit
def test_make_chebi_relations_ignores_non_accession_rows_of_a_wanted_source(tmp_path):
    """A CAS-typed row attributed to the KEGG COMPOUND source must not become a KEGG xref.

    A CAS registry number is a shared identifier many databases redistribute: this exact value also
    arrives under ChemIDplus and NIST. So on a CAS row source_id records who supplied the number, not
    the namespace it belongs to -- unlike MANUAL_X_REF/CITATION/REGISTRY_NUMBER rows, where the
    source is the namespace. 10,476 rows in the real file are CAS numbers attributed to source_id 45,
    so reading source_id at face value would emit "KEGG.COMPOUND:498-15-7".
    """
    concord_lines, _ = _run_make_chebi_relations(
        tmp_path, dbx_contents=DBX_HEADER + DBX_KEGG_ROW + DBX_CAS_ROW_UNDER_KEGG_SOURCE
    )

    assert f"CHEBI:3\txref\t{KEGGCOMPOUND}:C06147" in concord_lines
    assert not any("498-15-7" in line for line in concord_lines)


@pytest.mark.unit
def test_make_chebi_relations_raises_when_chebi_renames_a_dbx_source(tmp_path):
    """A source.tsv that no longer lists an expected source name should fail the build, naming it.

    Resolving source_id by name is what makes a renumbering safe; it is only safe if a *rename* is
    loud, otherwise we have swapped one silent-empty failure for another.
    """
    renamed = SOURCE_TSV.replace("KEGG COMPOUND", "KEGG Compound")

    with pytest.raises(ValueError, match="KEGG COMPOUND"):
        _run_make_chebi_relations(tmp_path, source_contents=renamed)


@pytest.mark.unit
def test_make_chebi_relations_skips_dbx_rows_for_structured_chebis(tmp_path):
    """A dbx row for a CHEBI already in the SDF should be skipped, since the SDF is authoritative for
    those. CHEBI:421707 is the fixture SDF's entry, so its dbx row must not be written twice."""
    duplicate = "1\t421707\tC07624\tMANUAL_X_REF\t1\t45\n"

    # DBX_KEGG_ROW rides along so the dbx still contributes something; a dbx whose every row is
    # skipped trips the empty-input guard, which is the subject of the test below rather than this one.
    concord_lines, _ = _run_make_chebi_relations(tmp_path, dbx_contents=DBX_HEADER + duplicate + DBX_KEGG_ROW)

    assert concord_lines.count(f"CHEBI:421707\txref\t{KEGGCOMPOUND}:C07624") == 1


@pytest.mark.unit
def test_make_chebi_relations_ignores_submitted_dbx_rows(tmp_path):
    """A SUBMITTED row is a depositor's unreviewed claim and must not become an xref, while its
    CHECKED/OK siblings do.

    These feed glom() as equivalences, so an unreviewed one merges cliques on a claim nobody
    checked. 793 KEGG and 30 of the 55 PubChem rows are SUBMITTED, so excluding them costs little.
    Revisit if issue #957 establishes that SUBMITTED is verified some other way.
    """
    concord_lines, _ = _run_make_chebi_relations(
        tmp_path, dbx_contents=DBX_HEADER + DBX_KEGG_ROW + DBX_SUBMITTED_KEGG_ROW
    )

    assert f"CHEBI:3\txref\t{KEGGCOMPOUND}:C06147" in concord_lines
    assert not any("C05478" in line for line in concord_lines)


@pytest.mark.unit
def test_make_chebi_relations_reads_gzipped_lookup_tables(tmp_path):
    """source.tsv/status.tsv should work gzipped as well as plain.

    ChEBI publishes them as .tsv.gz and the pipeline stores the decompressed copies, so both forms
    are in circulation -- docs/sources/CHEBI/README.md's audit invocation points straight at the
    downloads. Reading gzip bytes as UTF-8 fails far from the cause.
    """
    gz_source = tmp_path / "source.tsv.gz"
    with gzip.open(gz_source, "wt") as out:
        out.write(SOURCE_TSV)

    assert read_chebi_lookup_ids(str(gz_source), set(CHEBI_DBX_SOURCE_NAMES)) == {
        "45": "KEGG COMPOUND",
        "68": "PubChem Compound",
    }


@pytest.mark.unit
def test_make_chebi_relations_raises_when_a_lookup_table_is_reshaped(tmp_path):
    """A lookup table whose first two columns are no longer id/name should fail, naming the file.

    source.tsv and status.tsv decide which rows are accepted, so a column reshuffle there would
    silently change the ingest -- the same class of failure as #954 itself, one file further out.
    """
    with pytest.raises(ValueError, match="Unexpected columns"):
        _run_make_chebi_relations(tmp_path, source_contents="source_id\tsource_name\n45\tKEGG COMPOUND\n")


@pytest.mark.unit
def test_make_chebi_relations_raises_when_the_dbx_contributes_nothing(tmp_path):
    """A database_accession.tsv that yields no xrefs at all should fail the build, naming that file.

    This is the check that would have caught issue #954 the release it appeared. The SDF's ~197,000
    xrefs meant any whole-output guard stayed satisfied while this input silently contributed zero
    rows for an entire release, so it is counted and checked on its own.
    """
    with pytest.raises(ValueError, match="database_accession.tsv"):
        _run_make_chebi_relations(tmp_path, dbx_contents=DBX_HEADER)


# UMLS-UNII CONCORD

# Rows copied verbatim from UMLS 2026AA MRCONSO.RRF and the FDA Latest_UNII_Records.txt.
# C0011777 "Dexamethasone": an SPL substance atom (UNII 7S5I7G3JQL) and the NCIt preferred term C422, which
#   that UNII's record also names -- both routes agree on one UNII.
# C0740057 "Decadron": a brand name UMLS keeps as its own CUI, carrying NCIt C422 as a BN atom.
# C0972333 "vardenafil hydrochloride": SPL gives the trihydrate's UNII 5M8S2CU0TS, NCIt C170390 the anhydrous
#   UNII IF61NL91H3.
# C1960918 "vardenafil hydrochloride trihydrate": SPL and NCIt C76318 both give 5M8S2CU0TS, which C0972333
#   also reaches.
# C0000983 "acetic acid": an SPL substance atom with no code.
UMLS_UNII_MRCONSO = (
    "C0011777|ENG|P|L0011777|PF|S0417682|N|A11567235||||MTHSPL|SU|7S5I7G3JQL|dexamethasone|0|N|4096|\n"
    "C0011777|ENG|P|L0011777|VC|S0032168|N|A7570009||C422||NCI|PT|C422|Dexamethasone|0|N||\n"
    "C0740057|ENG|P|L0011083|PF|S0030298|N|A7569948||C422||NCI|BN|C422|Decadron|0|N||\n"
    "C0972333|ENG|P|L1876343|VC|S10902668|Y|A17046972||||MTHSPL|SU|5M8S2CU0TS|VARDENAFIL HYDROCHLORIDE|0|N|4096|\n"
    "C0972333|ENG|P|L1876343|VC|S6397943|N|A32379515||C170390||NCI|PT|C170390|Vardenafil Hydrochloride|0|N||\n"
    "C1960918|ENG|P|L6738298|VC|S13438550|Y|A20833717||||MTHSPL|SU|5M8S2CU0TS|VARDENAFIL HYDROCHLORIDE TRIHYDRATE|0|N|4096|\n"
    "C1960918|ENG|P|L6738298|VC|S13899690|N|A21416896||C76318||NCI|PT|C76318|Vardenafil Hydrochloride Trihydrate|0|N||\n"
    "C0000983|ENG|P|L0000983|VO|S12887503|Y|A20062454||||MTHSPL|SU|NOCODE|acetic acid,|0|N||\n"
)
UNII_RECORDS = (
    "UNII\tDISPLAY_NAME\tRN\tEC\tNCIT\tRXCUI\tPUBCHEM\tSMSID\tEPA_CompTox\tCATALOGUE_OF_LIFE\tITIS\tNCBI\tPLANTS\tPOWO\tGRIN\tMPNS\tINN_ID\tUSAN_ID\tDAILYMED\tMF\tINCHIKEY\tSMILES\tINGREDIENT_TYPE\tUTF8_DISPLAY_NAME\tSUBSTANCE_TYPE\n"
    "5M8S2CU0TS\tVARDENAFIL HYDROCHLORIDE\t330808-88-3\t\tC76318\t307306\t135413545\t100000088014\tDTXSID30954704\t\t\t\t\t\t\t\t\t\t5M8S2CU0TS\tC23H32N6O4S.ClH.3H2O\tFBCDRHDULQYRTB-UHFFFAOYSA-N\tCl.n1c(-c2cc(ccc2OCC)S(N3CCN(CC3)CC)(=O)=O)[nH]n4c(c1=O)c(C)nc4CCC.O.O.O\tINGREDIENT SUBSTANCE\tVARDENAFIL HYDROCHLORIDE\tchemical\n"
    "7S5I7G3JQL\tDEXAMETHASONE\t50-02-2\t\tC422\t3264\t5743\t100000092605\tDTXSID3020384\t\t\t\t\t\t\t\t816\t\t7S5I7G3JQL\tC22H29FO5\tUREBDLICKHMUKA-CXSFZGCWSA-N\tC[C@@H]1C[C@@]2([H])[C@]3([H])CCC4=CC(=O)C=C[C@]4(C)[C@]3([C@H](C[C@]2(C)[C@]1(C(=O)CO)O)O)F\tINGREDIENT SUBSTANCE\tDexamethasone\tchemical\n"
    "IF61NL91H3\tVARDENAFIL HYDROCHLORIDE ANHYDROUS\t224785-91-5\t\tC170390\t\t135404357\t100000089577\tDTXSID30945152\t\t\t\t\t\t\t\t\t\t\tC23H32N6O4S.ClH\tXCMULUAPJXCOHI-UHFFFAOYSA-N\tCl.n1c(-c2cc(ccc2OCC)S(N3CCN(CC3)CC)(=O)=O)[nH]n4c(c1=O)c(C)nc4CCC\tINGREDIENT SUBSTANCE\tVARDENAFIL HYDROCHLORIDE ANHYDROUS\tchemical\n"
)
UMLS_UNII_CUIS = ["UMLS:C0011777", "UMLS:C0740057", "UMLS:C0972333", "UMLS:C1960918", "UMLS:C0000983"]
UMLS_UNII_UNIIS = ["UNII:7S5I7G3JQL", "UNII:5M8S2CU0TS", "UNII:IF61NL91H3"]


def run_umls_unii(
    tmp_path, cuis=UMLS_UNII_CUIS, uniis=UMLS_UNII_UNIIS, mrconso=UMLS_UNII_MRCONSO, unii_records=UNII_RECORDS
):
    (tmp_path / "MRCONSO.RRF").write_text(mrconso)
    (tmp_path / "unii_records").write_text(unii_records, encoding="windows-1252")
    (tmp_path / "ids_UMLS").write_text("".join(f"{cui}\t{CHEMICAL_ENTITY}\n" for cui in cuis))
    (tmp_path / "ids_UNII").write_text("".join(f"{unii}\t{CHEMICAL_ENTITY}\n" for unii in uniis))
    build_umls_unii_relationships(
        str(tmp_path / "MRCONSO.RRF"),
        str(tmp_path / "unii_records"),
        str(tmp_path / "ids_UMLS"),
        str(tmp_path / "ids_UNII"),
        str(tmp_path / "concord"),
        str(tmp_path / "metadata.yaml"),
    )
    return (tmp_path / "concord").read_text()


@pytest.mark.unit
def test_umls_unii_concord_keeps_only_one_to_one_pairs(tmp_path):
    """Dexamethasone's CUI and UNII are linked by both routes and by nothing else, so they are written once.
    The Decadron brand CUI must not reach the UNII through its NCIt BN atom, C0972333 reaches two UNIIs,
    5M8S2CU0TS is reached by two CUIs, and the NOCODE atom names no UNII."""
    assert run_umls_unii(tmp_path) == "UMLS:C0011777\teq\tUNII:7S5I7G3JQL\n"


@pytest.mark.unit
def test_umls_unii_concord_counts_ambiguity_before_the_ids_filters(tmp_path):
    """C0972333 is outside ids/UMLS here, but 5M8S2CU0TS is still a UNII two CUIs reach, so C1960918 must not
    be given it."""
    cuis = [cui for cui in UMLS_UNII_CUIS if cui != "UMLS:C0972333"]
    assert run_umls_unii(tmp_path, cuis=cuis) == "UMLS:C0011777\teq\tUNII:7S5I7G3JQL\n"


@pytest.mark.unit
def test_umls_unii_concord_is_limited_to_the_pipelines_ids(tmp_path):
    """A UNII that write_unii_ids() left out (a whole organism) must not enter through the concord, nor a CUI
    another pipeline claims."""
    assert run_umls_unii(tmp_path, uniis=["UNII:5M8S2CU0TS"]) == ""
    assert run_umls_unii(tmp_path, cuis=["UMLS:C0972333"]) == ""


@pytest.mark.unit
def test_umls_unii_concord_raises_without_the_ncit_column(tmp_path):
    """Read as empty, a renamed column would also hide the NCIt half of an ambiguity, so the one-to-one guard would
    pass pairs it should refuse."""
    with pytest.raises(RuntimeError, match="no NCIT column"):
        run_umls_unii(tmp_path, unii_records=UNII_RECORDS.replace("\tNCIT\t", "\tNCI_THESAURUS\t", 1))


@pytest.mark.unit
@pytest.mark.parametrize("source", ["MTHSPL", "NCI"])
def test_umls_unii_concord_raises_when_a_route_links_nothing(tmp_path, source):
    """A source UMLS renames or stops shipping should fail the build, not halve the concord."""
    mrconso = "".join(line for line in UMLS_UNII_MRCONSO.splitlines(keepends=True) if f"|{source}|" not in line)
    with pytest.raises(RuntimeError, match=f"{source} atoms link no CUI"):
        run_umls_unii(tmp_path, mrconso=mrconso)


# THE UMLS-UNII JOIN GUARD
# These CURIEs are placeholders: the guard reads only their prefixes and the cliques glom() built.


def cliques_of(pairs):
    """glom() state built from ``pairs``, as the older concords would leave it."""
    dicts = {}
    glom(dicts, [set(pair) for pair in pairs], unique_prefixes=[INCHIKEY])
    return dicts


@pytest.mark.unit
def test_guard_refuses_a_cui_whose_clique_already_holds_another_unii():
    """The CUI's MeSH descriptor already brought UNII:Y into its clique, so joining UNII:X would merge two FDA
    substances, though neither clique has a structure for glom()'s INCHIKEY guard to catch."""
    dicts = cliques_of([("UMLS:C1", "MESH:D1"), ("MESH:D1", "UNII:Y"), ("UNII:X", "CHEBI:1")])
    refused = glom_without_joining_two(dicts, [("UMLS:C1", "UNII:X")], UNII, unique_prefixes=[INCHIKEY])
    assert refused == [("UMLS:C1", "UNII:X")]
    assert dicts["UMLS:C1"] == {"UMLS:C1", "MESH:D1", "UNII:Y"}
    assert dicts["UNII:X"] == {"UNII:X", "CHEBI:1"}


@pytest.mark.unit
def test_guard_counts_a_unii_in_no_clique_yet():
    """A UNII no older file named still stands for a clique of its own, so it cannot join a clique holding
    another UNII either."""
    dicts = cliques_of([("UMLS:C1", "UNII:Y")])
    assert glom_without_joining_two(dicts, [("UMLS:C1", "UNII:X")], UNII, [INCHIKEY]) == [("UMLS:C1", "UNII:X")]
    assert "UNII:X" not in dicts


@pytest.mark.unit
def test_guard_lets_a_cui_with_no_unii_join_a_clique_holding_two():
    """Only a join of two UNII-holding cliques is refused: a clique an older concord gave two UNIIs can still
    take a CUI that brings none."""
    dicts = cliques_of([("UNII:X", "MESH:D1"), ("MESH:D1", "UNII:Z"), ("UMLS:C1", "MESH:D2")])
    assert glom_without_joining_two(dicts, [("UMLS:C1", "UNII:X")], UNII, [INCHIKEY]) == []
    assert dicts["UMLS:C1"] == {"UMLS:C1", "MESH:D2", "UNII:X", "MESH:D1", "UNII:Z"}


@pytest.mark.unit
def test_guard_counts_a_pair_applied_earlier_in_the_same_file():
    """Two one-to-one pairs whose CUIs already share a clique would join their two UNIIs through it: the second
    is refused because the first has given the clique a UNII."""
    dicts = cliques_of([("UMLS:C1", "MESH:D1"), ("UMLS:C2", "MESH:D1")])
    pairs = [("UMLS:C1", "UNII:X"), ("UMLS:C2", "UNII:Y")]
    assert glom_without_joining_two(dicts, pairs, UNII, [INCHIKEY]) == [("UMLS:C2", "UNII:Y")]
    assert "UNII:Y" not in dicts


@pytest.mark.unit
def test_guard_passes_a_pair_already_in_one_clique():
    dicts = cliques_of([("UMLS:C1", "MESH:D1"), ("MESH:D1", "UNII:X")])
    assert glom_without_joining_two(dicts, [("UMLS:C1", "UNII:X")], UNII, [INCHIKEY]) == []


def run_untyped_compendia(tmp_path, concords):
    """Run build_untyped_compendia() over ``concords`` ({basename: [(a, b), ...]}) and return its cliques."""
    (tmp_path / "unichem.jsonl").write_text("")
    (tmp_path / "ids").write_text("")
    concord_files = []
    for name, pairs in concords.items():
        (tmp_path / name).write_text("".join(f"{a}\teq\t{b}\n" for a, b in pairs))
        concord_files.append(str(tmp_path / name))
    build_untyped_compendia(
        concord_files,
        [str(tmp_path / "ids")],
        str(tmp_path / "unichem.jsonl"),
        str(tmp_path / "untyped"),
        str(tmp_path / "types"),
        str(tmp_path / "metadata.yaml"),
        [],
        chebi_replacements={},
    )
    return sorted(sorted(ast.literal_eval(line)) for line in (tmp_path / "untyped").read_text().splitlines())


@pytest.mark.unit
def test_untyped_compendia_guards_the_umls_unii_concord(tmp_path):
    """The UMLS_UNII file goes through the guard; the same pair in any other concord is glommed as before."""
    older = [("UMLS:C1", "MESH:D1"), ("MESH:D1", "UNII:Y")]
    assert run_untyped_compendia(tmp_path, {"UMLS": older, "UMLS_UNII": [("UMLS:C1", "UNII:X")]}) == [
        ["MESH:D1", "UMLS:C1", "UNII:Y"]
    ]
    assert run_untyped_compendia(tmp_path, {"UMLS": older, "OTHER": [("UMLS:C1", "UNII:X")]}) == [
        ["MESH:D1", "UMLS:C1", "UNII:X", "UNII:Y"]
    ]


@pytest.mark.unit
def test_untyped_compendia_accepts_an_empty_concord(tmp_path):
    """UMLS_UNII can be empty on a small or partial input; an empty concord adds nothing rather than failing."""
    assert run_untyped_compendia(tmp_path, {"UMLS_UNII": [], "UMLS": [("UMLS:C1", "MESH:D1")]}) == [
        ["MESH:D1", "UMLS:C1"]
    ]


# GTOPDB STRUCTURES COME FROM GTOPDB, NOT UNICHEM (issue #1206)

# The first two lines of GtoPdb's ligands.tsv (release 2026.3.1) and three of its rows, verbatim.
GTOPDB_LIGANDS_VERSION_LINE = '"# GtoPdb Version: 2026.3.1 - published: 2026-10-12"\n'
GTOPDB_LIGANDS_HEADER = '"Ligand ID"\t"Name"\t"Species"\t"Type"\t"Approved"\t"Withdrawn"\t"Labelled"\t"Radioactive"\t"PubChem SID"\t"PubChem CID"\t"UniProt ID"\t"Ensembl ID"\t"ChEMBL ID"\t"Ligand Subunit IDs"\t"Ligand Subunit Name"\t"Ligand Subunit UniProt IDs"\t"Ligand Subunit Ensembl IDs"\t"IUPAC name"\t"INN"\t"Synonyms"\t"SMILES"\t"InChIKey"\t"InChI"\t"GtoImmuPdb"\t"GtoMPdb"\t"Antibacterial"\n'
# Ligand 5688, ruxolitinib: GtoPdb gives the stereo-specific key HFNKQEVNSGCOJV-OAHLLOKOSA-N.
GTOPDB_RUXOLITINIB_ROW = '"5688"\t"ruxolitinib"\t""\t"Synthetic organic"\t"yes"\t""\t""\t""\t"178102315"\t"25126798"\t""\t""\t"CHEMBL1789941"\t""\t""\t""\t""\t"(3R)-3-cyclopentyl-3-(4-{7H-pyrrolo[2,3-d]pyrimidin-4-yl}-1H-pyrazol-1-yl)propanenitrile"\t"ruxolitinib"\t"<i>(R)</i>-ruxolitinib|INC424|INCB 18424|INCB018424|Jakafi&reg;|Jakavi&reg;"\t"N#CC[C@@H](n1ncc(c1)c1ncnc2c1cc[nH]2)C1CCCC1"\t"HFNKQEVNSGCOJV-OAHLLOKOSA-N"\t"InChI=1S/C17H18N6/c18-7-5-15(12-3-1-2-4-12)23-10-13(9-22-23)16-14-6-8-19-17(14)21-11-20-16/h6,8-12,15H,1-5H2,(H,19,20,21)/t15-/m1/s1"\t"yes"\t""\t""\n'
# Ligands 1204 (histamine) and 1247 ([3H]histamine): GtoPdb gives both NTYJJOPFIAHURM-UHFFFAOYSA-N.
GTOPDB_HISTAMINE_ROW = '"1204"\t"histamine"\t""\t"Metabolite"\t""\t""\t""\t""\t"135651493"\t"774"\t""\t""\t"CHEMBL90"\t""\t""\t""\t""\t"2-(3H-imidazol-4-yl)ethanamine"\t""\t""\t"NCCc1cnc[nH]1"\t"NTYJJOPFIAHURM-UHFFFAOYSA-N"\t"InChI=1S/C5H9N3/c6-2-1-5-3-7-4-8-5/h3-4H,1-2,6H2,(H,7,8)"\t"yes"\t""\t""\n'
GTOPDB_LABELLED_HISTAMINE_ROW = '"1247"\t"[<sup>3</sup>H]histamine"\t""\t"Synthetic organic"\t""\t""\t"yes"\t"yes"\t"135651565"\t"774"\t""\t""\t"CHEMBL90"\t""\t""\t""\t""\t"2-(3H-imidazol-4-yl)ethanamine"\t""\t""\t"NCCc1cnc[nH]1"\t"NTYJJOPFIAHURM-UHFFFAOYSA-N"\t"InChI=1S/C5H9N3/c6-2-1-5-3-7-4-8-5/h3-4H,1-2,6H2,(H,7,8)"\t""\t""\t""\n'


def _write_gtopdb_structure_concord(tmp_path, *rows):
    """Run make_gtopdb_relations() over a ligands.tsv holding the given verbatim rows; return the concord."""
    ligands = tmp_path / "ligands.tsv"
    ligands.write_text(GTOPDB_LIGANDS_VERSION_LINE + GTOPDB_LIGANDS_HEADER + "".join(rows))
    concord = tmp_path / "GTOPDB"
    make_gtopdb_relations(str(ligands), str(concord), str(tmp_path / "metadata-GTOPDB.yaml"))
    return concord


def _read_partial(path):
    """Read a combine_unichem() partial as a list of sets of CURIEs."""
    return [set(json.loads(line)) for line in Path(path).read_text().splitlines()]


@pytest.mark.unit
def test_unichem_is_not_a_source_of_gtopdb_structures():
    """GTOPDB should stay out of both UniChem source lists, and its own concord should be a structure concord.

    UniChem's GtoPdb assignments lost their stereochemistry in 2026 (#1206). Re-adding the source
    would put GtoPdb ligands back in the stereo-less cliques, because whichever InChIKey an
    identifier is given first is the one it keeps.
    """
    config = get_config()
    assert GTOPDB not in unichem_data_sources.values()
    assert GTOPDB not in config["unichem_datasources"]
    assert GTOPDB in config["chemical_structure_concords"]
    # Its metadata is collected through chemical_concords, so it has to stay there as well.
    assert GTOPDB in config["chemical_concords"]


@pytest.mark.unit
def test_combine_unichem_puts_a_gtopdb_ligand_with_its_own_stereo_specific_structure(tmp_path):
    """GTOPDB:5688 should join the clique holding GtoPdb's own key, not the stereo-less one.

    The two UniChem rows are ruxolitinib's ChEBI records as 2026jul22 had them: CHEBI:66919 is the
    drug and CHEBI:91405 the stereo-unspecified record, which is where UniChem put GTOPDB:5688.
    """
    unichem_chebi = tmp_path / "UNICHEM_CHEBI"
    unichem_chebi.write_text(
        "CHEBI:66919\toio:equivalent\tINCHIKEY:HFNKQEVNSGCOJV-OAHLLOKOSA-N\n"
        "CHEBI:91405\toio:equivalent\tINCHIKEY:HFNKQEVNSGCOJV-UHFFFAOYSA-N\n"
    )
    gtopdb = _write_gtopdb_structure_concord(tmp_path, GTOPDB_RUXOLITINIB_ROW)
    partial = tmp_path / "partial"

    combine_unichem([str(unichem_chebi), str(gtopdb)], str(partial))

    cliques = _read_partial(partial)
    assert {"GTOPDB:5688", "CHEBI:66919", "INCHIKEY:HFNKQEVNSGCOJV-OAHLLOKOSA-N"} in cliques
    assert {"CHEBI:91405", "INCHIKEY:HFNKQEVNSGCOJV-UHFFFAOYSA-N"} in cliques


@pytest.mark.unit
def test_combine_unichem_keeps_gtopdb_ligands_that_share_one_structure(tmp_path):
    """Two GtoPdb ligands given the same InChIKey should both keep it and share a clique.

    GtoPdb gives a radiolabelled ligand its unlabelled compound's key. UniChem's GtoPdb rows merged
    such pairs before #1206, and build_untyped_compendia()'s remove_overused_xrefs() would instead
    drop the key from both, so this pins that the structure concord is not filtered that way.
    """
    gtopdb = _write_gtopdb_structure_concord(tmp_path, GTOPDB_HISTAMINE_ROW, GTOPDB_LABELLED_HISTAMINE_ROW)
    partial = tmp_path / "partial"

    combine_unichem([str(gtopdb)], str(partial))

    assert _read_partial(partial) == [{"GTOPDB:1204", "GTOPDB:1247", "INCHIKEY:NTYJJOPFIAHURM-UHFFFAOYSA-N"}]


# PUBCHEM STRUCTURES COME FROM PUBCHEM, NOT UNICHEM (issues #1165, #1207)

# Two rows of PubChem's CID-InChI-Key.gz (downloaded 2026-11-16), verbatim: CID 1, its first row,
# and CID 5284616, sirolimus, whose key is the one ChEBI gives CHEBI:9168.
PUBCHEM_CID_1_ROW = (
    "1\tInChI=1S/C9H17NO4/c1-7(11)14-8(5-9(12)13)6-10(2,3)4/h8H,5-6H2,1-4H3\tRDHQFKQIGNGIED-UHFFFAOYSA-N\n"
)
PUBCHEM_SIROLIMUS_ROW = "5284616\tInChI=1S/C51H79NO13/c1-30-16-12-11-13-17-31(2)42(61-8)28-38-21-19-36(7)51(60,65-38)48(57)49(58)52-23-15-14-18-39(52)50(59)64-43(33(4)26-37-20-22-40(53)44(27-37)62-9)29-41(54)32(3)25-35(6)46(56)47(63-10)45(55)34(5)24-30/h11-13,16-17,25,30,32-34,36-40,42-44,46-47,53,56,60H,14-15,18-24,26-29H2,1-10H3/b13-11+,16-12+,31-17+,35-25+/t30-,32-,33-,34-,36-,37+,38+,39+,40-,42+,43+,44-,46-,47+,51-/m1/s1\tQFJCIRLUMZQUOT-HPLJOQBZSA-N\n"


def _write_pubchem_inchikeys(tmp_path, *rows):
    """Write a gzipped CID-InChI-Key file holding the given rows; return its path."""
    path = tmp_path / "CID-InChI-Key.gz"
    with gzip.open(path, "wt") as out:
        out.write("".join(rows))
    return path


@pytest.mark.unit
def test_unichem_is_not_a_source_of_pubchem_structures():
    """PUBCHEM.COMPOUND should stay out of both UniChem source lists, and PubChem's own concord should be a
    structure concord that build_untyped_compendia() does not read again.

    UniChem's keys for 2.47 million CIDs stopped matching PubChem's in 2026 (#1207). The concord is
    125 million rows and has no metadata file, so listing it in chemical_concords would break the
    untyped_chemical_compendia rule's inputs as well as read it twice.
    """
    config = get_config()
    assert PUBCHEMCOMPOUND not in unichem_data_sources.values()
    assert PUBCHEMCOMPOUND not in config["unichem_datasources"]
    assert "PUBCHEM_INCHIKEY" in config["chemical_structure_concords"]
    assert "PUBCHEM_INCHIKEY" not in config["chemical_concords"]


@pytest.mark.unit
def test_make_pubchem_inchikey_concord_writes_one_structure_row_per_cid(tmp_path):
    """Each CID-InChI-Key row should become one PUBCHEM.COMPOUND -> INCHIKEY row, dropping the InChI."""
    infile = _write_pubchem_inchikeys(tmp_path, PUBCHEM_CID_1_ROW, PUBCHEM_SIROLIMUS_ROW)
    concord = tmp_path / "PUBCHEM_INCHIKEY"

    make_pubchem_inchikey_concord(str(infile), str(concord))

    assert concord.read_text().splitlines() == [
        "PUBCHEM.COMPOUND:1\toio:equivalent\tINCHIKEY:RDHQFKQIGNGIED-UHFFFAOYSA-N",
        "PUBCHEM.COMPOUND:5284616\toio:equivalent\tINCHIKEY:QFJCIRLUMZQUOT-HPLJOQBZSA-N",
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_row",
    [
        pytest.param("1\tRDHQFKQIGNGIED-UHFFFAOYSA-N\n", id="a-column-dropped"),
        pytest.param("1\tInChI=1S/H2O/h1H2\tXLYOFNOQVPJJNP\n", id="a-truncated-key"),
        pytest.param("CID\tInChI\tInChIKey\n", id="a-header-line"),
    ],
)
def test_make_pubchem_inchikey_concord_raises_on_a_reshaped_file(tmp_path, bad_row):
    """A line that is not a CID, an InChI and a 27-character InChIKey should raise, not be written or skipped."""
    infile = _write_pubchem_inchikeys(tmp_path, PUBCHEM_CID_1_ROW, bad_row)

    with pytest.raises(ValueError, match="line 2"):
        make_pubchem_inchikey_concord(str(infile), str(tmp_path / "PUBCHEM_INCHIKEY"))


@pytest.mark.unit
def test_combine_unichem_puts_sirolimus_pubchem_cid_with_its_chebi(tmp_path):
    """PUBCHEM.COMPOUND:5284616 should share a clique with CHEBI:9168 once its key comes from PubChem.

    The UniChem row is CHEBI:9168's as 2026jul22 had it. In that build UniChem gave the CID
    QFJCIRLUMZQUOT-KADBNGAOSA-N instead, the key of a different double-bond isomer, and the two split (#1165).
    """
    unichem_chebi = tmp_path / "UNICHEM_CHEBI"
    unichem_chebi.write_text("CHEBI:9168\toio:equivalent\tINCHIKEY:QFJCIRLUMZQUOT-HPLJOQBZSA-N\n")
    infile = _write_pubchem_inchikeys(tmp_path, PUBCHEM_SIROLIMUS_ROW)
    pubchem = tmp_path / "PUBCHEM_INCHIKEY"
    make_pubchem_inchikey_concord(str(infile), str(pubchem))
    partial = tmp_path / "partial"

    combine_unichem([str(unichem_chebi), str(pubchem)], str(partial))

    assert _read_partial(partial) == [
        {"CHEBI:9168", "PUBCHEM.COMPOUND:5284616", "INCHIKEY:QFJCIRLUMZQUOT-HPLJOQBZSA-N"}
    ]


# ----
# CHEMICAL BAD XREFS (input_data/chemical_badxrefs.txt)
# ----

# DrugCentral's identifier table gives DrugCentral:4951 (ofatumumab) PubChem CID 8254 (dimethyl ether); these rows
# are copied from Babel 2026jul22's intermediate/chemicals/concords/DrugCentral (via its duckdb/Concord.parquet),
# with the predicate the DrugCentral concord writes.
_OFATUMUMAB_DRUGCENTRAL_ROWS = (
    "DrugCentral:4951\toio:equivalent\tPUBCHEM.COMPOUND:8254\nDrugCentral:4951\toio:equivalent\tDRUGBANK:DB06650\n"
)
_DIMETHYL_ETHER_UNICHEM_SET = ["PUBCHEM.COMPOUND:8254", "INCHIKEY:LCGLNKUTAGEVQW-UHFFFAOYSA-N"]


def _untyped_sets(
    tmp_path, badxrefs_text, rows=_OFATUMUMAB_DRUGCENTRAL_ROWS, chebi_replacements=MappingProxyType({}), **kwargs
):
    """Run build_untyped_compendia() over DrugCentral `rows` (ofatumumab's by default) with the given bad-xrefs file; return its sets.

    ``kwargs`` go to build_untyped_compendia(); the metadata YAML is written to ``tmp_path / "metadata.yaml"``."""
    from src.createcompendia.chemicals import build_untyped_compendia

    partial = tmp_path / "UNICHEM"
    partial.write_text(json.dumps(_DIMETHYL_ETHER_UNICHEM_SET) + "\n")
    concord = tmp_path / "DrugCentral"
    concord.write_text(rows)
    badxrefs = tmp_path / "chemical_badxrefs.txt"
    badxrefs.write_text(badxrefs_text)
    untyped = tmp_path / "untyped_compendium"
    build_untyped_compendia(
        [str(concord)],
        [],
        str(partial),
        str(untyped),
        str(tmp_path / "types"),
        str(tmp_path / "metadata.yaml"),
        [],
        badxrefs=str(badxrefs),
        chebi_replacements=chebi_replacements,
        **kwargs,
    )
    return list(read_untyped_compendium(untyped))


@pytest.mark.unit
def test_build_untyped_compendia_drops_a_listed_bad_xref_in_either_direction(tmp_path):
    """A pair in the bad-xrefs file should not reach glom(), whichever way round it is listed, so ofatumumab's
    records stay out of the dimethyl-ether set; the antibody's other xrefs are unaffected."""
    sets = _untyped_sets(tmp_path, "# reason\nPUBCHEM.COMPOUND:8254 DrugCentral:4951\n")

    assert {"PUBCHEM.COMPOUND:8254", "INCHIKEY:LCGLNKUTAGEVQW-UHFFFAOYSA-N"} in sets
    assert {"DrugCentral:4951", "DRUGBANK:DB06650"} in sets


@pytest.mark.unit
def test_build_untyped_compendia_without_the_entry_merges_them(tmp_path):
    """The control: with an empty bad-xrefs file the DrugCentral row puts ofatumumab into the dimethyl-ether set."""
    sets = _untyped_sets(tmp_path, "# nothing listed\n")

    assert {
        "PUBCHEM.COMPOUND:8254",
        "INCHIKEY:LCGLNKUTAGEVQW-UHFFFAOYSA-N",
        "DrugCentral:4951",
        "DRUGBANK:DB06650",
    } in sets


@pytest.mark.unit
def test_the_checked_in_chemical_badxrefs_file_parses_and_lists_each_pair_once():
    """input_data/chemical_badxrefs.txt should parse, be non-empty, and not list a pair twice in either order."""
    from src.babel_utils import read_badxrefs
    from src.createcompendia.chemicals import CHEMICAL_BAD_XREFS

    pairs = read_badxrefs(CHEMICAL_BAD_XREFS)
    unordered = [frozenset(p) for p in pairs]
    assert pairs
    assert len(unordered) == len(set(unordered))


@pytest.mark.unit
def test_build_untyped_compendia_writes_the_pairs_it_applied_for_the_audit(tmp_path):
    """The build should write the pairs it applied, under a header read_applied_badxrefs() requires, so the audit can
    model that build rather than whatever input_data/chemical_badxrefs.txt says by the time it runs."""
    from src.createcompendia.chemicals import APPLIED_BADXREFS_HEADER, read_applied_badxrefs

    applied = tmp_path / "partials" / "applied_badxrefs.txt"
    _untyped_sets(tmp_path, "# reason\nPUBCHEM.COMPOUND:8254 DrugCentral:4951\n", applied_badxrefs=str(applied))

    assert applied.read_text().splitlines()[0] == APPLIED_BADXREFS_HEADER
    assert read_applied_badxrefs(str(applied)) == {("PUBCHEM.COMPOUND:8254", "DrugCentral:4951")}


@pytest.mark.unit
@pytest.mark.parametrize("listed", ["DrugCentral:4951 CHEBI:23652", "CHEBI:23652 DrugCentral:4951"])
def test_build_untyped_compendia_drops_a_bad_xref_listed_under_a_retired_chebi_id(tmp_path, listed):
    """The concord writers replace retired ChEBI IDs, so a pair listed before ChEBI retired its ID has to match the
    replacement too, or the bad xref comes back. The audit has to be given the pair that was matched, and the listed
    pair is not unmatched. The DrugCentral row is made up: no pair in chemical_badxrefs.txt is redirected today."""
    import yaml

    from src.createcompendia.chemicals import read_applied_badxrefs

    applied = tmp_path / "applied_badxrefs.txt"
    sets = _untyped_sets(
        tmp_path,
        f"{listed}\n",
        rows="DrugCentral:4951\toio:equivalent\tCHEBI:28675\nDrugCentral:4951\toio:equivalent\tDRUGBANK:DB06650\n",
        chebi_replacements=read_chebi_replacements(*_write_retired_ids(tmp_path)),
        applied_badxrefs=str(applied),
    )

    assert {"DrugCentral:4951", "DRUGBANK:DB06650"} in sets
    assert not any("CHEBI:28675" in clique for clique in sets)
    listed_pair = tuple(listed.split())
    current_pair = tuple(curie.replace("CHEBI:23652", "CHEBI:28675") for curie in listed_pair)
    assert read_applied_badxrefs(str(applied)) == {listed_pair, current_pair}
    counts = yaml.safe_load((tmp_path / "metadata.yaml").read_text())["counts"]
    assert counts == {
        "bad_xref_pairs": 1,
        "bad_xref_pairs_unmatched": [],
        "bad_xref_pairs_redirected": [f"{listed} -> {' '.join(current_pair)}"],
    }


@pytest.mark.unit
def test_read_applied_badxrefs_refuses_the_input_data_file():
    """Handing the audit the repo's chemical_badxrefs.txt, which may list pairs a build never applied, should fail."""
    from src.createcompendia.chemicals import CHEMICAL_BAD_XREFS, read_applied_badxrefs

    with pytest.raises(ValueError, match="applied_badxrefs.txt"):
        read_applied_badxrefs(CHEMICAL_BAD_XREFS)


@pytest.mark.unit
def test_build_untyped_compendia_records_unmatched_bad_pairs_in_its_metadata(tmp_path):
    """A listed pair no concord row names should be counted and listed in the metadata YAML, which is nested into
    every chemical compendium's metadata, rather than only logged."""
    import yaml

    _untyped_sets(tmp_path, "PUBCHEM.COMPOUND:8254 DrugCentral:4951\nDrugCentral:1 PUBCHEM.COMPOUND:2\n")
    counts = yaml.safe_load((tmp_path / "metadata.yaml").read_text())["counts"]

    assert counts == {
        "bad_xref_pairs": 2,
        "bad_xref_pairs_unmatched": ["DrugCentral:1 PUBCHEM.COMPOUND:2"],
        "bad_xref_pairs_redirected": [],
    }


@pytest.mark.unit
def test_build_untyped_compendia_requires_the_chebi_replacements(tmp_path):
    """A caller that leaves them out would silently let a bad xref back in once ChEBI retires its ID, so it should
    raise instead."""
    with pytest.raises(TypeError, match="chebi_replacements"):
        build_untyped_compendia([], [], "", "", "", "", [])


@pytest.mark.unit
def test_a_bad_pair_naming_a_cui_owned_elsewhere_still_counts_as_matched(tmp_path, monkeypatch):
    """A listed pair that also names a CUI another pipeline owns is skipped either way, but it still matches a concord
    row, so it should not be reported as unmatched (and so as safe to delete)."""
    import yaml

    from src.createcompendia import chemicals

    # The build skips any pair naming a member of this set, whatever its prefix; the ofatumumab rows name no CUI, so
    # CID 8254 stands in for one.
    monkeypatch.setattr(chemicals.umls, "read_cuis_owned_elsewhere", lambda *_: frozenset({"PUBCHEM.COMPOUND:8254"}))
    _untyped_sets(tmp_path, "PUBCHEM.COMPOUND:8254 DrugCentral:4951\n")
    counts = yaml.safe_load((tmp_path / "metadata.yaml").read_text())["counts"]

    assert counts["bad_xref_pairs_unmatched"] == []


# COMBINING UNICHEM CONCORDS


def _write_unichem_concord(path, pairs):
    """Write a UniChem concord file: tab-separated `subject \t eq \t object` rows."""
    path.write_text("".join(f"{subject}\teq\t{obj}\n" for subject, obj in pairs))
    return path


@pytest.mark.unit
def test_combine_unichem_gloms_a_single_prefix_file_into_cliques(tmp_path):
    """Pairs sharing an INCHIKEY should be glommed into one clique and written as a JSON array."""
    concord = _write_unichem_concord(
        tmp_path / f"UNICHEM_{CHEBI}",
        [(f"{CHEBI}:15377", f"{INCHIKEY}:XLYOFNOQVPJJNP-UHFFFAOYSA-N"), (f"{CHEBI}:16234", f"{INCHIKEY}:OTHERKEY-N")],
    )
    output = tmp_path / "UNICHEM"

    combine_unichem([str(concord)], str(output))

    cliques = {frozenset(json.loads(line)) for line in output.read_text().splitlines()}
    assert cliques == {
        frozenset({f"{CHEBI}:15377", f"{INCHIKEY}:XLYOFNOQVPJJNP-UHFFFAOYSA-N"}),
        frozenset({f"{CHEBI}:16234", f"{INCHIKEY}:OTHERKEY-N"}),
    }


@pytest.mark.unit
def test_combine_unichem_raises_on_an_empty_concord(tmp_path):
    """An empty UniChem concord means the upstream extract produced nothing, and must fail loudly.

    This guard depends on how combine_unichem() finds the file's prefix: it parses it from the first
    row read_concord_pairs() yields, and that yields no rows for an empty file, so the "no prefixes"
    branch is what catches it. If read_concord_pairs() ever skips blank or malformed lines instead of
    raising, a file of only such lines would land here too.
    """
    concord = _write_unichem_concord(tmp_path / f"UNICHEM_{CHEBI}", [])

    with pytest.raises(RuntimeError, match="No prefixes found"):
        combine_unichem([str(concord)], str(tmp_path / "UNICHEM"))


@pytest.mark.unit
def test_combine_unichem_raises_when_a_file_mixes_prefixes_in_column_1(tmp_path):
    """Each UniChem concord covers exactly one source, so two prefixes in column 1 is a format change.

    The subject prefix decides whether remove_overused_xrefs() runs for the file, so a mixed file
    would silently apply one source's policy to another's rows.
    """
    concord = _write_unichem_concord(
        tmp_path / f"UNICHEM_{CHEBI}",
        [(f"{CHEBI}:15377", f"{INCHIKEY}:AAA-N"), (f"{DRUGBANK}:DB00898", f"{INCHIKEY}:BBB-N")],
    )

    with pytest.raises(RuntimeError, match="Multiple prefixes found"):
        combine_unichem([str(concord)], str(tmp_path / "UNICHEM"))


# BUILD_UNTYPED_COMPENDIA


@pytest.mark.unit
@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([], id="empty-concord"),
        pytest.param([("UMLS:C0000001", f"{CHEBI}:15377")], id="every-row-owned-elsewhere"),
    ],
)
def test_build_untyped_compendia_survives_a_concord_with_no_pairs_left(tmp_path, rows):
    """Should build the untyped compendium, not raise IndexError, when a concord leaves no pairs to glom.

    A debug probe used to read ``pairs[0]`` unguarded, so an empty concord, or one whose every row
    names a CUI another pipeline owns, crashed the untyped_compendium rule.
    """
    concord = _write_unichem_concord(tmp_path / "UMLS", rows)
    unichem_partial = tmp_path / "unichem_partial.jsonl"
    unichem_partial.write_text(json.dumps([f"{CHEBI}:15377", f"{INCHIKEY}:XLYOFNOQVPJJNP-UHFFFAOYSA-N"]) + "\n")
    # The umls_mesh_ownership rule's format: CUI, owning pipeline, descriptor, Biolink type.
    mesh_ownership = tmp_path / "mesh_ownership.tsv"
    mesh_ownership.write_text("UMLS:C0000001\tdisease\tMESH:D000001\tbiolink:Disease\n")
    untyped_concord = tmp_path / "untyped_compendium"

    build_untyped_compendia(
        [str(concord)],
        [],
        str(unichem_partial),
        str(untyped_concord),
        str(tmp_path / "types"),
        str(tmp_path / "metadata.yaml"),
        [],
        mesh_ownership=str(mesh_ownership),
        chebi_replacements={},
    )

    assert untyped_concord.read_text().count("\n") == 1


@pytest.mark.unit
def test_build_untyped_compendia_skips_a_pair_naming_a_taxon_owned_mesh_record(tmp_path):
    """A PUBCHEM_MESH pair naming a MeSH record with an NCBI Taxon registry number should be skipped, so the
    record stays in the taxon compendium alone (#1240). make_pubchem_mesh_concord() matches MeSH labels without
    reading chemicals/ids/MESH, so leaving the record out of that file is not enough; the ownership file's row
    for it is what keeps it out. Without an ownership file the pair is glommed, which is the failure."""
    maize_virus = "MESH:C000626778"  # "maize chlorotic mottle virus": SCR_Chemical with txid12138 in supp2026.gz
    concord = tmp_path / "PUBCHEM_MESH"
    concord.write_text(f"{PUBCHEMCOMPOUND}:1\txref\t{maize_virus}\n")
    unichem_partial = tmp_path / "unichem_partial.jsonl"
    unichem_partial.write_text(json.dumps([f"{PUBCHEMCOMPOUND}:1", f"{INCHIKEY}:XLYOFNOQVPJJNP-UHFFFAOYSA-N"]) + "\n")
    mesh_ownership = tmp_path / "mesh_ownership.tsv"
    mesh_ownership.write_text(f"{maize_virus}\ttaxon\t{maize_virus}\tbiolink:OrganismTaxon\n")

    def members(ownership):
        untyped = tmp_path / "untyped_compendium"
        build_untyped_compendia(
            [str(concord)],
            [],
            str(unichem_partial),
            str(untyped),
            str(tmp_path / "types"),
            str(tmp_path / "metadata.yaml"),
            [],
            mesh_ownership=ownership,
            chebi_replacements={},
        )
        return set().union(*read_untyped_compendium(untyped))

    assert maize_virus not in members(str(mesh_ownership))
    assert maize_virus in members(None)


# THE UNTYPED-COMPENDIUM HANDOFF


@pytest.mark.unit
def test_untyped_compendium_round_trips(tmp_path):
    """What build_untyped_compendia writes must be exactly what build_compendia reads back."""
    path = tmp_path / "untyped_compendium"
    cliques = {
        frozenset({"CHEBI:15377", "PUBCHEM.COMPOUND:962", "INCHIKEY:XLYOFNOQVPJJNP-UHFFFAOYSA-N"}),
        frozenset({"CHEBI:16234"}),
    }

    write_untyped_compendium(path, cliques)

    assert read_untyped_compendium(path) == cliques


@pytest.mark.unit
def test_a_cliques_line_does_not_depend_on_member_insertion_order(tmp_path):
    """A given clique must always serialise to the same text, so two builds' files can be compared
    with `sort | diff` rather than re-parsed.

    Only within-line order is stable. Line order still follows set iteration and is not reproducible
    between runs -- sorting ~100M lines to fix that would cost more than the diffability is worth.
    """
    members = ["CHEBI:15377", "PUBCHEM.COMPOUND:962", "MESH:D005947"]
    forwards, backwards = tmp_path / "a", tmp_path / "b"

    write_untyped_compendium(forwards, [frozenset(members)])
    write_untyped_compendium(backwards, [frozenset(reversed(members))])

    assert forwards.read_text() == backwards.read_text()


@pytest.mark.unit
def test_reading_a_pre_jsonl_partial_says_to_delete_it(tmp_path):
    """A partial left over from before the format switch must fail with an actionable message.

    Snakemake will not rebuild a partial that is newer than its inputs, so a tree carried over from
    an older checkout reaches build_compendia still holding repr(set) lines. Failing inside
    json.loads would name neither the cause nor the fix.
    """
    path = tmp_path / "untyped_compendium"
    path.write_text("{'CHEBI:15377', 'PUBCHEM.COMPOUND:962'}\n")

    with pytest.raises(RuntimeError, match=r"pre-JSONL `repr\(set\)` format"):
        read_untyped_compendium(path)


@pytest.mark.unit
def test_blank_lines_are_skipped(tmp_path):
    """A trailing newline is not a clique."""
    path = tmp_path / "untyped_compendium"
    path.write_text('["CHEBI:15377"]\n\n')

    assert read_untyped_compendium(path) == {frozenset({"CHEBI:15377"})}


@pytest.mark.unit
def test_build_compendia_loads_icrdf_once_for_every_output(tmp_path, monkeypatch):
    """Every chemical output is written from one InformationContentFactory, not one per write.

    The rule writes one compendium per config.yaml: chemical_outputs entry, and icRDF.tsv is ~3.9
    million rows. build_compendia writes through write_typed_compendia(), which holds the factory for
    the call rather than caching it in src/node.py, so it is freed when the rule's work is done; this
    runs the real typing step and checks the sharing still happens.
    """
    type_file = tmp_path / "types"
    type_file.write_text(f"CHEBI:15377\t{SMALL_MOLECULE}\nCHEBI:16234\t{MOLECULAR_MIXTURE}\n")
    untyped = tmp_path / "untyped_compendium"
    write_untyped_compendium(untyped, [frozenset({"CHEBI:15377"}), frozenset({"CHEBI:16234"})])
    food_types = tmp_path / "food_types"
    food_types.write_text("")
    icrdf = str(tmp_path / "icRDF.tsv")

    factories, writes = [], []

    class RecordingFactory:
        def __init__(self, ic_file):
            self.ic_file = ic_file
            factories.append(self)

    monkeypatch.setattr(compendia, "InformationContentFactory", RecordingFactory)
    monkeypatch.setattr(compendia, "write_compendium", lambda *args, **kwargs: writes.append(kwargs))

    chemicals.build_compendia(str(type_file), str(untyped), [], [], icrdf, [str(food_types)])

    assert len(factories) == 1
    assert len(writes) == 2
    assert factories[0].ic_file == icrdf
    assert all(w["ic_factory"] is factories[0] and w["icrdf_filename"] == icrdf for w in writes)


@pytest.mark.unit
def test_build_compendia_keeps_rxcui_for_every_class_but_drug(tmp_path, monkeypatch):
    """build_compendia() should pass config.yaml: chemical_extra_prefixes_by_biolink_class through per class, so a
    SmallMolecule clique keeps its RXCUI and Drug, which Biolink already registers RXCUI for, is given nothing."""
    type_file = tmp_path / "types"
    type_file.write_text(f"CHEBI:15377\t{SMALL_MOLECULE}\n")
    untyped = tmp_path / "untyped_compendium"
    write_untyped_compendium(untyped, [frozenset({"CHEBI:15377"})])
    food_types = tmp_path / "food_types"
    food_types.write_text("")

    calls = []
    monkeypatch.setattr(chemicals, "write_typed_compendia", lambda *args, **kwargs: calls.append(kwargs))

    chemicals.build_compendia(str(type_file), str(untyped), [], [], str(tmp_path / "icRDF.tsv"), [str(food_types)])

    extra_prefixes_for = calls[0]["extra_prefixes_for"]
    assert extra_prefixes_for(SMALL_MOLECULE) == [RXCUI]
    assert extra_prefixes_for(DRUG) == []


@pytest.mark.unit
def test_build_compendia_passes_labels_to_every_compendium(tmp_path, monkeypatch):
    """The labels read_missing_chebi_labels() finds must reach write_compendium(), or an entry that UberGraph has
    no label for leaves its clique without a preferred name."""
    type_file = tmp_path / "types"
    type_file.write_text(f"CHEBI:28675\t{CHEMICAL_ENTITY}\nCHEBI:15377\t{SMALL_MOLECULE}\n")
    untyped = tmp_path / "untyped_compendium"
    write_untyped_compendium(untyped, [frozenset({"CHEBI:28675"}), frozenset({"CHEBI:15377"})])
    food_types = tmp_path / "food_types"
    food_types.write_text("")
    labels = {"CHEBI:28675": "dextrin"}

    received = []

    def fake_write_compendium(metadata_yamls, synonym_list, ofname, node_type, labels=None, **kwargs):
        received.append(labels)

    monkeypatch.setattr(compendia, "InformationContentFactory", lambda ic_file: None)
    monkeypatch.setattr(compendia, "write_compendium", fake_write_compendium)

    chemicals.build_compendia(
        str(type_file), str(untyped), [], [], str(tmp_path / "icRDF.tsv"), [str(food_types)], labels=labels
    )

    assert received == [labels, labels]


@pytest.mark.unit
def test_calmodulin_leaves_the_chemical_cliques(tmp_path):
    """MESH:D002147 "Calmodulin" is a protein, and is in the Protein compendium. Both chemical concord rows that name
    it must be skipped: with only PubChem's gone, Wikidata's puts it in a clique led by the withdrawn CHEBI:3324."""
    # Both rows as they are in 2026jul22's concords.
    pubchem, wikidata = tmp_path / "PUBCHEM_MESH", tmp_path / "wikipedia_mesh_chebi"
    pubchem.write_text("PUBCHEM.COMPOUND:25244460\txref\tMESH:D002147\n")
    wikidata.write_text("MESH:D002147\txref\tCHEBI:3324\n")
    ids, partial, untyped = tmp_path / "ids", tmp_path / "partial", tmp_path / "untyped"
    ids.write_text(f"PUBCHEM.COMPOUND:25244460\t{SMALL_MOLECULE}\n")
    write_untyped_compendium(partial, [])

    build_untyped_compendia(
        [str(wikidata), str(pubchem)],
        [str(ids)],
        str(partial),
        str(untyped),
        str(tmp_path / "types"),
        str(tmp_path / "metadata.yaml"),
        [],
        chebi_replacements={},
    )

    assert read_untyped_compendium(untyped) == {frozenset({"PUBCHEM.COMPOUND:25244460"})}


# ----
# PARSE_SMIFILE (GtoPdb ligands)
# ----


@pytest.mark.unit
def test_parse_smifile_raises_on_a_data_row_before_the_header(tmp_path):
    """A ligands file whose first row is data, not the "Ligand ID" header, leaves the column indices unset, so
    parse_smifile() should raise ValueError saying so, rather than exit the process or blame a missing column. The row
    is synthetic: it only has to come before any header."""
    from src.createcompendia.chemicals import write_gtopdb_ids

    infile = tmp_path / "ligands.tsv"
    infile.write_text('"1"\t"a ligand"\n')

    with pytest.raises(ValueError, match="data row before"):
        write_gtopdb_ids(str(infile), str(tmp_path / "ids"))


@pytest.mark.unit
def test_parse_smifile_raises_on_a_modified_header(tmp_path):
    """A "Ligand ID" header that differs from the expected GtoPdb column list should raise ValueError (not an assert,
    which `python -O` would skip). The header is synthetic: any deviation from the expected list will do."""
    from src.createcompendia.chemicals import write_gtopdb_ids

    infile = tmp_path / "ligands.tsv"
    infile.write_text('"Ligand ID"\t"Name"\n')

    with pytest.raises(ValueError, match="modified header"):
        write_gtopdb_ids(str(infile), str(tmp_path / "ids"))


@pytest.mark.unit
def test_parse_smifile_raises_on_a_column_not_in_the_expected_header(tmp_path):
    """A column name that GTOPDB_LIGANDS_COLUMNS doesn't list should raise ValueError naming the parameter, not a bare
    `'"X"' is not in list` from index()."""
    from src.createcompendia.chemicals import parse_smifile
    from src.prefixes import GTOPDB

    infile = tmp_path / "ligands.tsv"
    infile.write_text("")

    with pytest.raises(ValueError, match="smicol='\"Isomeric SMILES\"'"):
        parse_smifile(str(infile), str(tmp_path / "ids"), '"Isomeric SMILES"', '"Ligand ID"', GTOPDB)


# The version line, header and ethanol row (line 5302) copied verbatim from GtoPdb 2026.3.1's ligands.tsv.
# Don't build the header from chemicals.GTOPDB_LIGANDS_COLUMNS: this copy is the only check that the constant still
# matches the real file, and a header built from it would pass whatever the constant says.
GTOPDB_LIGANDS_SAMPLE = (
    '"# GtoPdb Version: 2026.3.1 - published: 2026-10-12"\n'
    + "\t".join(
        [
            '"Ligand ID"',
            '"Name"',
            '"Species"',
            '"Type"',
            '"Approved"',
            '"Withdrawn"',
            '"Labelled"',
            '"Radioactive"',
            '"PubChem SID"',
            '"PubChem CID"',
            '"UniProt ID"',
            '"Ensembl ID"',
            '"ChEMBL ID"',
            '"Ligand Subunit IDs"',
            '"Ligand Subunit Name"',
            '"Ligand Subunit UniProt IDs"',
            '"Ligand Subunit Ensembl IDs"',
            '"IUPAC name"',
            '"INN"',
            '"Synonyms"',
            '"SMILES"',
            '"InChIKey"',
            '"InChI"',
            '"GtoImmuPdb"',
            '"GtoMPdb"',
            '"Antibacterial"',
        ]
    )
    + "\n"
    + '"2299"\t"ethanol"\t""\t"Metabolite"\t""\t""\t""\t""\t"135651485"\t"702"\t""\t""\t"CHEMBL545"\t""\t""\t""\t""\t'
    '"ethanol"\t""\t""\t"CCO"\t"LFQSCWFLJHTTHZ-UHFFFAOYSA-N"\t"InChI=1S/C2H6O/c1-2-3/h3H,2H2,1H3"\t""\t""\t""\n'
)


@pytest.mark.unit
def test_parse_smifile_skips_blank_lines(tmp_path):
    """A blank line, such as a trailing one, should be skipped rather than raise IndexError, and the rows around it
    still typed from their SMILES."""
    from src.categories import SMALL_MOLECULE
    from src.createcompendia.chemicals import write_gtopdb_ids

    infile = tmp_path / "ligands.tsv"
    infile.write_text(GTOPDB_LIGANDS_SAMPLE + "\n")
    outfile = tmp_path / "ids"

    write_gtopdb_ids(str(infile), str(outfile))

    assert outfile.read_text() == f"GTOPDB:2299\t{SMALL_MOLECULE}\n"


@pytest.mark.unit
def test_write_pubchem_ids_types_each_cid_from_its_smiles(tmp_path):
    """Each labelled CID should be typed from its own SMILES row, matching CIDs as numbers: a CID with no SMILES
    becomes a ChemicalEntity, and a SMILES row with no label is passed over. The SMILES are minimal stand-ins, since
    only the "." that separates a mixture's components matters."""
    labels = tmp_path / "labels"
    labels.write_text("".join(f"{PUBCHEMCOMPOUND}:{cid}\tlabel {cid}\n" for cid in (2, 9, 10, 1000)))
    smiles = tmp_path / "CID-SMILES.gz"
    with gzip.open(smiles, "wt") as outf:
        outf.write("2\tC\n5\tCC\n10\tC.O\n")
    outfile = tmp_path / "ids"

    write_pubchem_ids(str(labels), str(smiles), str(outfile))

    assert outfile.read_text().splitlines() == [
        f"{PUBCHEMCOMPOUND}:2\t{SMALL_MOLECULE}",
        f"{PUBCHEMCOMPOUND}:9\t{CHEMICAL_ENTITY}",
        f"{PUBCHEMCOMPOUND}:10\t{MOLECULAR_MIXTURE}",
        f"{PUBCHEMCOMPOUND}:1000\t{CHEMICAL_ENTITY}",
    ]


@pytest.mark.unit
def test_make_pubchem_mesh_concord_matches_only_descriptors_and_scrs(tmp_path):
    """A label shared by a MeSH descriptor and a concept (M...) should map to the descriptor, though the concept comes
    later in the file, and only a CID's first mapping should be used."""
    mesh_labels = tmp_path / "labels"
    mesh_labels.write_text("MESH:D014867\tWater\nMESH:C000730045\tfoliglurax\nMESH:M0022883\tWater\n")
    pubchem_mesh = tmp_path / "CID-MeSH"
    pubchem_mesh.write_text("962\tWater\n962\tfoliglurax\n1\tnot a MeSH label\n")
    outfile = tmp_path / "PUBCHEM_MESH"

    make_pubchem_mesh_concord(str(pubchem_mesh), str(mesh_labels), str(outfile), str(tmp_path / "metadata.yaml"))

    assert outfile.read_text() == f"{PUBCHEMCOMPOUND}:962\txref\tMESH:D014867\n"


# CHEBI POLYMER RECORDS (#1394)


@pytest.mark.unit
@pytest.mark.parametrize(
    "line, expected",
    [
        ("M  STY  1   1 SRU", True),  # CHEBI:16838 polyphosphate
        ("M  STY  2   1 MON   2 MON", True),  # CHEBI:3814 colestipol
        ("M  STY  3   1 SRU   2 MOD   3 MOD", True),  # CHEBI:5699 hexadimethrine bromide
        ("M  STY  1   1 GEN", False),  # CHEBI:31193, a generic group, not a polymer
        ("M  STY  1   1 SUP", False),  # a superatom abbreviation
        ("M  SLB  1   1   1", False),  # another Sgroup line, not the type line
    ],
)
def test_is_polymer_sgroup_line(line, expected):
    """SRU, COP and MON Sgroups mark a polymer; the other Sgroup types ChEBI uses don't. Lines are from the ChEBI SDF
    downloaded 2026-12-14."""
    assert is_polymer_sgroup_line(line) is expected


@pytest.mark.unit
def test_read_sdf_flags_a_polymer_record_from_its_molfile():
    """Polyphosphate's SRU bracket should be found in its molfile; abacavir has none."""
    assert POLYMER_SGROUP_KEY in read_sdf(str(POLYPHOSPHATE_SDF), {"chebiid", POLYMER_SGROUP_KEY})["CHEBI:16838"]
    assert POLYMER_SGROUP_KEY not in read_sdf(str(ABACAVIR_SDF), {"chebiid", POLYMER_SGROUP_KEY})["CHEBI:421707"]


@pytest.mark.unit
def test_make_chebi_relations_skips_a_polymers_pubchem_link_and_lists_it(tmp_path):
    """Polyphosphate's PubChem link (hydrogenphosphate's CID) must not become an xref, but its curated KEGG link
    should, and it should be listed for write_unichem_concords() to exclude. Hydrogenphosphate keeps the CID."""
    concord_lines, _ = _run_make_chebi_relations(tmp_path)
    assert f"{CHEBI}:16838\txref\t{PUBCHEMCOMPOUND}:3681305" not in concord_lines
    assert f"{CHEBI}:16838\txref\t{KEGGCOMPOUND}:C00404" in concord_lines
    assert f"{CHEBI}:43474\txref\t{PUBCHEMCOMPOUND}:3681305" in concord_lines
    assert any(line.startswith(f"{CHEBI}:421707\txref\t{PUBCHEMCOMPOUND}:") for line in concord_lines)
    assert read_unit_structure_chebis(str(tmp_path / "chebi_unit_structures.tsv")) == {f"{CHEBI}:16838"}


@pytest.mark.unit
def test_make_chebi_relations_keeps_the_links_of_a_bracketed_record_with_its_own_structure(tmp_path):
    """Paromomycin sulfate has an SRU bracket, around a sulfate of unspecified count, but no other ChEBI record has
    its InChIKey: CID 441375 is "Paromomycin Sulfate" too, so the link should be kept and the record not excluded."""
    concord_lines, _ = _run_make_chebi_relations(tmp_path)
    assert f"{CHEBI}:7935\txref\t{PUBCHEMCOMPOUND}:441375" in concord_lines
    assert f"{CHEBI}:7935" not in read_unit_structure_chebis(str(tmp_path / "chebi_unit_structures.tsv"))


@pytest.mark.unit
def test_make_chebi_relations_raises_when_it_finds_no_polymer(tmp_path):
    """ChEBI always has about a thousand polymer records; finding none means the molfile parse broke, and the merges
    of #1394 would silently come back."""
    with pytest.raises(ValueError, match="no polymer records"):
        _run_make_chebi_relations(tmp_path, sdf=ABACAVIR_SDF)


@pytest.mark.unit
def test_make_chebi_relations_raises_when_no_polymer_shares_a_structure(tmp_path):
    """Over a hundred ChEBI polymers share a non-polymer's InChIKey; none means the InChIKeys are no longer read."""
    with pytest.raises(ValueError, match="none of them shares its InChIKey"):
        _run_make_chebi_relations(tmp_path, sdf=_join_sdfs(tmp_path, ABACAVIR_SDF, PAROMOMYCIN_SULFATE_SDF))


@pytest.mark.unit
def test_find_unit_structure_chebis():
    """A polymer should be found if a non-polymer has its InChIKey, or if it is on the reviewed list, and not if only
    another polymer has the key. A listed record that ChEBI no longer draws as a polymer is left alone."""
    listed, listed_not_polymer = sorted(CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE)[:2]
    shared, polymers_only = "AAAAAAAAAAAAAA-UHFFFAOYSA-N", "BBBBBBBBBBBBBB-UHFFFAOYSA-N"
    sdf_dat = {
        "CHEBI:1": {"inchikey": [shared], POLYMER_SGROUP_KEY: ["M  STY  1   1 SRU"]},
        "CHEBI:2": {"inchikey": [shared]},
        "CHEBI:3": {"inchikey": [polymers_only], POLYMER_SGROUP_KEY: ["M  STY  1   1 SRU"]},
        "CHEBI:4": {"inchikey": [polymers_only], POLYMER_SGROUP_KEY: ["M  STY  1   1 COP"]},
        "CHEBI:5": {POLYMER_SGROUP_KEY: ["M  STY  1   1 SRU"]},
        "CHEBI:6": {},
        listed: {"inchikey": ["CCCCCCCCCCCCCC-UHFFFAOYSA-N"], POLYMER_SGROUP_KEY: ["M  STY  1   1 SRU"]},
        listed_not_polymer: {"inchikey": ["DDDDDDDDDDDDDD-UHFFFAOYSA-N"]},
    }
    assert find_unit_structure_chebis(sdf_dat) == {"CHEBI:1", listed}


@pytest.mark.unit
def test_find_unit_structure_chebis_ignores_protonation_but_not_stereochemistry():
    """A polymer anion should be found when only the neutral molecule is a ChEBI record, since ChemicalParent would
    otherwise group it with that molecule. A stereoisomer's key is another substance's. The InChIKeys are ChEBI's
    (SDF downloaded 2026-12-24)."""
    sdf_dat = {
        # hyaluronate, and the disaccharide beta-D-GlcpA-(1->3)-beta-D-GlcpNAc it is drawn as
        "CHEBI:132153": {"inchikey": ["LJORHONFMDUUHP-VOGNPWKQSA-M"], POLYMER_SGROUP_KEY: ["M  STY  1   1 SRU"]},
        "CHEBI:61029": {"inchikey": ["LJORHONFMDUUHP-VOGNPWKQSA-N"]},
        # dermatan, whose unit differs from CHEBI:61029 only in stereochemistry
        "CHEBI:4439": {"inchikey": ["LJORHONFMDUUHP-ILWVTJRESA-N"], POLYMER_SGROUP_KEY: ["M  STY  1   1 SRU"]},
    }
    assert find_unit_structure_chebis(sdf_dat) == {"CHEBI:132153"}


@pytest.mark.unit
def test_find_unit_structure_chebis_keeps_dermatan_sulfate_polyanion():
    """CHEBI:58465 should keep its links although it shares its structure with a disaccharide, because PubChem and
    DrugBank give dermatan sulfate itself that InChIKey; its acid, CHEBI:18376, has no such link and is found."""
    polymer = {POLYMER_SGROUP_KEY: ["M  STY  1   1 SRU"]}
    sdf_dat = {
        "CHEBI:58465": {"inchikey": ["AVJBPWGFOQAPRH-FWMKGIEWSA-L"], **polymer},
        "CHEBI:18376": {"inchikey": ["AVJBPWGFOQAPRH-FWMKGIEWSA-N"], **polymer},
        "CHEBI:145592": {"inchikey": ["AVJBPWGFOQAPRH-FWMKGIEWSA-N"]},
    }
    assert find_unit_structure_chebis(sdf_dat) == {"CHEBI:18376"}
