"""
Unit tests for src/createcompendia/inchi_components.py: splitting multi-component InChIs with RDKit, reading the
reviewed component list, and reducing a salt or hydrate to its parent.

Every InChI below is copied verbatim from PubChem's CID-InChI-Key.gz (downloaded 2026-11-10), with its CID. The
expected component keys were checked against PubChem's own records for the parents: guanidine (CID 3520,
ZRALSGWEFCBTJO-UHFFFAOYSA-N), pethidine (CID 4058, XADCESSVHJOZHK-UHFFFAOYSA-N) and hydrogen chloride (CID 313,
VEXZGXHMUGYJMC-UHFFFAOYSA-N).

write_inchi_components() reads UniChem's structure.tsv.gz, GtoPdb's ligands.tsv and PubChem's CID-InChI-Key.gz. The
readers are tested on rows copied verbatim from those files (tests/data/chemicalparent/unichem-structure-excerpt.tsv:
UCIs 33232698, 148957031 and the InChI beta record 201259320; gtopdb-ligands-excerpt.tsv: ligands 1729 and 8461,
GtoPdb 2026.3.1; pubchem-cid-inchi-key-excerpt.tsv: CIDs 962, 3939, 4058 and 5750, downloaded 2026-11-16). Tests of
what happens after reading put the PubChem InChIs above into UniChem's three-column layout with write_unichem().
"""

import functools
import gzip
import os
import signal
import time
from pathlib import Path

import pytest

from src.createcompendia.inchi_components import (
    BLOCKED,
    DECISIONS_TSV_HEADER,
    EVERY_COMPONENT_DROPPED,
    INORGANIC_PARENT,
    RESOLVED,
    _split_lines,
    has_carbon,
    is_multi_component,
    parent_key,
    read_component_decisions,
    read_gtopdb_inchis,
    read_pubchem_inchis,
    read_unichem_inchis,
    resolve_parent,
    split_inchi,
    write_inchi_components,
    write_salt_parents,
)

# CID 5750, pethidine hydrochloride.
PETHIDINE_HCL = "InChI=1S/C15H21NO2.ClH/c1-3-18-14(17)15(9-11-16(2)12-10-15)13-7-5-4-6-8-13;/h4-8H,3,9-12H2,1-2H3;1H"
# CID 5742, guanidine hydrochloride.
GUANIDINE_HCL = "InChI=1S/CH5N3.ClH/c2-1(3)4;/h(H5,2,3,4);1H"
# CID 1301, naproxen sodium.
NAPROXEN_NA = "InChI=1S/C14H14O3.Na/c1-9(14(15)16)10-3-4-12-8-13(17-2)6-5-11(12)7-10;/h3-9H,1-2H3,(H,15,16);/q;+1/p-1"
# CID 3939, lithium hydroxide: standard InChI writes hydroxide as a deprotonated water component.
LITHIUM_HYDROXIDE = "InChI=1S/Li.H2O/h;1H2/q+1;/p-1"
# CID 11194182 (a large fused polyaromatic tetrahydrochloride): its main fragment sanitizes but RDKit can't kekulize
# it when generating the InChI, which crashed the first full run.
UNKEKULIZABLE = "InChI=1S/C78H42N4O4.4ClH/c1-81(5-9-85-13-11-83-7-3-79)15-75-67-53-43-32-23-19-20-22-27-21(19)28-25-30(23)38(43)49-41-34(25)45-36(28)47-40(27)48-37-29(22)26-31-24(20)33(32)44-39(31)50-42-35(26)46(37)58-62-52(42)64(60(50)68(75)54(44)53)74-66-65-71-61(51(41)63(59(49)67)73(65)78(74,75)18-81)57(45)69-55(47)56(48)70(58)77(72(62)66)17-82(2,16-76(69,71)77)6-10-86-14-12-84-8-4-80;;;;/h3-18,79-80H2,1-2H3;4*1H/q+2;;;;/p-2"
# UniChem UCI 1065244, magnesium sulfate, from structure.tsv.gz (downloaded 2026-11-13).
MAGNESIUM_SULFATE = "InChI=1S/Mg.H2O4S/c;1-5(2,3)4/h;(H2,1,2,3,4)/q+2;/p-2"
# UniChem UCI 24780583, lithium salicylate, from structure.tsv.gz (downloaded 2026-11-16).
LITHIUM_SALICYLATE = "InChI=1S/C7H6O3.Li/c8-6-4-2-1-3-5(6)7(9)10;/h1-4,8H,(H,9,10);/q;+1/p-1"
# UniChem UCI 1075713, strontium ranelate, from structure.tsv.gz (downloaded 2026-11-16).
STRONTIUM_RANELATE = (
    "InChI=1S/C12H10N2O8S.2Sr/c13-2-6-5(1-7(15)16)10(12(21)22)23-11(6)14(3-8(17)18)4-9(19)20;;"
    "/h1,3-4H2,(H,15,16)(H,17,18)(H,19,20)(H,21,22);;/q;2*+2/p-4"
)
# CID 4058, pethidine itself: a single component.
PETHIDINE = "InChI=1S/C15H21NO2/c1-3-18-14(17)15(9-11-16(2)12-10-15)13-7-5-4-6-8-13/h4-8H,3,9-12H2,1-2H3"

HCL_PARENT = "VEXZGXHMUGYJMC-UHFFFAOYSA"
WATER_PARENT = "XLYOFNOQVPJJNP-UHFFFAOYSA"
SODIUM_ION_PARENT = "FKNQFGJONOIPTF-UHFFFAOYSA"
LITHIUM_ION_PARENT = "HBBGRARXTFLTSG-UHFFFAOYSA"
MAGNESIUM_ION_PARENT = "JLVVSXFLKOJNIY-UHFFFAOYSA"
SULFURIC_ACID_PARENT = "QAOWNCQODCNURD-UHFFFAOYSA"


DATA = Path(__file__).parent.parent / "data" / "chemicalparent"
UNICHEM_EXCERPT = DATA / "unichem-structure-excerpt.tsv"
GTOPDB_EXCERPT = DATA / "gtopdb-ligands-excerpt.tsv"
PUBCHEM_EXCERPT = DATA / "pubchem-cid-inchi-key-excerpt.tsv"
# The reviewed component list the pipeline reads.
SHIPPED_DECISIONS = Path(__file__).parent.parent.parent / "input_data" / "chemical_parent_components.tsv"


def write_unichem(tmp_path, rows):
    """Write a gzipped UniChem structure file holding the given (UCI, InChI, InChIKey) rows; return its path."""
    path = tmp_path / "structure.tsv.gz"
    with gzip.open(path, "wt") as f:
        f.write("UCI\tSTANDARDINCHI\tSTANDARDINCHIKEY\n")
        f.writelines(f"{uci}\t{inchi}\t{key}\n" for uci, inchi, key in rows)
    return str(path)


def gzip_unichem_excerpt(tmp_path):
    """Gzip the verbatim UniChem excerpt, as UniChem ships it; return the path."""
    path = tmp_path / "structure.tsv.gz"
    with gzip.open(path, "wt") as f:
        f.write(UNICHEM_EXCERPT.read_text())
    return str(path)


def write_empty_gtopdb(tmp_path):
    """Write a GtoPdb ligands file with the excerpt's version and header lines and no ligands; return its path."""
    path = tmp_path / "ligands.tsv"
    path.write_text("".join(GTOPDB_EXCERPT.read_text().splitlines(keepends=True)[:2]))
    return str(path)


def gzip_pubchem(tmp_path, text=""):
    """Gzip PubChem CID-InChI-Key text (by default none, an empty file) as PubChem ships it; return the path."""
    path = tmp_path / "CID-InChI-Key.gz"
    with gzip.open(path, "wt") as f:
        f.write(text)
    return str(path)


def components_outputs(tmp_path):
    """The (components, carbon-free parent keys, InChI parent keys) paths write_inchi_components() writes."""
    return (
        str(tmp_path / "components.tsv"),
        str(tmp_path / "carbon_free.tsv"),
        str(tmp_path / "inchi_parent_keys.tsv.gz"),
    )


def read_parent_keys(path):
    """The rows of a gzipped InChI parent keys file after its header, in order."""
    with gzip.open(path, "rt") as f:
        lines = f.read().splitlines()
    assert lines[0] == "parent_key"
    return lines[1:]


def write_decisions(path, rows):
    """Write a component list with the given (parent key, decision) rows."""
    lines = ["\t".join(DECISIONS_TSV_HEADER)] + [f"{key}\t{decision}\t\t\t\t" for key, decision in rows]
    path.write_text("\n".join(lines) + "\n")
    return str(path)


def split_lines_hanging_on(hanging_inchikey, lines):
    """A write_inchi_components() worker that never returns on ``hanging_inchikey``, and otherwise splits as usual.

    It stands in for an InChI RDKit's parser hangs on, as RDKit 2026.9.1 did on the pentafoil knot (CID 53389302).
    The test can't rely on RDKit to hang, because a later release may parse the same InChI; 2026.9.3 does. Sleeping
    is a fair stand-in: a timed-out worker is killed with a signal, which stops it in Python or in RDKit's C++ alike.
    It must be a module-level function so the spawned workers can unpickle it.
    """
    if any(inchikey == hanging_inchikey for inchikey, _ in lines):
        time.sleep(600)
    return _split_lines(lines)


def split_lines_crashing_on(crashing_inchikey, lines):
    """A write_inchi_components() worker that dies on ``crashing_inchikey``, and otherwise splits as usual.

    It stands in for an InChI that crashes RDKit's C++ or gets its worker killed for running out of memory. SIGKILL
    is what the kernel's out-of-memory killer sends, and unlike SIGSEGV or SIGABRT it leaves no crash report behind.
    It must be a module-level function so the spawned workers can unpickle it.
    """
    if any(inchikey == crashing_inchikey for inchikey, _ in lines):
        os.kill(os.getpid(), signal.SIGKILL)
    return _split_lines(lines)


# SPLITTING


@pytest.mark.unit
def test_multi_component_is_read_from_the_formula_layer():
    """A dot in the formula layer marks a multi-component InChI; a single compound is not one."""
    assert is_multi_component(PETHIDINE_HCL)
    assert not is_multi_component(PETHIDINE)


@pytest.mark.unit
def test_split_hydrochloride_gives_parent_and_hcl_keys():
    """Pethidine HCl should split into pethidine (PubChem's own key for CID 4058) and HCl, largest first."""
    assert [(key, heavy) for key, heavy, _ in split_inchi(PETHIDINE_HCL)] == [
        ("XADCESSVHJOZHK-UHFFFAOYSA-N", 18),
        ("VEXZGXHMUGYJMC-UHFFFAOYSA-N", 1),
    ]


@pytest.mark.unit
def test_split_sodium_salt_keeps_the_anion_charge():
    """Naproxen sodium should split into the naproxen anion (-M) and the sodium cation."""
    keys = [key for key, _, _ in split_inchi(NAPROXEN_NA)]
    assert keys == ["CMWTZPSULFXXJA-UHFFFAOYSA-M", "FKNQFGJONOIPTF-UHFFFAOYSA-N"]


@pytest.mark.unit
def test_unparseable_inchi_returns_none():
    """An InChI RDKit can't parse should give None, so the caller counts it and the record keeps its own key."""
    assert split_inchi("InChI=1S/not-an-inchi") is None


@pytest.mark.unit
def test_fragment_that_cannot_be_kekulized_returns_none():
    """A fragment RDKit sanitizes but can't kekulize for its InChI should make the InChI unsplittable, not crash."""
    assert split_inchi(UNKEKULIZABLE) is None


@pytest.mark.unit
def test_parent_key_drops_protonation_block():
    """A component's parent key is its InChIKey without the protonation block."""
    assert parent_key("CMWTZPSULFXXJA-UHFFFAOYSA-M") == "CMWTZPSULFXXJA-UHFFFAOYSA"
    with pytest.raises(ValueError):
        parent_key("CMWTZPSULFXXJA-UHFFFAOYSA")


@pytest.mark.unit
def test_read_unichem_and_gtopdb_inchis(tmp_path):
    """Both readers should yield (InChIKey, InChI) for every row of the verbatim excerpts, unquoting GtoPdb's."""
    unichem = list(read_unichem_inchis(gzip_unichem_excerpt(tmp_path)))
    assert [key for key, _ in unichem] == [
        "DZHPOMAJVHEXQE-UHFFFAOYSA-N",
        "YIGYGHCZJVBIHC-UHFFFAOYSA-N",
        "MNCFTHPAOBNIAB-UHFFFAOYBA-N",
    ]
    gtopdb = list(read_gtopdb_inchis(str(GTOPDB_EXCERPT)))
    assert [key for key, _ in gtopdb] == ["MMPTYEXNPWSTOR-UHFFFAOYSA-N", "WWHGFIXWBLHHQB-UHFFFAOYSA-N"]
    assert all(inchi.startswith("InChI=1S/") for _, inchi in unichem[:2] + gtopdb)


@pytest.mark.unit
def test_read_unichem_inchis_rejects_unexpected_header(tmp_path):
    """A changed UniChem header should fail loudly, as read_inchikeys() does."""
    path = tmp_path / "structure.tsv.gz"
    with gzip.open(path, "wt") as f:
        f.write("UCI\tINCHI\tINCHIKEY\n")
    with pytest.raises(ValueError, match="unexpected header"):
        list(read_unichem_inchis(str(path)))


@pytest.mark.unit
def test_write_inchi_components_from_unichem_and_gtopdb(tmp_path):
    """Only multi-component InChIs from either source should be written, one row per distinct component."""
    out, carbon_free, parent_keys = components_outputs(tmp_path)
    out, carbon_free = Path(out), Path(carbon_free)
    counts = write_inchi_components(
        gzip_unichem_excerpt(tmp_path),
        str(GTOPDB_EXCERPT),
        gzip_pubchem(tmp_path),
        str(out),
        str(carbon_free),
        parent_keys,
        processes=1,
    )
    keys = [line.split("\t")[0] for line in out.read_text().splitlines()[1:]]
    # UCI 33232698 is a single component and the InChI beta record 201259320 isn't standard, so both are skipped;
    # the three salts give two components each.
    assert sorted(set(keys)) == [
        "MMPTYEXNPWSTOR-UHFFFAOYSA-N",
        "WWHGFIXWBLHHQB-UHFFFAOYSA-N",
        "YIGYGHCZJVBIHC-UHFFFAOYSA-N",
    ]
    assert counts == {
        "multi_component_inchis": 3,
        "component_rows": 6,
        "unparseable_inchis": 0,
        "timed_out_inchis": 0,
        "crashed_inchis": 0,
        "non_standard_inchis_skipped": 1,
        "non_v1_inchikeys_skipped": 0,
        "repeated_multi_component_inchis_skipped": 0,
        "carbon_free_parent_keys": 0,
    }
    assert carbon_free.read_text() == "parent_key\n"
    # Every standard InChI read, in reading order: UniChem's two, then GtoPdb's two.
    assert read_parent_keys(parent_keys) == [
        "DZHPOMAJVHEXQE-UHFFFAOYSA",
        "YIGYGHCZJVBIHC-UHFFFAOYSA",
        "MMPTYEXNPWSTOR-UHFFFAOYSA",
        "WWHGFIXWBLHHQB-UHFFFAOYSA",
    ]


@pytest.mark.unit
def test_hanging_inchi_times_out_without_losing_its_chunk(tmp_path):
    """An InChI whose split never returns should be counted as timed out, and its chunk-mates still split."""
    guanidine_hcl_key = "PJJJBBJSCAKJQF-UHFFFAOYSA-N"
    unichem = write_unichem(
        tmp_path,
        [("1", GUANIDINE_HCL, guanidine_hcl_key), ("2", PETHIDINE_HCL, "WCNLCIJMFAJCPX-UHFFFAOYSA-N")],
    )
    out = tmp_path / "components.tsv"
    counts = write_inchi_components(
        unichem,
        write_empty_gtopdb(tmp_path),
        gzip_pubchem(tmp_path),
        str(out),
        str(tmp_path / "carbon_free.tsv"),
        str(tmp_path / "inchi_parent_keys.tsv.gz"),
        processes=1,
        chunk_timeout=1,
        item_timeout=2,
        split_lines=functools.partial(split_lines_hanging_on, guanidine_hcl_key),
    )
    assert {line.split("\t")[0] for line in out.read_text().splitlines()[1:]} == {"WCNLCIJMFAJCPX-UHFFFAOYSA-N"}
    assert counts["timed_out_inchis"] == 1
    assert counts["multi_component_inchis"] == 2


@pytest.mark.unit
def test_crashing_inchi_costs_only_itself(tmp_path):
    """An InChI that kills its worker should be counted as crashed, and its chunk-mates still split."""
    guanidine_hcl_key = "PJJJBBJSCAKJQF-UHFFFAOYSA-N"
    unichem = write_unichem(
        tmp_path,
        [("1", GUANIDINE_HCL, guanidine_hcl_key), ("2", PETHIDINE_HCL, "WCNLCIJMFAJCPX-UHFFFAOYSA-N")],
    )
    out = tmp_path / "components.tsv"
    counts = write_inchi_components(
        unichem,
        write_empty_gtopdb(tmp_path),
        gzip_pubchem(tmp_path),
        str(out),
        str(tmp_path / "carbon_free.tsv"),
        str(tmp_path / "inchi_parent_keys.tsv.gz"),
        processes=1,
        split_lines=functools.partial(split_lines_crashing_on, guanidine_hcl_key),
    )
    assert {line.split("\t")[0] for line in out.read_text().splitlines()[1:]} == {"WCNLCIJMFAJCPX-UHFFFAOYSA-N"}
    assert counts["crashed_inchis"] == 1
    assert counts["timed_out_inchis"] == 0
    assert counts["multi_component_inchis"] == 2


@pytest.mark.unit
def test_too_many_crashes_fail_the_rule(tmp_path):
    """Past max_crashed dead workers, the workers are failing rather than a few InChIs, so the rule should raise."""
    guanidine_hcl_key = "PJJJBBJSCAKJQF-UHFFFAOYSA-N"
    unichem = write_unichem(tmp_path, [("1", GUANIDINE_HCL, guanidine_hcl_key)])
    with pytest.raises(RuntimeError, match="lost their worker"):
        write_inchi_components(
            unichem,
            write_empty_gtopdb(tmp_path),
            gzip_pubchem(tmp_path),
            *components_outputs(tmp_path),
            processes=1,
            max_crashed=0,
            split_lines=functools.partial(split_lines_crashing_on, guanidine_hcl_key),
        )


@pytest.mark.unit
def test_read_pubchem_inchis(tmp_path):
    """The PubChem reader should yield (InChIKey, InChI) for every row of the verbatim excerpt, which has no header."""
    pubchem = list(read_pubchem_inchis(gzip_pubchem(tmp_path, PUBCHEM_EXCERPT.read_text())))
    assert pubchem == [
        ("XLYOFNOQVPJJNP-UHFFFAOYSA-N", "InChI=1S/H2O/h1H2"),
        ("WMFOQBRAJBCJND-UHFFFAOYSA-M", LITHIUM_HYDROXIDE),
        ("XADCESSVHJOZHK-UHFFFAOYSA-N", PETHIDINE),
        ("WCNLCIJMFAJCPX-UHFFFAOYSA-N", PETHIDINE_HCL),
    ]


@pytest.mark.unit
def test_read_pubchem_inchis_rejects_a_reshaped_line(tmp_path):
    """A line that isn't CID, InChI, InChIKey should fail loudly, as make_pubchem_inchikey_concord() does."""
    with pytest.raises(ValueError, match="expected CID, InChI, InChIKey"):
        list(read_pubchem_inchis(gzip_pubchem(tmp_path, "5750\tWCNLCIJMFAJCPX-UHFFFAOYSA-N\n")))


@pytest.mark.unit
def test_pubchem_only_structures_are_split_and_listed(tmp_path):
    """A salt and a carbon-free structure found only in PubChem's file should be split and listed like UniChem's.

    Since #1207 a PubChem CID's INCHIKEY comes from CID-InChI-Key.gz, so a key only that file has must reach both
    the components file and the carbon-free list, or its salt is never mapped and its charge states group.
    """
    out, carbon_free, parent_keys = components_outputs(tmp_path)
    counts = write_inchi_components(
        write_unichem(tmp_path, []),
        write_empty_gtopdb(tmp_path),
        gzip_pubchem(tmp_path, PUBCHEM_EXCERPT.read_text()),
        out,
        carbon_free,
        parent_keys,
        processes=1,
    )
    assert {line.split("\t")[0] for line in Path(out).read_text().splitlines()[1:]} == {
        "WMFOQBRAJBCJND-UHFFFAOYSA-M",
        "WCNLCIJMFAJCPX-UHFFFAOYSA-N",
    }
    assert counts["multi_component_inchis"] == 2
    # Water (CID 962) and lithium hydroxide (CID 3939) have no carbon.
    assert Path(carbon_free).read_text() == "parent_key\nWMFOQBRAJBCJND-UHFFFAOYSA\nXLYOFNOQVPJJNP-UHFFFAOYSA\n"
    assert read_parent_keys(parent_keys) == [
        WATER_PARENT,
        "WMFOQBRAJBCJND-UHFFFAOYSA",
        "XADCESSVHJOZHK-UHFFFAOYSA",
        "WCNLCIJMFAJCPX-UHFFFAOYSA",
    ]


@pytest.mark.unit
def test_key_in_two_sources_is_split_once(tmp_path):
    """Pethidine HCl in both UniChem and PubChem should be split once, and the repeat counted."""
    out, carbon_free, parent_keys = components_outputs(tmp_path)
    counts = write_inchi_components(
        write_unichem(tmp_path, [("1", PETHIDINE_HCL, "WCNLCIJMFAJCPX-UHFFFAOYSA-N")]),
        write_empty_gtopdb(tmp_path),
        gzip_pubchem(tmp_path, PUBCHEM_EXCERPT.read_text()),
        out,
        carbon_free,
        parent_keys,
        processes=1,
    )
    keys = [line.split("\t")[0] for line in Path(out).read_text().splitlines()[1:]]
    assert keys.count("WCNLCIJMFAJCPX-UHFFFAOYSA-N") == 2  # its two components, once
    assert counts["repeated_multi_component_inchis_skipped"] == 1
    assert counts["multi_component_inchis"] == 2


@pytest.mark.unit
def test_standard_inchi_with_non_v1_key_is_skipped_before_splitting(tmp_path):
    """A standard InChI whose key isn't a v1 InChIKey should be counted and left out, so write_salt_parents() runs.

    Its key has the shape of UniChem's InChI beta key (flag ``B``), which INCHIKEY_PATTERN rejects; parent_key()
    would raise on it in write_salt_parents().
    """
    out, carbon_free, parent_keys = components_outputs(tmp_path)
    counts = write_inchi_components(
        write_unichem(
            tmp_path,
            [("1", PETHIDINE_HCL, "WCNLCIJMFAJCPX-UHFFFAOYBA-N"), ("2", GUANIDINE_HCL, "PJJJBBJSCAKJQF-UHFFFAOYSA-N")],
        ),
        write_empty_gtopdb(tmp_path),
        gzip_pubchem(tmp_path),
        out,
        carbon_free,
        parent_keys,
        processes=1,
    )
    assert counts["non_v1_inchikeys_skipped"] == 1
    assert counts["multi_component_inchis"] == 1
    assert read_parent_keys(parent_keys) == ["PJJJBBJSCAKJQF-UHFFFAOYSA"]
    decisions = write_decisions(tmp_path / "list.tsv", [(HCL_PARENT, "drop")])
    salt_counts = write_salt_parents(out, decisions, str(tmp_path / "salt_parents.tsv"))
    assert salt_counts["records"] == 1


# RESOLVING A PARENT


def components(inchi):
    """The (component InChIKey, component InChI) pairs resolve_parent() takes, split from a record's InChI."""
    return [(key, component_inchi) for key, _, component_inchi in split_inchi(inchi)]


@pytest.mark.unit
def test_salt_resolves_to_parent_when_counterion_is_dropped():
    """With HCl marked drop, pethidine HCl should map to pethidine's parent key."""
    assert resolve_parent(components(PETHIDINE_HCL), {HCL_PARENT: "drop"}) == (RESOLVED, "XADCESSVHJOZHK-UHFFFAOYSA")


@pytest.mark.unit
def test_unlisted_counterion_blocks_the_mapping():
    """An unreviewed component is kept, so a salt whose counterion isn't listed keeps its own key."""
    assert resolve_parent(components(NAPROXEN_NA), {HCL_PARENT: "drop"}) == (BLOCKED, None)


@pytest.mark.unit
def test_keep_decision_blocks_like_an_unlisted_component():
    """A component marked keep (e.g. a metal centre) must never be dropped."""
    assert resolve_parent(components(NAPROXEN_NA), {SODIUM_ION_PARENT: "keep"}) == (BLOCKED, None)


@pytest.mark.unit
def test_all_components_dropped_keeps_own_key():
    """If every component is on the drop list (here hydroxide as water, and lithium), there is no parent to map to.

    The shipped list keeps lithium; this list drops it only to exercise the every-component-dropped path.
    """
    decisions = {WATER_PARENT: "drop", LITHIUM_ION_PARENT: "drop"}
    assert resolve_parent(components(LITHIUM_HYDROXIDE), decisions) == (EVERY_COMPONENT_DROPPED, None)


@pytest.mark.unit
def test_inorganic_ion_left_over_keeps_own_key():
    """With water dropped, lithium hydroxide leaves only Li+: an inorganic ion, so it must not map onto lithium."""
    assert resolve_parent(components(LITHIUM_HYDROXIDE), {WATER_PARENT: "drop"}) == (INORGANIC_PARENT, None)


@pytest.mark.unit
def test_magnesium_sulfate_does_not_collapse_into_the_magnesium_cation():
    """Mg2+ is kept and sulfate dropped, but magnesium sulfate is a drug of its own and must keep its own key."""
    decisions = {MAGNESIUM_ION_PARENT: "keep", SULFURIC_ACID_PARENT: "drop"}
    assert resolve_parent(components(MAGNESIUM_SULFATE), decisions) == (INORGANIC_PARENT, None)


@pytest.mark.unit
@pytest.mark.parametrize(
    "inchi",
    [
        pytest.param(LITHIUM_SALICYLATE, id="lithium salicylate"),
        pytest.param(STRONTIUM_RANELATE, id="strontium ranelate"),
    ],
)
def test_shipped_list_keeps_salts_whose_metal_is_the_active_part(inchi):
    """With the list Babel ships, a lithium or strontium salt must not map onto its organic anion.

    In these salts the metal is the drug, so dropping it as a counterion would conflate lithium salicylate with
    salicylic acid and strontium ranelate with ranelic acid. Whether the record ends up BLOCKED or INORGANIC_PARENT
    depends on how the anion is listed; either way it keeps its own key.
    """
    decisions = read_component_decisions(SHIPPED_DECISIONS)
    outcome, parent = resolve_parent(components(inchi), decisions)
    assert parent is None
    assert outcome in (BLOCKED, INORGANIC_PARENT)


@pytest.mark.unit
@pytest.mark.parametrize(
    "inchi, expected",
    [
        (PETHIDINE, True),
        ("InChI=1S/CH4/h1H4", True),
        ("InChI=1S/Mg/q+2", False),
        ("InChI=1S/ClH/h1H", False),  # Cl, not C
        ("InChI=1S/Ca/q+2", False),  # Ca, not C
        ("InChI=1S/Co", False),  # Co, not C
        # Hydroxide and ammonium, from UniChem's structure.tsv.gz (downloaded 2026-11-16) for keys
        # XLYOFNOQVPJJNP-UHFFFAOYSA-M and QGZKDVFQNNGYKY-UHFFFAOYSA-O.
        ("InChI=1S/H2O/h1H2/p-1", False),
        ("InChI=1S/H3N/h1H3/p+1", False),
    ],
)
def test_has_carbon_reads_elements_not_letters(inchi, expected):
    """Carbon is the element C in the formula layer; Cl, Ca and Co must not count."""
    assert has_carbon(inchi) is expected


# THE REVIEWED LIST


@pytest.mark.unit
def test_read_component_decisions(tmp_path):
    """A valid list should load into {parent key: decision}."""
    path = write_decisions(tmp_path / "list.tsv", [(HCL_PARENT, "drop"), (SODIUM_ION_PARENT, "keep")])
    assert read_component_decisions(path) == {HCL_PARENT: "drop", SODIUM_ION_PARENT: "keep"}


@pytest.mark.unit
@pytest.mark.parametrize(
    "rows",
    [
        [(HCL_PARENT, "remove")],  # unknown decision
        [(HCL_PARENT + "-N", "drop")],  # a full key, not a parent key
        [(HCL_PARENT, "drop"), (HCL_PARENT, "keep")],  # listed twice
    ],
)
def test_read_component_decisions_rejects_bad_edits(tmp_path, rows):
    """A bad edit to the reviewed list should fail loudly rather than silently change what gets dropped."""
    with pytest.raises(ValueError):
        read_component_decisions(write_decisions(tmp_path / "list.tsv", rows))


# WRITING SALT PARENTS


@pytest.mark.unit
def test_write_salt_parents_resolves_blocks_and_counts(tmp_path):
    """Pethidine HCl should resolve, naproxen sodium stay blocked (Na+ unlisted), and LiOH have every part dropped."""
    unichem = write_unichem(
        tmp_path,
        [
            ("1", PETHIDINE_HCL, "WCNLCIJMFAJCPX-UHFFFAOYSA-N"),
            ("2", NAPROXEN_NA, "CDBRNDSHEYLDJV-UHFFFAOYSA-M"),
            ("3", LITHIUM_HYDROXIDE, "WMFOQBRAJBCJND-UHFFFAOYSA-M"),
        ],
    )
    components, carbon_free, parent_keys = components_outputs(tmp_path)
    carbon_free = Path(carbon_free)
    write_inchi_components(
        unichem, write_empty_gtopdb(tmp_path), gzip_pubchem(tmp_path), components, str(carbon_free), parent_keys, 1
    )
    # Lithium hydroxide is the one InChI without carbon.
    assert carbon_free.read_text() == "parent_key\nWMFOQBRAJBCJND-UHFFFAOYSA\n"
    decisions = write_decisions(
        tmp_path / "list.tsv", [(HCL_PARENT, "drop"), (WATER_PARENT, "drop"), (LITHIUM_ION_PARENT, "drop")]
    )
    out = tmp_path / "salt_parents.tsv"
    counts = write_salt_parents(str(components), decisions, str(out))
    assert out.read_text().splitlines() == [
        "salt_parent_key\tparent_key",
        "WCNLCIJMFAJCPX-UHFFFAOYSA\tXADCESSVHJOZHK-UHFFFAOYSA",
    ]
    assert counts == {"records": 3, "resolved": 1, "every_component_dropped": 1, "inorganic_parent": 0, "blocked": 1}
