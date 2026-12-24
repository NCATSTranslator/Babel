"""Unit tests for src/datahandlers/umls.py: the "a CUI follows its MeSH descriptor" rule that keeps a UMLS CUI,
its MeSH descriptor and its DrugBank partners in one pipeline's ids (issues #276, #308, #1123), and how UMLS GO atoms
become UMLS-GO concords and UMLS synonyms.

The MRSTY and MRCONSO rows are copied verbatim from UMLS 2026AA; each block names its CUI or GO term.
"""

import pytest
import yaml

from src.categories import (
    ANATOMICAL_ENTITY,
    BIOLOGICAL_PROCESS,
    CHEMICAL_ENTITY,
    CHEMICAL_ROLE,
    ORGANISM_TAXON,
    PROTEIN,
)
from src.createcompendia import (
    anatomy,
    chemical_role,
    chemicals,
    diseasephenotype,
    gene,
    processactivitypathway,
    protein,
    taxon,
)
from src.datahandlers import umls
from src.datahandlers.umls import DEFAULT_ACCEPTABLE_TTYS, GO_PREFERRED_TTYS, build_sets, pull_umls
from src.util import get_config
from tests.conftest import assert_concordance_file_valid, assert_labels_file_valid, assert_synonyms_file_valid

# C0242726 "Plant Roots": T002 Plant (taxon), descriptor D018517 in anatomy's A18 tree (#1123).
# C0000608 "Aminocaproic Acid": T116 (protein) + T121, descriptor D015119 in a chemical D-tree (#308).
# C0000005 "(131)I-Macroaggregated Albumin": T116, but its only MSH atoms are PEP/ET, so build_sets() never
#   concords it to D012711 and MeSH ownership must leave it alone.
MRSTY = (
    "C0242726|T002|A1.1.3.3|Plant|AT17675273||\n"
    "C0000608|T116|A1.4.1.2.1.7|Amino Acid, Peptide, or Protein|AT17641842|4096|\n"
    "C0000608|T121|A1.4.1.1.1|Pharmacologic Substance|AT17567390|4096|\n"
    "C0000005|T116|A1.4.1.2.1.7|Amino Acid, Peptide, or Protein|AT17648347||\n"
    "C0000005|T121|A1.4.1.1.1|Pharmacologic Substance|AT17575038||\n"
    "C0000005|T130|A1.4.1.1.4|Indicator, Reagent, or Diagnostic Aid|AT17634323||\n"
)

MRCONSO = (
    # C0242726: a Czech MH atom (must be ignored: not ENG), the English MH atom, and ET/PM atoms.
    "C0242726|CZE|P|L11818128|PF|S14691612|Y|A24275078||M0027763|D018517|MSHCZE|MH|D018517|kořeny rostlin|3|N||\n"
    "C0242726|ENG|P|L0315401|PF|S0396396|N|A0447154||M0027763|D018517|MSH|MH|D018517|Plant Roots|0|N||\n"
    "C0242726|ENG|P|L0315401|VO|S0396393|Y|A26677612||M0027763|D018517|MSH|ET|D018517|Plant Root|0|N||\n"
    "C0242726|ENG|P|L0315401|VW|S11094902|Y|A16992050||M0027763|D018517|MSH|PM|D018517|Roots, Plant|0|N||\n"
    # C0000608: the MH atom among PM/ET atoms.
    "C0000608|ENG|P|L0000608|VC|S0008731|Y|A0017463||M0023260|D015119|MSH|PM|D015119|6 Aminocaproic Acid|0|N||\n"
    "C0000608|ENG|S|L0002546|VC|S0013139|Y|A22790800||M0023260|D015119|MSH|MH|D015119|Aminocaproic Acid|0|N||\n"
    "C0000608|ENG|S|L0014638|PF|S0038520|Y|A26677291||M0023260|D015119|MSH|ET|D015119|epsilon-Aminocaproic Acid|0|N||\n"
    # C0000005: PEP and ET atoms only.
    "C0000005|ENG|P|L0000005|PF|S0007492|Y|A26634265||M0019694|D012711|MSH|PEP|D012711|(131)I-Macroaggregated Albumin|0|N||\n"
    "C0000005|ENG|S|L0270109|PF|S0007491|Y|A26634266||M0019694|D012711|MSH|ET|D012711|(131)I-MAA|0|N||\n"
)

# Semantic-type maps in the shape the pipelines use (subsets of taxon/anatomy/protein/chemicals.write_umls_ids).
TAXON_MAP = {"A1.1.3.3": ORGANISM_TAXON}
ANATOMY_MAP = {"A1.2": ANATOMICAL_ENTITY}
PROTEIN_MAP = {"A1.4.1.2.1.7": PROTEIN}
CHEMICAL_MAP = {"A1.4.1.1.1.1": CHEMICAL_ENTITY, "A1.4.1.2.1": CHEMICAL_ENTITY}
PROTEIN_STY_TREES = {"A1.4.1.2.1.7"}


@pytest.fixture
def rrf(tmp_path):
    (tmp_path / "MRSTY.RRF").write_text(MRSTY)
    (tmp_path / "MRCONSO.RRF").write_text(MRCONSO)
    write_labels(tmp_path, ["UMLS:C0242726", "UMLS:C0000608", "UMLS:C0000005"])
    return tmp_path


def write_labels(directory, curies):
    """Write a UMLS labels file (pull_umls()'s format) naming these CUIs, and return its path. write_umls_ids()
    keeps only CUIs that have a label; the label text itself is never read."""
    path = directory / "labels"
    path.write_text("".join(f"{curie}\tlabel of {curie}\n" for curie in curies))
    return str(path)


def mesh_ids(tmp_path, name, rows):
    """Write an ids/MESH-style file (CURIE<tab>type per row) and return its path."""
    path = tmp_path / f"MESH_{name}"
    path.write_text("".join(f"{curie}\t{biolink_type}\n" for curie, biolink_type in rows))
    return str(path)


def read_ids(path):
    return dict(line.rstrip("\n").split("\t") for line in open(path) if line.strip())


def ownership(rrf, mesh_ids_by_pipeline, blocklists=None, non_mesh_cuis=()):
    """Write the umls_mesh_ownership file for these pipelines' MeSH claims and return its path.

    ``blocklists`` maps a pipeline to the bare CUIs of its blocklist file (badumls-style); ``non_mesh_cuis`` are
    the CUIs of a gene/process-style ids/UMLS file."""
    path = rrf / "mesh_ownership.tsv"
    files = {pipeline: mesh_ids(rrf, pipeline, rows) for pipeline, rows in mesh_ids_by_pipeline.items()}
    blocklist_files = {}
    for pipeline, cuis in (blocklists or {}).items():
        blocklist_files[pipeline] = str(rrf / f"blocklist_{pipeline}")
        (rrf / f"blocklist_{pipeline}").write_text("#a comment line\n" + "".join(f"{cui} label\n" for cui in cuis))
    (rrf / "non_mesh_UMLS").write_text("".join(f"{cui}\tbiolink:Gene\n" for cui in non_mesh_cuis))
    umls.write_mesh_ownership(
        str(rrf / "MRCONSO.RRF"),
        files,
        str(path),
        blocklist_files_by_pipeline=blocklist_files,
        non_mesh_umls_ids_files=[str(rrf / "non_mesh_UMLS")],
    )
    return str(path)


def run(rrf, category_map, mesh_ownership, pipeline, **kwargs):
    out = rrf / "UMLS"
    umls.write_umls_ids(
        str(rrf / "MRSTY.RRF"),
        category_map,
        str(out),
        umls_labels=str(rrf / "labels"),
        mesh_ownership=mesh_ownership,
        pipeline=pipeline,
        **kwargs,
    )
    return read_ids(out)


# READING MRCONSO


@pytest.mark.unit
def test_read_cui_to_mesh_descriptors_uses_concord_atoms_only(rrf):
    """Only English MH/NM/HT/QAB atoms should map a CUI to a descriptor, so C0000005 (PEP/ET only) is absent and
    the Czech MH atom for C0242726 is ignored."""
    assert umls.read_cui_to_mesh_descriptors(str(rrf / "MRCONSO.RRF")) == {
        "UMLS:C0242726": {"MESH:D018517"},
        "UMLS:C0000608": {"MESH:D015119"},
    }


@pytest.mark.unit
def test_read_mesh_ids_types_rejects_an_untyped_row(tmp_path):
    """An ids/MESH row with no type should raise, naming the CURIE, rather than give an owned CUI no type."""
    path = tmp_path / "MESH"
    path.write_text(f"MESH:D018517\t{ANATOMICAL_ENTITY}\nMESH:D015119\n")
    with pytest.raises(ValueError, match="MESH:D015119 has no Biolink type"):
        umls.read_mesh_ids_types([str(path)])


@pytest.mark.unit
def test_read_cui_to_mesh_descriptors_skips_suppressed_atoms(tmp_path):
    """An obsolete (SUPPRESS=O) MH atom should not map its CUI, just as check_mrconso_line() drops it for build_sets()."""
    row = "C0242726|ENG|P|L0315401|PF|S0396396|N|A0447154||M0027763|D018517|MSH|MH|D018517|Plant Roots|0|O||\n"
    (tmp_path / "MRCONSO.RRF").write_text(row)
    assert umls.read_cui_to_mesh_descriptors(str(tmp_path / "MRCONSO.RRF")) == {}


# One atom of each of the other three concorded term types, copied verbatim from UMLS 2026AA: C0000268
# "2-bromolysergic acid diethylamide" (NM, a supplementary record), C0002784 (HT, a MeSH category heading) and
# C0000769 (QAB, a qualifier abbreviation).
OTHER_CONCORD_TTY_ROWS = (
    "C0000268|ENG|P|L0000268|PF|S0349869|N|A0383097||M0224845|C084642|MSH|NM|C084642|2-bromolysergic acid diethylamide|0|N||\n"
    "C0002784|ENG|P|L0002784|PF|S0101154|Y|A0135345|||U000001|MSH|HT|U000001|Analytical, Diagnostic and Therapeutic Techniques and Equipment (MeSH Category)|0|N||\n"
    "C0000769|ENG|S|L0655322|PF|S0787633|Y|A12081474||M0030203|Q000002|MSH|QAB|Q000002|AB|0|Y||\n"
)


@pytest.mark.unit
def test_build_sets_concords_exactly_the_descriptors_ownership_reads(tmp_path):
    """build_sets() should concord each CUI to exactly the descriptors read_cui_to_mesh_descriptors() returns for
    it, over atoms of every MeSH term type (MH, NM, HT, QAB, and the PM/ET/PEP/Czech atoms neither may use).
    Otherwise MeSH ownership would move a CUI for a descriptor it is never concorded to, or leave one behind
    that its concord still drags."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(MRCONSO + OTHER_CONCORD_TTY_ROWS)
    cuis = ["C0242726", "C0000608", "C0000005", "C0000268", "C0002784", "C0000769"]
    (tmp_path / "ids").write_text("".join(f"UMLS:{cui}\n" for cui in cuis))
    umls.build_sets(str(mrconso), str(tmp_path / "ids"), str(tmp_path / "concord"), {"MSH": "MESH"})

    concorded = {tuple(line.rstrip("\n").split("\teq\t")) for line in open(tmp_path / "concord")}
    read = {
        (cui, d) for cui, descriptors in umls.read_cui_to_mesh_descriptors(str(mrconso)).items() for d in descriptors
    }
    assert concorded == read
    assert len(read) == 5, "every concorded term type should be represented, and C0000005's PEP/ET atoms not"


# DECIDING OWNERSHIP


@pytest.mark.unit
def test_owner_is_the_only_pipeline_claiming_a_descriptor():
    """A CUI whose descriptors only one pipeline claims should be owned by it, typed as its first descriptor in
    sorted order; unclaimed descriptors do not count against it."""
    cui_to_mesh = {"UMLS:C1": {"MESH:D2", "MESH:D1", "MESH:D9"}}
    mesh_types = {"chemicals": {"MESH:D2": CHEMICAL_ENTITY, "MESH:D1": "biolink:Polypeptide"}, "anatomy": {}}
    assert umls.compute_mesh_owners(cui_to_mesh, mesh_types) == {
        "UMLS:C1": ("chemicals", "MESH:D1", "biolink:Polypeptide")
    }


@pytest.mark.unit
def test_owned_cui_takes_its_descriptors_type_before_a_supplementary_records():
    """UMLS:C0020388 "hydroxyproline" stands for descriptor D006909 (typed Polypeptide in 2026jul22's chemicals
    ids/MESH) and SCR C000716210 (typed ChemicalEntity). It should take the descriptor's type, although
    "MESH:C..." sorts first."""
    cui_to_mesh = {"UMLS:C0020388": {"MESH:D006909", "MESH:C000716210"}}
    mesh_types = {"chemicals": {"MESH:D006909": "biolink:Polypeptide", "MESH:C000716210": CHEMICAL_ENTITY}}
    assert umls.compute_mesh_owners(cui_to_mesh, mesh_types) == {
        "UMLS:C0020388": ("chemicals", "MESH:D006909", "biolink:Polypeptide")
    }


@pytest.mark.unit
def test_cui_has_no_owner_when_two_pipelines_claim_its_descriptors():
    """A descriptor cross-listed in two pipelines' ids/MESH, or two descriptors claimed by different pipelines,
    should leave the CUI without an owner, so that no pipeline drops it and none adds it."""
    cui_to_mesh = {"UMLS:C1": {"MESH:D1"}, "UMLS:C2": {"MESH:D2", "MESH:D3"}}
    mesh_types = {
        "anatomy": {"MESH:D1": ANATOMICAL_ENTITY, "MESH:D2": ANATOMICAL_ENTITY},
        "protein": {"MESH:D1": PROTEIN, "MESH:D3": PROTEIN},
    }
    assert umls.compute_mesh_owners(cui_to_mesh, mesh_types) == {}


@pytest.mark.unit
def test_cui_has_no_owner_when_its_only_claimant_refuses_it():
    """A CUI on its only claimant's never_add list (disease's badumls) should have no owner, so that the pipeline
    whose semantic types selected it keeps it."""
    mesh_types = {"disease": {"MESH:D1": "biolink:Disease"}}
    assert umls.compute_mesh_owners({"UMLS:C1": {"MESH:D1"}}, mesh_types, {"disease": {"UMLS:C1"}}) == {}


@pytest.mark.unit
def test_mesh_ownership_file_round_trips(rrf):
    """write_mesh_ownership() should write one row per owned CUI that read_mesh_ownership() reads back."""
    path = ownership(
        rrf, {"anatomy": [("MESH:D018517", ANATOMICAL_ENTITY)], "chemicals": [("MESH:D015119", CHEMICAL_ENTITY)]}
    )
    assert umls.read_mesh_ownership(path) == {
        "UMLS:C0242726": ("anatomy", "MESH:D018517", ANATOMICAL_ENTITY),
        "UMLS:C0000608": ("chemicals", "MESH:D015119", CHEMICAL_ENTITY),
    }


# APPLYING OWNERSHIP


@pytest.mark.unit
def test_cui_dropped_when_another_pipeline_owns_it(rrf):
    """Taxon selects C0242726 by T002, but anatomy alone claims D018517, so taxon should not claim it."""
    path = ownership(rrf, {"anatomy": [("MESH:D018517", ANATOMICAL_ENTITY)], "taxon": []})
    assert run(rrf, TAXON_MAP, path, "taxon") == {}


@pytest.mark.unit
def test_cui_added_to_the_pipeline_that_owns_it(rrf):
    """Anatomy's semantic types never select a T002 CUI, but it alone claims D018517, so it should claim C0242726
    typed as that descriptor."""
    path = ownership(rrf, {"anatomy": [("MESH:D018517", ANATOMICAL_ENTITY)], "taxon": []})
    assert run(rrf, ANATOMY_MAP, path, "anatomy") == {"UMLS:C0242726": ANATOMICAL_ENTITY}


@pytest.mark.unit
def test_cui_kept_when_both_pipelines_claim_its_descriptor(rrf):
    """A descriptor cross-listed in both pipelines' MeSH ids decides nothing: the semantic types stand, so
    taxon keeps C0242726 and anatomy does not add it (that would recreate the duplicate)."""
    path = ownership(
        rrf, {"anatomy": [("MESH:D018517", ANATOMICAL_ENTITY)], "taxon": [("MESH:D018517", ORGANISM_TAXON)]}
    )
    assert run(rrf, TAXON_MAP, path, "taxon") == {"UMLS:C0242726": ORGANISM_TAXON}
    assert run(rrf, ANATOMY_MAP, path, "anatomy") == {}


@pytest.mark.unit
def test_cui_kept_when_two_other_pipelines_claim_its_descriptor(rrf):
    """Taxon selects C0242726; if anatomy *and* chemicals both claim D018517, neither will add it, so taxon must
    keep it rather than drop it into the leftover compendium."""
    path = ownership(
        rrf,
        {
            "anatomy": [("MESH:D018517", ANATOMICAL_ENTITY)],
            "chemicals": [("MESH:D018517", CHEMICAL_ENTITY)],
            "taxon": [],
        },
    )
    assert run(rrf, TAXON_MAP, path, "taxon") == {"UMLS:C0242726": ORGANISM_TAXON}
    assert run(rrf, ANATOMY_MAP, path, "anatomy") == {}


@pytest.mark.unit
def test_cui_kept_when_nobody_claims_its_descriptor(rrf):
    """A descriptor in a tree no pipeline ingests leaves the CUI where its semantic types put it."""
    path = ownership(rrf, {"anatomy": [], "taxon": []})
    assert run(rrf, TAXON_MAP, path, "taxon") == {"UMLS:C0242726": ORGANISM_TAXON}


@pytest.mark.unit
def test_t116_cui_with_chemical_descriptor_moves_from_protein_to_chemicals(rrf):
    """C0000608 is T116 so protein selects it and chemicals' blocklist removes it; because D015119 is a chemical
    descriptor, protein should drop it and chemicals should re-admit it typed ChemicalEntity (#308)."""
    path = ownership(rrf, {"protein": [], "chemicals": [("MESH:D015119", CHEMICAL_ENTITY)]})
    assert run(rrf, PROTEIN_MAP, path, "protein") == {"UMLS:C0000005": PROTEIN}
    assert run(rrf, CHEMICAL_MAP, path, "chemicals", blocklist_umls_semantic_type_tree=PROTEIN_STY_TREES) == {
        "UMLS:C0000608": CHEMICAL_ENTITY
    }


@pytest.mark.unit
def test_cui_with_entry_term_atoms_only_is_untouched(rrf):
    """C0000005 maps to D012711 only through PEP/ET atoms, which build_sets() ignores, so even a chemical claim on
    D012711 should neither drop it from protein nor add it to chemicals."""
    path = ownership(rrf, {"protein": [], "chemicals": [("MESH:D012711", CHEMICAL_ENTITY)]})
    assert "UMLS:C0000005" in run(rrf, PROTEIN_MAP, path, "protein")
    assert "UMLS:C0000005" not in run(
        rrf, CHEMICAL_MAP, path, "chemicals", blocklist_umls_semantic_type_tree=PROTEIN_STY_TREES
    )


@pytest.mark.unit
def test_cui_the_owner_refuses_stays_where_its_semantic_types_put_it(rrf):
    """If the only claimant of D018517 blocks C0242726 (as disease's badumls does), taxon should keep it and the
    claimant should not get it -- not drop it from taxon and leave it nowhere."""
    path = ownership(rrf, {"disease": [("MESH:D018517", "biolink:Disease")], "taxon": []}, {"disease": ["C0242726"]})
    assert run(rrf, TAXON_MAP, path, "taxon") == {"UMLS:C0242726": ORGANISM_TAXON}
    assert run(rrf, ANATOMY_MAP, path, "disease", blocklist_umls_ids={"C0242726"}) == {}


@pytest.mark.unit
def test_ownership_computed_without_the_blocklist_raises(rrf):
    """An ownership file that gives a pipeline a CUI on its own blocklist was built from a different blocklist;
    write_umls_ids() should raise rather than add a CUI the pipeline refuses."""
    path = ownership(rrf, {"disease": [("MESH:D018517", "biolink:Disease")]})
    with pytest.raises(ValueError, match="blocks"):
        run(rrf, ANATOMY_MAP, path, "disease", blocklist_umls_ids={"C0242726"})


@pytest.mark.unit
def test_mesh_ownership_needs_the_pipeline(rrf):
    """Passing an ownership file without naming the pipeline it applies to should raise rather than guess."""
    with pytest.raises(ValueError):
        umls.write_umls_ids(
            str(rrf / "MRSTY.RRF"),
            TAXON_MAP,
            str(rrf / "UMLS"),
            umls_labels=str(rrf / "labels"),
            mesh_ownership=str(rrf / "x"),
        )


@pytest.mark.unit
def test_without_mesh_ownership_semantic_types_alone_decide(rrf):
    """The rule is optional: the classic call writes exactly what the category map selects."""
    out = rrf / "UMLS"
    umls.write_umls_ids(str(rrf / "MRSTY.RRF"), PROTEIN_MAP, str(out), umls_labels=str(rrf / "labels"))
    assert read_ids(out) == {"UMLS:C0000608": PROTEIN, "UMLS:C0000005": PROTEIN}


# CUIS WITH NO USABLE ATOM (#70)

# C0650607 "Basal insulin": T116 (protein) + T121, and both of its English atoms are obsolete (SUPPRESS=O)
# SNOMED CT atoms. Its two Spanish SCTSPA atoms are left out.
BASAL_INSULIN_MRSTY = (
    "C0650607|T116|A1.4.1.2.1.7|Amino Acid, Peptide, or Protein|AT08337354||\n"
    "C0650607|T121|A1.4.1.1.1|Pharmacologic Substance|AT58084036||\n"
)
BASAL_INSULIN_MRCONSO = (
    "C0650607|ENG|P|L0194049|PF|S6349936|Y|A29488709|2548811012|416303005||SNOMEDCT_US|OAP|416303005|Basal insulin|9|O||\n"
    "C0650607|ENG|S|L5542753|PF|S6349935|Y|A29566276|2546513010|416303005||SNOMEDCT_US|OAF|416303005|Basal insulin (product)|9|O||\n"
)


@pytest.mark.unit
def test_cui_with_only_suppressed_atoms_is_left_out(rrf):
    """A CUI whose English atoms are all suppressed gets no label from pull_umls(), so write_umls_ids() should
    leave it out rather than make it a clique with no name (#70), while keeping the CUIs that have a label."""
    (rrf / "MRSTY.RRF").write_text(MRSTY + BASAL_INSULIN_MRSTY)
    (rrf / "MRCONSO.RRF").write_text(MRCONSO + BASAL_INSULIN_MRCONSO)
    pull_umls(
        str(rrf / "MRCONSO.RRF"),
        str(rrf / "labels"),
        str(rrf / "synonyms"),
        str(rrf / "snomed_labels"),
        str(rrf / "snomed_synonyms"),
    )
    assert "UMLS:C0650607" not in (rrf / "labels").read_text()

    out = rrf / "UMLS"
    umls.write_umls_ids(str(rrf / "MRSTY.RRF"), PROTEIN_MAP, str(out), umls_labels=str(rrf / "labels"))
    assert read_ids(out) == {"UMLS:C0000608": PROTEIN, "UMLS:C0000005": PROTEIN}


@pytest.mark.unit
def test_cui_without_label_is_left_out_even_when_owned(rrf):
    """MeSH ownership only adds CUIs with a usable MSH atom, so it never adds one without a label; but the label
    check runs after it, so even an ownership file that names such a CUI can't put it back."""
    (rrf / "MRSTY.RRF").write_text(MRSTY + BASAL_INSULIN_MRSTY)
    (rrf / "own").write_text("UMLS:C0650607\ttaxon\tMESH:D007328\tbiolink:Protein\n")
    assert run(rrf, TAXON_MAP, str(rrf / "own"), "taxon") == {"UMLS:C0242726": ORGANISM_TAXON}


# PIPELINE WRAPPERS

# C0000722 "Abbreviated Injury Scale": T170 Intellectual Product, which no pipeline selects by semantic type.
UNSELECTED_MRSTY = "C0000722|T170|A2.4|Intellectual Product|AT17737160||\n"


@pytest.mark.unit
@pytest.mark.parametrize(
    "pipeline,write",
    [
        (
            "anatomy",
            lambda mrsty, out, own, badumls, labels: anatomy.write_umls_ids(mrsty, out, **labels, mesh_ownership=own),
        ),
        (
            "chemicals",
            lambda mrsty, out, own, badumls, labels: chemicals.write_umls_ids(mrsty, out, **labels, mesh_ownership=own),
        ),
        (
            "disease",
            lambda mrsty, out, own, badumls, labels: diseasephenotype.write_umls_ids(
                mrsty, out, badumls, **labels, mesh_ownership=own
            ),
        ),
        (
            "protein",
            lambda mrsty, out, own, badumls, labels: protein.write_umls_ids(mrsty, out, **labels, mesh_ownership=own),
        ),
        (
            "taxon",
            lambda mrsty, out, own, badumls, labels: taxon.write_umls_ids(mrsty, out, **labels, mesh_ownership=own),
        ),
    ],
)
def test_each_mesh_owning_wrapper_applies_ownership_under_its_config_name(tmp_path, pipeline, write):
    """Each MeSH-owning pipeline's write_umls_ids() should add a CUI the ownership file gives to its
    ``umls_mesh_owning_pipelines`` name. A wrapper passing a different name would silently treat its own CUIs
    as another pipeline's and drop them."""
    assert pipeline in get_config()["umls_mesh_owning_pipelines"]
    (tmp_path / "MRSTY.RRF").write_text(UNSELECTED_MRSTY)
    (tmp_path / "badumls").write_text("#nothing blocked\n")
    (tmp_path / "own").write_text(f"UMLS:C0000722\t{pipeline}\tMESH:D015998\tbiolink:Thing\n")
    labels = {"umls_labels": write_labels(tmp_path, ["UMLS:C0000722"])}
    write(str(tmp_path / "MRSTY.RRF"), str(tmp_path / "UMLS"), str(tmp_path / "own"), str(tmp_path / "badumls"), labels)
    assert read_ids(tmp_path / "UMLS") == {"UMLS:C0000722": "biolink:Thing"}


# PIPELINES WITHOUT MESH (gene and process)

# C0004372 "Autolysis": T043 Cell Function, which the process pipeline selects, but its descriptor D001329 is in
# MeSH's C23 tree, which the disease pipeline claims.
PROCESS_MRSTY = "C0004372|T043|B2.2.1.1.3|Cell Function|AT265805073||\n"
PROCESS_MRCONSO = "C0004372|ENG|P|L0004372|PF|S0016981|Y|A0028052||M0001990|D001329|MSH|MH|D001329|Autolysis|0|N||\n"

# C1413234 "CD68 gene": T028 Gene or Genome, which the gene pipeline selects, but UMLS also gives it the MeSH
# descriptor D000097382, which the protein pipeline claims.
GENE_MRSTY = "C1413234|T028|A1.2.3.5|Gene or Genome|AT40051042||\n"
GENE_MRCONSO = (
    "C1413234|ENG|P|L5135306|PF|S5868440|N|A20787987||HGNC:1693||HGNC|MTH_ACR|HGNC:1693|CD68 gene|0|N||\n"
    "C1413234|ENG|S|L6387821|PF|S22528022|Y|A35665631||M000763930|D000097382|MSH|MH|D000097382|CD68 Molecule|0|N||\n"
)


@pytest.mark.unit
def test_gene_cui_is_not_given_to_the_descriptors_owner(tmp_path):
    """Gene concords UMLS only to HGNC, so C1413234 "CD68 gene" drags no descriptor: with the gene pipeline's
    ids/UMLS passed to the ownership rule, protein should not add it although it alone claims D000097382, and
    gene's own output should be unchanged."""
    (tmp_path / "MRSTY.RRF").write_text(GENE_MRSTY)
    (tmp_path / "MRCONSO.RRF").write_text(GENE_MRCONSO)
    gene.write_umls_ids(str(tmp_path / "MRCONSO.RRF"), str(tmp_path / "MRSTY.RRF"), str(tmp_path / "gene_UMLS"))
    assert read_ids(tmp_path / "gene_UMLS") == {"UMLS:C1413234": "biolink:Gene"}

    claims = {"protein": [("MESH:D000097382", PROTEIN)]}
    assert umls.read_mesh_ownership(ownership(tmp_path, claims, non_mesh_cuis=["UMLS:C1413234"])) == {}
    # Without the gene pipeline's CUIs, protein would own C1413234 and add it: the duplicate this prevents.
    assert umls.read_mesh_ownership(ownership(tmp_path, claims)) == {
        "UMLS:C1413234": ("protein", "MESH:D000097382", PROTEIN)
    }


# C0017338 "ARAC gene": T028 Gene or Genome, with one of its nine English atoms, an obsolete (SUPPRESS=O) SNOMED CT
# atom. In UMLS 2026AA every gene CUI has a usable atom, so this subset stands in for one that has none.
SUPPRESSED_GENE_MRSTY = "C0017338|T028|A1.2.3.5|Gene or Genome|AT17632144||\n"
SUPPRESSED_GENE_MRCONSO = "C0017338|ENG|S|L2846719|PF|S3194162|Y|A4964973|793544019|55226005||SNOMEDCT_US|OF|55226005|ARAC gene (function)|9|O||\n"


@pytest.mark.unit
def test_gene_cui_with_only_suppressed_atoms_is_left_out(tmp_path):
    """The gene pipeline reads MRCONSO itself rather than the labels file, and should leave out a CUI with no
    English, unsuppressed atom just as umls.write_umls_ids() does (#70)."""
    (tmp_path / "MRSTY.RRF").write_text(GENE_MRSTY + SUPPRESSED_GENE_MRSTY)
    (tmp_path / "MRCONSO.RRF").write_text(GENE_MRCONSO + SUPPRESSED_GENE_MRCONSO)
    gene.write_umls_ids(str(tmp_path / "MRCONSO.RRF"), str(tmp_path / "MRSTY.RRF"), str(tmp_path / "gene_UMLS"))
    assert read_ids(tmp_path / "gene_UMLS") == {"UMLS:C1413234": "biolink:Gene"}


@pytest.mark.unit
def test_process_cui_is_not_given_to_the_descriptors_owner(tmp_path):
    """Process concords UMLS only to GO, so C0004372 "Autolysis" should not go to disease, the sole claimant of
    D001329, once the process pipeline's CUIs are passed to the ownership rule."""
    (tmp_path / "MRSTY.RRF").write_text(PROCESS_MRSTY)
    (tmp_path / "MRCONSO.RRF").write_text(PROCESS_MRCONSO)
    processactivitypathway.write_umls_ids(
        str(tmp_path / "MRSTY.RRF"),
        str(tmp_path / "process_UMLS"),
        umls_labels=write_labels(tmp_path, ["UMLS:C0004372"]),
    )
    assert read_ids(tmp_path / "process_UMLS") == {"UMLS:C0004372": "biolink:BiologicalProcess"}

    claims = {"disease": [("MESH:D001329", "biolink:PhenotypicFeature")]}
    assert umls.read_mesh_ownership(ownership(tmp_path, claims, non_mesh_cuis=["UMLS:C0004372"])) == {}


# CONCORDS THAT NAME A CUI ANOTHER PIPELINE OWNS


@pytest.mark.unit
def test_read_cuis_owned_elsewhere(tmp_path):
    """Only CUIs owned by a pipeline other than the one asking should be returned, and no file means none."""
    (tmp_path / "own").write_text(
        f"UMLS:C1\tanatomy\tMESH:D1\t{ANATOMICAL_ENTITY}\nUMLS:C2\tchemicals\tMESH:D2\t{CHEMICAL_ENTITY}\n"
    )
    assert umls.read_cuis_owned_elsewhere(str(tmp_path / "own"), "anatomy") == {"UMLS:C2"}
    assert umls.read_cuis_owned_elsewhere(None, "anatomy") == frozenset()


@pytest.mark.unit
def test_skip_pairs_owned_elsewhere_drops_a_pair_naming_an_owned_cui_on_either_side():
    """Should drop a pair whose subject or object is owned elsewhere, and yield the rest in order, as the same objects."""
    owned = frozenset({"UMLS:C2"})
    pairs = [("MESH:D1", "UMLS:C1"), ("UMLS:C2", "MESH:D2"), ("MESH:D3", "UMLS:C2"), ("MESH:D4", "UMLS:C4")]
    kept = list(umls.skip_pairs_owned_elsewhere(pairs, owned))
    assert kept == [pairs[0], pairs[3]]
    assert kept[0] is pairs[0] and kept[1] is pairs[3]
    assert umls.names_cui_owned_elsewhere("UMLS:C2", "MESH:D2", owned)
    assert not umls.names_cui_owned_elsewhere("MESH:D1", "UMLS:C1", owned)


@pytest.mark.unit
def test_skip_pairs_owned_elsewhere_is_lazy():
    """Should consume its input only as it is iterated, so a streamed concord is never held whole."""
    consumed = []

    def source():
        for pair in [("A:1", "B:1"), ("A:2", "B:2")]:
            consumed.append(pair)
            yield pair

    filtered = umls.skip_pairs_owned_elsewhere(source(), frozenset())
    assert consumed == []
    next(filtered)
    assert consumed == [("A:1", "B:1")]


@pytest.mark.unit
@pytest.mark.parametrize(
    "pipeline,compute",
    [
        ("anatomy", lambda c, i, own: anatomy.compute_cliques_for_impact_report(c, i, badxrefs="", mesh_ownership=own)),
        ("chemical_role", lambda c, i, own: chemical_role.compute_cliques_for_impact_report(c, i, mesh_ownership=own)),
        (
            "disease",
            lambda c, i, own: diseasephenotype.compute_cliques_for_impact_report(c, i, badxrefs={}, mesh_ownership=own),
        ),
    ],
)
def test_clique_build_skips_concord_pairs_naming_a_cui_owned_elsewhere(tmp_path, pipeline, compute):
    """A MONDO-style xref concord naming a CUI that chemicals owns would put the CUI into this pipeline's
    compendium as well as chemicals'. The clique build should skip that pair, and keep it without an ownership
    file."""
    (tmp_path / "ids").write_text("")
    (tmp_path / "MONDO").write_text("MONDO:0000001\teq\tUMLS:C0000608\nMONDO:0000001\teq\tUMLS:C0242726\n")
    (tmp_path / "own").write_text(f"UMLS:C0000608\tchemicals\tMESH:D015119\t{CHEMICAL_ENTITY}\n")
    concords, ids = [str(tmp_path / "MONDO")], [str(tmp_path / "ids")]

    dicts, _ = compute(concords, ids, str(tmp_path / "own"))
    assert "UMLS:C0000608" not in dicts
    assert dicts["MONDO:0000001"] == {"MONDO:0000001", "UMLS:C0242726"}
    dicts, _ = compute(concords, ids, None)
    assert "UMLS:C0000608" in dicts["MONDO:0000001"]


# GO ATOMS

# GO:0045943: the GO preferred term is in C1158785, but UMLS files two GO entry terms in CUIs of their own.
GO_0045943_ROWS = [
    "C1158785|ENG|P|L14795212|PF|S17987359|Y|A29357458|||GO:0045943|GO|PT|GO:0045943|positive regulation of transcription by RNA polymerase I|0|N||",
    "C1158785|ENG|S|L7626341|PF|S8824971|Y|A14275353|||GO:0045943|GO|SY|GO:0045943|up regulation of transcription from RNA polymerase I promoter|0|N||",
    "C2249862|ENG|P|L7623555|PF|S8799511|Y|A14238390|||GO:0045943|GO|ET|GO:0045943|activation of transcription from RNA polymerase I promoter|0|N||",
    "C2249863|ENG|P|L7626064|PF|S8822535|Y|A14254123|||GO:0045943|GO|ET|GO:0045943|stimulation of transcription from RNA polymerase I promoter|0|N||",
]

# C0039066 "Synaptonemal Complex": a MeSH heading, the GO preferred term, and NLM's MTH_PT for the same GO term.
C0039066_ROWS = [
    "C0039066|ENG|P|L0039066|PF|S0090147|Y|A0121905||M0020953|D013573|MSH|MH|D013573|Synaptonemal Complex|0|N||",
    "C0039066|ENG|P|L0039066|VC|S0529288|Y|A11625145|||GO:0000795|GO|PT|GO:0000795|synaptonemal complex|0|N||",
    "C0039066|ENG|S|L2486743|PF|S2937409|Y|A11600478|||GO:0000795|GO|MTH_PT|GO:0000795|synaptonemal complex location|0|N||",
]

# C0001811: an obsolete GO term, suppressed (SUPPRESS=O) in MRCONSO.
C0001811_ROWS = [
    "C0001811|ENG|S|L18742642|PF|S22463947|Y|A35572697|||GO:0007568|GO|OP|GO:0007568|obsolete aging|0|O||",
]

# C1152464 "cardiolipin synthase activity" (GO:0008808): UMLS also files entry terms of GO:0043337 and GO:0090483
# under it.
C1152464_ROWS = [
    "C1152464|ENG|P|L2429595|PF|S2865956|N|A11601962|||GO:0008808|GO|PT|GO:0008808|cardiolipin synthase activity|0|N||",
    "C1152464|ENG|P|L2429595|PF|S2865956|Y|A2499852||||MTH|PN|NOCODE|cardiolipin synthase activity|0|N||",
    "C1152464|ENG|S|L0054788|PF|S0141413|Y|A14253754|||GO:0043337|GO|ET|GO:0043337|cardiolipin synthetase|0|N||",
    "C1152464|ENG|S|L0289386|PF|S0416199|N|A21210960|||GO:0090483|GO|ET|GO:0090483|cardiolipin synthase|0|N||",
    "C1152464|ENG|S|L0289386|PF|S0416199|Y|A14243241|||GO:0043337|GO|ET|GO:0043337|cardiolipin synthase|0|N||",
    "C1152464|ENG|S|L2430485|PF|S2866460|Y|A14251799|||GO:0008808|GO|SY|GO:0008808|diphosphatidylglycerol synthase activity|0|N||",
    "C1152464|ENG|S|L5820893|PF|S6672146|Y|A14251798|||GO:0008808|GO|ET|GO:0008808|cardiolipin synthetase activity|0|N||",
]


def write_mrconso(tmp_path, rows):
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text("".join(row + "\n" for row in rows))
    return str(mrconso)


# BUILD_SETS


@pytest.mark.unit
def test_build_sets_go_term_type_restriction(tmp_path):
    """With GO restricted to GO_PREFERRED_TTYS, only the CUI holding a GO term's PT or MTH_PT should map to it; by
    default, every non-suppressed GO atom should map, and suppressed atoms should never map."""
    mrconso = write_mrconso(tmp_path, GO_0045943_ROWS + C0039066_ROWS + C0001811_ROWS)
    idfile = tmp_path / "ids"
    cuis = ["C1158785", "C2249862", "C2249863", "C0039066", "C0001811"]
    idfile.write_text("".join(f"UMLS:{cui}\t{BIOLOGICAL_PROCESS}\n" for cui in cuis))
    outfile = str(tmp_path / "concord")
    other_prefixes = {"GO": "GO", "MSH": "MESH"}

    build_sets(
        mrconso,
        str(idfile),
        outfile,
        other_prefixes,
        acceptable_ttys={**DEFAULT_ACCEPTABLE_TTYS, "GO": GO_PREFERRED_TTYS},
    )
    assert {tuple(row) for row in assert_concordance_file_valid(outfile)} == {
        ("UMLS:C1158785", "eq", "GO:0045943"),
        ("UMLS:C0039066", "eq", "GO:0000795"),
        ("UMLS:C0039066", "eq", "MESH:D013573"),
    }

    # The default (as used for anatomy) takes every GO atom. C0001811's OP atom is only dropped here by the
    # SUPPRESS check, since OP is not a restricted term type.
    build_sets(mrconso, str(idfile), outfile, other_prefixes)
    assert {tuple(row) for row in assert_concordance_file_valid(outfile)} == {
        ("UMLS:C1158785", "eq", "GO:0045943"),
        ("UMLS:C2249862", "eq", "GO:0045943"),
        ("UMLS:C2249863", "eq", "GO:0045943"),
        ("UMLS:C0039066", "eq", "GO:0000795"),
        ("UMLS:C0039066", "eq", "MESH:D013573"),
    }


@pytest.mark.unit
def test_build_sets_metadata_names_only_non_default_term_types(tmp_path):
    """The concord metadata should name a term-type restriction only when it differs from DEFAULT_ACCEPTABLE_TTYS, so
    pipelines on the defaults keep the description they had before acceptable_ttys existed."""
    mrconso = write_mrconso(tmp_path, GO_0045943_ROWS)
    idfile = tmp_path / "ids"
    idfile.write_text(f"UMLS:C1158785\t{BIOLOGICAL_PROCESS}\n")

    def description(**kwargs):
        metadata = tmp_path / "metadata.yaml"
        build_sets(
            mrconso,
            str(idfile),
            str(tmp_path / "concord"),
            {"GO": "GO"},
            provenance_metadata_yaml=str(metadata),
            **kwargs,
        )
        return yaml.safe_load(metadata.read_text())["description"]

    assert "term types" not in description()
    assert "term types" not in description(acceptable_ttys=dict(DEFAULT_ACCEPTABLE_TTYS))
    restricted = description(acceptable_ttys={**DEFAULT_ACCEPTABLE_TTYS, "GO": GO_PREFERRED_TTYS})
    assert f"taking only these term types from these sources: {{'GO': {sorted(GO_PREFERRED_TTYS)}}}" in restricted
    assert "MSH" not in restricted


@pytest.mark.unit
def test_default_acceptable_ttys_cannot_be_changed_in_place():
    """build_sets() uses DEFAULT_ACCEPTABLE_TTYS as its default, so neither the mapping nor its sets may be mutable:
    a change made by one caller would otherwise leak into every later build_sets() call."""
    with pytest.raises(TypeError):
        DEFAULT_ACCEPTABLE_TTYS["GO"] = GO_PREFERRED_TTYS
    with pytest.raises(AttributeError):
        DEFAULT_ACCEPTABLE_TTYS["MSH"].add("ET")
    with pytest.raises(AttributeError):
        GO_PREFERRED_TTYS.add("SY")


# PULL_UMLS


@pytest.mark.unit
def test_pull_umls_skips_go_atoms_of_other_go_terms(tmp_path, monkeypatch):
    """A CUI's GO atoms should become synonyms only when they carry one of the CUI's own GO preferred-term codes;
    a CUI with no GO preferred term (C2249862) should keep all of its GO atoms. Each CUI's synonyms should be written
    in sorted order, and pull_umls() should find input_data/umls_precedence.txt from any working directory."""
    monkeypatch.chdir(tmp_path)
    mrconso = write_mrconso(tmp_path, C1152464_ROWS + GO_0045943_ROWS[2:3])

    labels_file, synonyms_file = str(tmp_path / "UMLS_labels"), str(tmp_path / "UMLS_synonyms")
    pull_umls(
        mrconso, labels_file, synonyms_file, str(tmp_path / "SNOMEDCT_labels"), str(tmp_path / "SNOMEDCT_synonyms")
    )

    labels = {tuple(row) for row in assert_labels_file_valid(labels_file)}
    assert labels == {
        ("UMLS:C1152464", "cardiolipin synthase activity"),
        ("UMLS:C2249862", "activation of transcription from RNA polymerase I promoter"),
    }
    synonyms = [(curie, synonym) for curie, _, synonym in assert_synonyms_file_valid(synonyms_file)]
    assert synonyms == [
        ("UMLS:C1152464", "cardiolipin synthase activity"),
        ("UMLS:C1152464", "cardiolipin synthetase activity"),
        ("UMLS:C1152464", "diphosphatidylglycerol synthase activity"),
        ("UMLS:C2249862", "activation of transcription from RNA polymerase I promoter"),
    ]


# MESH RECORDS WITH AN NCBI TAXON REGISTRY NUMBER (#1240)

# C000626778 "maize chlorotic mottle virus" is an SCR_Chemical record with RegistryNumber txid12138 in supp2026.gz;
# D000068877 "Imatinib Mesylate" has UNII 8A1O1M485B (both also in tests/data/mesh/).
MAIZE_VIRUS = "MESH:C000626778"
IMATINIB = "MESH:D000068877"


def ownership_with_registry(rrf, mesh_ids_by_pipeline):
    """Like ownership(), but passing a registry in which MAIZE_VIRUS has an NCBI Taxon registry number."""
    registry = rrf / "registry.tsv"
    registry.write_text(f"{MAIZE_VIRUS}\ttxid12138\n{IMATINIB}\t8A1O1M485B\n")
    path = rrf / "mesh_ownership.tsv"
    umls.write_mesh_ownership(
        str(rrf / "MRCONSO.RRF"),
        {pipeline: mesh_ids(rrf, pipeline, rows) for pipeline, rows in mesh_ids_by_pipeline.items()},
        str(path),
        mesh_registry=str(registry),
    )
    return str(path)


@pytest.mark.unit
def test_ownership_gives_taxon_its_ncbitaxon_mesh_records(rrf):
    """A MeSH record with an NCBI Taxon registry number should be owned by taxon in the ownership file, so every
    other pipeline's compendium build skips a concord pair naming it (e.g. chemicals' PUBCHEM_MESH, which matches
    MeSH labels without reading chemicals/ids/MESH) and taxon's keeps it."""
    path = ownership_with_registry(
        rrf, {"chemicals": [(IMATINIB, CHEMICAL_ENTITY)], "taxon": [(MAIZE_VIRUS, ORGANISM_TAXON)]}
    )
    assert umls.read_mesh_ownership(path)[MAIZE_VIRUS] == ("taxon", MAIZE_VIRUS, ORGANISM_TAXON)
    assert MAIZE_VIRUS in umls.read_cuis_owned_elsewhere(path, "chemicals")
    assert MAIZE_VIRUS not in umls.read_cuis_owned_elsewhere(path, "taxon")
    assert IMATINIB not in umls.read_cuis_owned_elsewhere(path, "taxon")


@pytest.mark.unit
@pytest.mark.parametrize(
    "mesh_ids_by_pipeline,message",
    [
        pytest.param(
            {"chemicals": [(MAIZE_VIRUS, CHEMICAL_ENTITY)], "taxon": [(MAIZE_VIRUS, ORGANISM_TAXON)]},
            f"chemicals's .* claims 1 \\(e.g. {MAIZE_VIRUS}\\)",
            id="another-pipeline-claims-one",
        ),
        pytest.param(
            {"chemicals": [], "taxon": []}, f"taxon's .* lacks 1 \\(e.g. {MAIZE_VIRUS}\\)", id="taxon-lacks-one"
        ),
    ],
)
def test_ownership_raises_when_ids_files_disagree_about_ncbitaxon_records(rrf, mesh_ids_by_pipeline, message):
    """mesh.write_ids() puts every NCBI Taxon record in taxon's ids/MESH and no other; ids files that disagree
    would put a MeSH ID in two compendia, so the ownership rule should fail before any compendium is built."""
    with pytest.raises(ValueError, match=message):
        ownership_with_registry(rrf, mesh_ids_by_pipeline)


@pytest.mark.unit
def test_mesh_rows_never_reach_an_ids_umls_file(rrf):
    """apply_mesh_ownership() should ignore a MeSH record's own ownership row: taxon must not gain MESH:C000626778
    as a UMLS identifier, and no other pipeline loses anything for it."""
    path = ownership_with_registry(rrf, {"taxon": [(MAIZE_VIRUS, ORGANISM_TAXON)]})
    assert MAIZE_VIRUS not in run(rrf, TAXON_MAP, path, "taxon")


# IDENTIFIERS OWNED OUTRIGHT (chemical role's ChEBI and MeSH roles)

ANTIDEPRESSIVE_AGENTS = "MESH:D000928"  # a D27-only descriptor
ANTIDEPRESSANT = "CHEBI:35469"  # its ChEBI role


def ownership_with_outright(rrf, mesh_ids_by_pipeline, outright_rows):
    """Write an ownership file in which chemical role owns ``outright_rows`` (CURIE, type) outright."""
    files = {pipeline: mesh_ids(rrf, pipeline, rows) for pipeline, rows in mesh_ids_by_pipeline.items()}
    path = rrf / "mesh_ownership.tsv"
    umls.write_mesh_ownership(
        str(rrf / "MRCONSO.RRF"),
        files,
        str(path),
        owned_ids_files_by_pipeline={"chemical_role": [mesh_ids(rrf, "outright", outright_rows)]},
    )
    return str(path)


@pytest.mark.unit
def test_ids_owned_outright_are_skipped_by_every_other_pipeline(rrf):
    """A ChEBI or MeSH role should be owned by chemical role, so chemicals' clique build skips a Wikidata pair
    naming one (MESH:D000928 "Antidepressive Agents" <-> CHEBI:35469 "antidepressant") and chemical role's keeps it."""
    path = ownership_with_outright(
        rrf,
        {"chemical_role": [(ANTIDEPRESSIVE_AGENTS, CHEMICAL_ROLE)], "chemicals": []},
        [(ANTIDEPRESSIVE_AGENTS, CHEMICAL_ROLE), (ANTIDEPRESSANT, CHEMICAL_ROLE)],
    )
    assert umls.read_mesh_ownership(path)[ANTIDEPRESSANT] == ("chemical_role", ANTIDEPRESSANT, CHEMICAL_ROLE)
    assert {ANTIDEPRESSIVE_AGENTS, ANTIDEPRESSANT} <= umls.read_cuis_owned_elsewhere(path, "chemicals")
    assert not {ANTIDEPRESSIVE_AGENTS, ANTIDEPRESSANT} & umls.read_cuis_owned_elsewhere(path, "chemical_role")


@pytest.mark.unit
def test_ids_owned_outright_never_reach_an_ids_umls_file(rrf):
    """apply_mesh_ownership() should ignore a non-UMLS ownership row: chemical role must not gain CHEBI:35469 as
    a UMLS identifier."""
    path = ownership_with_outright(rrf, {"chemical_role": []}, [(ANTIDEPRESSANT, CHEMICAL_ROLE)])
    assert run(rrf, {}, path, "chemical_role") == {}


@pytest.mark.unit
def test_ownership_raises_when_another_ids_mesh_has_an_outright_id(rrf):
    """A MeSH role in another pipeline's ids/MESH would be in two compendia; tree_numbers.py's yield_shared
    should make that impossible, so the ownership rule should fail if it happens."""
    with pytest.raises(ValueError, match=f"chemicals's .* claims 1 \\(e.g. {ANTIDEPRESSIVE_AGENTS}\\)"):
        ownership_with_outright(
            rrf,
            {"chemical_role": [], "chemicals": [(ANTIDEPRESSIVE_AGENTS, CHEMICAL_ENTITY)]},
            [(ANTIDEPRESSIVE_AGENTS, CHEMICAL_ROLE)],
        )


@pytest.mark.unit
def test_an_outright_cui_row_is_dropped_by_every_other_pipeline(rrf):
    """A CUI in chemical role's ids/UMLS is owned outright, so chemicals drops it even though its semantic types
    (T121 Pharmacologic Substance) select it, and a clique build elsewhere skips a pair naming it."""
    path = ownership_with_outright(rrf, {"chemicals": []}, [("UMLS:C0000608", CHEMICAL_ROLE)])
    pharmacologic_substance = {"A1.4.1.1.1": CHEMICAL_ENTITY}
    assert "UMLS:C0000608" in run(rrf, pharmacologic_substance, None, None)
    assert "UMLS:C0000608" not in run(rrf, pharmacologic_substance, path, "chemicals")
    assert "UMLS:C0000608" in umls.read_cuis_owned_elsewhere(path, "anatomy")


@pytest.mark.unit
def test_ownership_raises_when_gene_or_process_selects_an_outright_cui(rrf):
    """Gene and process never apply ownership, so a CUI chemical role owns outright that one of them also selects
    would be in two compendia. No such CUI is in UMLS 2026AA; this one is constructed."""
    process_ids = rrf / "process_UMLS"
    process_ids.write_text("UMLS:C0000608\tbiolink:BiologicalProcess\n")
    with pytest.raises(ValueError, match="also in gene's or process's ids/UMLS.*UMLS:C0000608"):
        umls.write_mesh_ownership(
            str(rrf / "MRCONSO.RRF"),
            {"chemicals": mesh_ids(rrf, "chemicals", [])},
            str(rrf / "mesh_ownership.tsv"),
            non_mesh_umls_ids_files=[str(process_ids)],
            owned_ids_files_by_pipeline={
                "chemical_role": [mesh_ids(rrf, "outright", [("UMLS:C0000608", CHEMICAL_ROLE)])]
            },
        )


# CUIS MESH PUTS ON CHEMICAL ROLE DESCRIPTORS


def _mrconso_row(cui, lang, sab, code, suppress="N", tty="MH"):
    """Build a synthetic 18-column MRCONSO.RRF row; only the columns these functions read are set."""
    cols = [""] * 18
    cols[0], cols[1], cols[11], cols[12], cols[13], cols[16] = cui, lang, sab, tty, code, suppress
    return "|".join(cols) + "\n"


@pytest.mark.unit
def test_get_cuis_mapped_only_to_mesh(tmp_path):
    """Only CUIs whose usable MSH atoms, entry terms included, are all in the given MeSH set should be returned."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(
        "".join(
            [
                # Every MSH atom is a role descriptor -> returned.
                _mrconso_row("C9000001", "ENG", "MSH", "D000001"),
                _mrconso_row("C9000001", "ENG", "RXNORM", "12345"),
                # One MSH atom is outside the set -> not returned.
                _mrconso_row("C9000002", "ENG", "MSH", "D000001"),
                _mrconso_row("C9000002", "ENG", "MSH", "D000002"),
                # An SCR atom outside the set -> not returned.
                _mrconso_row("C9000003", "ENG", "MSH", "D000001"),
                _mrconso_row("C9000003", "ENG", "MSH", "C000003", tty="NM"),
                # No MSH atoms at all -> not returned.
                _mrconso_row("C9000004", "ENG", "RXNORM", "67890"),
                # The out-of-set atom is suppressed or non-English, so it is ignored -> returned.
                _mrconso_row("C9000005", "ENG", "MSH", "D000001"),
                _mrconso_row("C9000005", "ENG", "MSH", "D000002", suppress="O"),
                _mrconso_row("C9000005", "FRE", "MSH", "D000002"),
                # Entry-term atoms only, on a role descriptor -> returned.
                _mrconso_row("C9000006", "ENG", "MSH", "D000001", tty="ET"),
            ]
        )
    )
    assert umls.get_cuis_mapped_only_to_mesh(str(mrconso), {"MESH:D000001"}) == {"C9000001", "C9000005", "C9000006"}


@pytest.mark.unit
def test_chemical_role_takes_substance_typed_cuis_on_its_descriptors(tmp_path):
    """Chemical role's UMLS ids should be the substance-typed CUIs whose MSH atoms are all on its MeSH ids, with a
    protein-typed one only if it is a main heading and not in PROTEIN_CLASS_CUIS; chemicals should leave out every CUI whose MSH atoms are all on them, whatever its semantic type."""
    mesh_ids = tmp_path / "MESH"
    mesh_ids.write_text(f"MESH:D000001\t{CHEMICAL_ROLE}\n")
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(
        _mrconso_row("C9000001", "ENG", "MSH", "D000001")  # role, Pharmacologic Substance -> kept
        + _mrconso_row("C9000002", "ENG", "MSH", "D000001")  # also on a non-role descriptor -> not a role
        + _mrconso_row("C9000002", "ENG", "MSH", "D000002")
        + _mrconso_row("C9000003", "ENG", "MSH", "D000001")  # role, but a Physiologic Function -> not a role
        + _mrconso_row("C9000004", "ENG", "MSH", "D000001", tty="ET")  # also a protein, entry term -> not a role
        + _mrconso_row("C9000006", "ENG", "MSH", "D000001")  # also a protein, but the main heading -> kept
        + _mrconso_row("C0018909", "ENG", "MSH", "D000001")  # main heading in PROTEIN_CLASS_CUIS -> not a role
        + _mrconso_row("C9000005", "ENG", "MSH", "D000001", tty="ET")  # entry term only, Organic Chemical -> kept
    )
    # Synthetic MRSTY.RRF rows (CUI|TUI|STN|STY|ATUI|CVF|) using the real semantic type tree numbers.
    mrsty = tmp_path / "MRSTY.RRF"
    mrsty.write_text(
        "C9000001|T121|A1.4.1.1.1|Pharmacologic Substance|AT1|256|\n"
        "C9000002|T121|A1.4.1.1.1|Pharmacologic Substance|AT2|256|\n"
        "C9000003|T039|B2.2.1.2|Physiologic Function|AT3|256|\n"
        "C9000004|T121|A1.4.1.1.1|Pharmacologic Substance|AT4|256|\n"
        "C9000004|T116|A1.4.1.2.1.7|Amino Acid, Peptide, or Protein|AT5|256|\n"
        "C9000005|T109|A1.4.1.2.1|Organic Chemical|AT6|256|\n"
        "C9000006|T121|A1.4.1.1.1|Pharmacologic Substance|AT7|256|\n"
        "C9000006|T116|A1.4.1.2.1.7|Amino Acid, Peptide, or Protein|AT8|256|\n"
        "C0018909|T116|A1.4.1.2.1.7|Amino Acid, Peptide, or Protein|AT9|256|\n"
    )
    outfile = tmp_path / "role_UMLS"
    chemical_role.write_umls_ids(str(mrconso), str(mrsty), str(mesh_ids), str(outfile))
    assert read_ids(outfile) == {f"UMLS:C900000{n}": CHEMICAL_ROLE for n in (1, 5, 6)}

    chem_out = tmp_path / "chem_UMLS"
    labels = write_labels(tmp_path, ["UMLS:C9000005"])
    chemicals.write_umls_ids(
        str(mrsty), str(chem_out), umls_labels=labels, mrconso=str(mrconso), chemical_role_mesh_ids=str(mesh_ids)
    )
    # Chemicals' semantic types select only C9000005 (Organic Chemical), and its MeSH atoms are all on the role
    # descriptor, so it is left out; without the role descriptors it is kept.
    assert read_ids(chem_out) == {}
    chemicals.write_umls_ids(str(mrsty), str(chem_out), umls_labels=labels)
    assert read_ids(chem_out) == {"UMLS:C9000005": CHEMICAL_ENTITY}


@pytest.mark.unit
def test_chemical_role_takes_a_named_descriptors_main_heading_whatever_its_type(tmp_path):
    """UMLS:C0005516 "Biomarkers" is a Clinical Attribute, not a substance, but MESH:D015415 is a role by name, so its main
    heading should follow it. An entry term of that descriptor, and the main heading of a role descriptor that is not
    named (a Physiologic Function here), should still need a substance type."""
    mesh_ids = tmp_path / "MESH"
    mesh_ids.write_text(f"MESH:D015415\t{CHEMICAL_ROLE}\nMESH:D000001\t{CHEMICAL_ROLE}\n")
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(
        _mrconso_row("C0005516", "ENG", "MSH", "D015415")
        + _mrconso_row("C9000001", "ENG", "MSH", "D015415", tty="ET")
        + _mrconso_row("C9000002", "ENG", "MSH", "D000001")
    )
    mrsty = tmp_path / "MRSTY.RRF"
    mrsty.write_text(
        "C0005516|T201|A2.3.1|Clinical Attribute|AT121452549||\n"  # verbatim from UMLS 2026AA
        "C9000001|T201|A2.3.1|Clinical Attribute|AT1||\n"
        "C9000002|T039|B2.2.1.2|Physiologic Function|AT2||\n"
    )
    outfile = tmp_path / "role_UMLS"
    chemical_role.write_umls_ids(str(mrconso), str(mrsty), str(mesh_ids), str(outfile))
    assert read_ids(outfile) == {"UMLS:C0005516": CHEMICAL_ROLE}


# MEDDRA FOLLOWS ITS CUI (#1169)

# The MDR atoms of two T033 "Finding" CUIs, copied verbatim from UMLS 2026AA MRCONSO: C0852908 "Drug ineffective"
# (two codes, each with a PT and an LLT atom) and C0085639 "Falls" (three codes). Then C0000737's suppressed (O) OL
# atom for 10000039 "Abd. pain", which check_mrconso_line() drops.
FOLLOWER_MRCONSO = (
    "C0852908|ENG|P|L1378428|PF|S1636461|N|A25701480|||10013709|MDR|LLT|10013709|Drug ineffective|3|N||\n"
    "C0852908|ENG|P|L1378428|PF|S1636461|Y|A1596635|||10013709|MDR|PT|10013709|Drug ineffective|3|N||\n"
    "C0852908|ENG|S|L18257239|PF|S21940876|N|A35788245|||10087930|MDR|LLT|10087930|Lack of concomitant drug effect|3|N||\n"
    "C0852908|ENG|S|L18257239|PF|S21940876|Y|A35789411|||10087930|MDR|PT|10087930|Lack of concomitant drug effect|3|N||\n"
    "C0085639|ENG|P|L0085163|VO|S0001737|N|A0004512|||10016173|MDR|PT|10016173|Fall|3|N||\n"
    "C0085639|ENG|P|L0085163|VO|S0001737|N|A25710085|||10016173|MDR|LLT|10016173|Fall|3|N||\n"
    "C0085639|ENG|P|L0085163|VO|S0372190|Y|A25734980|||10016173|MDR|LLT|10016177|Falling|3|N||\n"
    "C0085639|ENG|S|L1016910|PF|S1636361|Y|A25701755|||10016173|MDR|LLT|10016178|Falling down|3|N||\n"
    "C0000737|ENG|S|L1366088|PF|S1616696|Y|A10926383|||10000081|MDR|OL|10000039|Abd. pain|3|O||\n"
)


@pytest.mark.unit
def test_read_follower_codes_maps_each_meddra_code_to_its_cui(tmp_path):
    """read_follower_codes() should map every English, unsuppressed MDR code to the one CUI it is on, whatever the
    atom's term type, and leave out a suppressed atom's code."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(FOLLOWER_MRCONSO)
    assert umls.read_follower_codes(str(mrconso)) == {
        "MEDDRA:10013709": "UMLS:C0852908",
        "MEDDRA:10087930": "UMLS:C0852908",
        "MEDDRA:10016173": "UMLS:C0085639",
        "MEDDRA:10016177": "UMLS:C0085639",
        "MEDDRA:10016178": "UMLS:C0085639",
    }


@pytest.mark.unit
def test_read_follower_codes_skips_a_code_on_two_cuis(tmp_path):
    """A code MRCONSO puts on two CUIs should follow neither, since following both would merge their cliques. No
    MedDRA code is on two CUIs in UMLS 2026AA, so this row is constructed: C0852908's PT atom for 10013709, moved
    to C0085639."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(
        FOLLOWER_MRCONSO
        + "C0085639|ENG|P|L1378428|PF|S1636461|Y|A1596635|||10013709|MDR|PT|10013709|Drug ineffective|3|N||\n"
    )
    codes = umls.read_follower_codes(str(mrconso))
    assert "MEDDRA:10013709" not in codes
    assert codes["MEDDRA:10087930"] == "UMLS:C0852908"


@pytest.mark.unit
def test_write_follower_concord_covers_only_unclaimed_cuis(tmp_path):
    """write_follower_concord() should write sorted UMLS->MEDDRA rows for the CUIs the ids file doesn't list, and
    none for a claimed CUI, whose codes build_sets() concords already."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(FOLLOWER_MRCONSO)
    ids = tmp_path / "UMLS"
    ids.write_text("UMLS:C0852908\tbiolink:PhenotypicFeature\n")
    outfile = tmp_path / "UMLS_followers"
    umls.write_follower_concord(str(mrconso), str(ids), str(outfile))
    assert_concordance_file_valid(outfile)
    assert outfile.read_text() == (
        "UMLS:C0085639\teq\tMEDDRA:10016173\nUMLS:C0085639\teq\tMEDDRA:10016177\nUMLS:C0085639\teq\tMEDDRA:10016178\n"
    )


# AN UNCLAIMED FINDING CUI FOLLOWS ITS HP TERM (#1493)

# HPO atoms copied verbatim from UMLS 2026AA MRCONSO: C0085639 "Falls" holds HP:0002527's PT atom and an SY atom for
# the same term; C0029883 holds the PT atoms of two HP terms, HP:0031353 "Otitis media with effusion" and HP:0040262
# "Glue ear", and an SY atom of the first.
HPO_MRCONSO = (
    "C0085639|ENG|P|L0085163|PF|S0005838|N|A24668641|||HP:0002527|HPO|PT|HP:0002527|Falls|0|N||\n"
    "C0085639|ENG|P|L0085163|PF|S0005838|N|A28254242|||HP:0002527|HPO|SY|HP:0002527|Falls|0|N||\n"
    "C0029883|ENG|P|L0029883|VC|S0392498|Y|A28681202|||HP:0031353|HPO|PT|HP:0031353|Otitis media with effusion|0|N||\n"
    "C0029883|ENG|S|L0298426|PF|S0487494|Y|A27329547|||HP:0040262|HPO|PT|HP:0040262|Glue ear|0|N||\n"
    "C0029883|ENG|S|L0822963|VO|S23637900|Y|A37187764|||HP:0031353|HPO|SY|HP:0031353|Middle ear effusions|0|N||\n"
)


@pytest.mark.unit
def test_read_hpo_preferred_cuis_takes_only_unambiguous_pt_atoms(tmp_path):
    """read_hpo_preferred_cuis() should map an HP term to the CUI holding its PT atom, ignore SY atoms, and leave out
    a CUI holding two HP terms' PT atoms, since attaching it to either would be a guess."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(HPO_MRCONSO)
    assert umls.read_hpo_preferred_cuis(str(mrconso)) == {"HP:0002527": "UMLS:C0085639"}


@pytest.mark.unit
def test_read_hpo_preferred_cuis_skips_a_term_on_two_cuis(tmp_path):
    """An HP term whose PT atom is on two CUIs should map to neither. No HP term is filed so in UMLS 2026AA, so the
    second row is constructed: C0085639's PT atom for HP:0002527, moved to C0000001."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(
        HPO_MRCONSO + "C0000001|ENG|P|L0085163|PF|S0005838|N|A24668641|||HP:0002527|HPO|PT|HP:0002527|Falls|0|N||\n"
    )
    assert umls.read_hpo_preferred_cuis(str(mrconso)) == {}


@pytest.mark.unit
def test_read_cuis_with_only_semantic_types(tmp_path):
    """read_cuis_with_only_semantic_types() should return a CUI whose every MRSTY type is in the set, and not one with
    another type as well. C0085639 (T033) and C0029883 (T047) are verbatim UMLS 2026AA rows; no T033 CUI has a second
    type in 2026AA, so C0000001's two rows are constructed from C0085639's and C0029883's."""
    mrsty = tmp_path / "MRSTY.RRF"
    mrsty.write_text(
        "C0085639|T033|A2.2|Finding|AT45587757|2048|\n"
        "C0029883|T047|B2.2.1.2.1|Disease or Syndrome|AT08567817||\n"
        "C0000001|T033|A2.2|Finding|AT45587757|2048|\n"
        "C0000001|T047|B2.2.1.2.1|Disease or Syndrome|AT08567817||\n"
    )
    assert umls.read_cuis_with_only_semantic_types(str(mrsty), {"T033", "T034"}) == {"UMLS:C0085639"}


@pytest.mark.unit
def test_write_follower_concord_places_cuis_before_their_codes(tmp_path):
    """The CUI rows should come first, each block sorted: attach_followers() applies rows in order, so a CUI has to
    join its HP term's clique before its MedDRA codes can follow it. The made-up XPO anchor sorts after every UMLS
    row, so sorting the file as a whole would fail this."""
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text(FOLLOWER_MRCONSO)
    ids = tmp_path / "UMLS"
    ids.write_text("UMLS:C0852908\tbiolink:PhenotypicFeature\n")
    outfile = tmp_path / "UMLS_followers"
    umls.write_follower_concord(
        str(mrconso), str(ids), str(outfile), cuis_to_attach={"XPO:0000001": "UMLS:C9", "HP:0002527": "UMLS:C0085639"}
    )
    assert outfile.read_text().splitlines() == [
        "HP:0002527\teq\tUMLS:C0085639",
        "XPO:0000001\teq\tUMLS:C9",
        "UMLS:C0085639\teq\tMEDDRA:10016173",
        "UMLS:C0085639\teq\tMEDDRA:10016177",
        "UMLS:C0085639\teq\tMEDDRA:10016178",
    ]
