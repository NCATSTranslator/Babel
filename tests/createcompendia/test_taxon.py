"""Tests for building the OrganismTaxon ids and concords (src/createcompendia/taxon.py), including how the taxon
and chemical pipelines split the MeSH records that carry an NCBI Taxon registry number (#1240).

tests/datahandlers/test_umls.py covers the ownership rows that keep other pipelines' concords from reaching them."""

import io
import json
import random
import tarfile
from collections import defaultdict
from unittest.mock import MagicMock, patch

import pytest
import yaml

from src.categories import CHEMICAL_ENTITY, ORGANISM_TAXON
from src.createcompendia import chemicals, taxon
from src.createcompendia.taxon import (
    build_taxon_umls_relationships,
    read_record_names,
    resolve_obsolete_ncbitaxon_ids,
    undecorated_label,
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
# merged.dmp rows and the delnodes.dmp row from that of 2026-10-09, the rows marked 2026-11-30 or 2026-12-19
# from that of that date, and everything else from that of 2026-11-17.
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
    # 2026-12-19:
    "1834\t|\t43767\t|",  # -> Rhodococcus (subgen. Prescottella) equi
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
    # 2026-12-19:
    "42188\t|\tDaboia\t|\t\t|\tscientific name\t|",
    "8707\t|\tDaboia russelii\t|\t\t|\tscientific name\t|",
    "8707\t|\tRussell's viper\t|\t\t|\tgenbank common name\t|",
    "5357\t|\tLentinus\t|\t\t|\tscientific name\t|",
    "5352\t|\tLentinula\t|\t\t|\tscientific name\t|",
    "171288\t|\tMesomycoplasma molare\t|\t\t|\tscientific name\t|",
    "171288\t|\tMesomycoplasma molare corrig. (Rosendal 1974) Gupta et al. 2018\t|\t\t|\tsynonym\t|",
    "96459\t|\tPupa\t|\t\t|\tscientific name\t|",
    "43767\t|\tRhodococcus (subgen. Prescottella) equi\t|\t\t|\tscientific name\t|",
    "43767\t|\tRhodococcus hoagii\t|\t\t|\tsynonym\t|",
    "43767\t|\tPrescottella equi\t|\t\t|\tsynonym\t|",
    "4962\t|\tWilliopsis\t|\t\t|\tscientific name\t|",
    "3713381\t|\tPetasospora\t|\t\t|\tscientific name\t|",
    "3867\t|\tLotus\t|\t\t|\tscientific name\t|",
    "163747\t|\tLoteae\t|\t\t|\tscientific name\t|",
    "3371007\t|\tEptesicus\t|\t\t|\tscientific name\t|",
    "29077\t|\tCnephaeus\t|\t\t|\tscientific name\t|",
    "1891747\t|\tBudgerigar fledgling disease polyomavirus\t|\t\t|\tequivalent name\t|",
    "1891747\t|\tGammapolyomavirus avis\t|\t\t|\tscientific name\t|",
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
    "MESH:D017840": "Daboia",
    "MESH:D020074": "Lentinula",
    "MESH:C000641243": "Mycoplasma molare",
    "MESH:D011679": "Pupa",
    "MESH:C000709673": "Pupa, gastropods",
    "MESH:D016929": "Rhodococcus equi",
    "MESH:C000639876": "Rhodococcus hoagii",
}
# UMLS labels (UMLS/labels) for the UMLS records used below, from UMLS 2026AA.
UMLS_LABELS = {
    "UMLS:C0000881": "Acanthocephala",
    "UMLS:C0326200": "Tockus erythrorhynchus",
    "UMLS:C0949892": "Ebolavirus",
    "UMLS:C0997376": "Williopsis",
    "UMLS:C1066610": "Rumex subgen. Emex",
    "UMLS:C5203676": "SARS-CoV-2",
    "UMLS:C0993566": "Daboia",
    "UMLS:C0023325": "Lentinus",
    "UMLS:C0317859": "Mycoplasma molare",
    "UMLS:C5580414": "Mesomycoplasma molare",
    "UMLS:C0034120": "Pupa",
    "UMLS:C5433605": "Pupa, gastropods",
    "UMLS:C0010152": "Rhodococcus equi",
    "UMLS:C5201000": "Rhodococcus hoagii",
    "UMLS:C1271540": "Genus Eptesicus",
    "UMLS:C0330839": "Lotus <Loteae>",
    "UMLS:C0999839": "Budgerigar fledgling disease polyomavirus",
    "UMLS:C5703429": "Gammapolyomavirus avis",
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
    "UMLS:C0010152": ["CORYNEBACT EQUI", "Corynebacterium equi", "Rhodococcus equi"],
    "UMLS:C5201000": [
        "Bacillus hoagii",
        "Corynebacterium (pyogenes) equi roseum",
        "Corynebacterium equi",
        "Corynebacterium hoagii",
        "Corynebacterium magnusson-holth",
        "Corynebacterium purulentus",
        "Corynebacterium pyogenes (equi)",
        "Mycobacterium equi",
        "Mycobacterium restrictum",
        "Nocardia restricta",
        "Prescottella equi",
        "Prescottia equi",
        "Proactinomyces restrictus",
        "Rhodococcus equi",
        "Rhodococcus equi (Magnusson 1923) Goodfellow and Alderson 1977 (Approved Lists 1980)",
        "Rhodococcus hoagii",
        "Rhodococcus hoagii (Morse 1912) Kampfer et al. 2014",
        "Rhodococcus hoagii (organism)",
    ],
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
    "UMLS:C0330839": ["Loteae", "Lotus", "Lotus (organism)", "Lotus <Loteae>", "Lotus, NOS", "lotus"],
    "UMLS:C1271540": ["Cnephaeus", "Eptesicus", "Genus Eptesicus", "Genus Eptesicus (organism)"],
    "UMLS:C0999839": [
        "Aves polyomavirus 1",
        "Avian polyomavirus",
        "Budgerigar fledgling disease polyomavirus",
        "Budgerigar fledgling disease virus",
        "Budgerigar fledgling disease virus (organism)",
        "Budgerigar fledgling polyomavirus",
    ],
    "UMLS:C5703429": ["BFDV", "Gammapolyomavirus avis"],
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
        "dropped_partner_conflict": 0,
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


@pytest.mark.unit
@pytest.mark.parametrize(
    "cui, named, other",
    [
        # "Genus Eptesicus", with atoms for "Eptesicus" and "Cnephaeus".
        ("UMLS:C1271540", "NCBITaxon:3371007", "NCBITaxon:29077"),
        # "Lotus <Loteae>", with atoms for the genus "Lotus" and its tribe "Loteae".
        ("UMLS:C0330839", "NCBITaxon:3867", "NCBITaxon:163747"),
    ],
)
def test_update_obsolete_ncbitaxon_ids_matches_a_label_without_its_decoration(
    tmp_path, taxdump, name_files, cui, named, other
):
    """A label that UMLS decorates should still name its taxon.

    Each CUI has NCBI atoms for two taxa and synonyms naming both, so only its label can tell them apart.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        UMLS=f"{cui}\teq\t{other}\n{cui}\teq\t{named}\n",
    )

    assert rows["UMLS"] == [[cui, "eq", named]]
    assert counts["UMLS"]["dropped_current_ambiguous"] == 1


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_prefers_an_exact_label_to_an_undecorated_one(tmp_path, taxdump, name_files):
    """A record labelled exactly as the taxon should beat one that matches only without its rank, not tie with it.

    Constructed: UMLS has no plain "Eptesicus" CUI, so one is added beside UMLS "Genus Eptesicus".
    """
    label_files, synonym_files = name_files
    extra = tmp_path / "extra_labels"
    extra.write_text("UMLS:C0000001\tEptesicus\n")
    rows, _, _ = update_concords(
        tmp_path,
        taxdump,
        (label_files + [str(extra)], synonym_files),
        UMLS="UMLS:C1271540\teq\tNCBITaxon:3371007\nUMLS:C0000001\teq\tNCBITaxon:3371007\n",
    )

    assert rows["UMLS"] == [["UMLS:C0000001", "eq", "NCBITaxon:3371007"]]


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_prefers_a_scientific_name_to_an_equivalent_name(tmp_path, taxdump, name_files):
    """A record labelled with the taxon's scientific name should beat one labelled with an equivalent name.

    UMLS "Gammapolyomavirus avis" and "Budgerigar fledgling disease polyomavirus" both have NCBI's atom for
    NCBITaxon:1891747: the first is its scientific name, the second an equivalent name.
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        UMLS="UMLS:C0999839\teq\tNCBITaxon:1891747\nUMLS:C5703429\teq\tNCBITaxon:1891747\n",
    )

    assert rows["UMLS"] == [["UMLS:C5703429", "eq", "NCBITaxon:1891747"]]
    assert counts["UMLS"]["dropped_current_ambiguous"] == 1


# CONFLICTS ACROSS A PARTNER ROW


@pytest.mark.unit
@pytest.mark.parametrize("mesh_first", [True, False])
def test_update_obsolete_ncbitaxon_ids_drops_a_direct_link_named_after_the_partners_taxon(
    tmp_path, taxdump, name_files, mesh_first
):
    """A record named after its partner's taxon should lose its own direct link to another taxon.

    UMLS "Daboia" has an NCBI atom for NCBITaxon:42188 "Daboia", while its MeSH heading "Daboia" cites
    NCBITaxon:8707 "Daboia russelii". glom() would follow both rows into one clique and keep whichever
    NCBITaxon it saw first. Both records are named after the genus, so the MeSH txid for the species goes.
    """
    mesh_rows = "MESH:D017840\txref\tNCBITaxon:8707\n"
    rows, counts, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH=mesh_rows,
        UMLS=("UMLS:C0993566\teq\tMESH:D017840\n" if mesh_first else "")
        + "UMLS:C0993566\teq\tNCBITaxon:42188\n"
        + ("" if mesh_first else "UMLS:C0993566\teq\tMESH:D017840\n"),
    )

    assert rows["NCBI_MESH"] == []
    assert sorted(rows["UMLS"]) == [
        ["UMLS:C0993566", "eq", "MESH:D017840"],
        ["UMLS:C0993566", "eq", "NCBITaxon:42188"],
    ]
    assert decision_for(decisions, "MESH:D017840") == "dropped_current_ambiguous"


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_cuts_partners_named_after_different_taxa(tmp_path, taxdump, name_files):
    """Partners each named after the taxon they link to directly should keep those links and lose their row.

    UMLS "Lentinus" has an NCBI atom for NCBITaxon:5357 "Lentinus" and MESH:D020074 "Lentinula" as its
    MeSH heading, which cites NCBITaxon:5352 "Lentinula": two genera. Each link is right, and only the row
    joining the two records would put both taxa in one clique.
    """
    rows, counts, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D020074\txref\tNCBITaxon:5352\n",
        UMLS="UMLS:C0023325\teq\tMESH:D020074\nUMLS:C0023325\teq\tNCBITaxon:5357\n",
    )

    assert rows == {
        "NCBI_MESH": [["MESH:D020074", "xref", "NCBITaxon:5352"]],
        "UMLS": [["UMLS:C0023325", "eq", "NCBITaxon:5357"]],
    }
    assert counts["UMLS"]["dropped_partner_conflict"] == 1
    (cut,) = [d for d in decisions if d["decision"] == "dropped_partner_conflict"]
    assert {cut["identifier"], cut["partner"]} == {"UMLS:C0023325", "MESH:D020074"}


@pytest.mark.unit
@pytest.mark.parametrize("mesh_first", [True, False])
def test_update_obsolete_ncbitaxon_ids_keeps_both_links_of_partners_named_after_each_others_taxa(
    tmp_path, taxdump, name_files, mesh_first
):
    """Partners each named after the other's taxon should keep their own links and lose the row between them.

    Constructed: the links of the previous test, crossed. UMLS "Lentinus" links to NCBITaxon:5352
    "Lentinula" and MeSH "Lentinula" to NCBITaxon:5357 "Lentinus". Each record is named after its partner's
    taxon, so step 3b would drop both links if it looked at each alone, leaving the row to join two
    records with no taxon. Neither partner's link survives for the other to defer to, so neither is
    dropped, and step 3c cuts the row instead.
    """
    mesh_rows = "MESH:D020074\txref\tNCBITaxon:5357\n"
    partner_row = "UMLS:C0023325\teq\tMESH:D020074\n"
    atom = "UMLS:C0023325\teq\tNCBITaxon:5352\n"
    rows, counts, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH=mesh_rows,
        UMLS=partner_row + atom if mesh_first else atom + partner_row,
    )

    assert rows == {
        "NCBI_MESH": [["MESH:D020074", "xref", "NCBITaxon:5357"]],
        "UMLS": [["UMLS:C0023325", "eq", "NCBITaxon:5352"]],
    }
    assert counts["UMLS"]["dropped_current_ambiguous"] == counts["NCBI_MESH"]["dropped_current_ambiguous"] == 0
    assert counts["UMLS"]["dropped_partner_conflict"] == 1


@pytest.mark.unit
@pytest.mark.parametrize("daboia_first", [True, False])
@pytest.mark.parametrize("daboia_names_the_species", [True, False])
def test_update_obsolete_ncbitaxon_ids_gives_a_taxon_to_the_record_left_when_its_rival_joins_another(
    tmp_path, taxdump, name_files, daboia_names_the_species, daboia_first
):
    """A record should keep its taxon when its only rival for it belongs to that rival's partner's taxon instead.

    Constructed: UMLS "Daboia" and UMLS "Williopsis" both cite NCBITaxon:8707 "Daboia russelii", and MeSH
    "Daboia" cites NCBITaxon:42188 "Daboia". UMLS "Daboia" is named after its heading's taxon and joins that,
    which leaves "Williopsis" the only CUI citing 8707. It should keep 8707 whether "Daboia" would have won
    8707 on names (when it has the species as a synonym) or the two would have tied.
    """
    label_files, synonym_files = name_files
    extra = tmp_path / "extra_synonyms"
    extra.write_text(f"UMLS:C0993566\t{HAS_EXACT_SYNONYM}\tDaboia russelii\n" if daboia_names_the_species else "")
    daboia = "UMLS:C0993566\teq\tNCBITaxon:8707\n"
    other = "UMLS:C0997376\teq\tNCBITaxon:8707\n"
    rows, _, decisions = update_concords(
        tmp_path,
        taxdump,
        (label_files, synonym_files + [str(extra)]),
        NCBI_MESH="MESH:D017840\txref\tNCBITaxon:42188\n",
        UMLS="UMLS:C0993566\teq\tMESH:D017840\n" + (daboia + other if daboia_first else other + daboia),
    )

    assert rows == {
        "NCBI_MESH": [["MESH:D017840", "xref", "NCBITaxon:42188"]],
        "UMLS": [["UMLS:C0993566", "eq", "MESH:D017840"], ["UMLS:C0997376", "eq", "NCBITaxon:8707"]],
    }
    assert decision_for(decisions, "UMLS:C0993566") == "dropped_current_ambiguous"


@pytest.mark.unit
@pytest.mark.parametrize("atom_first", [True, False])
def test_update_obsolete_ncbitaxon_ids_keeps_the_mesh_txid_when_two_cuis_compete(
    tmp_path, taxdump, name_files, atom_first
):
    """A CUI reaching a taxon only through its MeSH heading should give way to a CUI with NCBI's atom for it.

    UMLS "Mesomycoplasma molare" has an NCBI atom for NCBITaxon:171288; UMLS "Mycoplasma molare" reaches
    it through MeSH "Mycoplasma molare", which cites it. Only one CUI can join the clique. The CUI that
    gives way loses the row to its MeSH heading, not the MeSH heading its txid: that link is right.
    """
    atom = "UMLS:C5580414\teq\tNCBITaxon:171288\n"
    heading = "UMLS:C0317859\teq\tMESH:C000641243\n"
    rows, counts, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:C000641243\txref\tNCBITaxon:171288\n",
        UMLS=atom + heading if atom_first else heading + atom,
    )

    assert rows == {
        "NCBI_MESH": [["MESH:C000641243", "xref", "NCBITaxon:171288"]],
        "UMLS": [["UMLS:C5580414", "eq", "NCBITaxon:171288"]],
    }
    assert decision_for(decisions, "UMLS:C0317859") == "dropped_partner_conflict"


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_prefers_a_direct_link_to_a_name_through_a_partner(tmp_path, taxdump, name_files):
    """A record linking to a taxon directly should win over one named after it that reaches it through a partner.

    UMLS "Pupa" (the insect stage) has an NCBI atom for NCBITaxon:96459 "Pupa", a genus of snails, and
    MeSH "Pupa" as its heading. MeSH "Pupa, gastropods" cites 96459 itself. MeSH "Pupa" is named after
    the genus, but reaches it only through the CUI, so MeSH "Pupa, gastropods" keeps it; likewise UMLS
    "Pupa", with the atom, beats UMLS "Pupa, gastropods".
    """
    rows, counts, _ = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:C000709673\txref\tNCBITaxon:96459\n",
        UMLS="UMLS:C0034120\teq\tMESH:D011679\n"
        "UMLS:C0034120\teq\tNCBITaxon:96459\n"
        "UMLS:C5433605\teq\tMESH:C000709673\n",
    )

    assert rows == {
        "NCBI_MESH": [["MESH:C000709673", "xref", "NCBITaxon:96459"]],
        "UMLS": [["UMLS:C0034120", "eq", "NCBITaxon:96459"]],
    }
    assert counts["UMLS"]["dropped_partner_conflict"] == 2


# MERGED IDS AFTER AMBIGUOUS DIRECT LINKS


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_does_not_remap_for_a_record_whose_direct_links_were_ambiguous(
    tmp_path, taxdump, name_files
):
    """A merged ID should not place a record whose direct links were all dropped as ambiguous.

    Constructed: UMLS "Acanthocephala" really has NCBI atoms for both homonyms NCBITaxon:10232 and
    NCBITaxon:2316800, but not the merged NCBITaxon:71877 (-> 206318) added here. With the direct links
    gone, nothing would stop the merged ID from placing the CUI under 206318 with no name check.
    """
    rows, counts, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        UMLS="UMLS:C0000881\teq\tNCBITaxon:10232\n"
        "UMLS:C0000881\teq\tNCBITaxon:2316800\n"
        "UMLS:C0000881\teq\tNCBITaxon:71877\n",
    )

    assert rows["UMLS"] == []
    assert counts["UMLS"]["dropped_current_ambiguous"] == 2
    assert counts["UMLS"]["dropped_merged_conflicts_with_direct"] == 1


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_does_not_remap_a_record_that_lost_its_partner_to_another(
    tmp_path, taxdump, name_files
):
    """A merged ID should not place a record whose partner's taxon it lost to another record of its prefix.

    UMLS "Williopsis" cites the merged NCBITaxon:604195 (-> 3713381 "Petasospora"), and its MeSH heading
    cites NCBITaxon:4962 "Williopsis". Constructed: no second CUI carries NCBI's atom for 4962, so UMLS
    "Lentinus" stands in for one. That CUI wins 4962 in step 3d, and "Williopsis" loses its row to the
    MeSH heading. The heading still says what "Williopsis" is, so the merged ID mustn't move it to
    Petasospora: the cut decided which CUI joins Williopsis, not that this one is something else.
    """
    rows, _, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D055320\txref\tNCBITaxon:4962\n",
        UMLS="UMLS:C0997376\teq\tNCBITaxon:604195\n"
        "UMLS:C0997376\teq\tMESH:D055320\n"
        "UMLS:C0023325\teq\tNCBITaxon:4962\n",
    )

    assert rows == {
        "NCBI_MESH": [["MESH:D055320", "xref", "NCBITaxon:4962"]],
        "UMLS": [["UMLS:C0023325", "eq", "NCBITaxon:4962"]],
    }
    assert sorted(d["decision"] for d in decisions if d["identifier"] == "UMLS:C0997376") == [
        "dropped_merged_conflicts_with_direct",
        "dropped_partner_conflict",
    ]


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_does_not_remap_a_record_whose_partner_reaches_another_taxon(
    tmp_path, taxdump, name_files
):
    """A merged ID should not give a record's partner a second taxon.

    Constructed, as no MeSH heading has two CUIs in UMLS 2026AA: MeSH "Daboia" is the heading of both UMLS "Daboia",
    which has NCBI's atom for NCBITaxon:42188, and UMLS "Williopsis", which cites only the merged NCBITaxon:604195
    (-> 3713381 "Petasospora"). Following the merge would leave the heading reaching both taxa.
    """
    rows, _, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        UMLS="UMLS:C0993566\teq\tNCBITaxon:42188\n"
        "UMLS:C0993566\teq\tMESH:D017840\n"
        "UMLS:C0997376\teq\tMESH:D017840\n"
        "UMLS:C0997376\teq\tNCBITaxon:604195\n",
    )

    assert ["UMLS:C0993566", "eq", "NCBITaxon:42188"] in rows["UMLS"]
    assert ["UMLS:C0997376", "eq", "NCBITaxon:3713381"] not in rows["UMLS"]
    assert decision_for(decisions, "UMLS:C0997376") == "dropped_merged_conflicts_with_direct"


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_does_not_remap_to_a_taxon_whose_direct_links_were_ambiguous(
    tmp_path, taxdump, name_files
):
    """A merged ID should not join a taxon whose direct links from records of that prefix were all ambiguous.

    MeSH "Rhodococcus equi" and "Rhodococcus hoagii" both cite NCBITaxon:43767 "Rhodococcus (subgen.
    Prescottella) equi", and neither is named after it, so both rows are dropped. Constructed: MeSH
    "Crustacea" doesn't cite NCBITaxon:1834, merged into 43767; but if a third record did, its merged ID
    shouldn't settle what the direct links couldn't.
    """
    rows, counts, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D016929\txref\tNCBITaxon:43767\n"
        "MESH:C000639876\txref\tNCBITaxon:43767\n"
        "MESH:D003445\txref\tNCBITaxon:1834\n",
    )

    assert rows["NCBI_MESH"] == []
    assert counts["NCBI_MESH"]["dropped_current_ambiguous"] == 2
    assert decision_for(decisions, "MESH:D003445") == "dropped_merged_superseded_by_direct"


@pytest.mark.unit
def test_update_obsolete_ncbitaxon_ids_lets_a_cui_settle_competing_mesh_records(tmp_path, taxdump, name_files):
    """When neither of two MeSH records citing one taxon is named after it, the UMLS row decides which joins it.

    Both MeSH rows are dropped, but UMLS:C5201000 "Rhodococcus hoagii" cites NCBITaxon:43767 directly and
    brings MeSH "Rhodococcus hoagii" with it, while MeSH "Rhodococcus equi" stays with its own CUI. Preferring
    the descriptor D016929 would cut both CUIs from their MeSH records instead (docs/sources/NCBITaxon/README.md,
    "Conflicting current taxon IDs"). Rows from the 2026 MeSH registry and UMLS 2026AA.
    """
    umls = "UMLS:C0010152\teq\tMESH:D016929\nUMLS:C5201000\teq\tMESH:C000639876\nUMLS:C5201000\teq\tNCBITaxon:43767\n"
    rows, _, decisions = update_concords(
        tmp_path,
        taxdump,
        name_files,
        NCBI_MESH="MESH:D016929\txref\tNCBITaxon:43767\nMESH:C000639876\txref\tNCBITaxon:43767\n",
        UMLS=umls,
    )

    assert rows["NCBI_MESH"] == []
    assert rows["UMLS"] == [line.split("\t") for line in umls.splitlines()]
    assert {d["identifier"]: d["decision"] for d in decisions} == {
        "MESH:D016929": "dropped_current_ambiguous",
        "MESH:C000639876": "dropped_current_ambiguous",
    }


# ROW ORDER


def random_taxon_concords(rng, with_merged_ids=True):
    """Return resolve_obsolete_ncbitaxon_ids()'s arguments for a few records with random links and names.

    Four CUIs and three MeSH records link at random to each other, to three current taxa and, unless
    `with_merged_ids` is false, to a merged ID of each. Names come from a small pool, so that ties, contradictions and competing links are all common.
    """
    current = [f"NCBITaxon:{n}" for n in (1, 2, 3)]
    merged = {f"NCBITaxon:9{n}": f"NCBITaxon:{n}" for n in (1, 2, 3)}
    taxon_names = {
        f"NCBITaxon:{n}": {
            f"name {n}": {"scientific name"},
            f"other {n}": {"equivalent name"},
            f"part {n}": {"includes"},
        }
        for n in (1, 2, 3)
    }
    pool = [name for names in taxon_names.values() for name in names] + ["genus name 1", "unrelated"]
    cuis = [f"UMLS:{n}" for n in range(4)]
    headings = [f"MESH:{n}" for n in range(3)]
    taxa = current * 3 + (list(merged) if with_merged_ids else [])
    labels = {record: {rng.choice(pool)} for record in cuis + headings}
    names = {record: labels[record] | set(rng.sample(pool, rng.randint(0, 2))) for record in labels}
    umls = {(cui, "eq", rng.choice(taxa)) for cui in cuis + rng.sample(cuis, 2) if rng.random() < 0.8}
    umls |= {(cui, "eq", rng.choice(headings)) for cui in cuis if rng.random() < 0.7}
    mesh = {(heading, "xref", rng.choice(taxa)) for heading in headings if rng.random() < 0.8}
    return {"UMLS": sorted(umls), "NCBI_MESH": sorted(mesh)}, merged, set(), labels, names, taxon_names


@pytest.mark.unit
@pytest.mark.parametrize("with_merged_ids", [False, True])
def test_resolve_obsolete_ncbitaxon_ids_never_leaves_a_choice_to_row_order(with_merged_ids):
    """Whatever the links and names, the rows kept shouldn't depend on row order, or leave glom() a choice to make.

    glom() keeps one identifier of each prefix per clique, whichever it reads first. So no record may reach two
    taxa, directly or through a partner, and no two records of one prefix may reach the same taxon. The rules
    interact (3b can undo what 3a chose), which hand-written cases only cover one at a time.
    """
    rng = random.Random(1138)
    for case in range(3000):
        concords, *rest = random_taxon_concords(rng, with_merged_ids)
        output, _ = resolve_obsolete_ncbitaxon_ids(concords, *rest)

        shuffled = {name: rng.sample(rows, len(rows)) for name, rows in concords.items()}
        again, _ = resolve_obsolete_ncbitaxon_ids(shuffled, *rest)
        context = f"case {case}: {concords}, labels {rest[2]}, names {rest[3]}"
        assert {k: sorted(v) for k, v in again.items()} == {k: sorted(v) for k, v in output.items()}, context

        taxa_of = defaultdict(set)
        partners = defaultdict(set)
        for subject, _, obj in output["UMLS"] + output["NCBI_MESH"]:
            if obj.startswith("NCBITaxon:"):
                taxa_of[subject].add(obj)
            else:
                partners[subject].add(obj)
                partners[obj].add(subject)
        records_of = defaultdict(set)
        for record in set(taxa_of) | set(partners):
            reached = set().union(*(taxa_of.get(r, set()) for r in {record} | partners[record]))
            assert len(reached) <= 1, f"{record} reaches {reached} in {context}"
            for curie in reached:
                records_of[(record.split(":")[0], curie)].add(record)
        assert all(len(records) == 1 for records in records_of.values()), f"{dict(records_of)} in {context}"


# RECORD NAMES


@pytest.mark.unit
@pytest.mark.parametrize(
    "label, expected",
    [
        ("genus eptesicus", "eptesicus"),  # UMLS:C1271540
        ("molossus rufus (organism)", "molossus rufus"),  # UMLS:C1060081
        ("genus cardinalis (organism)", "cardinalis"),  # UMLS:C1320142
        ("lotus <loteae>", "lotus"),  # UMLS:C0330839
        # A subgenus can share its genus's name, and "(Vinckeia)" is itself the name of one.
        ("bironella <subgenus>", "bironella <subgenus>"),  # UMLS:C0322986
        ("x <flies,subgenus>", "x <flies,subgenus>"),
        ("subgenus osphranter", "subgenus osphranter"),
        ("plasmodium (vinckeia)", "plasmodium (vinckeia)"),
        # Not decorated: a genus whose name ends like a rank, and a rank word with nothing after it.
        ("chalepogenus caeruleus", "chalepogenus caeruleus"),
        ("genus", "genus"),
    ],
)
def test_undecorated_label(label, expected):
    """Only a leading rank from genus up, SNOMED CT's "(organism)" and NCBI's "<...>" should be removed."""
    assert undecorated_label(label) == expected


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
