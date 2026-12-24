"""Tests for the helpers shared across the Snakemake files (src/snakefiles/util.py).

The config/rule drift check tests load small Snakefiles through the Snakemake API (in-process, ~0.1s each) rather
than faking the workflow object, so that output matching is Snakemake's own: wildcard outputs, path modifiers and so on.
"""

import json
import os
import pathlib
import re

import pytest
from snakemake.api import SnakemakeApi
from snakemake.exceptions import WorkflowError
from snakemake.settings.types import ConfigSettings, OutputSettings, ResourceSettings

from src.snakefiles.util import (
    ID_PREFIX_LISTS,
    common_download_files,
    duckdb_memory_limit_mb,
    get_all_synonyms,
    get_all_synonyms_with_drugchemicalconflated,
    get_sapbert_training_synonyms,
    get_shared_synonym_audit_filenames,
    get_shared_synonym_audit_parquet_files,
)
from src.util import get_config, get_repo_root


@pytest.mark.unit
@pytest.mark.parametrize(
    "mem_mb,expected",
    [
        # Snakemake parses a rule's mem= with decimal suffixes, so mem="128G" reaches us as
        # mem_mb=128000, not 131072. These are the values the pipeline actually passes in.
        (128000, 96000),  # mem="128G" * 0.75
        (512000, 384000),  # mem="512G" * 0.75
        (1001, 750),  # a non-round allocation truncates rather than rounding up
    ],
)
def test_duckdb_memory_limit_mb(monkeypatch, mem_mb, expected):
    """Should take resources.mem_mb (a plain int) and return `fraction` of it in MB, truncated.

    Not resources.mem: Snakemake stores every sized resource as mem_mb internally and re-exposes
    `mem` through humanfriendly formatting for display, so our "512G" rule setting comes back as
    the string "512 GB". mem_mb sidesteps that round-trip entirely.
    """
    # A node larger than any allocation, so that the result doesn't depend on the machine running the test.
    monkeypatch.setattr("src.snakefiles.util.available_memory_bytes", lambda: 1_500_000 * 10**6)
    assert duckdb_memory_limit_mb(mem_mb) == expected


# COMMON DOWNLOAD FILES

SNAKEFILES = sorted((pathlib.Path(__file__).parent.parent / "src" / "snakefiles").glob("*.snakefile"))

# Rules that declare icRDF.tsv but never read the common label/synonym/description files, with the reason.
ICRDF_WITHOUT_COMMON_FILES = {
    # build_conflation() reads icRDF.tsv only through InformationContentFactory, not write_compendium().
    "drugchemical_conflation",
}


def rule_blocks(snakefile):
    """Yield (rule name, rule text) for every rule in a Snakefile."""
    text = snakefile.read_text()
    matches = list(re.finditer(r"^(?:rule|localrule|checkpoint) (\w+):", text, re.MULTILINE))
    for match, following in zip(matches, matches[1:] + [None]):
        yield match.group(1), text[match.start() : following.start() if following else len(text)]


@pytest.mark.unit
def test_common_download_files_lists_every_common_file():
    """Should return the labels, synonyms and descriptions files from config["common"], under common/."""
    config = {
        "download_directory": "babel_downloads",
        "common": {
            "labels": ["ubergraph/labels"],
            "synonyms": ["ubergraph/synonyms.jsonl"],
            "descriptions": ["ubergraph/descriptions.jsonl"],
        },
    }
    assert common_download_files(config) == [
        "babel_downloads/common/ubergraph/labels",
        "babel_downloads/common/ubergraph/synonyms.jsonl",
        "babel_downloads/common/ubergraph/descriptions.jsonl",
    ]


@pytest.mark.unit
def test_rules_declaring_icrdf_declare_common_files():
    """Every rule declaring icRDF.tsv should also declare the common files, unless it is listed as not reading them.

    write_compendium() requires icrdf_filename and reads all the common files, so declaring icRDF.tsv marks
    the rules that need them. Relying on icRDF.tsv to pull them in transitively (as get_icrdf's inputs) let
    a taxon-only build fail with FileNotFoundError when icRDF.tsv was copied from a published build.
    """
    icrdf_rules = {
        f"{snakefile.name}: {name}": block
        for snakefile in SNAKEFILES
        for name, block in rule_blocks(snakefile)
        if 'icrdf_filename=config["download_directory"] + "/icRDF.tsv"' in block
    }
    # Guards the match itself: if the icRDF.tsv declaration were ever spelled differently, nothing would be checked.
    assert len(icrdf_rules) >= 13, f"only found {len(icrdf_rules)} rules declaring icRDF.tsv"
    missing = [
        rule
        for rule, block in icrdf_rules.items()
        if "util.common_download_files(config)" not in block and rule.split(": ")[1] not in ICRDF_WITHOUT_COMMON_FILES
    ]
    assert not missing, f"rules reading icRDF.tsv without declaring the common files: {missing}"


@pytest.mark.unit
@pytest.mark.parametrize(
    "available_bytes,max_mb,expected",
    [
        (1_500_000 * 10**6, 64_000, 64_000),  # a cluster node: the cap is the lowest limit
        (32 * 1024**3, 64_000, 25_769),  # a 32 GiB laptop: 0.75 of its RAM (34,359 MB), not the cap
        (32 * 1024**3, None, 25_769),  # without a cap, a laptop still isn't given 0.75 of mem="512G"
    ],
)
def test_duckdb_memory_limit_mb_fits_the_machine(monkeypatch, available_bytes, max_mb, expected):
    """Should never exceed `max_mb`, nor `fraction` of the machine's memory when that is less than the rule's mem."""
    monkeypatch.setattr("src.snakefiles.util.available_memory_bytes", lambda: available_bytes)
    assert duckdb_memory_limit_mb(512000, max_mb=max_mb) == expected


@pytest.mark.unit
def test_get_shared_synonym_audit_filenames():
    """Should expand an audit group's config output lists into extensionless synonym file names."""
    config = {
        "shared_synonym_audit_groups": {"disease": ["disease_outputs"], "both": ["disease_outputs", "other_outputs"]},
        "disease_outputs": ["Disease.txt", "PhenotypicFeature.txt"],
        "other_outputs": ["DrugChemicalConflated.txt"],
    }
    assert get_shared_synonym_audit_filenames(config, "disease") == ["Disease", "PhenotypicFeature"]
    assert get_shared_synonym_audit_filenames(config, "both") == [
        "Disease",
        "PhenotypicFeature",
        "DrugChemicalConflated",
    ]


@pytest.mark.unit
def test_get_shared_synonym_audit_parquet_files():
    """Should read published synonym files in place and keep pre-conflation chemicals out of duckdb/parquet/."""
    from src.util import get_config

    config = get_config()
    od = config["output_directory"]
    assert get_shared_synonym_audit_parquet_files(config, "drugchemicalconflated") == [
        f"{od}/duckdb/parquet/filename=DrugChemicalConflated/Synonyms.parquet"
    ]
    assert f"{od}/duckdb/parquet/filename=Disease/Synonyms.parquet" in get_shared_synonym_audit_parquet_files(
        config, "disease"
    )
    chemical = get_shared_synonym_audit_parquet_files(config, "chemical")
    assert f"{od}/duckdb/audit_parquet/filename=Drug/Synonyms.parquet" in chemical
    assert not [path for path in chemical if "/duckdb/parquet/" in path]


@pytest.mark.unit
def test_shared_synonym_audit_groups_in_config():
    """Should cover disease, pre- and post-conflation chemicals, each resolving to files the build writes."""
    from src.util import get_config

    config = get_config()
    assert set(config["shared_synonym_audit_groups"]) == {"disease", "chemical", "drugchemicalconflated"}
    assert get_shared_synonym_audit_filenames(config, "drugchemicalconflated") == ["DrugChemicalConflated"]
    # Every pre-conflation chemical output, Food included, so the audit sees every file DrugChemicalConflated merges.
    chemical = get_shared_synonym_audit_filenames(config, "chemical")
    assert chemical == [os.path.splitext(filename)[0] for filename in config["chemical_outputs"]]
    assert {"Drug", "SmallMolecule", "Food"} <= set(chemical)
    assert "Disease" in get_shared_synonym_audit_filenames(config, "disease")


def load_snakefile(tmp_path, monkeypatch, snakefile_text, config):
    """Write `snakefile_text` to tmp_path/Snakefile and have Snakemake parse it with `config`."""
    # Snakemake changes into the workdir while parsing; monkeypatch restores the original directory afterwards.
    monkeypatch.chdir(tmp_path)
    snakefile = tmp_path / "Snakefile"
    snakefile.write_text(snakefile_text)
    with SnakemakeApi(OutputSettings(quiet={"all"})) as api:
        workflow_api = api.workflow(
            resource_settings=ResourceSettings(),
            config_settings=ConfigSettings(config=config),
            snakefile=snakefile,
            workdir=tmp_path,
        )
        workflow_api.list_rules()


FIND_MISSING_SNAKEFILE = """
import json
import os
from src.snakefiles.util import find_missing_id_prefixes

rule literal_hgnc:
    output: "out/gene/ids/HGNC"
    shell: "touch {output}"

rule nested_under_ids:
    output: "out/gene/ids/sub/NESTED"
    shell: "touch {output}"

rule extension_wildcard:
    output: "out/gene/ids/{prefix}.extra"
    shell: "touch {output}"

rule process_wildcard:
    output: "out/process/ids/{prefix}"
    shell: "touch {output}"

missing = find_missing_id_prefixes(workflow, config["ids_dir"], "test_ids", config["prefixes"])
with open("missing.json", "w") as f:
    json.dump(missing, f)
"""


def find_missing(tmp_path, monkeypatch, ids_dir, prefixes):
    load_snakefile(tmp_path, monkeypatch, FIND_MISSING_SNAKEFILE, {"ids_dir": ids_dir, "prefixes": prefixes})
    return json.loads((tmp_path / "missing.json").read_text())


@pytest.mark.unit
def test_literal_output_covers_prefix_and_missing_prefix_is_reported(tmp_path, monkeypatch):
    assert find_missing(tmp_path, monkeypatch, "out/gene/ids", ["HGNC", "ZZZ", "AAA"]) == ["AAA", "ZZZ"]


@pytest.mark.unit
def test_trailing_slash_on_ids_dir_is_ignored(tmp_path, monkeypatch):
    assert find_missing(tmp_path, monkeypatch, "out/gene/ids/", ["HGNC", "ZZZ"]) == ["ZZZ"]


@pytest.mark.unit
def test_outputs_that_are_not_ids_dir_slash_prefix_do_not_count(tmp_path, monkeypatch):
    # ids/sub/NESTED is not ids/NESTED, and ids/{prefix}.extra cannot produce ids/OTHER.
    assert find_missing(tmp_path, monkeypatch, "out/gene/ids", ["NESTED", "OTHER"]) == ["NESTED", "OTHER"]


@pytest.mark.unit
def test_wildcard_output_covers_every_prefix(tmp_path, monkeypatch):
    assert find_missing(tmp_path, monkeypatch, "out/process/ids", ["GO", "REACT", "RHEA"]) == []


@pytest.mark.unit
def test_string_instead_of_list_is_a_clear_error(tmp_path, monkeypatch):
    # `--config gene_ids=HGNC` gives a string; it must not be checked one character at a time.
    with pytest.raises(
        WorkflowError, match=r"test_ids must be a list of prefixes, not str 'HGNC'.*test_ids=\[\"HGNC\"\]"
    ):
        find_missing(tmp_path, monkeypatch, "out/gene/ids", "HGNC")


CHECK_SNAKEFILE = """
from src.snakefiles.util import check_id_prefix_rules

rule gene_hgnc:
    output: config["intermediate_directory"] + "/gene/ids/HGNC"
    shell: "touch {output}"

rule chemical_ids:
    output: config["intermediate_directory"] + "/chemicals/ids/{prefix}"
    shell: "touch {output}"

check_id_prefix_rules(workflow, config)
"""


def check_config(**prefix_lists):
    config = {"intermediate_directory": "out/intermediate"}
    config.update({config_key: [] for config_key in ID_PREFIX_LISTS})
    config.update(prefix_lists)
    return config


@pytest.mark.unit
def test_check_id_prefix_rules_passes_when_every_prefix_has_a_rule(tmp_path, monkeypatch):
    load_snakefile(
        tmp_path, monkeypatch, CHECK_SNAKEFILE, check_config(gene_ids=["HGNC"], chemical_ids=["CHEBI", "MESH"])
    )


@pytest.mark.unit
def test_check_id_prefix_rules_reports_every_list_with_its_real_path(tmp_path, monkeypatch):
    config = check_config(gene_ids=["HGNC", "NCBIGene"], chemical_ids=["CHEBI"], taxon_ids=["NCBITaxon"])
    with pytest.raises(WorkflowError) as excinfo:
        load_snakefile(tmp_path, monkeypatch, CHECK_SNAKEFILE, config)
    message = str(excinfo.value)
    # The message names the configured directory (not a hard-coded "intermediate/..."), and the chemicals
    # list maps to the "chemicals" directory rather than "chemical".
    assert "gene_ids: no rule produces out/intermediate/gene/ids/<prefix> for NCBIGene" in message
    assert "taxon_ids: no rule produces out/intermediate/taxon/ids/<prefix> for NCBITaxon" in message
    assert "chemical_ids" not in message
    assert "HGNC" not in message


@pytest.mark.unit
def test_id_prefix_lists_match_config_yaml():
    # Every *_ids list in config.yaml should be checked, so a new semantic type isn't silently skipped.
    config_text = (get_repo_root() / "config.yaml").read_text()
    id_keys = {line.split(":", 1)[0] for line in config_text.splitlines() if line.split(":", 1)[0].endswith("_ids")}
    assert id_keys == set(ID_PREFIX_LISTS)


@pytest.mark.unit
def test_top_level_snakefile_runs_check_after_every_rule():
    # check_id_prefix_rules() only sees rules defined before it runs, so it must stay the last statement in the
    # top-level Snakefile, after every include.
    code_lines = [
        line
        for line in (get_repo_root() / "Snakefile").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert code_lines[-1] == "check_id_prefix_rules(workflow, config)"


@pytest.mark.unit
def test_labels_directories_are_spelled_as_prefixes():
    """Every labels/synonyms directory a pipeline lists should be spelled exactly as a prefix in src/prefixes.py.

    NodeFactory and SynonymFactory read <download_directory>/<prefix>/labels with the prefix as written in the
    CURIE, so a directory spelled any other way loses every label on a case-sensitive filesystem while a macOS
    build, which ignores case, still finds them. Orphanet's directory was "Orphanet" for the prefix "orphanet",
    and the cluster builds shipped its ~10,700 identifiers unlabelled.
    """
    import src.prefixes
    from src.util import get_config

    prefixes = {v for k, v in vars(src.prefixes).items() if k.isupper() and isinstance(v, str)}
    config = get_config()
    lists = [k for k, v in config.items() if isinstance(v, list) and k.endswith(("_labels", "_synonyms"))]
    lists.append("disease_labelsandsynonyms")
    misspelled = {k: [d for d in config[k] if d not in prefixes] for k in lists}
    assert not {k: v for k, v in misspelled.items() if v}


# SYNONYM FILE LISTS


@pytest.mark.unit
def test_drugchemicalparentconflated_is_built_but_not_loaded_into_nameres_by_default():
    """DrugChemicalParentConflated.txt is built from the same per-type chemical files as DrugChemicalConflated.txt, so
    it must be among the files the build checks for, but not among those NameRes loads by default or the Parquet and
    SAPBERT exports read, each of which already has every chemical once through DrugChemicalConflated.txt."""
    config = get_config()
    assert "DrugChemicalParentConflated.txt" in get_all_synonyms(config)
    assert "DrugChemicalParentConflated.txt" not in get_all_synonyms_with_drugchemicalconflated(config)
    assert "DrugChemicalConflated.txt" in get_all_synonyms_with_drugchemicalconflated(config)


# SAPBERT EXPORT FILE LIST


@pytest.mark.unit
def test_sapbert_export_leaves_out_geneproteinconflated():
    """With config.yaml as shipped, the SAPBERT export should write Gene, Protein and DrugChemicalConflated
    but not GeneProteinConflated, and should otherwise match the full synonym list in its order."""
    config = get_config()
    files = get_sapbert_training_synonyms(config)
    assert "GeneProteinConflated.txt" not in files
    assert {"Gene.txt", "Protein.txt", "DrugChemicalConflated.txt"} <= set(files)
    all_files = get_all_synonyms_with_drugchemicalconflated(config)
    assert files == [filename for filename in all_files if filename != "GeneProteinConflated.txt"]


@pytest.mark.unit
def test_sapbert_export_writes_every_file_when_nothing_is_excluded():
    """Emptying sapbert_excluded_synonym_outputs should bring GeneProteinConflated back into the export."""
    config = {**get_config(), "sapbert_excluded_synonym_outputs": []}
    assert get_sapbert_training_synonyms(config) == get_all_synonyms_with_drugchemicalconflated(config)


@pytest.mark.unit
def test_sapbert_export_rejects_an_exclusion_that_matches_no_file():
    """A misspelled exclusion should raise rather than export the file it was meant to leave out."""
    config = {**get_config(), "sapbert_excluded_synonym_outputs": ["GeneProteinConflated.txt.gz"]}
    with pytest.raises(ValueError, match="GeneProteinConflated.txt.gz"):
        get_sapbert_training_synonyms(config)
