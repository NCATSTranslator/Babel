"""The lenient counterpart of ``Text.get_prefix()``, for code that must not raise on a colonless identifier.

``Text.get_prefix()`` (``src/util.py``) raises ``ValueError`` when an identifier has no colon. That is right for
code reading a finished compendium, which ``write_compendium()`` has already checked with ``curie_format_problem()``,
or a CURIE that ``curies.Converter.compress()`` built: a colonless value there is a bug worth stopping on.

Code reading anything earlier in the pipeline uses :func:`prefix_or_whole` instead. ``read_concords()`` checks a
concord's columns, not their contents, so neither an ids file, a concord nor an UberGraph query result has had its
CURIEs checked yet. A colonless value there must either reach ``write_compendium()``, which reports every malformed
CURIE in a compendium at once (#1109), or be filtered out by the code that met it (UberGraph's blank nodes,
``t27502167``), or be shown by a diagnostic tool such as the source-impact report, whose job is to surface bad
input. Raising on the first one would do none of those.

``glom()`` and the other compendium-building functions in ``src/babel_utils.py`` split inline rather than call this,
because they run once per member of every merge, where the cost of a Python call shows.
"""


def prefix_or_whole(curie: str) -> str:
    """Return the text before the first colon of ``curie``, case unchanged, or all of ``curie`` if it has no colon.

    A colonless identifier comes back as its own prefix, so it is counted, filtered or reported under that name
    instead of raising, as ``Text.get_prefix()`` would. Takes a ``str`` only, not a ``LabeledID``.
    """
    return curie.partition(":")[0]
