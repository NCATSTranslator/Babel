# Shared code used by Snakemake files
import gzip
import os
import shutil

from snakemake.exceptions import WorkflowError

import src.util

logger = src.util.LoggingUtil.init_logging(__name__, level="INFO")


def duckdb_memory_limit_mb(mem_mb, fraction=0.75):
    """Convert a Snakemake `resources.mem_mb` value into a DuckDB memory limit in MB.

    DuckDB otherwise auto-sizes its memory limit to 75% of *total system* RAM, which can far exceed
    the SLURM allocation on a multi-tenant HPC node. We give it `fraction` of the allocation so that
    Python and OS overhead don't push total RSS over the job's cgroup limit.

    Use `resources.mem_mb`, not `resources.mem` -- Snakemake round-trips `resources.mem` through
    `humanfriendly.format_size()` for display (e.g. our "512G" rule setting comes back as "512 GB"),
    while `mem_mb` stays a plain int.

    :param mem_mb: A `resources.mem_mb` value (int, in MB).
    :param fraction: The fraction of the allocation to give DuckDB.
    :return: The memory limit in MB.
    """
    return int(int(mem_mb) * fraction)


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
    List of all the synonym files, including DrugChemicalConflated. Note that this duplicates synonyms: chemical output
    synonyms will be in both the individual chemical outputs and the DrugChemicalConflated file.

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


def get_all_gzipped(file_list):
    """
    Helper method to add '.gz' to all the files in a list (presumably from get_all_synonyms_*()).

    :param file_list: List of filenames.
    :return: List of filenames with '.gz' appended.
    """
    return list(map(lambda x: x + ".gz", file_list))


# Each config.yaml list of identifier prefixes, mapped to the directory (under intermediate_directory) that holds one
# ids file per prefix. The compendium rules read `<intermediate_directory>/<dir>/ids/<prefix>` for every prefix in
# the list, so each one needs a rule that writes it. The directory names differ from the config key in places
# (chemical_ids → chemicals); see also compendium_directories in config.yaml.
def umls_subset_checked_path(config):
    """The marker file rule check_umls_subset writes once the UMLS download on disk is the release and subset this
    build is configured for.

    Both are in the file name, so that a marker left by a build of another subset (or copied in with that build's
    other files, as babel-seed-variant copies a full build to start a Level 0 one) can never satisfy this build.

    Every rule that first turns the UMLS download into something a compendium is built from takes this file as an
    input: get_umls_labels_and_synonyms, umls_mesh_ownership (which the five MeSH-owning pipelines wait for),
    gene_umls_ids and process_umls_ids (the two UMLS pipelines that don't), and leftover_umls. So no compendium,
    and no single-pipeline target, is built on the wrong subset. A new rule that reads MRCONSO, MRSTY or MRREL
    outside those pipelines needs it too.
    """
    return (
        f"{config['output_directory']}/reports/umls_subset_{config['umls_version']}_{config['umls']['subset']}.checked"
    )


# The config.yaml directories that Python code reads through src.util.get_config() rather than being handed by a
# rule: make_local_name() and the label, synonym and description lookups in write_compendium() use
# download_directory, write_compendium() writes under output_directory, and SynonymFilter reads input_directory.
# intermediate_directory and tmp_directory are here because a build with some directories moved and others not
# is never what was meant.
PYTHON_READ_DIRECTORY_KEYS = [
    "input_directory",
    "download_directory",
    "intermediate_directory",
    "output_directory",
    "tmp_directory",
]


def find_config_mismatches(snakemake_config, python_config, keys=PYTHON_READ_DIRECTORY_KEYS):
    """The ``keys`` whose value in Snakemake's config differs from the one the Python code will read.

    :return: A list of ``(key, snakemake_value, python_value)``, empty when they agree.
    """
    return [
        (key, snakemake_config.get(key), python_config.get(key))
        for key in keys
        if snakemake_config.get(key) != python_config.get(key)
    ]


def check_config_matches_python(config):
    """Raise a WorkflowError if a directory in Snakemake's config is not the one ``get_config()`` returns.

    Rules take their paths from Snakemake's ``config``, but ``write_compendium()`` and the label lookups read
    ``config.yaml`` again through ``src.util.get_config()``. The two differ when a directory is set with
    ``snakemake --config`` or ``--configfile``, which Python never sees, and the build that follows reads labels
    from one download directory while its rules read another, and writes compendia where no rule expects them.
    That is a wrong output with no error, so it stops the workflow here instead. Set directories in a
    ``BABEL_CONFIG_OVERLAY`` file, which both sides read (``src/utils/config_overlay.py``).
    """
    mismatches = find_config_mismatches(config, src.util.get_config())
    if mismatches:
        details = "\n".join(
            f"  - {key}: Snakemake has {snakemake_value!r}, Python code reads {python_value!r}"
            for key, snakemake_value, python_value in mismatches
        )
        raise WorkflowError(
            "These directories differ between Snakemake's config and the config.yaml that Python code reads "
            "through get_config():\n"
            f"{details}\n"
            "A directory given with `--config` or `--configfile` moves the rules' paths but not "
            "write_compendium()'s. Put it in an overlay file and name that in the "
            "BABEL_CONFIG_OVERLAY environment variable instead (see config/level-0.yaml)."
        )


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
