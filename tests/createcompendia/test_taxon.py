"""Tests for building the OrganismTaxon ids and concords (src/createcompendia/taxon.py), including how the taxon
and chemical pipelines split the MeSH records that carry an NCBI Taxon registry number (#1240).

tests/datahandlers/test_umls.py covers the ownership rows that keep other pipelines' concords from reaching them."""

import io
import json
import tarfile
from unittest.mock import MagicMock, patch

import pytest
import yaml

from src.categories import CHEMICAL_ENTITY, ORGANISM_TAXON
from src.createcompendia import chemicals, taxon
from src.createcompendia.taxon import (
    build_taxon_umls_relationships,
    read_record_names,
    update_obsolete_ncbitaxon_ids,
    write_taxon_concords,
)
from src.datahandlers.ncbitaxon import read_obsolete_taxa, read_taxon_names
from src.model.intermediates import MalformedConcordRowError
from src.predicates import HAS_EXACT_SYNONYM
from tests.conftest import assert_concordance_file_valid, read_tsv

# MRCONSO.RRF rows copied verbatim from the UMLS 2026AA release.
MRCONSO_ROWS = [
    # C1110641 Armoracia rusticana: UMLS calls NCBI Taxonomy "NCBI", and its CODE is the bare taxon ID.
    "C1110641|ENG|P|L0514063|PF|S0592368|N|A0647575||3704||NCBI|SCN|3704|Armoracia rusticana|0|N||",
    # C0003062 Animals: only the MeSH main heading (MH) is used; the entry term (ET) is skipped.
    "C0003062|ENG|P|L0003043|PF|S0014166|N|A2782515||M0001219|D000818|MSH|MH|D000818|Animals|0|N||",
    "C0003062|ENG|P|L0003043|VO|S0014083|Y|A26622215||M0001219|D000818|MSH|ET|D000818|Animal|0|N||",
    "C0003062|ENG|S|L0161925|PF|S0226340|N|A2687514||33208||NCBI|SY|33208|Animalia|0|N||",
    # C1704307 Fly (organism): a SNOMED CT atom, which isn't a source we map taxa from.
    "C1704307|ENG|S|L0016237|PF|S0004196|Y|A2876298|17694013|10147004||SNOMEDCT_US|PT|10147004|Fly|9|N||",
    # C0010395 Crustacea: NCBI 6657 has since been merged into 197562 (see MERGED_DMP_ROWS).
    "C0010395|ENG|S|L0010395|PF|S0028997|N|A0043885||6657||NCBI|SCN|6657|Crustacea|0|N||",
    # C0331518 Paspalum notatum: NCBI 147272 has since been deleted (see DELNODES_DMP_ROWS).
    "C0331518|ENG|P|L0599004|PF|S0711248|N|A2688028||147272||NCBI|SCN|147272|Paspalum notatum|0|N||",
]
TAXON_CUIS = ["C1110641", "C0003062", "C1704307", "C0010395", "C0331518"]

# merged.dmp, delnodes.dmp and names.dmp rows copied verbatim from the NCBI Taxonomy taxdump: the first three
# merged.dmp rows and the delnodes.dmp row from that of 2026-10-09, the rows marked 2026-11-30 from that of
# 2026-11-30, and everything else from that of 2026-11-17.
MERGED_DMP_ROWS = [
    "6657\t|\t197562\t|",  # Crustacea -> Pancrustacea
    "650420\t|\t2761485\t|",  # Marasmius distantifolius
    "71877\t|\t206318\t|",  # Collybia dryophila -> Gymnopus dryophilus
    "1560619\t|\t30592\t|",  # Cheracebus purinus -> Cheracebus torquatus
    "186125\t|\t2870670\t|",  # -> Fomitopsis palustris
    "103857\t|\t2870670\t|",  # -> Fomitopsis palustris
    "181964\t|\t2726193\t|",  # -> Callistosporium brunnescens
    "2108235\t|\t2726193\t|",  # -> Callistosporium brunnescens
    "137676\t|\t3618\t|",  # Emex -> Rumex
    # 2026-11-30:
    "186536\t|\t3044781\t|",  # Ebolavirus -> Orthoebolavirus
    "604195\t|\t3713381\t|",  # Williopsis saturnus -> Petasospora
]
DELNODES_DMP_ROWS = [
    "147272\t|",  # Paspalum notatum
]
NAMES_DMP_ROWS = [
    "197562\t|\tCrustacea\t|\t\t|\tincludes\t|",
    "197562\t|\tcrustaceans and hexapods\t|\t\t|\tgenbank common name\t|",
    "197562\t|\tcrustaceans\t|\t\t|\tblast name\t|",
    "197562\t|\tPancrustacea\t|\t\t|\tscientific name\t|",
    "206318\t|\tAgaricus dryophilus\t|\t\t|\tsynonym\t|",
    "206318\t|\tCollybia dryophila\t|\t\t|\tsynonym\t|",
    "206318\t|\tGymnopus dryophilus\t|\t\t|\tscientific name\t|",
    "30592\t|\tCallicebus purinus\t|\t\t|\tsynonym\t|",
    "30592\t|\tCallicebus torquatus purinus\t|\t\t|\tsynonym\t|",
    "30592\t|\tCallicebus torquatus\t|\t\t|\tsynonym\t|",
    "30592\t|\tCallitrix torquata Hoffmannsegg, 1807\t|\t\t|\tsynonym\t|",
    "30592\t|\tCheracebus purinus\t|\t\t|\tsynonym\t|",
    "30592\t|\tCheracebus torquatus\t|\t\t|\tscientific name\t|",
    "2870670\t|\tFomitopsis palustris (Berk. & M.A. Curtis) Gilb. & Ryvarden, 1985\t|\t\t|\tsynonym\t|",
    "2870670\t|\tFomitopsis palustris\t|\t\t|\tscientific name\t|",
    "2870670\t|\tPilatoporus palustris\t|\t\t|\tsynonym\t|",
    "2870670\t|\tPolyporus palustris\t|\t\t|\tsynonym\t|",
    "2726193\t|\tCallistosporium brunnescens\t|\t\t|\tscientific name\t|",
    "2726193\t|\tGeopetalum brunescens\t|\t\t|\tsynonym\t|",
    "2726193\t|\tPleurocollybia brunescens (Earle) Singer, 1973\t|\t\t|\tsynonym\t|",
    "3618\t|\tEmex Neck. ex Campd., 1819\t|\t\t|\tauthority\t|",
    "3618\t|\tEmex\t|\t\t|\tsynonym\t|",
    "3618\t|\tRumex\t|\t\t|\tscientific name\t|",
    "3618\t|\tRumex subgen. Emex\t|\t\t|\tincludes\t|",
    # 2026-11-30:
    "33208\t|\tMetazoa\t|\t\t|\tscientific name\t|",
    "2761485\t|\tMarasmius asiaticus\t|\t\t|\tscientific name\t|",
    "81911\t|\tTockus erythrorhynchus\t|\t\t|\tscientific name\t|",
    "458195\t|\tLophoceros camurus\t|\t\t|\tscientific name\t|",
    "10232\t|\tAcanthocephala\t|\tAcanthocephala <thorny-headed worms>\t|\tscientific name\t|",
    "2316800\t|\tAcanthocephala\t|\tAcanthocephala <true bugs>\t|\tscientific name\t|",
    "2697049\t|\tSevere acute respiratory syndrome coronavirus 2\t|\t\t|\tscientific name\t|",
    "3044781\t|\tEbola-like viruses\t|\t\t|\tincludes\t|",
    "3044781\t|\tEbolavirus\t|\t\t|\tequivalent name\t|",
    "3044781\t|\tOrthoebolavirus\t|\t\t|\tscientific name\t|",
    "4962\t|\tWilliopsis\t|\t\t|\tscientific name\t|",
    "3713381\t|\tPetasospora\t|\t\t|\tscientific name\t|",
]

# MeSH labels (MESH/labels) for the MeSH records used below, as in the MeSH 2026 supplementary records.
MESH_LABELS = {
    "MESH:D003445": "Crustacea",
    "MESH:C000630305": "Cheracebus torquatus",
    "MESH:C000630328": "Cheracebus purinus",
    "MESH:C000668355": "Collybia dryophila",
    "MESH:C000672803": "Gymnopus dryophilus",
    "MESH:C000675279": "Pleurocollybia brunnescens",
    "MESH:C000679014": "Fomitopsis palustris",
    "MESH:C000699486": "Pilatoporus palustris",
    "MESH:C000699630": "Pleurocollybia brunescens",
    "MESH:C000656484": "[OBSOLETE] severe acute respiratory syndrome coronavirus 2",
    "MESH:D000049": "Acanthocephala",
    "MESH:D000086402": "SARS-CoV-2",
    "MESH:D029043": "Ebolavirus",
    "MESH:D055320": "Williopsis",
}
# UMLS labels (UMLS/labels) for the UMLS records used below, from UMLS 2026AA.
UMLS_LABELS = {
    "UMLS:C0000881": "Acanthocephala",
    "UMLS:C0326200": "Tockus erythrorhynchus",
    "UMLS:C0949892": "Ebolavirus",
    "UMLS:C0997376": "Williopsis",
    "UMLS:C1066610": "Rumex subgen. Emex",
    "UMLS:C5203676": "SARS-CoV-2",
}
# UMLS synonyms (UMLS/synonyms) for the UMLS records used below: the distinct MRCONSO strings in UMLS 2026AA.
UMLS_SYNONYMS = {
    "UMLS:C0010395": [
        "Subphylum Crustacea",
        "Crustacea",
        "crustacea",
        "Crustaceans",
        "crustaceans",
        "Crustacean",
        "crustacean",
        "Crustaceas",
        "Subphylum Crustacea (organism)",
    ],
    "UMLS:C1003295": ["Cheracebus torquatus", "Callicebus torquatus", "Callitrix torquata", "Collared titi"],
    "UMLS:C3672314": ["Cheracebus purinus", "Callicebus purinus", "Callicebus torquatus purinus"],
    "UMLS:C1683638": ["Fomitopsis palustris"],
    "UMLS:C1066610": ["Emex", "Rumex subgen. Emex"],
    "UMLS:C0949892": [
        "Viruses, Ebola",
        "Ebola-like virus",
        "Ebola Virus",
        "Ebola virus",
        "Ebola-like Virus",
        "Ebolavirus",
        "Ebola Viruses",
        "Ebola-like viruses",
        "Genus Ebolavirus",
        "Ebolaviruses",
        "Virus, Ebola",
        "Ebola like Viruses",
        "Ebola-like Viruses",
        "Genus Ebolavirus (organism)",
    ],
    "UMLS:C0326200": [
        "Red-billed dwarf hornbill",
        "Tockus erythrorhynchus (organism)",
        "Tockus camurus Cassin, 1857",
        "Lophoceros camurus",
        "Tockus camurus (organism)",
        "Buceros erythrorhynchus",
        "Red-billed hornbill",
        "Tockus erythrorhynchus",
        "Tockus camurus",
    ],
    # Only the synonyms that matter here, of the 38 in UMLS 2026AA.
    "UMLS:C5203676": ["SARS-CoV-2", "Severe acute respiratory syndrome coronavirus 2", "2019-nCoV"],
}


def write_taxdump(path, merged_rows, delnodes_rows, names_rows=()):
    """Write a taxdump.tar containing only merged.dmp, delnodes.dmp and names.dmp."""
    with tarfile.open(path, "w") as tar:
        for name, rows in [("merged.dmp", merged_rows), ("delnodes.dmp", delnodes_rows), ("names.dmp", names_rows)]:
            data = "".join(row + "\n" for row in rows).encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return str(path)


@pytest.fixture
def taxdump(tmp_path):
    return write_taxdump(tmp_path / "taxdump.tar", MERGED_DMP_ROWS, DELNODES_DMP_ROWS, NAMES_DMP_ROWS)


@pytest.fixture
def name_files(tmp_path):
    """Write MeSH labels and UMLS synonyms files, returning (label_files, synonym_files)."""
    labels = tmp_path / "MESH_labels"
    labels.write_text("".join(f"{curie}\t{label}\n" for curie, label in (MESH_LABELS | UMLS_LABELS).items()))
    synonyms = tmp_path / "UMLS_synonyms"
    synonyms.write_text(
        "".join(f"{curie}\t{HAS_EXACT_SYNONYM}\t{s}\n" for curie, names in UMLS_SYNONYMS.items() for s in names)
    )
    return [str(labels)], [str(synonyms)]


def write_mesh_download_records(tmp_path):
    """Write minimal MESH/rdf_source.json and MESH/xml_sources.json files; return their paths."""
    rdf_source = tmp_path / "rdf_source.json"
    rdf_source.write_text(json.dumps({"mesh_year": "2026", "url": "https://example/mesh2026.nt.gz", "sha1": "a" * 40}))
    xml_sources = tmp_path / "xml_sources.json"
    xml_sources.write_text(
        json.dumps([{"mesh_year": "2026", "url": "https://example/supp2026.gz", "sha1": "b" * 40, "modified": None}])
    )
    return str(rdf_source), str(xml_sources)


def update_concords(tmp_path, taxdump, name_files, **concord_texts):
    """Run update_obsolete_ncbitaxon_ids() over the given concords; return (rows by concord, counts, decisions)."""
    concords = {}
    for name, text in concord_texts.items():
        infile = tmp_path / f"{name}.raw"
        infile.write_text(text)
        concords[name] = (str(infile), str(tmp_path / name))
    counts, decisions = update_obsolete_ncbitaxon_ids(concords, taxdump, *name_files)
    # read_tsv() rather than assert_concordance_file_valid(), which rejects the empty concords some tests expect.
    rows = {name: read_tsv(outfile) for name, (_, outfile) in concords.items()}
    return rows, {name: c["ncbitaxon_links"] for name, c in counts.items()}, decisions


def decision_for(decisions, identifier):
    (decision,) = [d["decision"] for d in decisions if d["identifier"] == identifier]
    return decision


# OBSOLETE NCBITAXON IDS


@pytest.mark.unit
def test_read_obsolete_taxa(taxdump):
    """merged.dmp should be read as old CURIE -> new CURIE, and delnodes.dmp as a set of CURIEs."""
    merged, deleted = read_obsolete_taxa(taxdump)
    assert merged == {f"NCBITaxon:{row.split()[0]}": f"NCBITaxon:{row.split()[2]}" for row in MERGED_DMP_ROWS}
    assert merged["NCBITaxon:6657"] == "NCBITaxon:197562"
    assert deleted == {"NCBITaxon:147272"}


@pytest.mark.unit
def test_read_obsolete_taxa_rejects_merge_chains(tmp_path):
    """A merge target that is itself merged should raise, since we only follow one step.

    NCBI flattens merge chains, so this taxdump is constructed rather than copied: it chains the two real
    merges above so that 650420 -> 2761485 -> 6657.
    """
    path = write_taxdump(tmp_path / "taxdump.tar", ["2761485\t|\t6657\t|", "650420\t|\t2761485\t|"], [])
    with pytest.raises(ValueError, match="merge targets are themselves obsolete"):
        read_obsolete_taxa(path)


@pytest.mark.unit
def test_read_taxon_names(taxdump):
    """names.dmp should be read as {name: name classes} for the requested taxa only."""
    names = read_taxon_names(taxdump, {"NCBITaxon:197562", "NCBITaxon:99999"})
    assert names == {
        "NCBITaxon:197562": {
            "Crustacea": {"includes"},
            "crustaceans and hexapods": {"genbank common name"},
            "crustaceans": {"blast name"},
            "Pancrustacea": {"scientific name"},
        }
    }


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids(tmp_path, taxdump, name_files):
    """Merged IDs should be replaced, rows with deleted IDs dropped, and rows that become duplicates removed."""
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        UMLS="UMLS:C2783570\teq\tNCBITaxon:650420\n"
        "UMLS:C2783570\teq\tNCBITaxon:650420\n"
        "UMLS:C0003062\teq\tNCBITaxon:33208\n"
        "UMLS:C0331518\teq\tNCBITaxon:147272\n"
        "UMLS:C0331518\teq\tMESH:C000695935\n",
    )

    assert rows["UMLS"] == [
        ["UMLS:C2783570", "eq", "NCBITaxon:2761485"],
        ["UMLS:C0003062", "eq", "NCBITaxon:33208"],
        ["UMLS:C0331518", "eq", "MESH:C000695935"],
    ]
    assert counts["UMLS"] == {
        "remapped_merged": 2,
        "dropped_merged_already_linked": 0,
        "dropped_merged_conflicts_with_direct": 0,
        "dropped_merged_into_broader_taxon": 0,
        "dropped_merged_superseded_by_direct": 0,
        "dropped_merged_ambiguous": 0,
        "dropped_deleted": 1,
        "dropped_unknown": 0,
        "dropped_current_ambiguous": 0,
    }


@pytest.mark.unit
@pytest.mark.parametrize("direct_first", [True, False])
def test_update_obsolete_ncbitaxon_ids_prefers_direct_links(tmp_path, taxdump, name_files, direct_first):
    """A remapped row should be dropped when another ID of the same prefix links to that taxon directly.

    These are the MeSH registry rows for Collybia dryophila (pointing at merged NCBITaxon:71877) and
    Gymnopus dryophilus (pointing at its replacement, NCBITaxon:206318). The remapped Collybia row must not
    compete with the direct Gymnopus row, whichever comes first in the file.
    """
    collybia = "MESH:C000668355\txref\tNCBITaxon:71877\n"
    gymnopus = "MESH:C000672803\txref\tNCBITaxon:206318\n"
    rows, counts, _ = update_concords(
        tmp_path, taxdump, name_files, NCBI_MESH=gymnopus + collybia if direct_first else collybia + gymnopus
    )

    assert rows["NCBI_MESH"] == [["MESH:C000672803", "xref", "NCBITaxon:206318"]]
    assert counts["NCBI_MESH"]["dropped_merged_superseded_by_direct"] == 1


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_checks_direct_links_across_concords(tmp_path, taxdump, name_files):
    """A direct link reached through the other concord should still supersede a remapped row.

    MeSH "Cheracebus purinus" cites NCBITaxon:1560619, since merged into NCBITaxon:30592 "Cheracebus
    torquatus". MeSH's own "Cheracebus torquatus" has no txid, but reaches 30592 through its UMLS CUI
    (C1003295), which cites it directly. Looking at the MeSH concord alone, nothing links to 30592, so
    the remapped row would be kept and compete with C000630305 for the clique's one MeSH slot.
    """
    rows, counts, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:C000630328\txref\tNCBITaxon:1560619\n",
        UMLS="UMLS:C1003295\teq\tNCBITaxon:30592\n"
        "UMLS:C1003295\teq\tMESH:C000630305\n"
        "UMLS:C3672314\teq\tNCBITaxon:1560619\n"
        "UMLS:C3672314\teq\tMESH:C000630328\n",
    )

    assert rows["NCBI_MESH"] == []
    assert rows["UMLS"] == [
        ["UMLS:C1003295", "eq", "NCBITaxon:30592"],
        ["UMLS:C1003295", "eq", "MESH:C000630305"],
        ["UMLS:C3672314", "eq", "MESH:C000630328"],
    ]
    assert decision_for(decisions, "MESH:C000630328") == "dropped_merged_superseded_by_direct"
    assert decision_for(decisions, "UMLS:C3672314") == "dropped_merged_superseded_by_direct"


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_does_not_follow_merges_into_broader_taxa(tmp_path, taxdump, name_files):
    """A record should not be linked to a merge target that NCBI says only includes it.

    NCBI merged Crustacea (6657) into Pancrustacea (197562), which also contains the insects, and lists
    "Crustacea" under it as a name it "includes". (UMLS also calls Crustacea "crustaceans", which NCBI uses
    as a blast name for Pancrustacea; that vernacular match should not make it the same taxon.)
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D003445\txref\tNCBITaxon:6657\n",
        UMLS="UMLS:C0010395\teq\tNCBITaxon:6657\nUMLS:C0010395\teq\tMESH:D003445\n",
    )

    assert rows == {"NCBI_MESH": [], "UMLS": [["UMLS:C0010395", "eq", "MESH:D003445"]]}
    assert counts["NCBI_MESH"]["dropped_merged_into_broader_taxon"] == 1
    assert counts["UMLS"]["dropped_merged_into_broader_taxon"] == 1


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_drops_partial_matches_even_with_a_synonym_match(tmp_path, taxdump, name_files):
    """A record with any name NCBI says the merge target only includes should not be linked to it.

    UMLS "Emex" cites NCBITaxon:137676, merged into NCBITaxon:3618 "Rumex". NCBI lists "Emex" as a synonym
    of Rumex, but also "Rumex subgen. Emex" -- UMLS's other name for the record -- as a name Rumex includes:
    the genus was sunk into Rumex as a subgenus, so the record is narrower than Rumex.
    """
    rows, counts, _ = update_concords(tmp_path, taxdump, name_files, UMLS="UMLS:C1066610\teq\tNCBITaxon:137676\n")

    assert rows["UMLS"] == []
    assert counts["UMLS"]["dropped_merged_into_broader_taxon"] == 1


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_prefers_the_scientific_name_among_remapped_rows(tmp_path, taxdump, name_files):
    """When several records reach a taxon only through merged IDs, the one with its scientific name should win.

    MeSH has "Fomitopsis palustris" and "Pilatoporus palustris", citing two IDs NCBI merged into
    NCBITaxon:2870670 "Fomitopsis palustris". Their UMLS CUIs are left out so that only the MeSH registry
    rows decide.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:C000699486\txref\tNCBITaxon:103857\nMESH:C000679014\txref\tNCBITaxon:186125\n",
    )

    assert rows["NCBI_MESH"] == [["MESH:C000679014", "xref", "NCBITaxon:2870670"]]
    assert counts["NCBI_MESH"]["dropped_merged_ambiguous"] == 1


@pytest.mark.unit
@pytest.mark.parametrize("brunnescens_first", [True, False])
def test_update_obsolete_ncbitaxon_ids_drops_ambiguous_remapped_rows(tmp_path, taxdump, name_files, brunnescens_first):
    """When several records reach a taxon only through merged IDs and none has its name, none should link to it.

    MeSH has "Pleurocollybia brunnescens" and "Pleurocollybia brunescens", citing two IDs NCBI merged into
    NCBITaxon:2726193 "Callistosporium brunnescens". Neither name is one NCBI lists for it, so whichever came
    first would otherwise win.
    """
    brunnescens = "MESH:C000675279\txref\tNCBITaxon:181964\n"
    brunescens = "MESH:C000699630\txref\tNCBITaxon:2108235\n"
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH=brunnescens + brunescens if brunnescens_first else brunescens + brunnescens,
    )

    assert rows["NCBI_MESH"] == []
    assert counts["NCBI_MESH"]["dropped_merged_ambiguous"] == 2


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_counts_already_linked_rows(tmp_path, taxdump, name_files):
    """A remapped row for a record that already reaches the taxon directly should be counted as already linked.

    MeSH "Fomitopsis palustris" cites merged NCBITaxon:186125, while its UMLS CUI cites the current
    NCBITaxon:2870670, so the remapped MeSH row adds nothing. The second concord's UMLS:C0010395 row is
    constructed (no real record cites both IDs): a record citing both a merged ID and its replacement
    shouldn't be counted as superseded by itself.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:C000679014\txref\tNCBITaxon:186125\n",
        UMLS="UMLS:C1683638\teq\tMESH:C000679014\n"
        "UMLS:C1683638\teq\tNCBITaxon:2870670\n"
        "UMLS:C0010395\teq\tNCBITaxon:197562\n"
        "UMLS:C0010395\teq\tNCBITaxon:6657\n",
    )

    assert rows["NCBI_MESH"] == []
    assert counts["NCBI_MESH"]["dropped_merged_already_linked"] == 1
    assert counts["UMLS"]["dropped_merged_already_linked"] == 1
    assert counts["UMLS"]["dropped_merged_superseded_by_direct"] == 0


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_follows_merges_for_records_with_the_taxons_own_name(
    tmp_path, taxdump, name_files
):
    """A record whose label is an equivalent name of the merge target should follow the merge.

    MeSH "Ebolavirus" cites NCBITaxon:186536, merged into NCBITaxon:3044781 "Orthoebolavirus" when the genus
    was renamed; NCBI lists "Ebolavirus" as an equivalent name of it. Its UMLS CUI is also called "Ebola-like
    viruses", which NCBI files under "includes", but that shouldn't make the record part of a broader taxon.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D029043\txref\tNCBITaxon:186536\n",
        UMLS="UMLS:C0949892\teq\tMESH:D029043\n",
    )

    assert rows["NCBI_MESH"] == [["MESH:D029043", "xref", "NCBITaxon:3044781"]]
    assert counts["NCBI_MESH"]["remapped_merged"] == 1


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_drops_merged_ids_conflicting_with_direct_links(tmp_path, taxdump, name_files):
    """A remapped row should be dropped when the record already reaches a different taxon directly.

    UMLS "Williopsis" cites NCBITaxon:604195, since merged into NCBITaxon:3713381 "Petasospora", while its
    MeSH heading cites NCBITaxon:4962 "Williopsis". Remapping would make the two taxa compete for the CUI.
    """
    rows, _, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D055320\txref\tNCBITaxon:4962\n",
        UMLS="UMLS:C0997376\teq\tNCBITaxon:604195\nUMLS:C0997376\teq\tMESH:D055320\n",
    )

    assert rows["UMLS"] == [["UMLS:C0997376", "eq", "MESH:D055320"]]
    assert decision_for(decisions, "UMLS:C0997376") == "dropped_merged_conflicts_with_direct"


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_drops_merged_ids_remapped_to_several_taxa(tmp_path, taxdump, name_files):
    """A record whose merged IDs are remapped to two different taxa should be linked to neither.

    Constructed: no real record cites two merged IDs with different targets. Here MeSH "Collybia dryophila"
    cites 71877 (-> 206318) and 1560619 (-> 30592), and nothing else links to either target.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:C000668355\txref\tNCBITaxon:71877\nMESH:C000668355\txref\tNCBITaxon:1560619\n",
    )

    assert rows["NCBI_MESH"] == []
    assert counts["NCBI_MESH"]["dropped_merged_ambiguous"] == 2


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_drops_unknown_ids(tmp_path, name_files):
    """A row should be dropped if its NCBITaxon ID, or the ID it was merged into, isn't in names.dmp.

    Constructed: no real concord row has such an ID today. 99999999 isn't a taxon at all, and this taxdump
    leaves out the names of 2761485, which 650420 was merged into.
    """
    names = [row for row in NAMES_DMP_ROWS if not row.startswith("2761485\t")]
    taxdump = write_taxdump(tmp_path / "taxdump.tar", MERGED_DMP_ROWS, DELNODES_DMP_ROWS, names)
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D003445\txref\tNCBITaxon:99999999\n",
        UMLS="UMLS:C2783570\teq\tNCBITaxon:650420\n",
    )

    assert rows == {"NCBI_MESH": [], "UMLS": []}
    assert counts["NCBI_MESH"]["dropped_unknown"] == 1
    assert counts["UMLS"]["dropped_unknown"] == 1


# CONFLICTING CURRENT NCBITAXON IDS


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_keeps_the_taxon_a_record_is_named_after(tmp_path, taxdump, name_files):
    """A record linked to several current taxa should keep only the one its label names.

    UMLS "Tockus erythrorhynchus" (red-billed hornbill) has NCBI atoms for both NCBITaxon:81911 "Tockus
    erythrorhynchus" and NCBITaxon:458195 "Lophoceros camurus" (red-billed dwarf hornbill), and synonyms
    naming both. Only one NCBITaxon can join its clique, so its label should decide, whatever the row order.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        UMLS="UMLS:C0326200\teq\tNCBITaxon:458195\nUMLS:C0326200\teq\tNCBITaxon:81911\n",
    )

    assert rows["UMLS"] == [["UMLS:C0326200", "eq", "NCBITaxon:81911"]]
    assert counts["UMLS"]["dropped_current_ambiguous"] == 1


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_drops_every_taxon_of_a_record_named_after_several(tmp_path, taxdump, name_files):
    """A record named after several of the current taxa it links to should be linked to none of them directly.

    UMLS "Acanthocephala" has NCBI atoms for both NCBITaxon:10232 (the thorny-headed worms) and
    NCBITaxon:2316800 (a genus of true bugs), both called "Acanthocephala". The CUI still reaches the worms
    through its MeSH heading, which cites 10232.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D000049\txref\tNCBITaxon:10232\n",
        UMLS="UMLS:C0000881\teq\tNCBITaxon:10232\n"
        "UMLS:C0000881\teq\tNCBITaxon:2316800\n"
        "UMLS:C0000881\teq\tMESH:D000049\n",
    )

    assert rows == {
        "NCBI_MESH": [["MESH:D000049", "xref", "NCBITaxon:10232"]],
        "UMLS": [["UMLS:C0000881", "eq", "MESH:D000049"]],
    }
    assert counts["UMLS"]["dropped_current_ambiguous"] == 2


@pytest.mark.unit
@pytest.mark.parametrize("current_first", [True, False])
def test_update_obsolete_ncbitaxon_ids_keeps_the_record_a_taxon_is_named_after(
    tmp_path, taxdump, name_files, current_first
):
    """A taxon linked to several records of one prefix should keep the one named after it, using partner names.

    Two MeSH records cite NCBITaxon:2697049 "Severe acute respiratory syndrome coronavirus 2": the current
    "SARS-CoV-2" and "[OBSOLETE] severe acute respiratory syndrome coronavirus 2". Neither label is the
    taxon's scientific name, but the current record's UMLS CUI has it as a synonym (MeSH synonyms aren't
    downloaded; a MeSH record's entry terms reach us through its CUI).
    """
    current = "MESH:D000086402\txref\tNCBITaxon:2697049\n"
    obsolete = "MESH:C000656484\txref\tNCBITaxon:2697049\n"
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH=current + obsolete if current_first else obsolete + current,
        UMLS="UMLS:C5203676\teq\tMESH:D000086402\n",
    )

    assert rows["NCBI_MESH"] == [["MESH:D000086402", "xref", "NCBITaxon:2697049"]]
    assert counts["NCBI_MESH"]["dropped_current_ambiguous"] == 1


# RECORD NAMES


@pytest.mark.unit
def test_read_record_names_rejects_lines_without_a_name(tmp_path):
    """A synonym line for a requested record with no synonym column should raise, naming the file and line."""
    synonyms = tmp_path / "synonyms"
    synonyms.write_text(f"UMLS:C0000881\t{HAS_EXACT_SYNONYM}\tAcanthocephala\nUMLS:C0000881\t{HAS_EXACT_SYNONYM}\n")
    with pytest.raises(ValueError, match=r"synonyms:2 has no name in column 3"):
        read_record_names({"UMLS:C0000881"}, [], [str(synonyms)])


@pytest.mark.unit
def test_read_record_names_keeps_labels_apart(tmp_path, name_files):
    """Labels should be returned on their own as well as together with synonyms, casefolded."""
    labels, names = read_record_names({"UMLS:C1066610"}, *name_files)
    assert labels == {"UMLS:C1066610": {"rumex subgen. emex"}}
    assert names == {"UMLS:C1066610": {"rumex subgen. emex", "emex"}}


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_rejects_malformed_rows(tmp_path, taxdump, name_files):
    """A malformed concord line should raise before anything is written, naming the file and line."""
    with pytest.raises(MalformedConcordRowError, match=r"NCBI_MESH\.raw:2 is not a valid concord row"):
        update_concords(tmp_path, taxdump, name_files, NCBI_MESH="MESH:D003445\txref\tNCBITaxon:6657\n\n")


@pytest.mark.unit
def test_write_taxon_concords_records_counts_in_metadata(tmp_path, taxdump, name_files):
    """write_taxon_concords() should write each concord's NCBITaxon link counts into its metadata YAML."""
    raw = tmp_path / "NCBI_MESH.raw"
    raw.write_text("MESH:C000668355\txref\tNCBITaxon:71877\nMESH:D003445\txref\tNCBITaxon:6657\n")
    outfile, metadata = tmp_path / "NCBI_MESH", tmp_path / "metadata-NCBI_MESH.yaml"

    rdf_source, xml_sources = write_mesh_download_records(tmp_path)

    write_taxon_concords(
        {"NCBI_MESH": (str(raw), str(outfile), str(metadata))},
        taxdump,
        *name_files,
        mesh_rdf_source=rdf_source,
        mesh_xml_sources=xml_sources,
    )

    assert assert_concordance_file_valid(str(outfile)) == [["MESH:C000668355", "xref", "NCBITaxon:206318"]]
    counts = yaml.safe_load(metadata.read_text())["counts"]
    assert counts["ncbitaxon_links"]["remapped_merged"] == 1
    assert counts["ncbitaxon_links"]["dropped_merged_into_broader_taxon"] == 1
    assert counts["concords"]["count_concords"] == 1
    sources = yaml.safe_load(metadata.read_text())["sources"]
    assert [source["name"] for source in sources] == [
        "MeSH 2026 XML (registry numbers)",
        "MeSH 2026 RDF (records kept)",
        "NCBI Taxonomy merged.dmp and delnodes.dmp",
    ]


# UMLS CONCORD


def run_build_taxon_umls_relationships(tmp_path, cuis):
    mrconso = tmp_path / "MRCONSO.RRF"
    mrconso.write_text("".join(row + "\n" for row in MRCONSO_ROWS))
    idfile = tmp_path / "ids"
    idfile.write_text("".join(f"UMLS:{cui}\t{ORGANISM_TAXON}\n" for cui in cuis))
    outfile = tmp_path / "concord"
    build_taxon_umls_relationships(str(mrconso), str(idfile), str(outfile))
    return outfile


@pytest.mark.unit
def test_build_taxon_umls_relationships(tmp_path):
    """UMLS taxon CUIs should be mapped to MeSH and to NCBITaxon as UMLS cites it, and other sources ignored."""
    outfile = run_build_taxon_umls_relationships(tmp_path, TAXON_CUIS)

    assert {tuple(row) for row in assert_concordance_file_valid(str(outfile))} == {
        ("UMLS:C1110641", "eq", "NCBITaxon:3704"),
        ("UMLS:C0003062", "eq", "MESH:D000818"),
        ("UMLS:C0003062", "eq", "NCBITaxon:33208"),
        # Obsolete IDs are left for update_obsolete_ncbitaxon_ids().
        ("UMLS:C0010395", "eq", "NCBITaxon:6657"),
        ("UMLS:C0331518", "eq", "NCBITaxon:147272"),
    }


@pytest.mark.unit
def test_build_taxon_umls_relationships_skips_cuis_not_in_id_list(tmp_path):
    """A CUI with an NCBI atom should not be mapped if it isn't one of the taxon UMLS IDs."""
    outfile = run_build_taxon_umls_relationships(tmp_path, ["C0003062"])

    assert "UMLS:C1110641" not in outfile.read_text()


# MESH IDS

# Registry rows in rule get_mesh_registry's format. C000626778 "maize chlorotic mottle virus" is an SCR_Chemical
# record with RegistryNumber txid12138 in supp2026.gz; C000612320 "UR2 sarcoma virus" is an SCR_Organism record
# with txid354090 (also tests/data/mesh/supp2026_sample.xml); D000068877 "Imatinib Mesylate" has UNII 8A1O1M485B.
VIRUS_SCR_CHEMICAL = "MESH:C000626778"
VIRUS_SCR_ORGANISM = "MESH:C000612320"
IMATINIB = "MESH:D000068877"
REGISTRY = f"{VIRUS_SCR_ORGANISM}\ttxid354090\n{VIRUS_SCR_CHEMICAL}\ttxid12138\n{IMATINIB}\t8A1O1M485B\n"


def _fake_mesh():
    """A Mesh stand-in whose only records are the three above: imatinib under D02, the maize virus as an
    SCR_Chemical record and UR2 sarcoma virus as an SCR_Organism record, none mapped to an excluded tree."""
    fake = MagicMock()
    fake.get_terms_in_tree.side_effect = lambda tree: [IMATINIB] if tree == "D02" else []
    fake.get_terms_with_type.side_effect = lambda vocab: {
        "SCR_Chemical": [VIRUS_SCR_CHEMICAL],
        "SCR_Organism": [VIRUS_SCR_ORGANISM],
    }.get(vocab, [])
    fake.get_scr_terms_mapped_to_trees.return_value = set()
    return fake


def _ids(path):
    return dict(line.rstrip("\n").split("\t") for line in open(path))


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_virus_scr_with_ncbitaxon_goes_to_taxon_not_chemicals(mock_cls, tmp_path):
    """An SCR_Chemical record with an NCBI Taxon registry number should be in the taxon ids/MESH and not the
    chemical one, while an ordinary chemical stays in chemicals and SCR_Organism records stay in taxon."""
    mock_cls.return_value = _fake_mesh()
    registry = tmp_path / "registry.tsv"
    registry.write_text(REGISTRY)

    chemicals.write_mesh_ids(tmp_path / "chemicals", registry)
    taxon.write_mesh_ids(tmp_path / "taxon", registry)

    assert _ids(tmp_path / "chemicals") == {IMATINIB: CHEMICAL_ENTITY}
    assert _ids(tmp_path / "taxon") == {VIRUS_SCR_ORGANISM: ORGANISM_TAXON, VIRUS_SCR_CHEMICAL: ORGANISM_TAXON}


# NCBI_MESH CONCORD


@pytest.mark.unit
def test_build_relationships_writes_every_txid(tmp_path):
    """Every record with an NCBI Taxon registry number should get its MeSH-NCBITaxon xref, and nothing else.

    The NCBITaxon IDs are written as MeSH has them; update_obsolete_ncbitaxon_ids() deals with obsolete ones.
    """
    registry = tmp_path / "registry.tsv"
    registry.write_text(REGISTRY)
    outfile = tmp_path / "NCBI_MESH"

    taxon.build_relationships(outfile, mesh_registry=registry)

    assert outfile.read_text().splitlines() == [
        f"{VIRUS_SCR_ORGANISM}\txref\tNCBITaxon:354090",
        f"{VIRUS_SCR_CHEMICAL}\txref\tNCBITaxon:12138",
    ]
