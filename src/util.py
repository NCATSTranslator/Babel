import gzip
import logging
import os
import re
import sys
from collections import namedtuple
from functools import cache
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import gmtime

import curies
import psutil
import yaml
from bmt import Toolkit
from humanfriendly import format_size

import src.prefixes as prefixes
from src.LabeledID import LabeledID
from src.prefixes import ICD10, ICD10CM, ICD11FOUNDATION, KEGGPATHWAY, KEGGREACTION, NCIT, OMIM, OMIMPS, SNOMEDCT, UMLS


def get_logger(name, loglevel=logging.INFO):
    """
    Get a logger with the specified name.

    The LoggingUtil is inconsistently used, and we don't want rolling logs anyway -- just logging everything to STDERR
    so that Snakemake can capture it is fine. However, we do want every logger to be configured identically and without
    duplicated handlers.

    Always call this instead of `logging.getLogger()` directly: it installs the shared stderr
    handler/formatter below, so a bare `logging.getLogger()` logger can produce unformatted output
    if it logs before any other module has called this function. A module that sits early in the
    import graph and must defer this import to avoid triggering config loading at import time
    (see `src/synonyms/filter.py`) should reassign its module-level `logger` inside the deferred
    block rather than at module scope.
    """

    # Set up the root handler for a logger. Ideally we would call this in one central location, but I'm not sure
    # what they would be for Snakemake. basicConfig() should be safe to call from multiple threads after Python 3.2, but
    # we might as well check.
    if not logging.getLogger().hasHandlers():
        formatter = logging.Formatter("%(levelname)s %(name)s [%(asctime)s]: %(message)s", "%Y-%m-%dT%H:%M:%S%z")
        formatter.converter = gmtime

        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        logging.basicConfig(level=logging.INFO, handlers=[stream_handler])

    # Set up a logger for the specified loglevel and return it.
    logger = logging.getLogger(name)
    logger.setLevel(loglevel)
    return logger


def get_repo_root():
    """Return the repository root as a :class:`pathlib.Path`.

    Use this to resolve a checked-in input file (``get_repo_root() / "input_data/foo.txt"``)
    rather than a bare relative path. Snakemake always runs from the repo root, so a relative
    path works there — but the CLI entry points (the source-impact report, the clique diff) can
    be invoked from anywhere, and a module-level constant built from a relative path would then
    silently point at nothing.

    Prefer this to counting ``Path(__file__).parents[n]`` in each caller, where the count is wrong
    as soon as the caller moves. It needs no marker-file search because it counts from this file,
    whose place in the repo is fixed.

    That includes the analysis scripts under ``docs/``: ``uv run`` installs this project in
    editable mode (``[tool.uv] package = true`` in ``pyproject.toml``), so ``from src.util import
    ...`` works in any script run from inside its own checkout, and a script needs no
    ``sys.path.insert`` of a root counted up from ``__file__``. From anywhere else, pass ``uv run
    --project <checkout>``: uv picks the project from the current directory, not the script's path,
    so from another clone or worktree both the import and this function would silently use that
    checkout instead. The exception is ``releases/scripts/``, which deliberately imports nothing
    from ``src/`` because release tooling is kept independent of pipeline code, and so computes the
    root itself.
    """
    return Path(__file__).resolve().parents[1]


def ensure_parent_dir(filename):
    """Create the parent directory of `filename` if it has one.

    Call this before writing any output file whose directory might not exist yet. Prefer it to a
    bare `os.makedirs(os.path.dirname(filename), exist_ok=True)`: `os.path.dirname` returns '' for
    a filename with no directory component, and `os.makedirs('')` raises FileNotFoundError even
    though the path is perfectly valid (it names a file in the current working directory, which
    already exists).
    """
    parent = os.path.dirname(filename)
    if parent:
        os.makedirs(parent, exist_ok=True)


def open_maybe_gzipped(filename, mode="rt"):
    """Open `filename` for text I/O, transparently gunzipping it when the name ends in `.gz`.

    Useful wherever a file may reach us either as the pipeline's decompressed copy or straight
    from an upstream download: several sources publish `.tsv.gz`, `pull_via_ftp(decompress_data=True)`
    stores the `.tsv`, and an analysis script pointed at the raw download would otherwise read gzip
    bytes as UTF-8 and fail somewhere far from the cause.
    """
    return gzip.open(filename, mode) if filename.endswith(".gz") else open(filename, mode)


def sql_str(value) -> str:
    """Render ``value`` as a single-quoted SQL string literal (DuckDB, SQLite), doubling any embedded quote.

    For values a query has to inline because they cannot be bound as parameters -- file paths in ``read_parquet()``,
    ``read_csv()`` and ``COPY ... TO``, or settings such as ``temp_directory``. Without the doubling, a build path
    like ``/home/me/gaurav's-builds`` ends the literal early and the query fails to parse.
    """
    return "'" + str(value).replace("'", "''") + "'"


def sql_list(values) -> str:
    """Render values as a SQL list literal of :func:`sql_str` strings, e.g. ``['a','b']``, for ``read_parquet()``
    over several files or ``list_contains()``."""
    return "[" + ",".join(sql_str(v) for v in values) + "]"


# loggers = {}
class LoggingUtil:
    """Logging utility controlling format and setting initial logging level"""

    @staticmethod
    def init_logging(name, level=logging.INFO, format="short", logFilePath=None, logFileLevel=None):
        logger = logging.getLogger(__name__)
        if not logger.parent.name == "root":
            return logger

        FORMAT = {
            "short": "%(funcName)s: %(message)s",
            "medium": "%(funcName)s: %(asctime)-15s %(message)s",
            "long": "%(asctime)-15s %(filename)s %(funcName)s %(levelname)s: %(message)s",
        }[format]

        # create a stream handler (default to console)
        stream_handler = logging.StreamHandler()

        # create a formatter
        formatter = logging.Formatter(FORMAT)

        # set the formatter on the console stream
        stream_handler.setFormatter(formatter)

        # get the name of this logger
        logger = logging.getLogger(name)

        # set the logging level
        logger.setLevel(level)

        # if there was a file path passed in use it
        if logFilePath is not None:
            # create a rotating file handler, 100mb max per file with a max number of 10 files
            file_handler = RotatingFileHandler(filename=logFilePath + name + ".log", maxBytes=1000000, backupCount=10)

            # set the formatter
            file_handler.setFormatter(formatter)

            # if a log level for the file was passed in use it
            if logFileLevel is not None:
                level = logFileLevel

            # set the log level
            file_handler.setLevel(level)

            # add the handler to the logger
            logger.addHandler(file_handler)

        # add the console handler to the logger
        logger.addHandler(stream_handler)

        # return to the caller
        return logger


class Munge:
    @staticmethod
    def gene(gene):
        return gene.split("/")[-1:][0] if gene.startswith("http://") else gene


class Text:
    """Utilities for processing text."""

    prefixmap = {x.lower(): x for k, x in vars(prefixes).items() if not k.startswith("__")}

    @staticmethod
    def get_curie(text):
        """
        Return a CURIE from either a text string or a LabeledID.
        Intended to be used with the output from NodeFactory.apply_labels().

        :param text: A LabeledID or a string.
        :return: The CURIE as a string, without changing its case.
        """
        if isinstance(text, LabeledID):
            return text.identifier
        if isinstance(text, str):
            return text
        raise ValueError(f"Unable to get_curie({text}) with type {type(text)}")

    @staticmethod
    def get_prefix_or_none(text):
        if isinstance(text, LabeledID):
            text = text.identifier
        return text.upper().split(":", 1)[0] if ":" in text else None

    @staticmethod
    def get_prefix(id):
        """Return the prefix of a CURIE string or LabeledID: the text before the first colon, case unchanged.

        Raises ValueError when there is no colon, rather than returning the whole string as a prefix.
        That suits a finished compendium, whose CURIEs write_compendium() has checked. Code reading
        unchecked input (ids files, concords, UberGraph results) uses
        src.utils.curie_prefix.prefix_or_whole() instead, which doesn't raise.
        get_prefix_or_none() upper-cases its result, so only this one can be compared with the
        mixed-case constants in src/prefixes.py (``NCBIGene``, ``orphanet``).

        Written for speed, since it runs once per CURIE in per-record loops: the str check comes
        first because nearly every caller passes a string, and find() scans once and builds nothing.
        What remains is mostly the cost of a Python call: it takes about 1.7 times as long as an inline
        ``curie.partition(":")[0]`` (Python 3.13, ``timeit``).
        """
        text = id if isinstance(id, str) else id.identifier
        colon = text.find(":")
        if colon < 0:
            raise ValueError(f"Unable to get_prefix({id}) with text '{text}': no colons found in identifier.")
        return text[:colon]

    @classmethod
    def recurie(cls, text, new_prefix=None):
        """Given input CURIE and a new prefix, replace the old prefix with the new"""
        if new_prefix is None:
            p = Text.get_prefix(text)
            try:
                new_prefix = cls.prefixmap[p.lower()]
            except KeyError:
                new_prefix = p
        if isinstance(text, LabeledID):
            newident = f"{new_prefix}:{Text.curie_suffix(text.identifier)}"
            return LabeledID(newident, text.label)
        return f"{new_prefix}:{Text.curie_suffix(text)}"

    @staticmethod
    def curie_suffix(text):
        """Return the suffix (local ID) of a CURIE string: the text after the first colon, always as a string.

        A string with no colon comes back whole, so a caller can pass a bare local ID (``D009243``) as well as a CURIE
        (``MESH:D009243``). get_prefix(), the other half of a CURIE, raises instead. Takes a ``str`` only, not a
        ``LabeledID``. For a suffix as an integer, or None if it isn't one, as in the ``curie_suffix`` field of the
        synonym files, use get_numerical_curie_suffix() in src/babel_utils.py.

        Written for speed, since create_node() reaches it through recurie() once per identifier: find() returns -1 when
        there is no colon, so one slice covers both cases. It takes about half as long as splitting and rejoining the
        string (Python 3.13, ``timeit``).
        """
        return text[text.find(":") + 1 :]

    @staticmethod
    def short(obj, limit=80):
        text = str(obj) if obj else None
        return (text[: min(len(text), limit)] + ("..." if len(text) > limit else "")) if text else None

    @staticmethod
    def path_last(text):
        return text.split("/")[-1:][0] if "/" in text else text

    @staticmethod
    def obo_to_curie(text):
        """Converts /somthing/something/CL_0000001 to CL:0000001"""
        return ":".join(text.split("/")[-1].split("_"))

    @staticmethod
    def omim_curie(local_id):
        """Return the Babel CURIE for a bare OMIM number, splitting phenotypic series off to OMIM.PS.

        OMIM numbers a phenotypic series "PS303350"; Babel spells that ``OMIM.PS:303350`` -- the
        "PS" belongs to the prefix, not to the local id -- and a plain entry ``OMIM:303350``. Both
        spellings arrive from more than one direction (omim.org URLs via :meth:`opt_to_curie`, and
        DOID's ``MIM:`` xrefs via ``norm()``), so the rule lives here rather than at each call site.
        """
        if local_id.startswith("PS"):
            return f"{OMIMPS}:{local_id[2:]}"
        return f"{OMIM}:{local_id}"

    @staticmethod
    def opt_to_curie(text):
        if text is None:
            return None
        # grumble, I should be better about handling prefixes
        if text.startswith("http://purl.obolibrary.org/obo/mondo/sources/icd11foundation/"):
            # This has to go on top because it's a 'purl.obolibrary.org' which doesn't follow the same pattern as the others.
            r = f"{ICD11FOUNDATION}:{text[61:]}"
        elif (
            text.startswith("http://purl.obolibrary.org")
            or text.startswith("http://www.orpha.net")
            or text.startswith("http://www.ebi.ac.uk/efo")
        ):
            p = text.split("/")[-1].split("_")
            r = ":".join(p)
        elif text.startswith("https://omim.org/"):
            r = Text.omim_curie(text.split("/")[-1])
        elif text.startswith("http://linkedlifedata.com/resource/umls"):
            r = f"{UMLS}:{text.split('/')[-1]}"
        elif text.startswith("http://identifiers.org/"):
            p = text.split("/")
            r = f"{p[-2].upper()}:{p[-1]}"
        elif text.startswith("http://en.wikipedia.org/wiki"):
            r = f"wikipedia.en:{text.split('/')[-1]}"
        elif text.startswith("http://apps.who.int/classifications/icd10"):
            r = f"{ICD10}:{text.split('/')[-1]}"
        elif text.startswith("http://purl.bioontology.org/ontology/ICD10CM"):
            r = f"{ICD10CM}:{text.split('/')[-1]}"
        elif text.startswith("http://www.snomedbrowser.com/"):
            r = f"{SNOMEDCT}:{text.split('/')[-1]}"
        elif text.startswith("KEGG_PATHWAY"):
            r = Text.recurie(text, KEGGPATHWAY)
        elif text.startswith("NCIt"):
            r = Text.recurie(text, NCIT)
        elif text.startswith("KEGG_REACTION"):
            r = Text.recurie(text, KEGGREACTION)
        else:
            r = text

        if ":" in r:
            return Text.recurie(r)
        else:
            raise ValueError(f"Unable to opt_to_curie({text}): output calculated as {r}, which has no colon.")

        return r

    @staticmethod
    def curie_to_obo(text):
        x = text.split(":")
        return f"<http://purl.obolibrary.org/obo/{x[0]}_{x[1]}>"

    @staticmethod
    def snakify(text):
        decomma = "_".join(text.split(","))
        dedash = "_".join(decomma.split("-"))
        resu = "_".join(dedash.split())
        return resu

    @staticmethod
    def upper_curie(text):
        if ":" not in text:
            return text
        p = text.split(":", 1)
        return f"{p[0].upper()}:{p[1]}"


# Characters no identifier scheme in Babel allows: whitespace, "|" (a list separator -- NCIt's
# multi-accession SwissProt mappings became UniProtKB:P0DP24|P0DP23|P0DP25, #1109) and control
# characters. Measured on babel-1.18, nothing else in a shipped compendium contains one.
MALFORMED_CURIE_CHARS_RE = re.compile(r"[\s|\x00-\x1f\x7f]")


def curie_format_problem(curie):
    """Return why ``curie`` is not a well-formed CURIE, or None if it is.

    This is deliberately universal: it checks for a prefix, a local ID and characters that no
    prefix allows, not whether the local ID fits its prefix's ID pattern. write_compendium() fails
    the build on any CURIE this rejects.
    """
    prefix, sep, local_id = curie.partition(":")
    if not sep or not prefix or not local_id:
        return "missing prefix or local ID"
    if m := MALFORMED_CURIE_CHARS_RE.search(curie):
        return f"contains {m.group()!r}"
    return None


class DataStructure:
    @staticmethod
    def to_named_tuple(type_name, d):
        return namedtuple(type_name, d.keys())(**d)


# Cache the config.yaml so we don't need to load it every time get_config() is called.
config_yaml = None


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """A SafeLoader that refuses a mapping with a repeated key. PyYAML otherwise keeps the last value and drops
    the others without a word, which in a hand-edited or badly merged input file loses an entry silently."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                repeated = key in seen
            except TypeError:
                continue  # Unhashable; SafeLoader's own construct_mapping raises a clearer error for it.
            if repeated:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark, f"found duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def safe_load_yaml_unique_keys(stream):
    """
    ``yaml.safe_load()``, but raising ``yaml.constructor.ConstructorError`` on a mapping that repeats a key,
    rather than keeping the last value. Use it for input files people edit or merge by hand.
    """
    return yaml.load(stream, Loader=_UniqueKeySafeLoader)


def get_config():
    """
    Retrieve the configuration data from the 'config.yaml' file.

    :return: The configuration data loaded from the 'config.yaml' file.
    """
    global config_yaml
    if config_yaml is not None:
        return config_yaml

    cname = get_repo_root() / "config.yaml"
    with open(cname) as yaml_file:
        config_yaml = yaml.safe_load(yaml_file)
    return config_yaml


# What biolink_version may be: a Biolink Model release tag (v4.6.0, v4.2.6-rc5) or a full, lowercase commit SHA.
_BIOLINK_TAG_RE = re.compile(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?")
GIT_SHA_RE = re.compile(r"[0-9a-f]{40}")


def check_biolink_version(biolink_version: str) -> None:
    """Raise ``ValueError`` unless ``biolink_version`` is a Biolink Model release tag or a 40-character commit SHA.

    Both are git refs, so a checked version goes into a GitHub URL unchanged. A release number without the ``v``
    (``"4.6.0"``) is refused rather than corrected: ``config.yaml`` and the vendored manifest are compared as
    strings, so accepting two spellings of one release would make a vendored version look like another one.
    """
    if _BIOLINK_TAG_RE.fullmatch(biolink_version) or GIT_SHA_RE.fullmatch(biolink_version):
        return
    hint = f" Write it as v{biolink_version}." if _BIOLINK_TAG_RE.fullmatch(f"v{biolink_version}") else ""
    raise ValueError(
        f"{biolink_version!r} is not a Biolink Model release tag (such as v4.6.0) or a 40-character commit SHA.{hint}"
    )


@cache
def get_biolink_model_toolkit(biolink_version):
    """
    Return a BMT Toolkit object for the specified Biolink Model version.

    Cached per version: constructing a Toolkit reads ``biolink-model.yaml`` (from GitHub, for a version
    that isn't vendored) and parses it through linkml, and callers construct one far more often than the handful of distinct
    versions in play would suggest. ``write_compendium`` builds a ``NodeFactory`` -- and therefore a
    Toolkit -- on every call, and the chemical build calls it once per entry in
    ``config.yaml: chemical_outputs``, so an uncached Toolkit meant eight fetches and eight full
    model parses in a single rule. A build uses exactly one ``biolink_version``, so in practice this
    cache holds one entry.

    Every caller in the process gets the same Toolkit, so treat it as read-only: anything set on it is
    seen by every later caller. BMT offers no read-only view to enforce that; nothing in Babel sets
    state on it today. Unlike icRDF (see ``write_compendium``'s ``ic_factory``), keeping it for the
    life of the process is cheap next to a full model parse per caller.

    For the version vendored in ``input_data/biolink_model/`` -- always ``config.yaml: biolink_version``,
    which a unit test enforces -- the Toolkit is built from the committed ``biolink-model.yaml`` and
    ``predicate_mapping.yaml``, with no network access (see ``src/utils/biolink_model.py``). Any other
    version is fetched from GitHub, both files at that version's tag or commit. The predicate map is
    always passed explicitly: left to itself, bmt downloads it from the Biolink release bmt was written
    for (its ``LATEST_BIOLINK_RELEASE``), whichever model the Toolkit is built from.

    Pass the version string from config.yaml (``biolink_version`` key): a release tag, with its ``v``, or a
    Git commit SHA (see ``check_biolink_version()``).
    Always use mapped class URIs from the returned toolkit
    (e.g. ``get_element(x)["class_uri"]`` → ``"biolink:ChemicalEntity"``), not raw
    element names.

    :param biolink_version: The Biolink Model version to use (e.g. ``"v4.6.0"`` or a commit SHA).
    :return: A Toolkit instance from the bmt library using the specified Biolink version.
    :raises ValueError: If ``biolink_version`` is neither a release tag nor a commit SHA.
    """
    # Deferred: src.utils.biolink_model imports this module.
    from src.utils.biolink_model import raw_github_url, vendored_biolink_file  # noqa: PLC0415

    check_biolink_version(biolink_version)
    schema = vendored_biolink_file("biolink-model.yaml", biolink_version)
    predicate_map = vendored_biolink_file("predicate_mapping.yaml", biolink_version)
    if schema is not None and predicate_map is not None:
        return Toolkit(str(schema), predicate_map=str(predicate_map))
    return Toolkit(
        raw_github_url(biolink_version, "biolink-model.yaml"),
        predicate_map=raw_github_url(biolink_version, "predicate_mapping.yaml"),
    )


def get_biolink_prefix_map():
    """
    Get the prefix map for the BioLink Model, for ``config.yaml: biolink_version``.

    Read from the copy vendored in ``input_data/biolink_model/`` when that is the configured version, which
    a unit test enforces, and otherwise fetched from GitHub (see ``src/utils/biolink_model.py``).

    :return: The prefix map for the BioLink Model.
    :raises RuntimeError: If the BioLink version is not supported.
    :raises ValueError: If ``biolink_version`` is neither a release tag nor a commit SHA.
    """
    # Deferred: src.utils.biolink_model imports this module.
    from src.utils.biolink_model import vendored_biolink_file  # noqa: PLC0415

    config = get_config()
    biolink_version = config["biolink_version"]
    check_biolink_version(biolink_version)
    # From v4.0.0 on, read the hyphenated biolink-model-prefix-map.json: v4.5.0 deleted the underscored
    # biolink_model_prefix_map.json, which earlier v4 releases ship beside it as a stale copy (no ICD-11, METPO or
    # MOD, and ICD10 expanding to an ICD-9-CM URL).
    #
    # strict=False because the hyphenated map gives two prefixes one URI (icd11 and icd11.foundation are both
    # http://id.who.int/icd/entity/), which curies otherwise rejects. Babel writes neither prefix, so which of the two
    # compress() picks for such an IRI doesn't matter here. Both paths below need it: the vendored copy is the same
    # file.
    vendored = vendored_biolink_file("biolink-model-prefix-map.json", biolink_version)
    if vendored is not None:
        return curies.Converter.from_prefix_map(vendored, strict=False)
    if biolink_version.startswith(("v1.", "v2.")):
        raise RuntimeError(f"Biolink version {biolink_version} is not supported.")
    if biolink_version.startswith("v3."):
        # biolink-model v3.* releases keeps the prefix map in a different place.
        return curies.Converter.from_prefix_map(
            f"https://raw.githubusercontent.com/biolink/biolink-model/{biolink_version}/prefix-map/biolink-model-prefix-map.json"
        )
    else:
        # biolink-model v4.0.0 and beyond (including commit SHAs) is in the /project directory.
        return curies.Converter.from_prefix_map(
            f"https://raw.githubusercontent.com/biolink/biolink-model/{biolink_version}/project/prefixmap/biolink-model-prefix-map.json",
            strict=False,
        )


def get_memory_usage_summary():
    """
    Provide a short summary of current memory usage to write into logs.

    :return: A string summarizing current memory usage.
    """
    process = psutil.Process()
    process.memory_percent()
    mem_info = process.memory_info()

    return f"Using {process.memory_percent():.2f}% of available memory (RSS: {format_size(mem_info.rss, binary=True)}, VMS: {format_size(mem_info.vms, binary=True)})"
