"""Tests for src/util.py helpers."""

import duckdb
import pytest
import yaml

import src.util
from src.LabeledID import LabeledID
from src.util import (
    Text,
    check_biolink_version,
    curie_format_problem,
    ensure_parent_dir,
    get_biolink_prefix_map,
    safe_load_yaml_unique_keys,
    sql_list,
    sql_str,
)

# CHECK_BIOLINK_VERSION

BIOLINK_SHA = "b0d9ef6494af9b3ab931e9505d446ca8c212f50f"


@pytest.mark.unit
@pytest.mark.parametrize("version", ["v4.6.0", "v3.5.4", "v4.2.6-rc5", BIOLINK_SHA])
def test_check_biolink_version_accepts_tags_and_commits(version):
    check_biolink_version(version)


@pytest.mark.unit
@pytest.mark.parametrize("version", ["4.6.0", "4.2.6-rc5"])
def test_check_biolink_version_says_how_to_write_a_bare_release_number(version):
    with pytest.raises(ValueError, match=f"Write it as v{version}"):
        check_biolink_version(version)


@pytest.mark.unit
@pytest.mark.parametrize(
    "version",
    ["", "v4.6", "vv4.6.0", "master", "v4.6.0\n", BIOLINK_SHA[:-1], BIOLINK_SHA.upper(), f"v{BIOLINK_SHA}"],
)
def test_check_biolink_version_refuses_anything_else(version):
    with pytest.raises(ValueError, match="is not a Biolink Model release tag") as error:
        check_biolink_version(version)
    assert "Write it as" not in str(error.value)


@pytest.mark.unit
def test_prefix_map_refuses_biolink_2(monkeypatch):
    monkeypatch.setattr(src.util, "get_config", lambda: {"biolink_version": "v2.4.7"})
    with pytest.raises(RuntimeError, match="v2.4.7 is not supported"):
        get_biolink_prefix_map()


# GET_BIOLINK_MODEL_TOOLKIT
# Which files a Toolkit is built from, vendored or fetched, is unit-tested in tests/test_biolink_model_vendoring.py.


@pytest.mark.unit
def test_toolkit_is_cached_per_version(monkeypatch):
    """Two calls for the same version should return the same Toolkit, and different versions should not share one.

    Building a Toolkit parses biolink-model.yaml through linkml, after fetching it from GitHub for a version that
    isn't vendored. write_compendium() builds a NodeFactory -- and so a Toolkit -- on every call, and the chemical
    build calls write_compendium once per entry in config.yaml: chemical_outputs, so without the cache that is eight
    parses in one rule. The Toolkit is stubbed, and the versions are ones no other test asks for, since the cache
    outlives the test.
    """
    from src.util import get_biolink_model_toolkit

    monkeypatch.setattr(src.util, "Toolkit", lambda schema, predicate_map: object())
    assert get_biolink_model_toolkit("v0.0.1") is get_biolink_model_toolkit("v0.0.1")
    assert get_biolink_model_toolkit("v0.0.1") is not get_biolink_model_toolkit("v0.0.2")


@pytest.mark.unit
def test_biolink_prefix_map_loads_for_the_configured_version(no_network):
    """get_biolink_prefix_map() should load config.yaml's biolink_version and round-trip Babel's Orphanet CURIEs.

    v4.5.0 deleted the prefix map file it used to read, and the one it reads now maps two prefixes to one URI, so
    either a wrong path or a strict curies load fails here. A unit test, since the configured version is read from
    the copy vendored in input_data/biolink_model/.
    """
    converter = get_biolink_prefix_map()
    assert converter.expand("ORDO:Orphanet_558") == "http://www.orpha.net/ORDO/Orphanet_558"
    assert converter.compress("http://www.orpha.net/ORDO/Orphanet_558") == "ORDO:Orphanet_558"


@pytest.mark.network
def test_toolkit_loads_unvendored_commit_from_github():
    """get_biolink_model_toolkit() should build a working Toolkit from GitHub for a commit SHA that isn't vendored.

    The one real fetch of the fallback path: biolink-model.yaml, the attributes.yaml it imports and
    predicate_mapping.yaml, all at that commit.
    """
    from src.util import get_biolink_model_toolkit

    # The SHA set in config.yaml for the 1.17 build (a post-4.4.2 commit).
    toolkit = get_biolink_model_toolkit("b0d9ef6494af9b3ab931e9505d446ca8c212f50f")
    assert toolkit.get_element("chemical entity") is not None


@pytest.mark.unit
class TestEnsureParentDir:
    """Unit tests for ensure_parent_dir(), which every output-writing module calls before writing."""

    def test_missing_parents_are_created(self, tmp_path):
        """A path several directories deep should have all of its parents created."""
        output_file = tmp_path / "does" / "not" / "exist" / "output.txt"
        ensure_parent_dir(str(output_file))
        assert output_file.parent.is_dir()

    def test_existing_parent_is_not_an_error(self, tmp_path):
        """An already-existing parent directory should be left alone rather than raising."""
        output_file = tmp_path / "output.txt"
        ensure_parent_dir(str(output_file))
        assert tmp_path.is_dir()

    def test_bare_filename_does_not_raise(self, tmp_path, monkeypatch):
        """A bare filename has no directory component (os.path.dirname returns ''), and
        os.makedirs('') raises FileNotFoundError even though the path is valid in the CWD --
        so this should be a no-op rather than an error."""
        monkeypatch.chdir(tmp_path)
        ensure_parent_dir("output.txt")
        assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
class TestOmimCurie:
    """Unit tests for Text.omim_curie(), which splits OMIM phenotypic series off to OMIM.PS."""

    def test_plain_entry_becomes_an_omim_curie(self):
        """An ordinary MIM number is an OMIM identifier."""
        assert Text.omim_curie("115210") == "OMIM:115210"

    def test_phenotypic_series_becomes_an_omim_ps_curie(self):
        """OMIM writes a phenotypic series "PS303350"; the "PS" belongs to Babel's prefix, so it
        must be stripped from the local id rather than carried into OMIM:PS303350 -- which would
        ship an identifier no ids file carries but write_compendium still keeps, OMIM being a
        registered biolink:Disease prefix."""
        assert Text.omim_curie("PS303350") == "OMIM.PS:303350"

    def test_opt_to_curie_uses_the_same_rule(self):
        """omim.org URLs reach the same helper, so the two call sites cannot drift."""
        assert Text.opt_to_curie("https://omim.org/PS303350") == "OMIM.PS:303350"
        assert Text.opt_to_curie("https://omim.org/115210") == "OMIM:115210"


# CURIE FORMAT


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie",
    [
        # Malformed CURIEs shipped in babel-1.18 (2026jul22).
        "UniProtKB:P0DP24|P0DP23|P0DP25",  # #1109
        "doi:10.3760/cma. j. issn.2095-4352. 2014. 07.015",  # PMID:25027433, #1112
        "doi:10.31857/S0026898424050076, EDN: HUNTKB",  # PMID:39970118, #1112
        "PMID:25167691 ",  # trailing space, from the EFO xrefs
        "PMID:1\t2",
        "NCIT:C123 ",  # non-breaking space
        "MONDO:0000001\x00",
        "MONDO0000001",
        ":0000001",
        "MONDO:",
    ],
)
def test_curie_format_problem_rejects_malformed_curies(curie):
    """Should report a problem for whitespace, "|", control characters, or a missing prefix/local ID."""
    assert curie_format_problem(curie) is not None


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie",
    [
        # Real shipped CURIEs whose local IDs use punctuation that an "alphanumeric only" rule would reject.
        "INCHIKEY:RGXATDXOZOLMMY-UHFFFAOYSA-N",
        "PANTHER.FAMILY:PTHR24377:SF1013",
        "UniProtKB:P0DP24-1",
        "EC:7.6.2.4",
        "ENSEMBL:F53B6.2c.1",
        "REACT:R-HSA-937045",
        "icd11:2A81.Z",
        "doi:10.1097/01.brs.0000182083.43553.fa",
    ],
)
def test_curie_format_problem_accepts_valid_punctuation(curie):
    """Should accept real CURIEs whose local IDs contain punctuation, including further colons."""
    assert curie_format_problem(curie) is None


# YAML LOADING


@pytest.mark.unit
def test_safe_load_yaml_unique_keys_reads_what_safe_load_reads():
    """A document without repeated keys, nested mappings included, should load exactly as yaml.safe_load()."""
    text = "a: [1, 2]\nb:\n  c: x\n  d: y\n"
    assert safe_load_yaml_unique_keys(text) == yaml.safe_load(text)


@pytest.mark.unit
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("a: 1\nb: 2\na: 3\n", id="top-level"),
        pytest.param("outer:\n  a: 1\n  a: 2\n", id="nested"),
    ],
)
def test_safe_load_yaml_unique_keys_refuses_a_repeated_key(text):
    """A mapping that repeats a key should raise, naming the key, where yaml.safe_load() would silently keep the
    last value."""
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key 'a'"):
        safe_load_yaml_unique_keys(text)


# SQL LITERALS


@pytest.mark.unit
def test_sql_str_and_sql_list_survive_an_embedded_quote():
    """A value holding a single quote (a path like gaurav's-builds) should round-trip through DuckDB unchanged."""
    value = "/home/me/gaurav's-builds/duckdb"
    con = duckdb.connect()
    assert con.sql(f"SELECT {sql_str(value)}").fetchone()[0] == value
    assert con.sql(f"SELECT {sql_list([value, 'plain'])}").fetchone()[0] == [value, "plain"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie, prefix",
    [
        ("NCBIGene:1017", "NCBIGene"),  # case is kept, so it compares equal to src/prefixes.py
        ("orphanet:558", "orphanet"),
        ("UMLS:C0012345", "UMLS"),
        ("ex:a:b", "ex"),  # only the first colon splits
        (":1", ""),
        (LabeledID("MONDO:0005148", "type 2 diabetes mellitus"), "MONDO"),
    ],
)
def test_get_prefix(curie, prefix):
    """Should return the text before the first colon, case unchanged, from a string or a LabeledID."""
    assert Text.get_prefix(curie) == prefix


@pytest.mark.unit
def test_get_prefix_raises_without_a_colon():
    """Should raise rather than return a colonless string whole as its prefix."""
    with pytest.raises(ValueError, match="no colons found"):
        Text.get_prefix("MONDO0005148")


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie, local_id",
    [
        ("PUBCHEM.COMPOUND:1000", "1000"),
        ("ex:a:b", "a:b"),  # only the first colon splits
        ("D009243", "D009243"),  # no colon: already a local ID
        (":1", "1"),
        ("MONDO:", ""),
        (":", ""),
        ("", ""),
    ],
)
def test_curie_suffix(curie, local_id):
    """Should return the text after the first colon, or a colonless string whole rather than raising."""
    assert Text.curie_suffix(curie) == local_id
