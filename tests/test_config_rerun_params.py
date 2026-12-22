"""Tests that a rule declares the config.yaml values it reads, so that Snakemake reruns it when one is edited.

Snakemake reruns a rule when its params, inputs or outputs change, but not when a value that its ``run:`` block, or the
Python that block calls, looks up in the config does. Without a param, a local build that reuses its outputs silently
keeps the old result (#1299, #1469). tests/config_reads.py finds what each rule reads, for every rule in the real
Snakefile, so a new rule or a new read is checked without being listed here.
"""

import ast
import functools
import importlib
import sys
from types import SimpleNamespace

import pytest

import src.util
from src import node
from src.babel_utils import unique_prefixes_from_config, write_compendium
from src.categories import CHEMICAL_ENTITY
from src.createcompendia import anatomy, chemicals, protein
from src.snakefiles.util import WRITE_COMPENDIUM_CONFIG_KEYS, get_all_compendia
from src.util import get_config
from tests import config_reads
from tests.config_reads import LoadedSnakefile, load_snakefile, module_level_config_reads, trace, trace_rule

pytestmark = pytest.mark.unit

# Where files are read and written. These reach a rule through its input and output paths, so they need no param.
PATH_KEYS = {"download_directory", "input_directory", "intermediate_directory", "output_directory", "tmp_directory"}

# Settings that change how a rule does its work but not what it writes, so no rule needs to rerun for them.
NO_EFFECT_ON_OUTPUT = {
    "babel",  # the project's URL, sent in the User-Agent header of a download
    "build",  # the branch name, sent in the same header
    "duckdb_config",  # DuckDB's memory and thread settings
    "sparql",  # how often, and how patiently, to retry a query
}

# (rule, config.yaml key) -> why the rule reads the value without declaring it. Add one only when a rerun would be wrong
# or harmful, not to save a param. An entry that is no longer true fails the test, so delete it when you fix it.
UNDECLARED_ON_PURPOSE = {
    ("get_icrdf", "biolink_version"): "only checks that the download loads; a rerun would download it again",
    ("get_icrdf", "ubergraph_iri_stem_to_prefix_map"): "only checks that the download loads, as above",
    ("get_drugbank_vocabulary", "drugbank_version"): "a rerun would delete a file that can't be downloaded again now",
    ("download_umls", "umls"): "declared by #1241",
    ("download_umls", "umls_version"): "declared by #1241",
    ("download_rxnorm", "rxnorm_version"): "declared by #1241",
    ("chemical_compendia", "chemical_extra_prefixes_by_biolink_class"): "declared by #1135",
    ("disease_compendia", "disease_extra_prefixes_by_biolink_class"): "declared by #1135",
    ("process_compendia", "process_extra_prefixes_by_biolink_class"): "declared by #1135",
    ("protein_compendia", "protein_extra_prefixes_by_biolink_class"): "declared by #1135",
    ("get_disease_obo_relationships", "disease_xref_prefixes"): "declared by #1135",
    ("get_disease_doid_relationships", "disease_xref_prefixes"): "declared by #1135",
}

# Rules whose reads tests/config_reads.py can't follow, and why that is acceptable.
NOT_FOLLOWED = {
    "report_source_impact": "runs a developer tool as a separate program; run by hand, and no build depends on it",
}


# EVERY RULE IN THE SNAKEFILE


@pytest.fixture(scope="module")
def workdir(tmp_path_factory):
    """A directory to load the Snakefile in."""
    return tmp_path_factory.mktemp("snakefile")


@pytest.fixture(scope="module")
def snakefile(workdir):
    """The real Snakefile, loaded with the real config.yaml."""
    return load_snakefile(workdir, get_config())


@pytest.fixture(scope="module")
def traces(snakefile):
    """What each rule reads from the config, as {rule name: Trace}."""
    return {name: trace_rule(snakefile, rule) for name, rule in snakefile.rules.items()}


def _changed_values(value):
    """Yield edits of a config value to try, since the Snakefile rejects some (an unknown file name, an empty list)."""
    if isinstance(value, dict):
        for edit in (0, 1):
            yield {k: list(_changed_values(v))[edit] for k, v in value.items()}
    elif isinstance(value, list):
        yield [*value, next(_changed_values(value[-1])) if value else "changed"]
        yield value[:-1]
    else:
        changed = (
            not value if isinstance(value, bool) else value + 1 if isinstance(value, (int, float)) else f"{value}x"
        )
        yield changed
        yield changed


def _load_with_changed_value(workdir, key):
    """Load the Snakefile as if one config.yaml value had been edited."""
    errors = []
    for changed in _changed_values(get_config()[key]):
        try:
            return load_snakefile(workdir, {**get_config(), key: changed})
        except Exception as error:  # noqa: BLE001 -- whatever the Snakefile raises for a value it rejects.
            errors.append(repr(error))
    pytest.fail(f"The Snakefile doesn't load with any edit of {key} that _changed_values() makes: {errors}")


def test_loading_an_unedited_config_changes_no_rule(workdir, snakefile):
    """Should find every rule unchanged when nothing was edited, or the test below would pass whatever was declared."""
    again = load_snakefile(workdir, get_config())
    assert [name for name in snakefile.rules if again.compared(name) != snakefile.compared(name)] == []


def test_every_rule_declares_the_config_values_it_reads(workdir, snakefile, traces):
    """Should find that editing any config.yaml value changes the params, inputs or outputs of every rule reading it.

    Edits each value in turn and loads the Snakefile again, so a value counts as declared however it gets there: as a
    param of any name, through get_write_compendium_config(), or in a path. Each top-level key is edited as a whole, so
    a rule that reads one entry of it and declares another isn't caught.
    """
    readers = {}
    for name, found in traces.items():
        for key in found.reads.keys() - PATH_KEYS - NO_EFFECT_ON_OUTPUT:
            readers.setdefault(key, []).append(name)
    undeclared = {}
    for key, names in readers.items():
        edited = _load_with_changed_value(workdir, key)
        for name in names:
            # An edit that removes the rule or renames it leaves nothing to rerun.
            if name in edited.rules and edited.compared(name) == snakefile.compared(name):
                undeclared[(name, key)] = traces[name].reads[key]

    messages = [
        f"rule {name} reads {key} ({' → '.join(path)}) but doesn't declare it, so editing it won't rerun the rule: add "
        f'{key}=config["{key}"] to its params'
        for (name, key), path in sorted(undeclared.items())
        if (name, key) not in UNDECLARED_ON_PURPOSE
    ]
    messages += [
        f"UNDECLARED_ON_PURPOSE lists {entry}, but that rule now declares the value or doesn't read it: delete the entry"
        for entry in sorted(UNDECLARED_ON_PURPOSE.keys() - undeclared.keys())
    ]
    assert not messages, "\n" + "\n".join(messages)


@pytest.mark.parametrize(
    ("rule", "module", "constant", "edited"),
    [
        (
            "get_anatomy_po_label_relationships",
            anatomy,
            "PO_LABEL_MATCH_REJECTED_PAIRS",
            anatomy.PO_LABEL_MATCH_REJECTED_PAIRS | {("NCIT:C0", "PO:0")},
        ),
        ("get_protein_ncit_umls_relationships", protein, "PROTEIN_UMLS_NCIT_BAD_MAPPINGS", {}),
    ],
)
def test_editing_a_hand_kept_list_of_bad_pairs_reruns_its_rule(
    workdir, snakefile, monkeypatch, rule, module, constant, edited
):
    """Should rerun the rule that filters a concord when a pair is added to, or removed from, the Python constant
    listing the pairs it leaves out. check_po_curies_are_kept() tells a maintainer to add one, and without a param the
    next run would reuse the old concord and fail the same way."""
    monkeypatch.setattr(module, constant, edited)
    assert load_snakefile(workdir, get_config()).compared(rule) != snakefile.compared(rule)


def test_every_config_read_can_be_followed(traces):
    """Should be able to tell which config.yaml value each read is of, so that the test above misses none."""
    problems = {name: found.problems for name, found in traces.items() if found.problems}
    assert problems.keys() == NOT_FOLLOWED.keys(), "\n" + "\n".join(
        f"rule {name}: {problem}" for name in sorted(problems) for problem in problems[name]
    )


def test_every_unique_prefixes_entry_is_read_by_a_rule(traces):
    """Should find each ``*_unique_prefixes`` entry read by some rule, or editing it would change nothing.

    The test above checks that what a rule reads is declared, not that what is declared is read: a builder that stopped
    calling unique_prefixes_from_config() would leave its entry, and its rule's param, doing nothing.
    """
    read = set().union(*(found.reads for found in traces.values()))
    assert {key for key in get_config() if key.endswith("_unique_prefixes")} - read == set()


def test_no_config_value_is_read_on_import():
    """Should find no get_config() call that runs on import, since its value would reach a rule unseen."""
    assert module_level_config_reads() == []


# FOLLOWING CODE TO ITS CONFIG READS
#
# trace() follows only code under src/, so these start from real functions there where one has the shape being tested.


def _trace(source, **names):
    """Trace some code as if it were a ``run:`` block that could see ``names``."""
    return trace(ast.parse(source).body, names, {"config"})


@pytest.mark.parametrize(
    "source, names, key",
    [
        pytest.param('config["release_name"]', {}, "release_name", id="config-in-run-block"),
        pytest.param('config.get("release_name", "")', {}, "release_name", id="get-with-default"),
        pytest.param('get_config()["release_name"]', {}, "release_name", id="get_config"),
        pytest.param('settings = get_config()\nprint(settings["release_name"])', {}, "release_name", id="variable"),
        pytest.param('shell("echo {config[release_name]}")', {}, "release_name", id="shell-command"),
        pytest.param("classify()", {"classify": chemicals.create_typed_sets}, "chemical_type_order", id="function"),
        pytest.param("run(classify)", {"classify": chemicals.create_typed_sets}, "chemical_type_order", id="callback"),
        pytest.param("SynonymFactory(d)", {"SynonymFactory": node.SynonymFactory}, "common", id="class-self.config"),
        pytest.param("src.util.get_biolink_prefix_map()", {"src": src}, "biolink_version", id="cached-function"),
        pytest.param(
            "from src.node import SynonymFactory\nSynonymFactory(d)", {}, "common", id="import-inside-the-code"
        ),
        pytest.param(
            'read("gene_unique_prefixes")',
            {"read": unique_prefixes_from_config},
            "gene_unique_prefixes",
            id="key-passed",
        ),
        pytest.param("files(config)", {"files": get_all_compendia}, "anatomy_outputs", id="config-passed"),
    ],
)
def test_a_config_read_is_found(source, names, key):
    """Should find the config.yaml value that some code reads, directly or in what it calls, with no problem."""
    found = _trace(source, **names)
    assert key in found.reads
    assert found.problems == []


@pytest.mark.parametrize(
    "obj, key",
    [
        pytest.param(functools.partial(chemicals.create_typed_sets, None), "chemical_type_order", id="partial"),
        pytest.param(object.__new__(node.SynonymFactory), "common", id="instance"),
    ],
)
def test_an_object_is_followed_to_the_code_behind_it(obj, key):
    """Should find the reads of the function a partial() wraps, and of the class a ready-made object belongs to."""
    assert key in _trace("thing.run()", thing=obj).reads


def test_a_rule_that_runs_a_script_is_a_problem():
    """Should report a rule with a script:, whose code is in a file that trace_rule() doesn't open."""
    rule = SimpleNamespace(run_func=print, norun=False, script="analyse.py", notebook=None, wrapper=None)
    assert trace_rule(None, rule).problems


def test_a_config_read_on_import_is_found(tmp_path):
    """Should find get_config() in a module-level value, class body, or a def's decorator, default or annotation, but
    not inside a function's body or under tools/."""
    source = """
LIMIT = get_config()["limit"]


class Settings:
    prefixes = {"all": get_config()["prefixes"]}

    def later(self):
        return get_config()["later"]


@cache(get_config()["size"])
def defaulted(limit=get_config()["default"], *, other=get_config()["keyword"]) -> get_config()["returns"]:
    return lambda x=get_config()["lambda"]: x
"""
    (tmp_path / "tools").mkdir()
    (tmp_path / "module.py").write_text(source)
    (tmp_path / "tools" / "cli.py").write_text(source)
    assert sorted(module_level_config_reads(tmp_path)) == [f"module.py:{n}" for n in (12, 13, 13, 13, 2, 6)]


def test_a_snakefile_function_is_followed():
    """Should find the reads in a function a snakefile defines, which a ``run:`` block then calls."""
    snakefile = LoadedSnakefile({}, [("x.snakefile", 'def pick_roots():\n    return config["food_ncit_roots"]\n')])
    found = trace(ast.parse("write(pick_roots())").body, {}, {"config"}, snakefile.assignments)
    assert found.reads == {"food_ncit_roots": ("run", "pick_roots")}
    assert found.problems == []


def test_a_snakefile_variable_is_followed():
    """Should find the value behind a variable set at the top of a snakefile, which a ``run:`` block then uses."""
    assignments = {"files": [ast.parse('config["gene_outputs"]', mode="eval").body]}
    found = trace(ast.parse("check(files)").body, {}, {"config"}, assignments)
    assert found.reads == {"gene_outputs": ("run", "files")}


@pytest.mark.parametrize(
    "source, names",
    [
        pytest.param('config[prefix + "_outputs"]', {}, id="key-worked-out"),
        pytest.param("for key in keys:\n    config[key]", {}, id="key-from-a-loop"),
        pytest.param("read(key)", {"read": unique_prefixes_from_config}, id="key-passed-as-a-variable"),
        pytest.param("read_all = map(read, keys)", {"read": unique_prefixes_from_config}, id="key-reader-not-called"),
        pytest.param("settings = config", {}, id="config-copied"),
        pytest.param("elsewhere(config)", {}, id="config-passed-out-of-src"),
        pytest.param("config.items()", {}, id="config-read-whole"),
        pytest.param('shell("uv run some-tool")', {}, id="another-program"),
        pytest.param('shell("cd {params.dir} && uv run some-tool")', {}, id="another-program-after-cd"),
        pytest.param("shell(\"bash -c 'python -m tool'\")", {}, id="another-program-in-bash"),
        pytest.param('subprocess.run(["uv", "run", "tool"])', {}, id="another-program-as-a-list"),
        pytest.param('def get(key):\n    return config[key]\nget("x")', {}, id="key-is-a-parameter-of-a-def-in-run"),
    ],
)
def test_a_read_that_cannot_be_followed_is_a_problem(source, names):
    """Should report a read whose key can't be told from the source, rather than leave it out."""
    assert _trace(source, **names).problems


def test_a_snakefile_function_taking_the_key_is_a_problem():
    """Should report a snakefile function that reads the key it is passed, since its callers aren't checked."""
    snakefile = LoadedSnakefile({}, [("x.snakefile", "def get(key):\n    return config[key]\n")])
    assert trace(ast.parse('get("release_name")').body, {}, {"config"}, snakefile.assignments).problems


# Shapes no code under src/ has yet, in a scratch module that the tracer is told is under src/.
SCRATCH_SHAPES = """
from src.util import get_config


def nested_key():
    def inner(key):
        return get_config()[key]

    return inner("release_name")


class Reader:
    def __init__(self):
        self.config = get_config()

    def value(self, key):
        return self.config[key]


def needs_config(config):
    return config["secret_key"]
"""


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """The module SCRATCH_SHAPES, imported as if it were under src/."""
    (tmp_path / "scratch_shapes.py").write_text(SCRATCH_SHAPES)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(config_reads, "SRC_DIR", tmp_path)
    module = importlib.import_module("scratch_shapes")
    yield module
    del sys.modules["scratch_shapes"]


@pytest.mark.parametrize(
    "source, name",
    [
        pytest.param("thing()", "nested_key", id="key-is-a-parameter-of-a-nested-def"),
        pytest.param("thing()", "Reader", id="key-is-a-parameter-of-a-method"),
        pytest.param("run(thing)", "needs_config", id="config-reader-passed-uncalled"),
        pytest.param("run(partial(thing))", "needs_config", id="config-reader-in-a-partial"),
    ],
)
def test_a_read_in_src_that_cannot_be_followed_is_a_problem(scratch, source, name):
    """Should report, rather than crash on or skip, a read in src/ whose key can't be tied to a call."""
    assert _trace(source, thing=getattr(scratch, name), partial=functools.partial).problems


def test_a_partial_that_binds_the_key_is_followed():
    """Should read partial(reader, "key") as a call that passes the key, with nothing left to report."""
    found = _trace(
        'run(partial(read, "gene_unique_prefixes"))', read=unique_prefixes_from_config, partial=functools.partial
    )
    assert "gene_unique_prefixes" in found.reads
    assert found.problems == []


# SETTINGS write_compendium() READS


class _RecordingConfig(dict):
    """A config that remembers which of its top-level keys were read."""

    def __init__(self, config):
        super().__init__(config)
        self.read = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)


def test_write_compendium_config_keys_are_the_ones_write_compendium_reads(tmp_path, monkeypatch):
    """Should list exactly the config.yaml keys, other than directories, that writing a compendium reads.

    Runs the real write_compendium() and the factories it builds over one clique. A key it starts to read has to be
    added to WRITE_COMPENDIUM_CONFIG_KEYS, which adds it to every rule's param, and one it stops reading removed.
    """
    downloads = tmp_path / "downloads"
    config = _RecordingConfig(
        {**get_config(), "download_directory": str(downloads), "output_directory": str(tmp_path / "outputs")}
    )
    for common_files in get_config()["common"].values():
        for common_file in common_files:
            path = downloads / "common" / common_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
    icrdf = tmp_path / "icRDF.tsv"
    icrdf.write_text("http://purl.obolibrary.org/obo/CHEBI_15377\t50.0\n")
    monkeypatch.setattr(src.util, "config_yaml", config)

    write_compendium([], [["CHEBI:15377"]], "Test.txt", CHEMICAL_ENTITY, {}, icrdf_filename=str(icrdf))

    assert (tmp_path / "outputs" / "compendia" / "Test.txt").read_text().count("\n") == 1
    assert config.read - PATH_KEYS == set(WRITE_COMPENDIUM_CONFIG_KEYS)
