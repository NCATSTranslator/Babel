# Shared code used by Snakemake files
import gzip
import os
import shutil

from snakemake.exceptions import WorkflowError

import src.util
from src.utils.memory import available_memory_bytes

logger = src.util.LoggingUtil.init_logging(__name__, level="INFO")


def common_download_files(config):
    """
    Return every shared label, synonym and description file under ``{download_directory}/common/``.

    ``write_compendium()`` reads all of them, through ``NodeFactory``, ``SynonymFactory`` and
    ``DescriptionFactory``, and ``leftover_umls``'s ``NodeFactory`` reads the labels, so every rule that
    reaches either must list these as inputs. They used to arrive only as ``get_icrdf``'s inputs, relying on
    every compendium rule declaring ``icRDF.tsv``. That stops working once ``icRDF.tsv`` exists without them
    (copied from a published build, say): Snakemake then has no reason to fetch them, and the compendium
    rule fails with ``FileNotFoundError``. ``tests/test_snakefile_util.py`` checks that every rule
    declaring ``icRDF.tsv`` declares these too.

    :param config: The Snakemake config, whose ``common`` section lists the files by kind.
    :return: A list of paths, labels first, then synonyms, then descriptions.
    """
    return [
        os.path.join(config["download_directory"], "common", filename)
        for kind in ("labels", "synonyms", "descriptions")
        for filename in config["common"][kind]
    ]


def duckdb_memory_limit_mb(mem_mb, fraction=0.75, max_mb=None):
    """Convert a Snakemake `resources.mem_mb` value into a DuckDB memory limit in MB.

    DuckDB otherwise auto-sizes its memory limit to most of the *total system* RAM, which can far exceed
    the SLURM allocation on a multi-tenant HPC node. We give it `fraction` of the allocation so that
    Python and OS overhead don't push total RSS over the job's cgroup limit.

    The allocation is only real on SLURM. A local run doesn't check a rule's `mem` against the machine, so
    `mem="512G"` arrives here as 512000 on a 32 GB laptop too, and a DuckDB told it has more memory than exists
    fills RAM instead of spilling to disk. So the limit is `fraction` of the allocation or of the machine's memory,
    whichever is less.

    Use `resources.mem_mb`, not `resources.mem` -- Snakemake round-trips `resources.mem` through
    `humanfriendly.format_size()` for display (e.g. our "512G" rule setting comes back as "512 GB"),
    while `mem_mb` stays a plain int.

    :param mem_mb: A `resources.mem_mb` value (int, in MB).
    :param fraction: The fraction of the allocation, or of the machine's memory if that is less, to give DuckDB.
    :param max_mb: An upper bound on the result in MB, for a rule that needs DuckDB kept below its allocation for
        another reason; None for no bound.
    :return: The memory limit in MB.
    """
    # Snakemake's mem_mb is decimal, and so is DuckDB's "MB", so bytes convert by 10**6, not 1024**2.
    limit_mb = int(min(int(mem_mb), available_memory_bytes() / 10**6) * fraction)
    return limit_mb if max_mb is None else min(limit_mb, max_mb)


def write_done(filename):
    """Write a file to indicate that we are done."""
    with open(filename, "w") as f:
        print("done", f)


def gzip_files(input_filenames):
    """Compress files using Gzip. Like with `gzip`, we compress the file by adding `.gz` to the end of the filename, but
    we do NOT delete the original file -- we'll leave that to the user.

    :param input_filenames: A list of Gzip files to compress.
    """
    logger.info(f"Compressing: {input_filenames}")
    for filename in input_filenames:
        output_filename = filename + ".gz"
        with open(filename, "rb") as f_in, gzip.open(output_filename, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out)
        logger.info(f"Compressed {filename} to {output_filename} using the gzip module.")
    logger.info(f"Done compressing: {input_filenames}")


def get_shared_synonym_audit_filenames(config, audit_group):
    """
    The synonym files audited together by the `audit_group` entry of `shared_synonym_audit_groups`.

    Each group names config.yaml output lists (e.g. `chemical_outputs`) rather than files, so the
    audit follows those lists as they change.

    :param config: The Babel config to use.
    :param audit_group: A key of `shared_synonym_audit_groups`.
    :return: The synonym file names without extension (e.g. `Disease`), as used in the
        `filename=<X>/` Parquet directories.
    """
    output_lists = config["shared_synonym_audit_groups"][audit_group]
    return [os.path.splitext(filename)[0] for output_list in output_lists for filename in config[output_list]]


def get_shared_synonym_audit_parquet_files(config, audit_group):
    """
    The Synonyms.parquet paths that rule check_for_shared_synonyms reads for `audit_group`.

    A synonym file that export_all_synonyms_to_duckdb publishes is read from its published
    `duckdb/parquet/filename=<X>/` directory. Any other -- the pre-conflation chemical files, which the
    published tree replaces with DrugChemicalConflated -- is read from `duckdb/audit_parquet/`, which
    rule export_audit_synonyms_to_duckdb writes as temp() files. Exporting those into `duckdb/parquet/`
    instead would publish every chemical synonym twice, so a `**/Synonyms.parquet` glob over a release
    would double-count them.

    :param config: The Babel config to use.
    :param audit_group: A key of `shared_synonym_audit_groups`.
    :return: One Synonyms.parquet path per file in the group, in get_shared_synonym_audit_filenames() order.
    """
    published = {os.path.splitext(filename)[0] for filename in get_all_synonyms_with_drugchemicalconflated(config)}
    duckdb_dir = config["output_directory"] + "/duckdb"
    return [
        f"{duckdb_dir}/{'parquet' if filename in published else 'audit_parquet'}/filename={filename}/Synonyms.parquet"
        for filename in get_shared_synonym_audit_filenames(config, audit_group)
    ]


# List of all the compendia files that need to be converted.
def get_all_compendia(config):
    return (
        config["anatomy_outputs"]
        + config["chemical_outputs"]
        + config["disease_outputs"]
        + config["gene_outputs"]
        + config["genefamily_outputs"]
        + config["process_outputs"]
        + config["protein_outputs"]
        + config["taxon_outputs"]
        + config["cell_line_outputs"]
        + config["umls_outputs"]
        + config["macromolecularcomplex_outputs"]
        + config["publications"]["outputs"]
    )


def get_all_synonyms(config):
    """
    List of all the synonym files, including DrugChemicalConflated and DrugChemicalParentConflated. Note that this
    duplicates synonyms: chemical output synonyms will be in the individual chemical outputs and in both conflated
    chemical files. check_synonyms_gzipped_files asserts that `synonyms/` holds exactly these files.

    :param config: The Babel config to use.
    :return: A list of filenames expected in the `synonyms/` directory.
    """
    return (
        config["anatomy_outputs"]
        + config["gene_outputs"]
        + config["protein_outputs"]
        + config["disease_outputs"]
        + config["process_outputs"]
        + config["chemical_outputs"]
        + config["taxon_outputs"]
        + config["cell_line_outputs"]
        + config["genefamily_outputs"]
        + config["drugchemicalconflated_synonym_outputs"]
        + config["drugchemicalparentconflated_synonym_outputs"]
        + config["geneproteinconflated_synonym_outputs"]
        + config["umls_outputs"]
        + config["macromolecularcomplex_outputs"]
        +
        # Publication.txt is empty, but it's still created, so it needs to be here.
        config["publications"]["outputs"]
    )


def get_all_synonyms_except_drugchemicalconflated(config):
    """
    List of all the synonym files, except DrugChemicalConflated.

    :param config: The Babel config to use.
    :return: A list of filenames expected in the `synonyms/` directory.
    """
    return (
        config["anatomy_outputs"]
        + config["gene_outputs"]
        + config["protein_outputs"]
        + config["disease_outputs"]
        + config["process_outputs"]
        + config["chemical_outputs"]
        + config["taxon_outputs"]
        + config["cell_line_outputs"]
        + config["genefamily_outputs"]
        +
        # config['drugchemicalconflated_synonym_outputs'] +
        config["geneproteinconflated_synonym_outputs"]
        + config["umls_outputs"]
        + config["macromolecularcomplex_outputs"]
    )


def get_all_synonyms_with_drugchemicalconflated(config):
    """
    List of all the synonym files including DrugChemicalConflated instead of the files it duplicates.

    :param config: The Babel config to use.
    :return: A list of filenames expected in the `synonyms/` directory.
    """
    return (
        config["anatomy_outputs"]
        + config["gene_outputs"]
        + config["protein_outputs"]
        + config["disease_outputs"]
        + config["process_outputs"]
        +
        # config['chemical_outputs'] +
        config["taxon_outputs"]
        + config["cell_line_outputs"]
        + config["genefamily_outputs"]
        + config["drugchemicalconflated_synonym_outputs"]
        + config["geneproteinconflated_synonym_outputs"]
        + config["umls_outputs"]
        + config["macromolecularcomplex_outputs"]
    )


def get_sapbert_training_synonyms(config):
    """
    List of the synonym files exported to `sapbert-training-data/`: every file in
    get_all_synonyms_with_drugchemicalconflated() that config["sapbert_excluded_synonym_outputs"]
    doesn't name. See that config entry for why GeneProteinConflated.txt is excluded.

    :param config: The Babel config to use.
    :return: A list of filenames expected in the `synonyms/` directory.
    :raises ValueError: If an excluded filename is not one of those synonym files. A misspelled
        exclusion would otherwise export the file it was meant to leave out, without a word.
    """
    synonym_files = get_all_synonyms_with_drugchemicalconflated(config)
    excluded = set(config["sapbert_excluded_synonym_outputs"])
    unknown = sorted(excluded - set(synonym_files))
    if unknown:
        raise ValueError(
            f"config.yaml: sapbert_excluded_synonym_outputs names {unknown}, which are not among the "
            f"synonym files exported for SAPBERT: {synonym_files}"
        )
    return [filename for filename in synonym_files if filename not in excluded]


def get_all_gzipped(file_list):
    """
    Helper method to add '.gz' to all the files in a list (presumably from get_all_synonyms_*()).

    :param file_list: List of filenames.
    :return: List of filenames with '.gz' appended.
    """
    return list(map(lambda x: x + ".gz", file_list))


# The config.yaml settings, other than directories, that write_compendium() and the factories it builds read for
# themselves, so every rule that writes a compendium depends on them. tests/test_config_rerun_params.py runs
# write_compendium() and fails if this list and what it reads differ.
WRITE_COMPENDIUM_CONFIG_KEYS = (
    "biolink_version",  # which prefixes a class keeps, their order, and each clique's ancestor types
    "common",  # which shared files supply labels, synonyms and descriptions
    "demote_labels_longer_than",  # preferred labels
    "preferred_name_boost_prefixes",  # preferred labels
    "ubergraph_iri_stem_to_prefix_map",  # which information content values are found
)


def get_write_compendium_config(config):
    """Return the settings write_compendium() reads, for a compendium rule to declare among its ``params:``.

    Snakemake reruns a rule when its params change, but not when a value that its Python reads with get_config() does.
    So every rule that writes to ``compendia/`` declares ``**util.get_write_compendium_config(config)``, though nothing
    reads those params: without them, editing one of these settings would leave an existing local compendium unchanged.
    Unpack it with ``**`` so that each setting is its own param: Snakemake's reason for a rerun then prints only the
    setting that changed, rather than all of them twice.

    :param config: The Snakemake `config` dictionary.
    """
    return {key: config[key] for key in WRITE_COMPENDIUM_CONFIG_KEYS}


# Each config.yaml list of identifier prefixes, mapped to the directory (under intermediate_directory) that holds one
# ids file per prefix. The compendium rules read `<intermediate_directory>/<dir>/ids/<prefix>` for every prefix in
# the list, so each one needs a rule that writes it. The directory names differ from the config key in places
# (chemical_ids → chemicals); see also compendium_directories in config.yaml.
ID_PREFIX_LISTS = {
    "anatomy_ids": "anatomy",
    "chemical_ids": "chemicals",
    "disease_ids": "disease",
    "gene_ids": "gene",
    "genefamily_ids": "genefamily",
    "process_ids": "process",
    "protein_ids": "protein",
    "taxon_ids": "taxon",
}


def find_missing_id_prefixes(workflow, ids_dir, config_key, prefixes):
    """Return the sorted prefixes in `prefixes` that no rule in `workflow` can produce as `ids_dir/<prefix>`.

    Each path is checked the way Snakemake itself resolves a target: it is passed through the workflow's path
    modifier (so a `--prefix`/`replace_prefix` or a default storage provider is applied, as it is to rule outputs)
    and then matched against every rule's outputs with `Rule.is_producer()`, so a wildcard output such as
    `ids/{prefix}` counts as covering every prefix it matches.

    :param workflow: The Snakemake `workflow` object of a fully parsed Snakefile.
    :param ids_dir: The ids directory, e.g. `config["intermediate_directory"] + "/gene/ids"`.
    :param config_key: The config.yaml key the prefixes came from; only used in error messages.
    :param prefixes: The list of prefixes from config.yaml.
    :raises WorkflowError: If `prefixes` is a string rather than a list (e.g. from `--config gene_ids=HGNC`), which
        would otherwise be checked one character at a time.
    """
    if not isinstance(prefixes, (list, tuple)):
        message = f"config {config_key} must be a list of prefixes, not {type(prefixes).__name__} {prefixes!r}."
        if isinstance(prefixes, str):
            message += f" On the command line, write it as a YAML list: --config '{config_key}=[\"{prefixes}\"]'."
        raise WorkflowError(message)

    path_modifier = workflow.modifier.path_modifier
    ids_dir = ids_dir.rstrip("/")
    missing = set()
    for prefix in prefixes:
        target = path_modifier.modify(f"{ids_dir}/{prefix}", "output")
        if not any(rule.is_producer(target) for rule in workflow.rules):
            missing.add(prefix)
    return sorted(missing)


def check_id_prefix_rules(workflow, config):
    """Raise WorkflowError if any prefix in a config.yaml `*_ids` list has no rule producing its ids file.

    This catches drift between config.yaml and the snakefiles when Snakemake loads the workflow, instead of hours
    into a run when a compendium rule finally asks for the missing file.

    Call this from the top-level Snakefile *after every `include:`*. It can only see rules that have already been
    defined, so calling it from an individual snakefile would report a false error for any ids rule that lives in a
    snakefile included later.

    :param workflow: The Snakemake `workflow` object.
    :param config: The Snakemake `config` dictionary.
    """
    problems = []
    for config_key, directory in ID_PREFIX_LISTS.items():
        ids_dir = f"{config['intermediate_directory']}/{directory}/ids"
        missing = find_missing_id_prefixes(workflow, ids_dir, config_key, config[config_key])
        if missing:
            problems.append(f"  {config_key}: no rule produces {ids_dir}/<prefix> for {', '.join(missing)}")
    if problems:
        raise WorkflowError(
            "config.yaml lists identifier prefixes that no Snakemake rule produces an ids file for:\n"
            + "\n".join(problems)
            + "\nEither add a rule that writes each of these files or remove the prefix from config.yaml."
        )
