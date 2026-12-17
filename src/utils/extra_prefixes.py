"""Read a pipeline's ``<pipeline>_extra_prefixes_by_biolink_class`` map from config.yaml.

``write_compendium()`` keeps only the prefixes the Biolink Model registers for a clique's class, plus any
``extra_prefixes`` it is given, and drops every other identifier silently -- after ``glom()`` has already merged
cliques on it. Each pipeline that ships an unregistered prefix anyway names it in config.yaml, keyed by Biolink class;
the rationale for that whole family of maps is the comment above ``disease_extra_prefixes_by_biolink_class``, and
``tests/test_extra_prefixes.py`` fails when an entry goes stale.
"""

from collections.abc import Callable

from src.util import get_config

EXTRA_PREFIXES_CONFIG_SUFFIX = "_extra_prefixes_by_biolink_class"


def extra_prefixes_from_config(config_key: str) -> Callable[[str], list[str]]:
    """Return a function mapping a Biolink class to the extra prefixes config.yaml grants it.

    The result fits ``write_typed_compendia(extra_prefixes_for=...)`` and can be called directly for a pipeline that
    writes one class. A class with no entry gets an empty list: an exemption argued for one class is never lent to
    another, which is why the map is keyed by class rather than one list per pipeline.

    Call it where the compendium is written, not at import time, so a module can be imported without a complete
    config. Raises ``ValueError`` if the entry is missing, is not a mapping, has a key that isn't a ``biolink:`` class
    URI, or names a prefix that isn't one of the constants in src/prefixes.py, since a misspelt prefix exempts nothing
    without a word.
    """
    from src import prefixes as prefix_constants

    if not config_key.endswith(EXTRA_PREFIXES_CONFIG_SUFFIX):
        raise ValueError(f"{config_key} is not an extra-prefixes key: those end in {EXTRA_PREFIXES_CONFIG_SUFFIX}")
    by_class = get_config().get(config_key)
    if not isinstance(by_class, dict):
        raise ValueError(f"config.yaml: {config_key} must be a mapping of Biolink class to prefixes, not {by_class!r}")
    known = {value for name, value in vars(prefix_constants).items() if name.isupper() and isinstance(value, str)}
    for biolink_class, prefixes in by_class.items():
        if not str(biolink_class).startswith("biolink:"):
            raise ValueError(f"config.yaml: {config_key}: {biolink_class!r} is not a biolink: class URI")
        unknown = [p for p in prefixes if p not in known]
        if unknown:
            raise ValueError(f"config.yaml: {config_key}: {biolink_class}: {unknown} not in src/prefixes.py")

    return lambda biolink_class: list(by_class.get(biolink_class, []))
