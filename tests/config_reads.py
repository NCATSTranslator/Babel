"""Work out which config.yaml values each Snakemake rule reads, for tests/test_config_rerun_params.py.

Snakemake reruns a rule when its params, inputs or outputs change, but not when a config.yaml value that its ``run:``
block looks up for itself does. To find those values without running anything, trace_rule() starts at the rule's ``run:``
block and follows every function and class under ``src/`` that it names, and that those name in turn, noting each read
of the config on the way.

It reads the source rather than running the rule, so it follows every branch, and a class counts as all of its methods.
That can report a value the rule never reaches, which is the safe way to be wrong. Anything it can't follow (a key
worked out at run time, the config copied into another variable) is reported as a problem, never skipped, so that the
test can't pass by having looked at too little.
"""

import ast
import functools
import importlib
import inspect
import re
import sys
import textwrap
import types
from collections import deque
from dataclasses import dataclass, field

import pytest
import snakemake.api  # Also loads snakemake.workflow, which fails with a circular import if it is imported first.
import yaml
from snakemake.api import SnakemakeApi
from snakemake.settings.types import ConfigSettings, OutputSettings, ResourceSettings

from src.util import get_repo_root

REPO_ROOT = get_repo_root()
SRC_DIR = REPO_ROOT / "src"

# A config value in a shell command or other format string, e.g. "wget {config[some_url]}".
_FORMATTED_KEY = re.compile(r"\{config\[[\"']?(\w+)")

# A shell command that starts another Python program, whose reads can't be followed from here.
_PYTHON_COMMAND = re.compile(r"^\s*(uv run|python3?)\s")


# LOADING THE SNAKEFILE


@dataclass
class LoadedSnakefile:
    """The real Snakefile, as Snakemake loaded it."""

    rules: dict  # Rule name -> Snakemake's Rule object.
    compiled: list  # (snakefile path, the Python that Snakemake compiled it to) for each file.

    @functools.cached_property
    def run_blocks(self):
        """The ``run:`` blocks, as {(snakefile path, compiled function name): ast.FunctionDef}."""
        return {
            (path, node.name): node
            for path, code in self.compiled
            for node in ast.walk(ast.parse(code))
            if isinstance(node, ast.FunctionDef) and node.name.startswith("__rule_")
        }

    @functools.cached_property
    def assignments(self):
        """The variables set at the top level of a snakefile, as {name: [expression assigned to it]}."""
        found = {}
        for _, code in self.compiled:
            for node in ast.parse(code).body:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            found.setdefault(target.id, []).append(node.value)
        return found

    def compared(self, rule_name):
        """Return what Snakemake compares to decide whether a rule must rerun, other than its code and file times.

        Like Snakemake's own record of a finished job, this ignores the params' names and order, and leaves out any
        param or input that is a function.
        """
        rule = self.rules[rule_name]
        return tuple(
            frozenset(repr(value) for value in values if not callable(value))
            for values in (rule.params, rule.input, rule.output)
        )


_captured = []
_parsed = {}


def capture(workflow):
    """Keep the workflow of the Snakefile being loaded. Called by the wrapper Snakefile load_snakefile() writes."""
    _captured.append(workflow)


def load_snakefile(workdir, config):
    """Load the repository's Snakefile through Snakemake with the dict ``config`` as its config.yaml.

    :param workdir: The directory to load it in, since the Snakefile's ``configfile:`` is read relative to the directory
        Snakemake runs in. It can be used again for the next load.
    """
    # In the config's own order: Snakemake compares a dict param by its repr(), so sorting the keys would make every rule
    # with one look changed, whatever was edited.
    (workdir / "config.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    wrapper = workdir / "Snakefile"
    wrapper.write_text(
        f'include: "{REPO_ROOT / "Snakefile"}"\n\nfrom tests.config_reads import capture\n\ncapture(workflow)\n'
    )
    # Snakemake compiles each snakefile to Python and keeps only the result, so keep the Python too. Its own record of a
    # rule's source (Rule.run_func_src) is no substitute: it drops lines from statements that span several. Compiling is
    # most of the cost of a load and doesn't depend on the config, so each file is compiled once.
    compiled = []
    parse = snakemake.workflow.parse

    def recording_parse(snakefile, workflow, linemap, rulecount=0, **kwargs):
        path = snakefile.get_path_or_uri(secret_free=True)
        if (path, rulecount) not in _parsed:
            lines = {}
            _parsed[(path, rulecount)] = (
                *parse(snakefile, workflow, linemap=lines, rulecount=rulecount, **kwargs),
                lines,
            )
        code, new_rulecount, lines = _parsed[(path, rulecount)]
        linemap.update(lines)
        compiled.append((path, code))
        return code, new_rulecount

    _captured.clear()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.chdir(workdir)
        monkeypatch.setenv("TMPDIR", str(workdir))  # The Snakefile sets TMPDIR; this puts the old value back after.
        monkeypatch.setattr(snakemake.workflow, "parse", recording_parse)
        with SnakemakeApi(OutputSettings(quiet={"all"})) as api:
            api.workflow(
                resource_settings=ResourceSettings(),
                config_settings=ConfigSettings(),
                snakefile=wrapper,
                workdir=workdir,
            ).list_rules()
    (workflow,) = _captured
    return LoadedSnakefile({rule.name: rule for rule in workflow.rules}, compiled)


# FOLLOWING THE CODE


@dataclass
class Trace:
    """What was found by following one rule's code."""

    reads: dict = field(default_factory=dict)  # config.yaml key -> the shortest call path to a read of it.
    problems: list = field(default_factory=list)  # Reads that couldn't be followed, as messages.


def trace_rule(snakefile, rule):
    """Return the Trace of a rule's ``run:`` or ``shell:`` block; an empty one if it has neither."""
    if rule.run_func is None or rule.norun:
        return Trace()
    if rule.script or rule.notebook or rule.wrapper:
        return Trace(problems=["run: uses script:, notebook: or wrapper:, which tests/config_reads.py can't follow"])
    code = rule.run_func.__code__
    block = snakefile.run_blocks[(code.co_filename, code.co_name)]
    return trace(block.body, rule.run_func.__globals__, {"config"}, snakefile.assignments)


def trace(body, env, config_names=frozenset(), assignments=None):
    """Follow some code, and everything under ``src/`` it names, to each config.yaml value it reads.

    :param body: The code to start from, as a list of AST nodes.
    :param env: The global names that code can see.
    :param config_names: The variables in it that hold the config, as ``config`` does in a ``run:`` block.
    :param assignments: Snakefile-level variables, as in LoadedSnakefile, whose values are followed too.
    """
    result = Trace()
    assignments = assignments or {}
    # Breadth first, so the first path to reach a read is the shortest.
    queue = deque([(body, env, frozenset(config_names), ("run",))])
    seen = set()
    while queue:
        nodes, scope, names, path = queue.popleft()
        code = _Code(nodes, scope, names)
        for key in code.keys:
            result.reads.setdefault(key, path)
        result.problems += [f"{' → '.join(path)}: {problem}" for problem in code.problems]

        for function in code.uncalled:
            if _analyse(function, frozenset()).key_parameters:
                result.problems.append(
                    f"{' → '.join(path)}: can't tell which config value {function.__name__} reads when it is called "
                    "later; call it here with the key as a string literal"
                )
        followed = [(obj, frozenset()) for obj in code.references]
        for call, function in code.calls:
            taken = _config_parameters(call, function, code)
            if taken:
                followed.append((function, taken))
            for parameter in _analyse(function, frozenset()).key_parameters:
                key = _argument(call, function, parameter)
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    result.reads.setdefault(key.value, (*path, function.__name__))
                else:
                    result.problems.append(
                        f"{' → '.join(path)}: can't tell which config value {ast.unparse(call)} reads; pass the key as "
                        "a string literal"
                    )
        for obj, taken in followed:
            if (obj, taken) not in seen:
                seen.add((obj, taken))
                queue.append((*_source(obj), taken | _own_config_names(obj), (*path, obj.__qualname__)))
        if path == ("run",) or path[-1] in assignments:
            for name in code.global_names & set(assignments):
                if name not in seen:
                    seen.add(name)
                    queue.append((assignments[name], env, frozenset(config_names), (*path, name)))
    return result


def _own_config_names(obj):
    """A class may keep the config as ``self.config``, as the factories in src/node.py do."""
    return frozenset({"self.config"}) if isinstance(obj, type) else frozenset()


def _ours(obj):
    """Whether an object is a function or class defined under ``src/``.

    Checked by file rather than module name: Snakemake adds src/snakefiles/ to sys.path, so a snakefile can import
    src/snakefiles/util.py as plain ``util``.
    """
    if not isinstance(obj, (types.FunctionType, type)):
        return False
    filename = getattr(sys.modules.get(obj.__module__), "__file__", None)
    return filename is not None and filename.startswith(str(SRC_DIR))


def _followable(obj):
    """Return the function or class under ``src/`` behind ``obj``, or None. Looks through lru_cache() and partial()."""
    while isinstance(obj, functools.partial):
        obj = obj.func
    if callable(obj):
        obj = inspect.unwrap(obj)
    if isinstance(obj, types.MethodType):
        obj = obj.__func__
    if _ours(obj):
        return obj
    # A module-level instance, whose methods may be called: follow its class.
    return type(obj) if _ours(type(obj)) else None


def _source(obj):
    """Return a function's or class's code, as (AST nodes, global names)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(obj)))
    return tree.body, vars(sys.modules[obj.__module__])


@functools.cache
def _analyse(obj, config_names):
    nodes, scope = _source(obj)
    return _Code(nodes, scope, config_names | _own_config_names(obj))


def _parameters(function):
    """Return a function's parameter names, in order. For a class, those of __init__() without self."""
    if isinstance(function, type):
        return list(inspect.signature(function.__init__).parameters)[1:]
    return list(inspect.signature(function).parameters)


def _argument(call, function, parameter):
    """Return the AST node a call passes for one parameter, or None."""
    for keyword in call.keywords:
        if keyword.arg == parameter:
            return keyword.value
    position = _parameters(function).index(parameter)
    return call.args[position] if position < len(call.args) else None


def _config_parameters(call, function, code):
    """Return the names of the parameters through which a call hands the whole config to a function."""
    return frozenset(
        parameter
        for parameter in _parameters(function)
        if (argument := _argument(call, function, parameter)) is not None and code.is_config(argument)
    )


class _Code:
    """The config reads in one piece of code, and the ``src/`` functions and classes it names."""

    def __init__(self, nodes, scope, config_names):
        self.scope = dict(scope)
        self.config_names = set(config_names)
        self.keys = set()
        self.key_parameters = set()
        self.problems = []
        tree = ast.Module(list(nodes), [])
        walked = list(ast.walk(tree))
        self._read_imports_and_assignments(walked)

        parameters = {arg.arg for node in walked if isinstance(node, ast.arguments) for arg in _all_arguments(node)}
        self.global_names = {node.id for node in walked if isinstance(node, ast.Name)} - parameters
        self.references = []
        self.calls = []
        self.uncalled = set()  # Those of the references that are passed around rather than called.
        callees = {id(node.func) for node in walked if isinstance(node, ast.Call)}
        for node in walked:
            if isinstance(node, (ast.Name, ast.Attribute)) and (obj := _followable(self._resolve(node))):
                self.references.append(obj)
                if id(node) not in callees:
                    self.uncalled.add(obj)
            if isinstance(node, ast.Call) and (function := _followable(self._resolve(node.func))):
                self.calls.append((node, function))
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.keys |= set(_FORMATTED_KEY.findall(node.value))
                if _PYTHON_COMMAND.match(node.value):
                    self.problems.append(f"can't follow the program run by {node.value[:60]!r}")
        self._find_reads(walked, parameters)

    def _read_imports_and_assignments(self, walked):
        """Take in the names that imports inside the code define, and the variables that hold the config."""
        for node in walked:
            if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "src":
                module = importlib.import_module(node.module)
                for alias in node.names:
                    if not hasattr(module, alias.name):
                        importlib.import_module(f"{node.module}.{alias.name}")
                    self.scope[alias.asname or alias.name] = getattr(module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] == "src":
                        module = importlib.import_module(alias.name)
                        name = alias.asname or "src"
                        self.scope[name] = module if alias.asname else sys.modules["src"]
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and _is_get_config(node.value):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                self.config_names |= {ast.unparse(target) for target in targets}

    def _resolve(self, node):
        """Return the object a name or dotted name refers to, or None if that can't be told without running it."""
        if isinstance(node, ast.Name):
            return self.scope.get(node.id)
        if isinstance(node, ast.Attribute):
            owner = self._resolve(node.value)
            if isinstance(owner, (types.ModuleType, type)):
                return getattr(owner, node.attr, None)
        return None

    def is_config(self, node):
        """Whether an expression is the whole config."""
        if _is_get_config(node):
            return True
        return isinstance(node, (ast.Name, ast.Attribute)) and ast.unparse(node) in self.config_names

    def _find_reads(self, walked, parameters):
        understood = set()  # The ids of the nodes holding the whole config whose use is accounted for.
        for node in walked:
            if isinstance(node, ast.Subscript) and self.is_config(node.value):
                key, holder = node.slice, node.value
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and self.is_config(node.func.value)
            ):
                key, holder = node.args[0], node.func.value
            else:
                continue
            understood.add(id(holder))
            if isinstance(key, ast.Constant):
                self.keys.add(key.value)
            elif isinstance(key, ast.Name) and key.id in parameters:
                self.key_parameters.add(key.id)
            elif isinstance(self._resolve(key), str):
                self.keys.add(self._resolve(key))
            else:
                self.problems.append(f"can't tell which config value {ast.unparse(node)} reads; use a literal key")
        for node in walked:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and _is_get_config(node.value):
                understood.add(id(node.value))
        for call, function in self.calls:
            for parameter in _config_parameters(call, function, self):
                understood.add(id(_argument(call, function, parameter)))
        for node in walked:
            if self.is_config(node) and id(node) not in understood and not isinstance(_context(node), ast.Store):
                self.problems.append(
                    f"line {node.lineno} uses the whole config as {ast.unparse(node)}; read one value from it by name"
                )


def _context(node):
    return getattr(node, "ctx", None)


def _all_arguments(node):
    extra = [arg for arg in (node.vararg, node.kwarg) if arg]
    return [*node.posonlyargs, *node.args, *node.kwonlyargs, *extra]


def _is_get_config(node):
    return (
        isinstance(node, ast.Call)
        and (getattr(node.func, "id", None) or getattr(node.func, "attr", None)) == "get_config"
        and not node.args
    )


def module_level_config_reads(root=SRC_DIR):
    """Return each ``get_config()`` call under ``src/`` that runs on import, as ``path:line`` relative to it.

    A value read on import ends up in a constant, which trace() doesn't follow. Leaves out src/tools/, whose command
    lines no ``run:`` block imports.
    """
    found = []
    for path in sorted(set(root.rglob("*.py")) - set((root / "tools").rglob("*.py"))):
        pending = list(ast.parse(path.read_text()).body)
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if _is_get_config(node):
                found.append(f"{path.relative_to(root)}:{node.lineno}")
            pending += ast.iter_child_nodes(node)
    return found
